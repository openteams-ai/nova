"""A proposed version of a record type on its approval page (``nova/web/type_preview.py``): the form people would meet comes
first, with what it changes from the version in force said on each field (``nova/type_changes.py``), and the text's changes fold
under it. The type is read without being stored (``Hub.draft_type``).

Walked on the equipment loan of tests/test_type_preview.py."""

import copy
import re

import pytest

from measure_page import _measure
from nova import remarks, type_changes
from nova.web.server import App
from nova.workflows import DefinitionError
from station import firm  # noqa: F401
from test_narrow_a11y import _ratio
from test_type_preview import LOAN, _controls, _page, school  # noqa: F401


def _field(d: dict, name: str) -> dict:
    return next(f for f in d["field"] if f["name"] == name)


def _with(change, base=LOAN) -> dict:
    d = copy.deepcopy(base)
    change(d)
    return d


def _set(name: str, **keys):
    return lambda d: _field(d, name).update(keys)


def _propose(hub, doc: dict, who: str = "ruth") -> int:
    return hub.propose("type", hub.member(who), remarks.dumps(doc), "a change")["version"]


def _card(page: str, version: int) -> str:
    """What the approver of one version reads."""
    return page[page.index(f"<h3>Before you approve v{version}</h3>"):]


def _marks(html: str) -> dict:
    """The mark in each field's own label or legend."""
    out = {}
    for c in _controls(html):
        words = [(c["label"] or {}).get("text", "")] + [s["legend"] for s in c["sets"][1:]]
        for w in words:
            if m := re.search(r"^(.*?)(?: \*)? (New|Moved|Changed: .*)$", w):
                out[m[1]] = m[2]
    return out


CHANGES = [
    ("days", _set("days", required=True), "Changed: now required"),
    ("title", _set("title", required=False), "Changed: no longer required"),
    ("days", _set("days", label="Nights"), "Changed: was called “Days”"),
    ("days", _set("days", unit="wk"), "Changed: now in wk"),
    ("days", _set("days", help="counted from the day it leaves"), "Changed: help text"),
    ("days", _set("days", min=1, max=30), "Changed: its limits"),
    ("terms", _set("terms", type="text"), "Changed: now Long text, was Formatted text"),
    ("borrower", _set("borrower", list=True), "Changed: now A person (several), was A person"),
    ("days", _set("days", by="workflow"), "Changed: now written by the workflow"),
    ("place", _set("place", show=True), "Changed: now shown"),
    ("item", _set("item", target=["Equipment", "Craft"]), "Changed: now links to Equipment or Craft"),
    ("size", _set("size", choices=["small", "large", "extra-large"]), "Changed: choice added: Extra large"),
    ("size", _set("size", choices=["large"]), "Changed: choice removed: Small"),
    ("size", _set("size", choices=["large", "small"]), "Changed: its choices in another order"),
    ("kept_at", _set("kept_at", labels={"van": "The blue van"}), "Changed: choice The van is now called The blue van"),
    ("size", _set("size", default="small"), "Changed: what it starts as"),
    ("parts", lambda d: _field(d, "parts")["column"].append({"name": "worn", "label": "Worn", "type": "boolean"}),
     "Changed: column added: Worn"),
    ("parts", lambda d: _field(d, "parts")["column"][0].update(required=True), "Changed: column Part: now required"),
    ("days", _set("days", required=True, label="Nights"), "Changed: was called “Days”; now required"),
    ("days", lambda d: d["field"].insert(0, d["field"].pop(5)), "Moved"),
    ("days", lambda d: d["field"].insert(0, {**d["field"].pop(5), "required": True}), "Changed: now required · Moved"),
    ("due", lambda d: d["field"].insert(3, {"name": "due", "label": "Due back", "type": "date"}), "New"),
]


@pytest.mark.parametrize("name, change, mark", CHANGES, ids=[f"{n}: {m}" for n, _, m in CHANGES])
def test_each_kind_of_change_is_said_on_its_field_and_on_no_other(school, name, change, mark):  # noqa: F811
    hub, _ = school
    was, draft = hub.record_type("Loan"), hub.draft_type(remarks.dumps(_with(change)))
    changes = type_changes.compare(was, draft)
    assert {f["name"]: m for f in draft.fields if (m := changes.mark(f["name"]))} == {name: mark}
    label = draft.field(name)["label"]
    assert _marks(App(hub, dev=False).type_preview(draft, was)) == {label: mark}


def test_a_field_put_on_another_tab_or_left_off_the_form_is_said(school):  # noqa: F811
    def tabs(*parts):
        return _with(lambda d: d.update(screen=[{"id": "make", "on": ["create"], "tab": [
            {"label": label, "fields": names} for label, names in parts]}]))
    hub, _ = school
    first = hub.draft_type(remarks.dumps(tabs(("What", ["title", "item"]), ("Who", ["borrower", "days"]))))
    then = hub.draft_type(remarks.dumps(tabs(("What", ["title", "item", "borrower"]), ("Who", ["insured"]))))
    changes = type_changes.compare(first, then)
    assert {f["name"]: m for f in then.fields if (m := changes.mark(f["name"]))} == {
        "borrower": "Moved", "days": "Changed: no longer on the form", "insured": "Changed: now on the form"}


