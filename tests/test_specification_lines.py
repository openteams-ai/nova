"""What a specification says, drawn as what it means, and its form (#774): a line for each type with the workflow it follows, the types a space
offers in their order. The form saves the record that a table's grid would save. The pages are asked for over the site's own handler, and each
form is sent as a browser without scripts sends it."""
import json
import re

import pytest

import specs
from conftest import M
from nova import specification_effects as effects
from nova import specifications
from nova.web.server import App
from specs import RECORDS, WORKFLOWS, approve, browser_form, change, draft, follows, held, offers, send
from test_carried_workflow import POST
from test_check_together import in_force, task
from test_module_added_pages import _get

HAND = "equipment-loan"


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def line(page: str, label: str, cls: str = "spec-line") -> str:
    """The line of the type ``label``: of a page a line, of a record specification's form a row of its one list of types."""
    starts = [m.start() for m in re.finditer(rf'<li (?:class="{cls}"|data-name=)', page)] + [len(page)]
    rows = (page[a:b].partition("</li></ol>")[0] for a, b in zip(starts, starts[1:]))   # (the last one ends with its list)
    return next(row for row in rows if f"<b>{label}</b>" in row)


def place(fields: dict, tid: str, table: str = "workflows") -> str:
    """The place the form gives the type: ``workflows.3``."""
    return next(k for k, v in fields.items() if k.startswith(f"{table}.") and k.endswith(".type") and v == [tid]).removesuffix(".type")


# ------------------------------------------------------------------------------------------------ the form saves what it did
SAID = [(RECORDS, {"offers": "listed", "types": offers("LoanNote", "Sketch", "EquipmentLoan")}),
        (RECORDS, {"offers": "every", "types": offers("Sketch")}), (RECORDS, {"offers": "every"}),
        (WORKFLOWS, {"workflows": follows(EquipmentLoan=HAND)}), (WORKFLOWS, {"workflows": follows(EquipmentLoan=POST)}), (WORKFLOWS, {})]


@pytest.mark.parametrize(("kind", "says"), SAID)
def test_the_form_sent_as_it_came_leaves_the_record_as_it_was(yard, kind, says):
    ref = draft(yard, kind, about="For the counter", **says)
    before = json.dumps(held(yard, ref))
    send(yard, "liam", f"/records/{ref}/edit", browser_form(yard, "liam", f"/records/{ref}?edit=1"))
    assert json.dumps(held(yard, ref)) == before


def test_a_type_taken_in_one_taken_out_and_the_order_are_saved_as_the_grid_saved_them(yard):
    says = offers("EquipmentLoan", "LoanNote")
    ours, plain = draft(yard, RECORDS, types=says), draft(yard, RECORDS, types=says)
    fields = browser_form(yard, "liam", f"/records/{ours}?edit=1")
    del fields["types.1.type"]                          # the box of the notes, not ticked any more
    page = _get(yard, "liam", f"/records/{ours}?edit=1")
    sketch = re.search(r'<input type="checkbox" name="(types\.\d+\.type)" value="Sketch">', page).group(1)   # there to tick
    send(yard, "liam", f"/records/{ours}/edit", {**fields, sketch: "Sketch"})
    grid = {k: v for k, v in fields.items() if not k.startswith("types")}
    send(yard, "liam", f"/records/{plain}/edit", {**grid, "types": "rows", "types.0.type": "EquipmentLoan", "types.1.type": "Sketch"})
    assert held(yard, ours)["types"] == held(yard, plain)["types"] == offers("EquipmentLoan", "Sketch")


def test_a_workflow_chosen_changed_and_left_to_the_usual_is_saved_as_the_grid_saved_it(yard):
    ours, plain = draft(yard, WORKFLOWS), draft(yard, WORKFLOWS)
    for wid in (POST, HAND):
        fields = browser_form(yard, "liam", f"/records/{ours}?edit=1")
        send(yard, "liam", f"/records/{ours}/edit", {**fields, f"{place(fields, 'EquipmentLoan')}.workflow": wid})
        grid = {k: v for k, v in fields.items() if not k.startswith("workflows")}
        send(yard, "liam", f"/records/{plain}/edit", {**grid, "workflows": "rows", "workflows.0.type": "EquipmentLoan", "workflows.0.workflow": wid})
        assert held(yard, ours)["workflows"] == held(yard, plain)["workflows"] == follows(EquipmentLoan=wid)
    fields = browser_form(yard, "liam", f"/records/{ours}?edit=1")
    send(yard, "liam", f"/records/{ours}/edit", {**fields, f"{place(fields, 'EquipmentLoan')}.workflow": ""})
    assert "workflows" not in held(yard, ours)          # no row is left behind for it


