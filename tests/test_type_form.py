"""The type form (``/define/types/<id>/edit``) says what a process needs without its text: the lifecycle's locked and
end states, a field's decimal places, unit, default and identifier, a table's columns and rows, unique keys and checks; it
names types by their labels; and a type under another sends back only its own part."""

import html
import json
import re

import pytest

from nova import remarks, schema
from nova.hub import Invalid
from nova.places import moves_by_place
from nova.web import definitions_pages as pages
from nova.workflows import DefinitionError

from conftest import M, tree_org
from dmstree import target
from test_web import _BuilderForm, _modules, _textarea, call, server, token  # noqa: F401 (server: a fixture)
from type_desk import controls, placed

JOB = {
    "id": "Job", "key": "JOB", "label": "Work order", "plural": "Work orders", "scheme": "documents",
    "field": [
        {"name": "title", "required": True, "identifier": True},
        {"name": "status", "type": "choice", "choices": ["open", "doing", "done"]},
        {"name": "ready", "type": "boolean", "default": False},
        {"name": "opened", "type": "date", "default": "today"},
        {"name": "lead", "type": "member", "default": "me"},
        {"name": "size", "type": "choice", "choices": ["small", "large"], "default": "small"},
        {"name": "cost", "type": "decimal", "scale": 3, "unit": "$"},
        {"name": "lines", "type": "table", "min_rows": 1, "max_rows": 20, "column": [
            {"name": "part", "label": "Part", "required": True},
            {"name": "qty", "type": "decimal", "scale": 2},
            {"name": "grade", "type": "choice", "choices": ["a", "b"]},
        ]},
    ],
    "lifecycle": {"terminal": ["done"], "field": "status", "initial": "open", "locked": ["done"], "transition": [
        {"from": ["open"], "to": "doing", "label": "Start it"},
        {"from": ["doing"], "to": "done", "label": "Finish it"},
    ]},
    "unique": ["title", ["lead", "opened"]],
    "check": [{"must": "record.title != ''", "message": "A work order needs a title"}],
}


def _in_force(hub, doc):
    p = hub.propose("type", M(hub, "rana"), remarks.dumps(doc), "")
    hub.approve(M(hub, "amara"), "type", doc["id"], p["version"])
    return hub.record_type(doc["id"])


def _own(page):
    return remarks.loads(_textarea(page, "source"))


def test_the_form_shows_every_setting_a_process_needs_and_sends_back_the_same_type(hub, server):
    """Locked states, decimal places, units, identifiers, defaults (choices too), a table's columns and rows, unique keys
    and checks are controls of the form: the form posted as it stands, and shown again as JSON, is the type as it was."""
    rana = _modules(hub, server)
    _in_force(hub, JOB)
    page = call(server, "GET", "/define/types/Job/edit", rana)[1]
    for words in ("Decimal places", "Unit", "What people name a record by", "starts at today", "as the person making it",
                  "A new record starts as", "Columns", "Fewest rows", "Most rows", "Locked in", "Unique", "Checks",
                  "It must hold"):
        assert words in page, words
    assert 'name="f.7.c.1.scale"' in page and 'name="u.1.fields"' in page and 'name="c.0.must"' in page
    form = _BuilderForm(page).pairs
    assert ("lc.locked", "done") in form and ("f.6.scale", "3") in form and ("f.7.min_rows", "1") in form
    assert ("f.5.d.choice", "small") in form and ("f.3.d.today", "today") in form and ("f.4.d.me", "me") in form
    assert ("f.2.d.bool", "false") in form and ("f.0.identifier", "1") in form
    assert "Nova accepts this" in call(server, "POST", "/define/types/build", rana, form=form + [("op", "check")])[1]
    out = _own(call(server, "POST", "/define/types/build", rana, form=form + [("op", "json")])[1])
    want = {k: v for k, v in JOB.items()}
    assert out["field"] == want["field"] and out["lifecycle"] == want["lifecycle"]
    assert out["unique"] == want["unique"] and out["check"] == want["check"]
    # and the text's button "Form" goes back to the form, the same form
    again = call(server, "POST", "/define/types/build", rana,
                 form=[("source", remarks.dumps(out)), ("did", "Job"), ("note", ""), ("op", "form")])[1]
    assert _BuilderForm(again).pairs == form


