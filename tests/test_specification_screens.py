"""What a screen specification says, drawn as what it means, and its form (#774): a line for each type with its screens side by side, and what the
left panel lists. The form saves what the tables' grids would save; each is sent as a browser without scripts sends it."""
import json
import re

import pytest

import specs
from conftest import M, private
from nova import space_panel
from nova.space_panel import HEADING, KIND, KINDS, OUTLINE, VIEW, VIEWS
from nova.web.server import App
from specs import SCREENS, browser_form, draft, held, send
from test_module_added_pages import _get
from test_screens import but, put
from test_space_panel import SHORT
from test_specification_lines import line, place

PANEL = [{"shows": VIEW, "view": "Board"}, {"shows": HEADING, "text": "Out now"}, {"shows": KIND, "type": "EquipmentLoan", "view": "Calendar"},
         {"shows": KIND, "type": "Sketch"}, {"shows": OUTLINE}]
SHOWN = [{"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}, {"type": "EquipmentLoan", "action": "edit", "screen": "loan-short"}]


@pytest.fixture
def yard(hub):
    specs.lending(hub)
    put(hub, "screen", SHORT, but(SHORT, id="loan-other", title="Loan, item alone"), {"id": "words", "title": "Words", "tab": [{"label": "Said", "fields": ["owned_by", "words"]}]})
    return hub


def slot(fields: dict, tid: str, action: str) -> str:
    """The place the form gives a type's screen: ``screens.2``."""
    return next(k for k, v in fields.items() if k.startswith("screens.") and k.endswith(".action") and v == [action]
                and fields[k.replace(".action", ".type")] == [tid]).removesuffix(".action")


def bare(fields: dict, name: str) -> dict:
    return {k: v for k, v in fields.items() if k != name and not k.startswith(f"{name}.")}


# ------------------------------------------------------------------------------------------------ the form saves what it did
@pytest.mark.parametrize("says", [{}, {"screens": SHOWN}, {"panel": PANEL}, {"screens": SHOWN[:1], "panel": [dict(r) for r in space_panel.STANDARD]}])
def test_the_form_sent_as_it_came_leaves_the_record_as_it_was(yard, says):
    ref = draft(yard, SCREENS, about="For the counter", **says)
    before = json.dumps(held(yard, ref))
    send(yard, "liam", f"/records/{ref}/edit", browser_form(yard, "liam", f"/records/{ref}?edit=1"))
    assert json.dumps(held(yard, ref)) == before


def test_a_screen_added_changed_and_left_to_the_usual_is_saved_as_the_grid_saved_it(yard):
    ours, plain = draft(yard, SCREENS, screens=SHOWN[:1]), draft(yard, SCREENS, screens=SHOWN[:1])
    fields = browser_form(yard, "liam", f"/records/{ours}?edit=1")
    view, new = slot(fields, "EquipmentLoan", "view"), slot(fields, "EquipmentLoan", "edit")
    send(yard, "liam", f"/records/{ours}/edit", {**fields, f"{view}.screen": "loan-other", f"{new}.screen": "loan-short"})
    rows = [{**SHOWN[0], "screen": "loan-other"}, SHOWN[1]]
    send(yard, "liam", f"/records/{plain}/edit", {**bare(fields, "screens"), "screens": "rows",
                                                  **{f"screens.{i}.{c}": v for i, r in enumerate(rows) for c, v in r.items()}})
    assert held(yard, ours)["screens"] == held(yard, plain)["screens"] == rows
    fields = browser_form(yard, "liam", f"/records/{ours}?edit=1")
    send(yard, "liam", f"/records/{ours}/edit", {**fields, f"{slot(fields, 'EquipmentLoan', 'view')}.screen": ""})
    assert held(yard, ours)["screens"] == rows[1:]


def test_a_line_of_the_panel_added_changed_and_taken_out_is_saved_as_the_grid_saved_it(yard):
    ours, plain = draft(yard, SCREENS, panel=PANEL), draft(yard, SCREENS, panel=PANEL)
    fields = browser_form(yard, "liam", f"/records/{ours}?edit=1")
    assert fields["panel.5.shows"] == [""]              # one blank line, for whoever has no script
    sent = {**fields, "panel.5.shows": KINDS, "panel.0.shows": VIEWS, "panel.3.shows": ""}   # what goes with something else is not taken along
    send(yard, "liam", f"/records/{ours}/edit", sent)
    rows = [{"shows": VIEWS}, *PANEL[1:3], PANEL[4], {"shows": KINDS}]
    send(yard, "liam", f"/records/{plain}/edit", {**bare(fields, "panel"), "panel": "rows", **{f"panel.{i}.{c}": v for i, r in enumerate(rows) for c, v in r.items()}})
    assert held(yard, ours)["panel"] == held(yard, plain)["panel"] == rows


# ------------------------------------------------------------------------------------------------ what it says
def test_each_type_has_its_screens_side_by_side_and_one_not_set_says_which_is_used(yard):
    page = _get(yard, "liam", f"/records/{draft(yard, SCREENS, screens=SHOWN)}")
    said = re.sub(r'<span class="spec-acts small">.*?</span>', "", line(page, "Equipment loan"))   # (but for the links beside each)
    said = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", said))
    assert said.split("A new one")[1].split() == "Not set: built from its fields Its page Loan, short Differs from Standard A change Loan, short Differs from Standard".split()
    form = line(_get(yard, "liam", f"/records/{SCREENS}/new"), "Equipment loan")
    offered = re.findall(r'<select name="screens\.\d+\.screen" aria-label="The screen of equipment loan: its page">(.*?)</select>', form)[0]
    assert re.findall(r'<option value="([^"]*)"', offered) == ["", "loan-other", "loan-short"] and "As usual: its fields" in offered   # not one that shows a field it has not


def test_a_type_that_no_other_screen_fits_is_said_and_asks_for_nothing(yard):
    said = line(_get(yard, "liam", f"/records/{SCREENS}/new"), "Loan note")
    new = said.partition("A new one")[2].partition("Its page")[0]
    assert "<select" in new and "Words" in new          # it has the words that one shows
    sketch = line(_get(yard, "liam", f"/records/{SCREENS}/new"), "Picture")
    assert "<select" not in sketch and "<input" not in sketch and "As usual: " in sketch


def test_a_screen_the_reader_may_not_open_is_not_named_and_stays_as_it_was_said(yard, monkeypatch):
    ref = draft(yard, SCREENS, screens=SHOWN[:1])
    before = json.dumps(held(yard, ref))
    monkeypatch.setattr(App, "_shut_definition", lambda self, me, kind, did: did == "loan-short")
    for path in (f"/records/{ref}", f"/records/{ref}?edit=1"):
        page = _get(yard, "liam", path)
        assert "loan-short" not in page and "Loan, short" not in page and "a screen you may not open" in line(page, "Equipment loan")
    send(yard, "liam", f"/records/{ref}/edit", browser_form(yard, "liam", f"/records/{ref}?edit=1"))
    assert json.dumps(held(yard, ref)) == before


def test_the_left_panel_is_said_as_it_is_drawn_and_an_empty_one_as_standard_has_it(yard):
    panel = lambda ref: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.search(r'<ul class="spec-panel">.*?</section>', _get(yard, "liam", f"/records/{ref}"), re.S).group(0))).strip()   # noqa: E731
    assert panel(draft(yard, SCREENS, panel=PANEL)) == "The view “Board” Out now Equipment loans, as the view “Calendar” Sketches Its outline"
    ref = draft(yard, SCREENS)
    page = _get(yard, "liam", f"/records/{ref}")
    assert panel(ref) == panel(f"{SCREENS}/standard") == "Views Its views Contents Its outline Every other type of record" and "as Standard has it" in page
    assert "Differs from Standard" not in page and "Differs from Standard" in _get(yard, "liam", f"/records/{draft(yard, SCREENS, panel=PANEL)}")


