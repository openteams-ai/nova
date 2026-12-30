"""A record type is its fields (#783): a type that names no access scheme is closed until a list names somebody, a field may say no
two records have the same, and the form of a type asks for its fields only, keeping what its text says besides."""

import html
import json
import re
from pathlib import Path

import pytest

from nova import remarks, schema
from nova.hub import Denied, Invalid
from nova.web.definitions_pages import TOP_FORM, _remark_first
from nova.workflows import DefinitionError

from conftest import M
from test_web import _textarea, call, server, token  # noqa: F401 (server: a fixture)
from type_desk import Desk, controls, filled

ROOT = Path(__file__).parent.parent

NOTE = {"id": "SiteNote", "label": "Site note", "key": "SN", "field": [{"name": "title", "required": True}]}


def _in_force(hub, doc):
    try:
        p = hub.propose("type", M(hub, "rana"), remarks.dumps(doc), "")
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    hub.approve(M(hub, "amara"), "type", doc["id"], p["version"])
    return hub.record_type(doc["id"])


def test_a_type_that_names_no_scheme_is_closed_until_a_list_names_somebody(hub):
    rt = _in_force(hub, NOTE)
    kind = _in_force(hub, {"id": "RoofNote", "label": "Roof note", "extends": "SiteNote"})
    assert rt.scheme == kind.scheme == "type-SiteNote"
    assert hub.scheme_lists(rt.scheme) == {a: [] for a in hub.scheme_lists(rt.scheme)}
    members = [m for m in hub.members() if m.get("status") == "active"]
    assert members and not [m["id"] for m in members if hub.may_read(m, "SiteNote") or hub.may_create(m, "SiteNote")]
    with pytest.raises(Denied):
        hub.create_record(M(hub, "rana"), "SiteNote", {"title": "Gate latch"})
    group = next(g for g in hub.roles_of("rana") if not hub.role_agents_only(g))
    row = hub.propose_access(M(hub, "rana"), ("scheme", rt.scheme), {"view": [group], "create": [group]})
    hub.approve_policy(M(hub, "amara"), "access", f"scheme:{rt.scheme}", row["version"])
    made = hub.create_record(M(hub, "rana"), "SiteNote", {"title": "Gate latch"})
    assert hub.read_record(M(hub, "rana"), f"SiteNote/{made['id']}")["title"] == "Gate latch"
    outside = [m for m in members if group not in hub.roles_of(m["id"])]
    assert outside and not [m["id"] for m in outside if hub.may_read(m, "SiteNote")]


def _made(hub, rtype, data):
    return hub.create_record(next(m for m in hub.members("person") if hub.may_create(m, rtype)), rtype, data)


def test_a_field_that_says_unique_is_held_as_the_types_list_holds_it_and_a_kind_has_it_too(hub):
    lot = {"id": "Lot", "label": "Lot", "scheme": "workshop-service", "key": "LOT",
           "field": [{"name": "title", "required": True}, {"name": "code", "unique": True}]}
    rt = _in_force(hub, lot)
    assert rt.unique == [["code"]]
    kind = _in_force(hub, {"id": "CornerLot", "label": "Corner lot", "extends": "Lot", "field": [{"name": "code", "required": True}]})
    assert kind.unique == [["code"]]
    _made(hub, "Lot", {"title": "First", "code": "N-4"})
    for t in ("Lot", "CornerLot"):
        with pytest.raises(Invalid, match="not unique"):
            _made(hub, t, {"title": "Second", "code": " n-4 "})


def test_a_field_and_the_types_list_that_both_say_it_are_one_key():
    doc = {"id": "Lot", "scheme": "s", "unique": ["code", ["code", "title"]], "field": [{"name": "title"}, {"name": "code", "unique": True}]}
    assert schema.parse(remarks.dumps(doc)).unique == [["code"], ["code", "title"]]


@pytest.mark.parametrize("field, says", [
    ({"name": "tags", "type": "reference", "target": "Lot", "list": True}, "field tags: unique: it holds several values"),
    ({"name": "body", "type": "text"}, "field body: unique: it is text; a key is one of"),
    ({"name": "rows", "type": "table", "column": [{"name": "serial", "unique": True}]}, "column serial: unique is for a field with one value"),
    ({"name": "code", "unique": "yes"}, "unique is true or false")])
