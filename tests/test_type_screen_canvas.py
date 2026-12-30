"""A record type's own screen on the canvas (``nova/web/screen_kind.py``): opened and saved unchanged it has the same text; a save
goes into the type's draft and touches nothing else; what a parent type or a module gives a screen is locked; and somebody who may
not change the type is refused. Without a browser: what the page's script would send is sent. The browser is in
``tests/test_type_screen_in_browser.py``."""
import json
import re
from urllib.parse import urlencode

import pytest

from conftest import M
from nova import definitions, remarks, schema
from test_module_added_pages import _at, _get, _post
from test_screens import put
from test_setup_flow import MANAGERS, ask, follow
from nova.setup_flow import DRAFT, IN_FORCE
from test_specifications import yard  # noqa: F401
from nova.web.definitions_pages import _asked_of_new
from nova.web.screen_kind import new_screen
from nova.web.server import App

BERTH = {"id": "Berth", "label": "Berth", "plural": "Berths", "key": "BRTH", "scheme": "workshop-service", "title": "{name}",
         "field": [{"name": "name", "label": "Name", "type": "string", "required": True},
                   {"name": "depth", "label": "Depth", "type": "number"},
                   {"name": "since", "label": "Since", "type": "date"}],
         "screen": [{"id": "create", "on": ["create"], "tab": [{"label": "Main", "fields": ["name", "depth"]},
                                                              {"label": "Dates", "fields": ["since"]}]}]}


def draft(hub, who, did, body) -> tuple[int, dict]:
    """What the canvas asks as it is changed."""
    code, _, said = App(hub, dev=False).handle("POST", f"/api/define/types/{did}/screen-draft",
                                               _at(hub, who, **{"content-type": "application/json"}), json.dumps(body).encode())
    return code, json.loads(said) if code == 200 else {}


def boot(page: str) -> dict:
    return json.loads(re.search(r'<script type="application/json" id="dz-boot">(.*?)</script>', page, re.S).group(1))


def opened(hub, did, sid, who="rana") -> dict:
    return boot(_page(hub, who, f"/define/types/{did}/screens/{sid}"))


def _page(hub, who, path) -> str:
    code, _, said = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    assert code == 200, (code, said[:2000])
    return said.decode()


def in_force(hub, did) -> str:
    return next(v for v in hub.definition_versions("type", did) if v["status"] == "active")["source"]


def mine(hub, did, who="rana") -> dict | None:
    return next(iter(hub.drafts("type", did, M(hub, who)["id"])), None)


def saved_unchanged(hub, did, sid) -> str:
    """Open the screen, send it back as it came, keep it: the text of the draft that results (which is then dropped)."""
    held = opened(hub, did, sid)["doc"]
    code, got = draft(hub, "rana", did, {"doc": held, "screen": sid})
    assert code == 200 and got["source"], got
    code, _, said = _post(hub, "rana", f"/define/types/{did}/screens", screen=sid, source=got["source"], keep="1", note="")
    assert code == 303, said[:2000]
    kept = mine(hub, did)
    hub.drop_draft(M(hub, "rana"), "type", did, kept["version"])
    return kept["source"]


def whole(source: str) -> str:
    return remarks.dumps(remarks.raw(schema.own_text(source)))


def test_every_screen_of_the_organization_s_types_saved_unchanged_keeps_the_type_s_text(hub):
    screens = [(did, sc["id"]) for did in hub.record_types() for row in hub.definition_versions("type", did) if row["status"] == "active"
               for sc in remarks.raw(schema.own_text(row["source"])).get("screen", [])]
    assert screens
    for did, sid in screens:
        assert saved_unchanged(hub, did, sid) == whole(in_force(hub, did)), (did, sid)


def test_remarks_a_screen_s_own_fields_and_a_key_the_canvas_does_not_know_are_kept(hub):
    put(hub, "type", BERTH)
    text = remarks.dumps({**BERTH, "screen": [
        {"id": "create", "remark": "at the desk", "on": ["create"], "label": "First", "fields": ["name"], "odd": {"a": 1},
         "tab": [{"remark": "later", "label": "Then", "fields": ["since", "depth"]}]},
        {"id": "edit", "on": "edit", "tab": []}, {"id": "moor", "tab": [{"fields": ["depth"]}, {"label": "None yet"}]}]})
    hub.keep_draft(M(hub, "amara"), "type", text)
    for sid in ("create", "edit", "moor"):
        held = opened(hub, "Berth", sid, "amara")["doc"]
        got = draft(hub, "amara", "Berth", {"doc": held, "screen": sid})[1]["source"]
        entry = next(x for x in remarks.raw(text)["screen"] if x["id"] == sid)
        assert got == remarks.dumps(entry), sid


