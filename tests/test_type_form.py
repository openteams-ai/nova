"""The type form (``/define/types/<id>/edit``) says what a process needs without its text: the lifecycle's locked and
end states, a field's decimal places, unit, default and identifier, a table's columns and rows, unique keys and checks; it
names types by their labels; and a type under another sends back only its own part."""

import html
import json
import re

import pytest

from nova import remarks, schema
from nova.hub import Invalid
from nova.web import definitions_pages as pages
from nova.workflows import DefinitionError

from conftest import M
from test_web import _BuilderForm, _modules, _textarea, call, server, token  # noqa: F401 (server: a fixture)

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
    "lifecycle": {"field": "status", "initial": "open", "locked": ["done"], "transition": [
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


def test_the_lifecycle_s_end_states_are_shown_as_final_and_written_nowhere(hub, server):
    """A state no move leaves is an end by itself (the form says so; nothing is written into the type for it)."""
    rana = _modules(hub, server)
    _in_force(hub, JOB)
    page = call(server, "GET", "/define/types/Job/edit", rana)[1]
    assert re.search(r'id="b-lc-final">End states: <b>done</b>\. No move leaves it', page)
    assert 'done (final)' in page and 'doing (final)' not in page
    assert pages.end_states(["a", "b", "c"], [{"from": "a", "to": "b"}, {"from": ["b"], "to": "c"}]) == ["c"]
    assert pages.end_states(["a", "b"], [{"to": "b"}]) == []                       # from any state: every one has a way out
    assert pages.end_states(["a", "b", "c"], [{"from": ["a"], "to": "b"}], final=["c"]) == ["b", "c"]
    form = _BuilderForm(page).pairs
    doc = _own(call(server, "POST", "/define/types/build", rana, form=form + [("op", "json")])[1])
    assert "final" not in doc["lifecycle"]


def test_the_form_names_types_by_their_labels_and_a_type_page_is_headed_by_its_label(hub, server):
    rana = _modules(hub, server)
    _in_force(hub, JOB)
    page = call(server, "GET", "/define/types/Job/edit", rana)[1]
    kinds = re.search(r'<select name="t.extends".*?</select>', page, re.S).group(0)
    assert '<option value="Document">Controlled document</option>' in kinds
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
    form = _BuilderForm(page).pairs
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
    (a link, not "Short text"), plainly says whose field it narrows, and names the target by its label; the kind picker shows
    the link, and saving the form unchanged writes no type into the narrowing."""
    rana = _modules(hub, server)
    _in_force(hub, {"id": "Memo", "extends": "Document", "label": "Memo", "plural": "Memos", "key": "MEMO",
                    "field": [{"name": "parent", "required": True, "target": ["DocumentFolder"]}]})
    page = call(server, "GET", "/define/types/Memo/edit", rana)[1]
    line = html.unescape(re.search(r"<b>1\. Parent</b>.*?<span class=\"muted\">(.*?)</span></summary>", page, re.S).group(1))
    assert line == "A link to a record · required · narrows the field from controlled document · → Document folder", line
    assert re.search(r'<option value="reference" selected', page.split('name="f.0.type"')[1].split("</select>")[0])
    assert 'name="f.0.type_inherited" value="reference"' in page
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
             "lifecycle": {"field": "status", "initial": "a", "transition": [{"from": ["a"], "to": "b"}]}}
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