def test_unique_on_a_field_is_refused_where_the_types_list_would_be(field, says):
    doc = {"id": "Lot", "scheme": "s", "field": [{"unique": True, **field} if field["type" if "type" in field else "name"] != "table" else field]}
    with pytest.raises(DefinitionError, match=says):
        schema.parse(remarks.dumps(doc))


def test_a_kind_does_not_take_unique_off_its_parents_field():
    parent = schema.parse(remarks.dumps({"id": "Lot", "scheme": "s", "field": [{"name": "code", "unique": True}]}))
    with pytest.raises(DefinitionError, match="unique is Lot's"):
        schema.parse(remarks.dumps({"id": "CornerLot", "extends": "Lot", "field": [{"name": "code", "unique": False}]}), parent=parent)


# ---- the form
def _types_of_the_repository() -> dict[str, list[dict]]:
    """The types of each module, shipped organization and test organization, as their files write them."""
    out: dict[str, list[dict]] = {}
    for base in ("modules", "overlays", "tests/packs"):
        for folder in sorted((ROOT / base).glob("*/types")):
            out[f"{base}/{folder.parent.name}"] = [remarks.raw(p.read_text()) for p in sorted(folder.glob("*.json"))]
    return out


def _desk(docs: list[dict]) -> tuple[Desk, list[dict]]:
    """A desk with the types of one folder and those of the modules they stand on, and those of the folder that can be read there."""
    desk, waiting = Desk(), [d for ds in _types_of_the_repository().values() for d in ds if d not in docs] + docs
    while waiting:
        read = []
        for d in waiting:
            try:
                desk.types[d["id"]] = desk.read(remarks.dumps(d))
                read.append(d)
            except DefinitionError:
                continue
        if not read:
            break
        waiting = [d for d in waiting if d not in read]
    return desk, [d for d in docs if d not in waiting]


def test_every_type_of_the_repository_saved_in_the_form_keeps_what_the_form_does_not_ask_to_the_letter():
    seen, changed = 0, {}
    for where, docs in _types_of_the_repository().items():
        desk, readable = _desk(docs)
        for doc in readable:
            after = remarks.raw(_textarea(desk.press(controls(desk.show(doc)), "json"), "source"))
            seen += 1
            apart = [k for k in {*doc, *after} - {*TOP_FORM, "unique", remarks.REMARK}
                     if json.dumps(_remark_first(doc.get(k))) != json.dumps(after.get(k))]
            if apart or remarks.meaning(remarks.dumps(doc)) != remarks.meaning(remarks.dumps(after)):
                changed[f"{where}: {doc['id']}"] = apart
    assert seen > 20 and changed == {}


SAYS = {"id": "Errand", "label": "Errand", "plural": "Errands", "key": "ERR", "scheme": "plain", "order": 4, "owner": "Yard",
        "assignee": "lead", "due": "wanted",
        "field": [{"name": "title"}, {"name": "lead", "type": "member"}, {"name": "wanted", "type": "date"},
                  {"name": "status", "type": "choice", "choices": ["open", "done"]}],
        "lifecycle": {"field": "status", "initial": "open", "transition": [{"from": ["open"], "to": "done"}]},
        "check": [{"must": "record.title != ''", "message": "Give it a title"}], "unique": [["lead", "wanted"]],
        "screen": [{"id": "create", "on": ["create"], "tab": [{"fields": ["title", "owned_by"]}]}]}
YARD = {"id": "Yard", "label": "Yard", "plural": "Yards", "key": "YARD", "scheme": "plain", "field": [{"name": "title"}]}


def test_what_a_type_says_besides_its_fields_is_listed_closed_with_where_it_is_said_and_saved_as_written():
    desk = Desk(YARD)
    page = desk.show(SAYS)
    listed = html.unescape(re.search(r'<details class="fb-keep">.*?</details>', page, re.S).group(0))
    for words, where in (("States: open, done", "/workflows"), ("1 check a record must meet", "/define/gates"),
                         ("Screen: create", "/define/screens"), ("Access scheme: Plain", "/records/PermissionSpecification"),
                         ("Where its records are kept: Yard", ""), ("Who has a record: the field lead", "/workflows"),
                         ("When a record is due: the field wanted", "/workflows"), ("Where it sits in lists: 4", "/define/screens"),
                         ("No two records may have the same lead and wanted together", "")):
        line = re.search(rf"<li><b>{re.escape(words)}</b>.*?</li>", listed).group(0)
        assert (f'href="{where}"' in line) if where else "Changed in the type's text." in line, line
    assert "Change it as text" in listed and "<details open" not in page.split('class="fb-keep"')[0][-40:]
    for control in ("t.scheme", "t.order", "t.assignee", "t.due", "t.kept", "lc.on", "u.n", "c.n", "s.n"):
        assert f'name="{control}"' not in page, control
    assert desk.text(controls(page)) == SAYS
    kind = desk.show({"id": "Rush", "extends": "Errand", "label": "Rush", "plural": "Rushes"})
    assert "fb-keep" not in kind   # (the desk has no Errand)
    desk = Desk(YARD, SAYS)
    kind = html.unescape(desk.show({"id": "Rush", "extends": "Errand", "label": "Rush", "plural": "Rushes"}))
    assert re.search(r'<li><b>States: open, done</b> <span class="muted"><a href="/define/types/Errand">Errand</a>\'s\. ', kind)
    assert "fb-keep" not in desk.show(YARD | {"id": "Lot"}) or "Access scheme" in desk.show(YARD | {"id": "Lot"})