def test_a_save_goes_into_the_draft_leaves_the_rest_of_the_type_and_changes_nothing_until_approved(hub):
    put(hub, "type", BERTH)
    before = in_force(hub, "Berth")
    held = opened(hub, "Berth", "create")["doc"]
    for block in held["block"]:
        if block["field"] == "depth":
            block["tab"] = 1
    source = draft(hub, "rana", "Berth", {"doc": held, "screen": "create"})[1]["source"]
    code, head, said = _post(hub, "rana", "/define/types/Berth/screens", screen="create", source=source, note="depth with the dates")
    assert code == 303, said[:2000]
    waiting = next(v for v in hub.definition_versions("type", "Berth") if v["status"] == "proposed")
    was, now = remarks.raw(before), remarks.raw(waiting["source"])
    assert [t["fields"] for t in now["screen"][0]["tab"]] == [["name"], ["depth", "since"]]
    assert {k: v for k, v in now.items() if k != "screen"} == {k: v for k, v in was.items() if k != "screen"}
    assert list(now) == list(was)
    assert in_force(hub, "Berth") == before and hub.record_type("Berth").own_screen("create").tabs[0]["fields"] == ["name", "depth"]
    hub.approve(M(hub, "amara"), "type", "Berth", waiting["version"])
    assert hub.record_type("Berth").own_screen("create").tabs[1]["fields"] == ["depth", "since"]


def test_a_required_field_left_off_a_create_screen_is_named_and_each_field_drawn_as_the_form_draws_it(hub):
    put(hub, "type", BERTH)
    held = opened(hub, "Berth", "create")["doc"]
    all_ = draft(hub, "rana", "Berth", {"doc": held, "screen": "create"})[1]
    assert all_["problems"] == [] and 'name="name"' in all_["widgets"][0]["html"] and "<input" in all_["widgets"][0]["html"]
    held["block"] = [b for b in held["block"] if b["field"] != "name"]
    got = draft(hub, "rana", "Berth", {"doc": held, "screen": "create"})[1]
    assert "screen create: name is required, so the create screen shows it" in got["problems"]


def test_a_problem_of_the_screen_is_on_the_field_it_is_about_and_labels_are_escaped(hub):
    put(hub, "type", {**BERTH, "field": [{**BERTH["field"][0], "label": "<img src=x>"}, *BERTH["field"][1:]]})
    held = opened(hub, "Berth", "create")["doc"]
    held["block"].append({"field": "tide", "tab": 0})
    got = draft(hub, "rana", "Berth", {"doc": held, "screen": "create"})[1]
    assert got["widgets"][-1]["bad"] and "there is no field &#x27;tide" in got["widgets"][-1]["html"]
    assert "<img" not in got["widgets"][0]["html"] and "&lt;img" in got["widgets"][0]["html"]
    assert not got["widgets"][0]["bad"]
    page = _page(hub, "rana", "/define/types/Berth/screens/create")
    assert "<img src=x>" not in re.sub(r'<script type="application/json".*?</script>', "", page, flags=re.S)


def test_a_new_screen_is_added_to_the_type_and_one_is_removed_and_the_form_links_to_both(hub):
    put(hub, "type", BERTH)
    form = _get(hub, "rana", "/define/types/Berth/edit")
    assert '<a href="/define/types/Berth/screens/create">create</a>' in form and 'href="/define/types/Berth/new-screen"' in form
    first = boot(_page(hub, "rana", "/define/types/Berth/new-screen"))["doc"]
    assert first["screen"]["id"] == ""   # it has a create screen already
    first["screen"]["id"] = "create"
    taken = draft(hub, "rana", "Berth", {"doc": first, "screen": ""})[1]
    assert taken["problems"][0].startswith("screen create: the type has a screen of that id already")
    first["screen"]["id"] = "sound"
    first["block"] = [{"field": "depth", "tab": 0}]
    source = draft(hub, "rana", "Berth", {"doc": first, "screen": ""})[1]["source"]
    assert _post(hub, "rana", "/define/types/Berth/screens", screen="", source=source, keep="1")[0] == 303
    assert [s["id"] for s in remarks.raw(mine(hub, "Berth")["source"])["screen"]] == ["create", "sound"]
    assert _post(hub, "rana", "/define/types/Berth/screens", screen="create", source="", remove="1")[0] == 303
    assert [s["id"] for s in remarks.raw(mine(hub, "Berth")["source"])["screen"]] == ["sound"]


def test_what_a_parent_type_gives_a_screen_is_shown_and_not_changed(hub):
    put(hub, "type", BERTH, {"id": "Slip", "extends": "Berth", "label": "Slip", "plural": "Slips", "key": "SLIP",
                             "field": [{"name": "crane", "type": "boolean"}]})
    got = opened(hub, "Slip", "create")
    assert got["whole"] == "From Berth" and {b["field"] for b in got["doc"]["block"]} == {"name", "depth", "since", "crane"}
    assert all(b["locked"] == "From Berth" for b in got["doc"]["block"])
    code, _, said = _post(hub, "rana", "/define/types/Slip/screens", screen="create", source="{}")
    assert code == 422 and "it is changed there" in said, said[:600]
    assert mine(hub, "Slip") is None