def test_the_form_adds_a_unique_key_a_check_and_a_column_and_refuses_what_the_type_would_not(hub, server):
    rana = _modules(hub, server)
    _in_force(hub, JOB)
    form = _BuilderForm(call(server, "GET", "/define/types/Job/edit", rana)[1]).pairs
    page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "add-col:7")])[1]
    assert 'name="f.7.c.3.name"' in page
    page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "add-unique")])[1]
    assert 'name="u.2.fields"' in page
    page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "add-check")])[1]
    assert 'name="c.1.must"' in page
    page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "del-unique:0")])[1]
    assert 'name="u.1.fields"' not in page and 'name="u.0.fields"' in page
    # a decimal with no places is refused, on its own control
    bad = [(k, v) for k, v in form if k != "f.6.scale"]
    page = call(server, "POST", "/define/types/build", rana, form=bad + [("op", "check")])[1]
    assert 'id="b-f6-scale-err"' in page
    # a choice's default must be one of its choices
    wrong = [(k, v) for k, v in form if k != "f.5.d.choice"] + [("f.5.d.choice", "huge")]
    page = html.unescape(call(server, "POST", "/define/types/build", rana, form=wrong + [("op", "check")])[1])
    assert "default is for" in page


def test_a_new_record_of_a_type_with_a_choice_default_starts_at_that_choice(hub, server):
    rana = _modules(hub, server)
    _in_force(hub, JOB)
    page = call(server, "GET", "/records/Job/new", rana)[1]
    tag = re.search(r'<[^>]*value="small"[^>]*>', page)
    assert tag and re.search(r"\b(checked|selected)\b", tag.group(0)), "the form starts at the default choice"


def test_the_states_the_work_is_finished_in_are_said_beside_them_and_one_that_is_not_ticked_is_asked_for(hub, server):
    """"(finished)" is what the type ticks, never worked out from the moves; a state no move leaves that isn't ticked is named."""
    rana = _modules(hub, server)
    _in_force(hub, JOB)
    page = call(server, "GET", "/define/types/Job/edit", rana)[1]
    assert 'done (finished)' in page and 'doing (finished)' not in page and 'id="b-lc-ends"' not in page
    form = _BuilderForm(page).pairs
    assert ("lc.terminal", "done") in form
    other = [("lc.terminal", "doing") if x == ("lc.terminal", "done") else x for x in form]
    page = call(server, "POST", "/define/types/build", rana, form=other + [("op", "check")])[1]
    assert 'doing (finished)' in page and 'done (finished)' not in page
    assert re.search(r'id="b-lc-ends">No move leaves <b>done</b>\. Tick it in Finished in when', page)
    assert "lifecycle.terminal: no move leaves &#x27;done&#x27;" in page
    assert pages.no_move_leaves(["a", "b", "c"], [{"from": "a", "to": "b"}, {"from": ["b"], "to": "c"}]) == ["c"]
    assert pages.no_move_leaves(["a", "b"], [{"to": "b"}]) == []                       # from any state: every one has a way out
    assert pages.no_move_leaves(["a", "b", "c"], [{"from": ["a"], "to": "b"}], final=["c"]) == ["b", "c"]


def test_the_form_names_types_by_their_labels_and_a_type_page_is_headed_by_its_label(hub, server):
    rana = _modules(hub, server)
    _in_force(hub, JOB)
    page = call(server, "GET", "/define/types/Job/edit", rana)[1]
    kinds = re.search(r'<select name="t.extends".*?</select>', page, re.S).group(0)
    assert re.search(r'<option value="Document"[^>]*>Controlled document</option>', kinds)
    assert "<h1>Propose a change: Work order</h1>" in page or "Propose a change: Work order" in page
    assert "Work order" in call(server, "GET", "/define/types/Job", rana)[1].split("</h1>")[0]
    # "Text" sends `json`; the older `toml` is still understood
    assert 'name="op" value="json"' in page and 'value="toml"' not in page
    form = _BuilderForm(page).pairs
    for op in ("json", "toml"):
        assert _own(call(server, "POST", "/define/types/build", rana, form=form + [("op", op)])[1])["id"] == "Job"
    assert 'id="type-builder"' not in call(server, "GET", "/define/types/Job/edit?as=json", rana)[1]