def test_the_approval_page_opens_on_the_marked_preview_with_the_text_folded_under_it(school):  # noqa: F811
    hub, _ = school

    def change(d):
        d["field"].remove(_field(d, "insured"))
        _field(d, "days")["required"] = True
        _field(d, "status")["choices"].append("mislaid")
        d["field"].insert(3, {"name": "due", "label": "Due back", "type": "date"})
    v = _propose(hub, _with(change))
    card = _card(_page(school, "nell"), v)
    places = [card.index(w) for w in ("Compared with v1, the version in force", '<section class="type-preview">',
                                      "<legend>Preview: create an equipment loan</legend>", "<h4>Removed fields</h4>",
                                      "New field Due back.", "<details><summary>Changes to the text</summary>")]
    assert places == sorted(places)
    assert _marks(card) == {"Due back": "New", "Days": "Changed: now required"}
    assert '<ul><li>Insured <span class="muted">(Yes or no)</span></li></ul>' in card
    # the state has no control: what changes of it is said below, in the same words
    assert re.search(r"<h4>Changed, with no control in the form</h4><ul><li>Status\s+<span [^>]*>Changed: choice added: "
                     r"Mislaid</span></li></ul>", card)
    # the notes read the same comparison, in the words they had
    assert "Field Insured is removed" in card and "Days becomes required." in card
    assert not _marks(_page(school, "nell").split("<h2>Versions</h2>")[0])       # the version in force has no marks


def test_a_change_outside_the_fields_marks_none_and_says_so(school):  # noqa: F811
    hub, _ = school
    v = _propose(hub, _with(lambda d: d.update(summary="Something the school lends out.")))
    card = _card(_page(school), v)
    assert "Its fields are those of v1, the version in force." in card and "type-mark" not in card and "<h4>Removed" not in card


KIND = {"id": "SailLoan", "extends": "Loan", "label": "Sail loan", "plural": "Sail loans",
        "field": [{"name": "rig", "label": "Rig", "type": "string"}]}


def test_an_inherited_field_is_compared_like_the_type_s_own(school):  # noqa: F811
    hub, _ = school
    hub.approve(hub.member("ruth"), "type", "SailLoan", _propose(hub, KIND, "gus"))
    same = hub.draft_type(remarks.dumps({**KIND, "summary": "A sail, lent."}))
    assert same.field("days") and not type_changes.compare(hub.record_type("SailLoan"), same)
    v = _propose(hub, _with(lambda d: d["field"].append({"name": "days", "required": True}), KIND))
    assert _marks(_card(_page(school, tid="SailLoan"), v)) == {"Days": "Changed: now required"}


SHELF = {"id": "Shelf", "label": "Storage shelf", "plural": "Storage shelves", "scheme": "sail-requests",
         "workflow": {"id": "store"},
         "field": [{"name": "code", "label": "Code", "type": "string", "required": True},
                   {"name": "above", "label": "Above", "type": "reference", "target": ["Shelf"]},
                   {"name": "status", "label": "Status", "type": "choice", "choices": ["free", "full"]}],
         "lifecycle": {"field": "status", "initial": "free", "transition": [
             {"from": ["free"], "to": "full", "label": "Fill it"}]}}


def test_a_new_type_is_shown_with_no_marks(school):  # noqa: F811
    hub, _ = school
    v = _propose(hub, _with(lambda d: None, SHELF))
    card = _card(_page(school, tid="Shelf"), v)
    assert "No version is in force: everything in this one is new." in card
    assert "Preview: create a storage shelf" in card and "type-mark" not in card and "<h4>Removed" not in card
    assert [c["name"] for c in _controls(card) if c["sets"]] == ["code", "above"]
    assert "Links to Storage shelf</small>" in card              # itself, by the words of this text: it is not in force
    assert "The type's own states: its workflow is not in force." in card
    assert "<details><summary>Changes to the text</summary>" in card


def test_the_states_of_a_proposal_are_its_workflow_s_in_force(school):  # noqa: F811
    hub, _ = school
    v = _propose(hub, _with(_set("days", required=True)))
    card = _card(_page(school), v)
    assert 'The states of its workflow, <a href="/workflows/lend">Lend equipment</a>.' in card
    strip = card[card.index('<ol class="wfs'):card.index("</ol>")]
    assert "Out on loan" in strip and "aria-current" not in strip


def _kept(hub) -> tuple:
    """All that reading a draft could leave behind: versions, events (but the test's own sign-in), types said to be broken."""
    return ({k: sorted((r["_id"], r["status"], r["source"]) for r in hub.db[t].find({})) for k, (t, _) in hub.KINDS.items()},
            hub.db.events.count({"action": {"$ne": "credential.issued"}}), dict(getattr(hub, "broken_types", {})))