def test_a_new_one_asks_for_no_type_twice_and_has_no_line_that_must_stay_empty(yard):
    fields = browser_form(yard, "liam", f"/records/{WORKFLOWS}/new")
    types = [v[0] for k, v in fields.items() if k.startswith("workflows.") and k.endswith(".type")]
    assert sorted(types) == sorted(effects.followers(yard)) and len(set(types)) == len(types)
    made = send(yard, "liam", f"/records/{WORKFLOWS}", {**fields, "offers": "every", "name": "Lending", f"{place(fields, 'EquipmentLoan')}.workflow": POST})
    assert held(yard, made.removeprefix("/records/"))["workflows"] == follows(EquipmentLoan=POST)


# ------------------------------------------------------------------------------------------------ a line for each type
def test_a_type_that_comes_later_is_a_line_on_its_usual_workflow_and_a_box_not_ticked(yard):
    flows, recs = draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=POST)), draft(yard, RECORDS, types=offers("EquipmentLoan"))
    pages = lambda: (_get(yard, "liam", f"/records/{flows}"), _get(yard, "liam", f"/records/{recs}?edit=1"))   # noqa: E731
    assert not any("Tool loan" in p for p in pages())
    in_force(yard, ("type", {"id": "ToolLoan", "extends": "EquipmentLoan", "label": "Tool loan", "plural": "Tool loans", "workflow": HAND}))
    said, form = pages()
    assert "Its usual workflow:" in line(said, "Tool loan") and "<b>Lend equipment</b>" in line(said, "Tool loan")
    assert re.search(r'<input type="checkbox" name="types\.\d+\.type" value="ToolLoan">', form)


def test_a_line_says_the_workflow_with_its_states_and_offers_the_others_about_the_type(yard):
    flows = approve(yard, draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=POST)))
    said = line(_get(yard, "liam", f"/records/{flows}"), "Equipment loan")
    assert re.findall(r'<span class="spec-state \w+">([^<]+)</span>', said) == ["Asked for", "In the post", "Back"] and "Differs from Standard" in said
    change(yard, flows, name="Yard")
    form = line(_get(yard, "liam", f"/records/{flows}?edit=1"), "Equipment loan")
    assert re.findall(r'<input type="radio" name="workflows\.0\.workflow" value="([^"]*)"( checked)?', form) == [("", ""), ("plain", ""), (POST, " checked")]
    assert "Differs from Standard" in form


def test_a_workflow_about_the_type_that_cannot_be_chosen_is_named_with_the_reason(yard, monkeypatch):
    in_force(yard, ("workflow", {**specs.POSTED, "id": "lend-abroad", "title": "Lend abroad", "start": {"to": "posted"},
                              "edge": [*specs.POSTED["edge"], {"id": "again", "from": "posted", "to": "asked"}]}))
    at = f"/records/{WORKFLOWS}/new"
    said = line(_get(yard, "liam", at), "Equipment loan")
    nots = said.partition("Not offered here")[2]
    assert 'value="lend-abroad"' not in said and "<b>Lend abroad</b>: " in nots and "starts a record in" in nots and "the workflow Lend abroad" not in nots
    shut = App._shut_definition
    monkeypatch.setattr(App, "_shut_definition", lambda self, me, kind, did: did == "lend-abroad" or shut(self, me, kind, did))
    assert "abroad" not in _get(yard, "liam", at).replace("lend-abroad (", "")


def test_a_workflow_the_reader_may_not_open_is_not_named_and_stays_as_it_was_said(yard, monkeypatch):
    ref = draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=POST))
    before = json.dumps(held(yard, ref))
    monkeypatch.setattr(App, "_shut_definition", lambda self, me, kind, did: did == POST)
    for path in (f"/records/{ref}", f"/records/{ref}?edit=1"):
        page = _get(yard, "liam", path)
        assert POST not in page and "Lend by post" not in page and "A workflow you may not open" in line(page, "Equipment loan")
    fields = browser_form(yard, "liam", f"/records/{ref}?edit=1")
    send(yard, "liam", f"/records/{ref}/edit", fields)
    assert json.dumps(held(yard, ref)) == before
    yard.update_record(M(yard, "liam"), ref, {"workflows": None})       # what the line said is not there any more
    with pytest.raises(AssertionError, match="somebody has changed it since"):
        send(yard, "liam", f"/records/{ref}/edit", {**fields, "_version": str(held(yard, ref)["meta"]["versionId"])})