def test_a_type_under_another_sends_back_only_its_own_part(hub, server):
    """Memo is a kind of Document: it adds a field and narrows a move. The form shows Document's fields read only, adds a field
    to Memo, and what is saved is Memo's own text with the one new field: no inherited field, no copied move."""
    rana = _modules(hub, server)
    memo = {"id": "Memo", "extends": "Document", "label": "Memo", "plural": "Memos", "key": "MEMO",
            "field": [{"name": "topic", "required": True}],
            "lifecycle": {"transition": [{"label": "Revise", "drop": True}]}}
    _in_force(hub, memo)
    page = call(server, "GET", "/define/types/Memo/edit", rana)[1]
    assert "Fields from Controlled document" in page and "from Controlled document" in page
    assert not re.search(r'name="f\.\d+\.name" value="keeper"', page), "an inherited field is not a control"
    assert "Not offered: Revise" in page and 'name="lc.narrow"' in page
    assert 'name="lc.states"' not in page and 'name="lc.field"' not in page
    # its parent's marks are said and are not its own to take back; it may tick others
    assert "<b>released</b> (finished)" in page and "<b>draft</b> (finished)" not in page
    ticks = re.findall(r'name="lc.terminal" value="([^"]*)"( checked)?', page)
    assert ("draft", "") in ticks and not {"released", "superseded"} & {st for st, _ in ticks}
    form = _BuilderForm(page).pairs
    assert _own(call(server, "POST", "/define/types/build", rana, form=form + [("lc.terminal", "draft"), ("op", "json")])[1])["lifecycle"] == {
        "transition": memo["lifecycle"]["transition"], "terminal": ["draft"]}
    n = int(dict(form)["f.n"])
    page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "add-field")])[1]
    form = [(k, v) for k, v in _BuilderForm(page).pairs if k not in (f"f.{n}.name", f"f.{n}.type")]
    form += [(f"f.{n}.name", "due"), (f"f.{n}.type", "date"), (f"f.{n}.required", "1")]
    assert "Nova accepts this" in call(server, "POST", "/define/types/build", rana, form=form + [("op", "check")])[1]
    code, _ = call(server, "POST", "/define/types/build", rana, form=form + [("op", "propose"), ("note", "a due date")])
    assert code == 303
    saved = remarks.loads(schema.own_text(hub.definition_versions("type", "Memo")[0]["source"]))
    assert [f["name"] for f in saved["field"]] == ["topic", "due"]
    assert saved["lifecycle"] == memo["lifecycle"] and saved["extends"] == "Document"
    assert set(saved) <= {"id", "extends", "label", "plural", "key", "field", "lifecycle"}
    # narrowing another of Document's moves is a pick, with the words of the move
    page = call(server, "GET", "/define/types/Memo/edit", rana)[1]
    form = _BuilderForm(page).pairs + [("nr.move", "Propose superseding it"), ("nr.how", "drop"), ("op", "check")]
    out = _own(call(server, "POST", "/define/types/build", rana,
                    form=[(k, v) for k, v in form if k != "op"] + [("op", "json")])[1])
    assert {"label": "Propose superseding it", "drop": True} in out["lifecycle"]["transition"]
    # dropping it strands a state the validator names, on the lifecycle (the form says it, and keeps what was picked)
    last = call(server, "POST", "/define/types/build", rana, form=form)[1]
    assert 'href="#b-lc"' in last and "abandoned" in html.unescape(last) and "Not offered: Propose superseding it" in last