def test_an_unreadable_proposal_shows_its_problems_and_its_text_and_leaves_the_type_in_force(school):  # noqa: F811
    """One stored before a check that now refuses it."""
    hub, _ = school
    v = _propose(hub, _with(_set("days", required=True)))
    bad = remarks.dumps(_with(_set("days", type="weight")))
    hub.db.type_versions.update({"type_id": "Loan", "version": v}, {"$set": {"source": bad}})
    before = _kept(hub)
    with pytest.raises(DefinitionError):
        hub.draft_type(bad)
    assert _kept(hub) == before and not before[-1]       # said to be broken nowhere, before anything reads the type again
    card = _card(_page(school), v)
    assert "unknown type &#x27;weight&#x27;" in card and "<details open><summary>Changes to the text</summary>" in card
    assert "type-preview" not in card
    assert _kept(hub) == before and hub.record_type("Loan") is not None


def test_reading_a_proposal_stores_nothing(school):  # noqa: F811
    hub, _ = school
    _propose(hub, _with(_set("days", required=True)))
    before, now = _kept(hub), hub.record_type("Loan")
    draft = hub.draft_type(remarks.dumps(_with(_set("title", label="Reason"))))
    assert draft.field("title")["label"] == "Reason"
    _page(school)
    assert _kept(hub) == before
    assert hub.record_type("Loan") is now and now.field("title")["label"] == "What for"


def test_two_drafts_of_a_type_keep_their_own_moves(school):  # noqa: F811
    """What a workflow adds to a type's moves is kept by the type's chain, which an unsaved text has none of."""
    hub, _ = school
    words = lambda label: _with(lambda d: d["lifecycle"]["transition"][0].update(label=label))  # noqa: E731
    drafts = [hub.draft_type(remarks.dumps(words(x))) for x in ("Give it up", "Call it lost")]
    assert [[t["label"] for t in d.lifecycle["transition"] if t["to"] == "lost" and t["by"] == "anyone"] for d in drafts] == [
        ["Give it up"], ["Call it lost"]]
    assert all("Taken back" in [t["label"] for t in d.lifecycle["transition"]] for d in drafts)    # and the workflow's


def test_a_draft_offers_the_choices_a_provider_gives(school):  # noqa: F811
    hub, _ = school

    def change(d):
        d["field"].append({"name": "desk", "label": "Desk", "type": "choice", "choices_from": "groups"})
    draft = hub.draft_type(remarks.dumps(_with(change)))
    assert "sail-desk" in draft.field("desk")["choices"]
    assert re.search(r'<option value="sail-desk"[^>]*>Front desk</option>', App(hub, dev=False).type_preview(draft))


def test_a_draft_of_the_text_in_force_reads_as_the_type_in_force(firm):  # noqa: F811
    """Each type of a larger organization, its parents, its workflow and its providers with it: the same preview, no change."""
    app = App(firm, dev=False)
    plain = lambda html: re.sub(r"(f-[A-Za-z0-9_-]+?)-\d+(?=[-\"])", r"\1", html)  # noqa: E731
    seen = 0
    for tid, rt in firm.record_types().items():
        row = firm._def_row("type", tid)
        if row is None:
            continue
        seen += 1
        draft = firm.draft_type(row["source"])
        assert not type_changes.compare(rt, draft), tid
        assert plain(app.type_preview(draft, rt)) == plain(app.type_preview(rt)), tid
    assert seen > 5


READ = """
const probe = document.createElement('canvas').getContext('2d');
const hex = (c) => { probe.fillStyle = c; return probe.fillStyle; };
return {page: document.documentElement.scrollWidth,
        marks: [...document.querySelectorAll('.type-mark')].map(m => ({words: m.innerText, fg: hex(getComputedStyle(m).color),
          bg: hex(getComputedStyle(m).backgroundColor), cut: m.scrollWidth > m.clientWidth, wide: m.getBoundingClientRect().right}))};
"""


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [390, 1280])
def test_the_marks_are_words_that_read_and_fit(school, width):  # noqa: F811
    hub, _ = school

    def change(d):
        _field(d, "days")["required"] = True
        _field(d, "kept_at")["choices"] += ["the upstairs room", "the shed behind the slip", "the harbour office"]
        d["field"].insert(3, {"name": "due", "label": "Due back", "type": "date"})
    v = _propose(hub, _with(change))
    page = ('<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main>'
            f'<div class="card">{_card(_page(school), v).split("<details>")[0]}</div></main></body>')
    got = _measure(page, width, READ)
    assert got["page"] <= width
    assert [m["words"] for m in got["marks"]] == ["New", "Changed: now required", (
        "Changed: choices added: the upstairs room, the shed behind the slip, the harbour office")]
    for m in got["marks"]:
        assert not m["cut"] and m["wide"] <= width and _ratio(m["fg"], m["bg"]) >= 4.5, m