# ------------------------------------------------------------------------------------------------ beside Standard
def test_what_differs_from_standard_is_marked_and_what_comes_to_the_same_is_not(yard):
    of = lambda kind, **said: effects.unlike_standard(yard, kind, said)   # noqa: E731
    kept = list(yard.kept_in_spaces())
    assert of(WORKFLOWS, workflows=follows(EquipmentLoan=HAND)) == set() == of(RECORDS, offers="every", types=offers("Sketch"))
    assert of(WORKFLOWS, workflows=follows(EquipmentLoan=POST)) == {"EquipmentLoan"}
    assert of(RECORDS, offers="listed", types=offers("Sketch")) == set(kept) - {"Sketch"}
    recs = _get(yard, "liam", f"/records/{draft(yard, RECORDS, types=offers('Sketch'))}")
    assert "<b>Sketch</b>" in recs and "Standard offers" in recs and "equipment loans" in recs.partition("Standard offers")[2].partition("</p>")[0]
    assert "Differs from Standard" not in _get(yard, "liam", f"/records/{RECORDS}/standard")


def test_nothing_is_said_of_a_standard_the_reader_may_not_open(yard, monkeypatch):
    ref = draft(yard, RECORDS, types=offers("Sketch"))
    closed = App._record_closed
    monkeypatch.setattr(App, "_record_closed", lambda self, me, r: r == f"{RECORDS}/{specifications.STANDARD}" or closed(self, me, r))
    page = _get(yard, "liam", f"/records/{ref}")
    assert "<b>Sketch</b>" in page and "Standard offers" not in page and "Differs from Standard" not in page


# ------------------------------------------------------------------------------------------------ the page
def test_the_spaces_that_use_it_come_first_and_once_and_no_table_repeats_what_it_says(yard):
    recs = approve(yard, draft(yard, RECORDS, types=offers("EquipmentLoan")))
    shed = specs.space(yard, "Shed", record_specification=recs)
    main = _get(yard, "liam", f"/records/{recs}").partition("<main")[2]
    assert main.count(f'href="/records/{shed}"') == 1 and main.index("Spaces that use it") < main.index("What it says") < main.index("Details")
    details = main.partition("Details")[2]
    assert "Equipment loan" not in details.partition("All values")[0], details[:1500]


def test_a_field_somebody_added_is_there_below_and_a_column_somebody_added_brings_the_grid_back(yard):
    ref = draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=POST))
    doc = json.loads(yard._def_row("type", WORKFLOWS)["source"])
    in_force(yard, ("type", {**doc, "field": [*doc["field"], {"name": "review_by", "type": "date", "label": "Look at it again"}]}))
    yard.update_record(M(yard, "liam"), ref, {"review_by": "2030-05-01"})
    form = _get(yard, "liam", f"/records/{ref}?edit=1")
    assert form.index('class="spec-follows"') < form.index('name="review_by"') and "Look at it again" in _get(yard, "liam", f"/records/{ref}")
    table = next(f for f in doc["field"] if f["name"] == "workflows")
    more = {**table, "column": [*table["column"], {"name": "why", "type": "string", "label": "Why"}]}
    in_force(yard, ("type", {**doc, "field": [more if f is table else f for f in doc["field"]]}))
    form = _get(yard, "liam", f"/records/{ref}?edit=1")
    assert 'name="workflows.0.why"' in form and 'class="spec-follows"' not in form and "Lend by post" not in _get(yard, "liam", f"/records/{ref}").partition('id="says-h"')[2].partition("</section>")[0]


def test_what_a_specification_would_change_says_nothing_of_the_types_it_leaves_to_standard(yard):
    ref = draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=POST))
    said = _get(yard, "liam", f"/records/{ref}").partition("Compared with Standard")[2].partition("</ul>")[0]
    assert "Equipment loan" in said and "Sketch" not in said and "sketch" not in said