def test_a_narrowed_field_reads_as_the_field_it_narrows_and_saves_without_a_type_of_its_own(hub, server):
    """Memo narrows Document's link to its folder (required, one target) and says no type. Its line reads the inherited kind
    (a link, not "Short text"), plainly says whose field it narrows, and names the target by its label; its kind is
    Document's to say, so it is not asked, and saving the form unchanged writes no type into the narrowing."""
    rana = _modules(hub, server)
    _in_force(hub, {"id": "Memo", "extends": "Document", "label": "Memo", "plural": "Memos", "key": "MEMO",
                    "field": [{"name": "parent", "required": True, "target": ["DocumentFolder"]}]})
    page = call(server, "GET", "/define/types/Memo/edit", rana)[1]
    line = html.unescape(re.search(r"<b>1\. Folder</b>.*?<span class=\"muted\">(.*?)</span></summary>", page, re.S).group(1))
    assert line == "A link to a record · required · narrows the field from controlled document · → Document folder", line
    assert 'name="f.0.type"' not in page and 'name="f.0.type_inherited" value="reference"' in page
    out = _own(call(server, "POST", "/define/types/build", rana,
                    form=[(k, v) for k, v in _BuilderForm(page).pairs] + [("op", "json")])[1])
    assert out["field"] == [{"name": "parent", "required": True, "target": ["DocumentFolder"]}], out["field"]


def test_a_field_of_the_core_base_is_narrowed_with_no_type_of_its_own_in_text_form_and_in_force(hub, server):
    """A kind of Page repeats ``parent`` with only a label and a target. The text's check, the form's check and the proposal
    read it as the reference it is; the form shows it as one and sends it back with no type written into it."""
    rana = _modules(hub, server)
    doc = {"id": "Errand", "extends": "Page", "label": "Errand", "plural": "Errands", "key": "ERR", "scheme": "documents",
           "field": [{"name": "parent", "label": "Under", "target": ["Errand"]}, {"name": "keeper", "default": "me"}]}
    check = lambda d: json.loads(call(server, "POST", "/api/define/types/check", rana,  # noqa: E731
                                      body={"source": remarks.dumps(d)})[1])
    assert check(doc) == {"ok": True, "problems": []}
    own = {**doc, "field": [{"name": "errand", "target": ["Errand"]}]}   # no field of Page: a string of its own
    assert check(own)["problems"] == ["field errand: target is for a reference field (this one is string)"]
    page = call(server, "POST", "/define/types/build", rana,
                form=[("source", remarks.dumps(doc)), ("did", ""), ("note", ""), ("op", "form")])[1]
    line = html.unescape(re.search(r"<b>1\. Under</b>.*?<span class=\"muted\">(.*?)</span></summary>", page, re.S).group(1))
    assert line.startswith("A link to a record · narrows the field from page · →"), line
    form = _BuilderForm(page).pairs
    assert "Nova accepts this" in call(server, "POST", "/define/types/build", rana, form=form + [("op", "check")])[1]
    out = _own(call(server, "POST", "/define/types/build", rana, form=form + [("op", "json")])[1])
    assert out["field"] == doc["field"], out["field"]
    rt = _in_force(hub, doc)
    assert rt.field("parent")["type"] == "reference" and rt.parent == "parent"
    rana = M(hub, "rana")
    top = f"Errand/{hub.create_record(rana, 'Errand', {'title': 'Fit out'})['id']}"
    under = hub.create_record(rana, "Errand", {"title": "Order paint", "parent": top})
    assert schema.ref_of(under["parent"]) == top


def test_a_missing_choices_is_one_clear_problem_and_not_a_cascade():
    """A choice with no choices, the lifecycle's field and everything that names it: one problem, the first."""
    doc = {"id": "Box", "scheme": "documents", "key": "BOX",
           "field": [{"name": "title"}, {"name": "status", "type": "choice"}],
           "lifecycle": {"field": "status", "initial": "open", "transition": [{"from": ["open"], "to": "done"}]},
           "unique": ["status"], "screen": [{"id": "create", "on": ["create"], "tab": [{"fields": ["title", "status"]}]}]}
    with pytest.raises(DefinitionError) as exc:
        schema.parse(remarks.dumps(doc))
    assert exc.value.problems == ["field status: a choice needs choices"]
    # the other problems come back once it is fixed
    doc["field"][1]["choices"] = ["open"]
    with pytest.raises(DefinitionError) as exc:
        schema.parse(remarks.dumps(doc))
    assert exc.value.problems and not any("a choice needs choices" in p for p in exc.value.problems)


