"""The record type form saves a type as it was written, so saving a shipped type unchanged is no change: each type of the
document module and the test-only field station is shown in the form, read back as a browser would post it, and says what it said.
A key of one name stays the list it was, a ``"type": "string"`` or ``"required": false`` that was written stays written, and a
workflow that only fills in a document, or makes one from a template, is not told it will stick (it moves nothing)."""

from html.parser import HTMLParser
from pathlib import Path

import pytest

from nova import remarks, schema
from nova.web import definitions_pages as pages
from nova.web.server import App
from station import OVERLAY, firm  # noqa: F401  (the field station, with the document module it is built on)
from type_desk import Desk, controls

ROOT = Path(__file__).parent.parent
SHIPPED = sorted([*(ROOT / "modules" / "dms" / "types").glob("*.json"),
                  *(OVERLAY / "types").glob("*.json")])


class _Posted(HTMLParser):
    """What a browser posts for the first form of a page: each named control that is on, in the page's order."""

    def __init__(self):
        super().__init__()
        self.fields: dict[str, list[str]] = {}
        self._select = self._textarea = None
        self._text = ""

    def _add(self, name, value):
        self.fields.setdefault(name, []).append(value)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input" and a.get("name") and a.get("type") not in ("submit", "button"):
            if a.get("type") in ("checkbox", "radio") and "checked" not in a:
                return
            self._add(a["name"], a.get("value") or ("on" if a.get("type") == "checkbox" else ""))
        elif tag == "select" and a.get("name"):
            self._select = {"name": a["name"], "multiple": "multiple" in a, "first": None, "picked": []}
        elif tag == "option" and self._select is not None:
            value = a.get("value", "")
            self._select["first"] = value if self._select["first"] is None else self._select["first"]
            if "selected" in a:
                self._select["picked"].append(value)
        elif tag == "textarea" and a.get("name"):
            self._textarea, self._text = a["name"], ""

    def handle_data(self, data):
        if self._textarea:
            self._text += data

    def handle_endtag(self, tag):
        if tag == "select" and self._select is not None:
            sel = self._select
            for v in sel["picked"] or ([] if sel["multiple"] else [sel["first"] or ""]):
                self._add(sel["name"], v)
            self._select = None
        elif tag == "textarea" and self._textarea:
            self._add(self._textarea, self._text)
            self._textarea = None


def _saved_unchanged(h, did: str) -> tuple[str, str]:
    """The type in force, and what the form makes of it when it is saved without a change."""
    app = App(h, dev=True)
    in_force = app._in_force("type", did)
    doc = remarks.raw(schema.own_text(in_force))
    body, _, _ = app._builder_form(did, doc)
    posted = _Posted()
    posted.feed(body)
    again = pages.doc_from_form(posted.fields)
    return in_force, h.with_module_additions("type", pages.json_dumps(again))


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: f"{p.parent.parent.name}-{p.stem}")
def test_each_shipped_type_saved_unchanged_in_the_type_form_says_what_it_said(firm, path):  # noqa: F811
    did = remarks.raw(path.read_text())["id"]
    if did not in firm.record_types():
        pytest.skip(f"{did} is not one of this organization's types")
    before, after = _saved_unchanged(firm, did)
    assert remarks.same_meaning(before, after), (did, remarks.meaning(before), remarks.meaning(after))


def test_each_type_of_the_test_organization_saved_unchanged_says_what_it_said():
    """The workshop's own types: parts of a customer, a message reached only through its subject, one that comes first (order 0)."""
    docs = [remarks.raw(p.read_text()) for p in sorted((ROOT / "tests" / "packs" / "workshop" / "types").glob("*.json"))]
    desk, changed = Desk(*sorted(docs, key=lambda x: "extends" in x and x["extends"] not in schema.bases())), {}
    for doc in docs:
        said, says = (remarks.meaning(remarks.dumps(x)) for x in (doc, desk.text(controls(desk.show(doc)))))
        if said != says:
            changed[doc["id"]] = {k: (said.get(k), says.get(k)) for k in {*said, *says} if said.get(k) != says.get(k)}
    assert docs and changed == {}


def test_a_key_of_one_field_stays_a_list_and_an_explicit_string_type_stays_written():
    doc = {"id": "Memo", "field": [{"name": "number", "type": "string", "required": False},
                                   {"name": "title"},
                                   {"name": "rows", "type": "table", "column": [
                                       {"name": "item", "type": "string", "required": False}, {"name": "qty"}]}],
           "unique": [["number"], "title"]}
    posted = _Posted()
    posted.feed(pages.render_builder(doc, did="Memo", types=[], classes=[], module_fields=[], problems=[], note="",
                                     notice="", ok=False, focus=""))
    again = pages.doc_from_form(posted.fields)
    assert again["unique"] == [["number"], "title"]
    number, title, rows = again["field"]
    assert number == {"name": "number", "type": "string", "required": False}
    assert title == {"name": "title"}
    assert rows["column"] == [{"name": "item", "type": "string", "required": False}, {"name": "qty"}]


def test_a_screen_keeps_its_own_fields_where_they_are_written_and_a_tab_what_the_form_has_no_control_for():
    """A screen of one tab may say its fields itself, with no tab; more tabs may follow. Undo: ``own`` read back in ``doc_from_form``,
    or ``more`` of a tab there."""
    doc = {"id": "Memo", "field": [{"name": "title"}, {"name": "body"}, {"name": "sent_on"}], "screen": [
        {"id": "send", "remark": "asked as it is sent", "fields": ["title", "sent_on"]},
        {"id": "edit", "on": ["edit"], "label": "First", "fields": ["title"], "tab": [{"label": "Then", "fields": ["body"]}]},
        {"id": "view", "on": ["view"], "tab": [{"label": "Main", "fields": ["title"], "remark": "what is read first"}, {"fields": ["body"]}]}]}
    posted = _Posted()
    posted.feed(pages.render_builder(doc, did="Memo", types=[], classes=[], module_fields=[], problems=[], note="",
                                     notice="", ok=False, focus=""))
    assert pages.doc_from_form(posted.fields)["screen"] == doc["screen"]


def test_a_document_workflow_that_moves_no_status_is_not_warned_it_will_stick(firm):  # noqa: F811
    for wid in ("dms-document-fill", "dms-use-template"):
        row = firm._active_row("workflow", wid)
        assert row is not None, wid
        wf = firm.check_workflow(row["source"], legacy=True)
        assert firm._unnamed_by_type(wf) == [], wid