def test_a_view_the_reader_may_not_open_is_not_named(yard):
    vault = private(yard, specs.space(yard, "Vault"), ["rana"])
    yard.save_view(M(yard, "rana"), json.dumps({"id": "vault-keys", "title": "Keys held", "widget": [{"kind": "table", "title": "Keys", "type": "Record"}]}), space=vault)
    ref = draft(yard, SCREENS, "rana", panel=[{"shows": VIEW, "view": "Keys held"}, {"shows": VIEWS}])
    assert "The view “Keys held”" in _get(yard, "rana", f"/records/{ref}")
    for path in (f"/records/{ref}", f"/records/{ref}?edit=1"):
        page = _get(yard, "liam", path)
        assert "Keys held" not in page and "a view that you may not open, or that is gone" in page.replace("A view", "a view")


def test_a_column_somebody_added_brings_that_table_s_grid_back(yard):
    rt, app = yard.record_type(SCREENS), App(yard)
    f = next(f for f in rt.fields if f["name"] == "panel")
    assert app._drawn_as(rt, f) and not app._drawn_as(rt, {**f, "columns": [*f["columns"], {"name": "why", "type": "string"}]})
    assert 'value="Sketch"' in _get(yard, "liam", f"/records/{SCREENS}/new")


def test_a_screen_for_a_new_one_that_leaves_out_a_required_field_is_listed_greyed_with_why(yard):
    form = line(_get(yard, "liam", f"/records/{SCREENS}/new"), "Equipment loan")
    offered = re.findall(r'<select name="screens\.\d+\.screen" aria-label="The screen of equipment loan: a new one">(.*?)</select>', form)[0]
    greyed = re.findall(r'<option value="loan-other"[^>]* disabled[^>]*>Loan, item alone \(leaves out ([^<]*), which is required\)', offered)
    assert greyed == ["Belongs to"]
    assert "words" not in re.findall(r'<option value="([^"]*)"', offered)   # it shows a field the type has not: it is not one of its screens