def test_a_choice_default_must_be_one_of_the_choices_and_the_state_field_takes_none():
    base = {"id": "Box", "scheme": "documents", "key": "BOX",
            "field": [{"name": "size", "type": "choice", "choices": ["s", "l"], "default": "s"}]}
    assert schema.parse(remarks.dumps(base)).field("size")["form_default"] == "s"
    base["field"][0]["default"] = "xl"
    with pytest.raises(DefinitionError) as exc:
        schema.parse(remarks.dumps(base))
    assert any("a choice field (one of its choices)" in p for p in exc.value.problems)
    state = {"id": "Box", "scheme": "documents", "key": "BOX",
             "field": [{"name": "status", "type": "choice", "choices": ["a", "b"], "default": "a"}],
             "lifecycle": {"terminal": ["b"], "field": "status", "initial": "a", "transition": [{"from": ["a"], "to": "b"}]}}
    with pytest.raises(DefinitionError) as exc:
        schema.parse(remarks.dumps(state))
    assert any("takes no default" in p for p in exc.value.problems)


def test_each_field_of_the_form_is_summarised_by_its_kind_of_value_in_words_not_its_type_id(hub, server):
    """The summary line of a field in the type form (F11, 2026-12-11): "Short text · required", never "string"."""
    rana = _modules(hub, server)
    _in_force(hub, JOB)
    page = call(server, "GET", "/define/types/Job/edit", rana)[1]
    gists = re.findall(r'<span class="muted">([^<]*)</span></summary>', page)
    assert len(gists) >= 5, gists
    kinds = {g.split(" · ")[0] for g in gists}
    assert "Short text" in kinds and not kinds & {"string", "text", "markdown", "decimal", "boolean", "choice", "reference", "member"}, kinds


# ---- the fields a type has without writing them (issue #571): the form shows them, and offers them wherever a field is named
ENTRY = {"id": "LogEntry", "label": "Log entry", "plural": "Log entries", "extends": "Page", "scheme": "workshop-service",
         "field": [{"name": "due", "type": "date"}]}


def _ticks(page, name) -> list[tuple[str, str, bool]]:
    """The ticks of one group of the form, in order: each value, its words, and whether it is ticked."""
    return [(value, html.unescape(words), bool(on)) for value, on, words in re.findall(
        rf'<input type="checkbox" class="opt-input" name="{re.escape(name)}" value="([^"]*)"( checked)?> <span>(.*?)</span>', page)]


def _build(server, who, form, op):
    code, page = call(server, "POST", "/define/types/build", who, form=form + [("op", op)])
    assert code == 200
    return page


def _shown(server, who, doc) -> str:
    """The form of a type written as text."""
    return _build(server, who, [("source", remarks.dumps(doc)), ("note", "")], "form")


def _from(page) -> list[tuple[str, str, str]]:
    """The list of inherited fields: each one's label, name, and what is said of it, beside the button that changes it here."""
    part = html.unescape(re.search(r'<details class="fb-inherited".*?</details>', page, re.S).group(0))
    assert "<input" not in part and "<select" not in part
    rows = re.findall(r'<li><b>(.*?)</b> <code>(.*?)</code> <span class="muted">(.*?)</span> <button[^>]* name="op" value="change-field:(.*?)"', part)
    assert all(name == at for _, name, _, at in rows) and len(rows) == part.count("<li>")
    return [row[:3] for row in rows]