def test_a_new_type_is_asked_for_its_fields_only_and_its_id_is_made_from_its_name():
    desk = Desk()
    start = desk.press([("source", "{}"), ("note", "")], "form")
    assert "fb-keep" not in start
    form = controls(desk.press(filled(controls(start), t_label="Site note", t_plural="Site notes"), "add-field"))
    form = controls(desk.press(filled(form, f_0_name="title", f_0_unique="1"), "add-field"))
    made = desk.text(filled(form, f_1_name="seen_on", f_1_type="date"))
    assert dict(form)["t.id"] == "SiteNote"
    assert desk.text(filled(form, t_label="Roof note"))["id"] == "RoofNote", "an id Nova made follows the name"
    assert desk.text(filled(form, t_label="Roof note", t_id="Note"))["id"] == "Note"
    assert made == {"id": "SiteNote", "label": "Site note", "plural": "Site notes",
                    "field": [{"name": "title", "unique": True}, {"name": "seen_on", "type": "date"}]}


def test_the_tick_stands_for_the_types_list_and_for_the_fields_own_word():
    desk = Desk()
    doc = {"id": "Lot", "scheme": "plain", "unique": [["code"], "title", ["code", "title"]],
           "field": [{"name": "title"}, {"name": "code"}, {"name": "tag"}]}
    form = controls(desk.show(doc))
    assert ("f.0.unique", "1") in form and ("f.1.unique", "1") in form and ("f.2.unique", "1") not in form
    assert desk.text(form) == doc, "saved unchanged, it is no change"
    out = desk.text(filled(form, f_1_unique=None, f_2_unique="1"))
    assert out["unique"] == ["title", ["code", "title"]] and out["field"] == [{"name": "title"}, {"name": "code"}, {"name": "tag", "unique": True}]
    back = desk.text(filled(controls(desk.show(out)), f_2_unique=None, f_1_unique="1"))
    assert back["field"] == [{"name": "title"}, {"name": "code", "unique": True}, {"name": "tag"}]
    assert desk.text(filled(form, f_1_name="number"))["unique"][0] == ["number"]
    assert desk.text(controls(desk.press(form, "del-field:1")))["unique"] == ["title", ["code", "title"]]


def test_a_type_that_names_no_scheme_says_on_its_page_what_is_still_to_be_said(hub, server):
    rana, amara = token(hub, "rana"), token(hub, "amara")
    p = hub.propose("type", M(hub, "rana"), remarks.dumps(NOTE), "")
    for who in (rana, amara):
        page = call(server, "GET", "/define/types/SiteNote", who)[1]
        assert "no states until a workflow is applied" in page and 'href="/records/WorkflowSpecification"' in page
        assert "until a <a href=\"/records/PermissionSpecification\">permission specification</a> says who." in page
    hub.approve(M(hub, "amara"), "type", "SiteNote", p["version"])
    page = call(server, "GET", "/define/types/SiteNote", amara)[1]
    assert "no states until a workflow" in page and 'says who: say who on its <a href="/define/types/SiteNote/access">Access tab</a>.' in page
    group = next(g for g in hub.roles_of("rana") if not hub.role_agents_only(g))
    row = hub.propose_access(M(hub, "rana"), ("scheme", "type-SiteNote"), {"view": [group]})
    hub.approve_policy(M(hub, "amara"), "access", "scheme:type-SiteNote", row["version"])
    page = call(server, "GET", "/define/types/SiteNote", amara)[1]
    assert "no states until a workflow" in page and "Nobody may see or make" not in page