def test_what_a_module_gives_a_screen_is_locked_beside_the_organization_s_own(hub, monkeypatch):
    put(hub, "type", {**BERTH, "screen": [{**BERTH["screen"][0], "tab": BERTH["screen"][0]["tab"][:1]}]})
    added = {"screen": [{"id": "create", "tab": [{"label": "Main", "fields": ["since"]}]}]}
    monkeypatch.setattr(definitions, "additions", lambda source: [("harbour", added)])
    held = opened(hub, "Berth", "create")["doc"]
    assert [(b["field"], b.get("locked", "")) for b in held["block"]] == [("name", ""), ("depth", ""), ("since", "From the harbour module")]
    got = draft(hub, "rana", "Berth", {"doc": held, "screen": "create"})[1]
    assert remarks.raw(got["source"])["tab"] == [{"label": "Main", "fields": ["name", "depth"]}]


def test_who_may_not_change_the_type_is_refused_the_page_the_draft_and_the_save(yard):  # noqa: F811
    hub = yard
    put_ = hub.propose("type", M(hub, "amara"), json.dumps(BERTH))["version"]
    hub.approve(M(hub, "rana"), "type", "Berth", put_)
    held = opened(hub, "Berth", "create", "rana")["doc"]
    follow(hub, ask(IN_FORCE, DRAFT, groups=[MANAGERS]))
    who = "noor"
    assert hub.begin_refusal(M(hub, who), "type", "Berth")
    app = App(hub, dev=False)
    for path in ("/define/types/Berth/screens/create", "/define/types/Berth/new-screen"):
        assert app.handle("GET", path, _at(hub, who), b"")[0] == 403, path
    assert draft(hub, who, "Berth", {"doc": held, "screen": "create"})[0] == 403
    code, _, said = App(hub, dev=False).handle("POST", "/define/types/Berth/screens", _at(hub, who, **{
        "content-type": "application/x-www-form-urlencoded"}), urlencode({"screen": "create", "source": '{"id":"create"}', "keep": "1"}).encode())
    assert code == 403, said[:600]
    assert hub.drafts("type", "Berth") == []


ENTRY = {"id": "LogEntry", "extends": "Page", "label": "Log entry", "plural": "Log entries", "key": "LOG", "scheme": "workshop-service",
         "field": [{"name": "due", "type": "date"}]}
KINDS = {
    "of nothing": {"id": "Slip", "label": "Slip", "plural": "Slips", "scheme": "workshop-service", "owner": ["Space"],
                   "field": [{"name": "due", "required": True}]},
    "of Page": {**ENTRY, "owner": ["Space"], "field": [{"name": "due", "required": True}, {"name": "title", "label": "Name"}]},
    "of Folder": {"id": "Binder", "extends": "Folder", "label": "Binder", "plural": "Binders", "scheme": "workshop-service",
                  "base": {"body": False}},
}


@pytest.mark.parametrize("which", KINDS)
def test_a_new_type_s_first_screen_starts_with_what_it_must_have_and_is_offered_what_a_form_draws(hub, which):
    doc = KINDS[which]
    hub.keep_draft(M(hub, "rana"), "type", json.dumps(doc))
    did = doc["id"]
    got = boot(_page(hub, "rana", f"/define/types/{did}/new-screen"))
    read = hub.check_definition("type", remarks.dumps(doc))
    assert got["doc"]["screen"]["id"] == "create"
    must = {f["name"] for f in read.fields if f["required"] and f["name"] != (read.lifecycle or {}).get("field")}
    assert must and {b["field"] for b in got["doc"]["block"]} == must
    assert [n for n, f in got["fields"].items() if f["offered"]] == [f["name"] for f in read.fields if f["show"] is not False]
    drawn = draft(hub, "rana", did, {"doc": got["doc"], "screen": ""})[1]
    assert drawn["problems"] == [], drawn["problems"]


def test_a_new_create_screen_leaves_out_the_state():
    """The lifecycle gives a new record its state, the type's own lifecycle or its parent's."""
    job = {"id": "Job", "scheme": "documents", "key": "JOB", "field": [
        {"name": "title", "required": True}, {"name": "note"},
        {"name": "status", "type": "choice", "choices": ["open", "done"], "required": True}],
        "lifecycle": {"terminal": ["done"], "field": "status", "initial": "open", "transition": [{"from": ["open"], "to": "done"}]}}
    parent = schema.parse(remarks.dumps(job))
    rush = {"id": "Rush", "extends": "Job", "field": [{"name": "why", "required": True}, {"name": "note", "required": True}]}
    for doc, above, want in ((job, None, ["title"]), (rush, parent, ["title", "why", "note"])):
        first = new_screen(doc, above, False, _asked_of_new)
        assert first == {"id": "create", "on": ["create"], "tab": [{"label": "Main", "fields": want}]}
        assert schema.parse(remarks.dumps({**doc, "screen": [first]}), parent=above).own_screen("create")