def test_a_kind_of_page_gets_a_create_screen_in_the_form_alone(hub, server):
    """Page's title is required, so the create screen shows it: a new screen starts with it ticked, Nova accepts it, and the
    text holds the screen and no field of Page's copied into the type."""
    rana = token(hub, "rana")
    page = _build(server, rana, _BuilderForm(_shown(server, rana, ENTRY)).pairs, "add-screen")
    assert _ticks(page, "s.0.t.0.fields") == [
        ("title", "title (from Page)", True), ("due", "due", False), ("body", "body (from Page)", False),
        ("parent", "parent (from Page)", False), ("keeper", "keeper (from Page)", False),
        ("made_from", "made_from (from Page)", False)]
    form = _BuilderForm(page).pairs + [("s.0.t.0.fields", "due")]
    assert "Nova accepts this" in _build(server, rana, form, "check")
    text = _build(server, rana, form, "json")
    assert _own(text) == {**ENTRY, "screen": [{"id": "create", "on": ["create"],
                                               "tab": [{"label": "Main", "fields": ["title", "due"]}]}]}
    # Form, Text and Form again: the same form
    again = _BuilderForm(_build(server, rana, [("source", _textarea(text, "source")), ("note", "")], "form")).pairs
    assert again == _BuilderForm(_build(server, rana, form, "form")).pairs
    code, _ = call(server, "POST", "/define/types/build", rana, form=form + [("op", "propose"), ("note", "a log")])
    assert code == 303
    version = hub.definition_versions("type", "LogEntry")[0]["version"]
    hub.approve(M(hub, "amara"), "type", "LogEntry", version)
    assert hub.record_type("LogEntry").own_screen("create").tabs == [{"label": "Main", "fields": ["title", "due"]}]


def test_a_required_field_left_off_a_screen_has_its_tick_wherever_it_comes_from(hub, server):
    """The check names what a create screen leaves out, and its tick is there: Page's title, and the core's reference to the
    record that owns it. A screen added in the form starts with both."""
    rana = token(hub, "rana")
    doc = {**ENTRY, "owner": ["Customer"], "screen": [{"id": "create", "on": ["create"], "tab": [{"fields": ["due"]}]}]}
    page = _shown(server, rana, doc)
    assert _ticks(page, "s.0.t.0.fields") == [
        ("due", "due", True), ("owned_by", "owned_by (its owner)", False), ("title", "title (from Page)", False),
        ("body", "body (from Page)", False), ("parent", "parent (from Page)", False), ("keeper", "keeper (from Page)", False),
        ("made_from", "made_from (from Page)", False)]
    form = _BuilderForm(page).pairs
    said = html.unescape(_build(server, rana, form, "check"))
    for name in ("title", "owned_by"):
        assert f"screen create: {name} is required, so the create screen shows it" in said
    form += [("s.0.t.0.fields", "owned_by"), ("s.0.t.0.fields", "title")]
    assert "Nova accepts this" in _build(server, rana, form, "check")
    doc["screen"][0]["tab"][0]["fields"] += ["owned_by", "title"]
    assert _own(_build(server, rana, form, "json")) == doc
    bare = _BuilderForm(_shown(server, rana, {k: v for k, v in doc.items() if k != "screen"})).pairs
    page = _build(server, rana, bare, "add-screen")
    assert {n for n, _, on in _ticks(page, "s.0.t.0.fields") if on} == {"owned_by", "title"}
    assert "Nova accepts this" in _build(server, rana, _BuilderForm(page).pairs, "check")


def test_a_kind_of_page_lists_page_s_fields_apart_from_its_own(hub, server):
    page = _shown(server, token(hub, "rana"), ENTRY)
    assert _from(page) == [
        ("Title", "title", "Short text, required · from Page"), ("Page", "body", "Formatted text · from Page"),
        ("Under", "parent", "A link to a record · from Page"), ("Owner", "keeper", "A person · from Page"),
        ("Copied from", "made_from", "A link to a record · from Page")]
    assert "<b>Fields from Page</b> <span class=\"muted\">5: Page comes with Nova</span>" in page
    assert "/define/types/Page" not in page, "a core base type has no page"
    assert [v for k, v in _BuilderForm(page).pairs if re.fullmatch(r"f\.\d+\.name", k)] == ["due"]


def test_a_base_field_the_type_repeats_is_its_own_once_and_one_it_dropped_is_offered_nowhere(hub, server):
    """A type that points Page's parent at its own kind, holds the title in another field and keeps no text: each field is there
    once, by who gives it, and Form, Text and Form lose and copy nothing."""
    rana = token(hub, "rana")
    doc = {**ENTRY, "base": {"title": "subject_line", "body": False},
           "field": [{"name": "subject_line", "required": True}, {"name": "parent", "target": ["LogEntry"]}],
           "screen": [{"id": "create", "on": ["create"], "tab": [{"label": "Main", "fields": ["subject_line", "parent"]}]}]}
    page = _shown(server, rana, doc)
    form = _BuilderForm(page).pairs
    assert _ticks(page, "s.0.t.0.fields") == [
        ("subject_line", "subject_line", True), ("parent", "parent", True), ("keeper", "keeper (from Page)", False),
        ("made_from", "made_from (from Page)", False)]
    assert [v for k, v in form if re.fullmatch(r"f\.\d+\.name", k)] == ["subject_line", "parent"]
    assert [name for _, name, _ in _from(page)] == ["keeper", "made_from"]
    assert "Nova accepts this" in _build(server, rana, form, "check")
    text = _build(server, rana, form, "json")
    assert _own(text) == doc
    assert _BuilderForm(_build(server, rana, [("source", _textarea(text, "source")), ("note", "")], "form")).pairs == form


def test_a_field_no_form_draws_is_listed_and_not_offered_for_a_screen(hub, server):
    """A Folder keeps Page's text and never shows it: its kinds list it, and a screen has no tick for it."""
    rana = token(hub, "rana")
    binder = {"id": "Binder", "extends": "Folder", "scheme": "workshop-service", "unique": ["title"]}
    page = _build(server, rana, _BuilderForm(_shown(server, rana, binder)).pairs, "add-screen")
    assert [name for _, name, _ in _from(page)] == ["title", "body", "parent", "keeper", "made_from"]
    assert [n for n, _, _ in _ticks(page, "s.0.t.0.fields")] == ["title", "parent", "keeper", "made_from"]
    assert [n for n, _, _ in _ticks(page, "u.0.fields")] == ["title", "body", "parent", "keeper", "made_from"]


KINDS = {
    "of nothing": {"id": "Slip", "scheme": "documents", "owner": ["Space"], "field": [{"name": "due", "required": True}]},
    "of Page": {**ENTRY, "scheme": "documents", "owner": ["Space"], "field": [
        {"name": "due", "required": True}, {"name": "keeper", "required": True}, {"name": "title", "label": "Name"}]},
    "of Folder": {"id": "Binder", "extends": "Folder", "scheme": "documents", "base": {"body": False}},
    "of the organization's own": {"id": "Memo", "extends": "Document", "field": [
        {"name": "topic", "required": True}, {"name": "keeper", "label": "Editor"}, {"name": "parent", "required": True}]},
}


@pytest.mark.parametrize("which", KINDS)
def test_the_ticks_are_the_fields_the_type_is_read_with_and_a_new_screen_starts_with_those_it_must_have(hub, server, which):
    rana = _modules(hub, server)
    doc = KINDS[which]
    read = hub.check_definition("type", remarks.dumps(doc))
    page = _build(server, rana, _BuilderForm(_shown(server, rana, doc)).pairs, "add-screen")
    ticks = _ticks(page, "s.0.t.0.fields")
    must = {f["name"] for f in read.fields if f["required"] and f["name"] != (read.lifecycle or {}).get("field")}
    assert must and {n for n, _, on in ticks if on} == must
    form = _BuilderForm(page).pairs
    assert "Nova accepts this" in _build(server, rana, form, "check")
    # none ticked: they stand in the order the type has them
    bare = _build(server, rana, [(k, v) for k, v in form if k != "s.0.t.0.fields"], "form")
    assert [n for n, _, _ in _ticks(bare, "s.0.t.0.fields")] == [f["name"] for f in read.fields if f["show"] is not False]


def test_a_new_create_screen_leaves_out_the_state():
    """The lifecycle gives a new record its state, the type's own lifecycle or its parent's."""
    job = {"id": "Job", "scheme": "documents", "key": "JOB", "field": [
        {"name": "title", "required": True}, {"name": "note"},
        {"name": "status", "type": "choice", "choices": ["open", "done"], "required": True}],
        "lifecycle": {"terminal": ["done"], "field": "status", "initial": "open", "transition": [{"from": ["open"], "to": "done"}]}}
    parent = schema.parse(remarks.dumps(job))
    rush = {"id": "Rush", "extends": "Job", "field": [{"name": "why", "required": True}, {"name": "note", "required": True}]}
    for doc, above, want in ((job, None, ["title"]), (rush, parent, ["title", "why", "note"])):
        assert pages.apply_op(doc, "add-screen", "", above)
        assert doc["screen"] == [{"id": "create", "on": ["create"], "tab": [{"label": "Main", "fields": want}]}]
        assert schema.parse(remarks.dumps(doc), parent=above).own_screen("create")


# ---- where a type's records are kept (issue #549, phase 1; what the form says of it: tests/test_type_form_desk.py)
@pytest.mark.parametrize("doc", [{"field": [{"name": "title", "required": True}]}, {"extends": "Page"}], ids=["of-its-own", "a-kind-of-page"])
def test_records_of_a_type_the_form_keeps_in_a_space_or_under_its_own_kind_are_moved_from_place_to_place(hub, server, doc):
    tree_org(hub)
    rana, me = token(hub, "rana"), M(hub, "rana")
    form = controls(_shown(server, rana, {"id": "Chore", "label": "Chore", "plural": "Chores", "key": "CHOR", "scheme": "documents", **doc}))
    code, _ = call(server, "POST", "/define/types/build", rana,
                   form=placed(form, "in", "Space", own=True) + [("op", "propose"), ("note", "chores")])
    assert code == 303
    hub.approve(M(hub, "amara"), "type", "Chore", hub.definition_versions("type", "Chore")[0]["version"])
    assert moves_by_place(hub, hub.record_type("Chore"))
    space = f"Space/{hub.create_record(me, 'Space', {'name': 'Yard', **hub.space_defaults('Space')})['id']}"
    top = hub.create_record(me, "Chore", {"title": "Paint", "owned_by": {"reference": space}})
    low = hub.create_record(me, "Chore", {"title": "Sand", "owned_by": {"reference": f"Chore/{top['id']}"}})
    hub.place(me, f"Chore/{low['id']}", space)
    assert target(hub.records.read("Chore", low["id"])["owned_by"]) == space


# ---- what a field holds (issue #549, phase 2)
def test_a_list_of_people_offers_people_on_the_record_and_a_field_of_its_own_type_finds_its_records(hub, server):
    """People and groups are picked by name, and kept by id; a list of words is still typed."""
    tree_org(hub)
    rana = token(hub, "rana")
    _in_force(hub, {"id": "Chore", "label": "Chore", "plural": "Chores", "key": "CHOR", "scheme": "documents", "title": "{title}", "field": [
        {"name": "title", "required": True}, {"name": "crew", "type": "list", "people": True}, {"name": "tags", "type": "list"},
        {"name": "checkers", "type": "member", "list": True}, {"name": "after", "type": "reference", "list": True, "target": "Chore"}]})
    first = hub.create_record(M(hub, "rana"), "Chore", {"title": "First"})
    new, group = call(server, "GET", "/records/Chore/new", rana)[1], hub.roles()[0]
    offered = html.unescape(re.search(r'name="crew".*?name="tags"', new, re.S).group(0))
    assert 'value="sam"' in offered and M(hub, "sam")["name"] in offered and f"{group['name']} (group)" in offered
    assert re.search(r'<textarea name="tags"', new) and not re.search(r'<textarea name="crew"', new) and "First" in new
    code, _ = call(server, "POST", "/records/Chore", rana, form=[
        ("title", "Second"), ("crew", ""), ("crew", "sam"), ("crew", group["id"]), ("tags", "a\nb"), ("checkers", "rana"), ("checkers", "sam"),
        ("after", f"Chore/{first['id']}")])
    rec = next(r for r in hub.records.search("Chore") if r["title"] == "Second")
    assert code == 303 and rec["crew"] == ["sam", group["id"]] and rec["tags"] == ["a", "b"] and len(rec["checkers"]) == 2
    assert [target(x) for x in rec["after"]] == [f"Chore/{first['id']}"]
    again = call(server, "GET", f"/records/Chore/{rec['id']}?edit=1", rana)[1]
    assert all(re.search(rf'value="{v}"( checked| selected)', again) for v in ("sam", group["id"]))
