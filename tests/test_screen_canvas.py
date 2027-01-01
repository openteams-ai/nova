"""A screen on the canvas (``nova/web/screen_kind.py``): it edits the screen's own definition and never a record type; one opened and
saved unchanged has the same text; it says which type it is for, and whether it is a page; what a type adds to it is locked; a field the
person may not read is not named; and somebody who may not write screens is refused. Without a browser: what the page's script would
send is sent. The browser is in ``tests/test_screen_canvas_in_browser.py``."""
import json
import re
from urllib.parse import urlencode

import pytest

import specs
from conftest import M
from nova import remarks, schema
from nova.setup_flow import DRAFT, IN_FORCE
from nova.web.server import App
from specs import SCREENS, approve, draft, held, space
from test_module_added_pages import _at, _get, _post
from test_screens import put, refused
from test_setup_flow import MANAGERS, ask, follow
from test_specifications import yard  # noqa: F401

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

BERTH = {"id": "Berth", "label": "Berth", "plural": "Berths", "key": "BRTH", "scheme": "workshop-service", "title": "{name}",
         "field": [{"name": "name", "label": "Name", "type": "string", "required": True},
                   {"name": "depth", "label": "Depth", "type": "number"},
                   {"name": "since", "label": "Since", "type": "date"}]}
SCREEN = {"id": "berth-create", "title": "Berth, new", "for": "Berth",
          "tab": [{"label": "Main", "fields": ["name", "depth"]}, {"label": "Dates", "fields": ["since"]}]}
NAMED = {**BERTH, "screens": {"create": "berth-create"}}
SLIP = {"id": "Slip", "extends": "Berth", "label": "Slip", "plural": "Slips", "key": "SLIP", "field": [{"name": "crane", "type": "boolean"}]}
OLD = {k: v for k, v in SCREEN.items() if k != "for"}   # written before there was the key


def yard_of(hub, screen=SCREEN, kind=NAMED):
    put(hub, "type", BERTH)
    put(hub, "screen", screen)
    put(hub, "type", kind)


def draft_said(hub, who, body) -> tuple[int, dict]:
    """What the canvas asks as it is changed."""
    code, _, said = App(hub, dev=False).handle("POST", "/api/define/screen-draft",
                                               _at(hub, who, **{"content-type": "application/json"}), json.dumps(body).encode())
    return code, json.loads(said) if code == 200 else {}


def checked(hub, held_, screen="berth-create", tid="Berth", who="rana", **more) -> dict:
    code, got = draft_said(hub, who, {"doc": held_, "screen": screen, "for": tid, **more})
    assert code == 200, code
    return got


def boot(page: str) -> dict:
    return json.loads(re.search(r'<script type="application/json" id="dz-boot">(.*?)</script>', page, re.S).group(1))


def opened(hub, sid="berth-create", who="rana", query="") -> dict:
    return boot(_get(hub, who, f"/define/screens/{sid}/edit{query}"))


def saves(hub, who="rana", **fields):
    return _post(hub, who, "/define/screens/canvas", **fields)


def in_force(hub, kind, did) -> str:
    return next(v for v in hub.definition_versions(kind, did) if v["status"] == "active")["source"]


def mine(hub, did="berth-create", who="rana") -> dict | None:
    return next(iter(hub.drafts("screen", did, M(hub, who)["id"])), None)


def saved_unchanged(hub, sid, tid="Berth") -> str:
    """Open the screen, send it back as it came, keep it: the text of the draft that results (which is then dropped)."""
    got = checked(hub, opened(hub, sid, query=f"?for={tid}")["doc"], sid, tid)
    assert got["source"], got
    code, _, said = saves(hub, screen=sid, **{"for": tid}, source=got["source"], keep="1", note="")
    assert code == 303, said[:2000]
    kept = mine(hub, sid)
    hub.drop_draft(M(hub, "rana"), "screen", sid, kept["version"])
    return kept["source"]


def test_a_screen_written_before_saved_unchanged_keeps_its_text_and_one_changed_says_its_type(hub):
    shapes = [OLD, {**OLD, "id": "moor", "remark": "at the desk", "summary": "Mooring", "tab": [
        {"remark": "later", "label": "Then", "fields": [{"field": "since", "width": 6, "remark": "why"}, {"field": "depth"}]}, {"fields": ["name"]}]}]
    put(hub, "type", BERTH)
    for screen in shapes:
        put(hub, "screen", screen)
        assert saved_unchanged(hub, screen["id"]) == in_force(hub, "screen", screen["id"]), screen["id"]
    held_ = opened(hub, "berth-create", query="?for=Berth")["doc"]
    held_["screen"]["title"] = "Berth, at the desk"
    got = remarks.raw(checked(hub, held_)["source"])
    assert got["for"] == "Berth" and list(got) == ["id", "title", "for", "tab"]


def test_a_screen_from_before_is_opened_for_the_type_that_uses_it_or_asks_which(hub):
    put(hub, "type", BERTH)
    put(hub, "screen", OLD)
    page = _get(hub, "rana", "/define/screens/berth-create/edit")   # nobody uses it: any type
    assert 'name="for"' in page and '<option value="Berth">' in page and "dz-boot" not in page
    put(hub, "type", NAMED)
    assert opened(hub)["for"] == "Berth"
    put(hub, "type", SLIP)
    page = _get(hub, "rana", "/define/screens/berth-create/edit")
    assert "Several types of record use this screen" in page and re.findall(r'<option value="(\w+)">', page) == ["Berth", "Slip"]


def test_a_save_goes_into_the_screen_leaves_the_type_as_it_is_and_changes_nothing_until_approved(hub):
    yard_of(hub)
    types, screen = in_force(hub, "type", "Berth"), in_force(hub, "screen", "berth-create")
    held_ = opened(hub)["doc"]
    next(b for b in held_["block"] if b["field"] == "depth")["tab"] = 1
    source = checked(hub, held_)["source"]
    code, head, said = saves(hub, screen="berth-create", **{"for": "Berth"}, source=source, note="depth with the dates")
    assert code == 303 and dict(head)["Location"].startswith("/define/screens/berth-create#v"), said[:2000]
    waiting = next(v for v in hub.definition_versions("screen", "berth-create") if v["status"] == "proposed")
    assert [t["fields"] for t in remarks.raw(waiting["source"])["tab"]] == [["name"], ["depth", "since"]]
    assert in_force(hub, "type", "Berth") == types and in_force(hub, "screen", "berth-create") == screen
    assert len(hub.definition_versions("type", "Berth")) == 2 and not hub.drafts("type", "Berth")
    hub.approve(M(hub, "amara"), "screen", "berth-create", waiting["version"])
    assert hub.screen("berth-create").tabs[1]["fields"] == ["depth", "since"]


def test_a_draft_is_carried_on_from_the_canvas(hub):
    yard_of(hub)
    held_ = opened(hub)["doc"]
    held_["screen"]["title"] = "Berth, at the desk"
    assert saves(hub, screen="berth-create", **{"for": "Berth"}, source=checked(hub, held_)["source"], keep="1")[0] == 303
    page = _get(hub, "rana", "/define/screens/berth-create/edit")
    assert "This is your draft, version 2" in page and boot(page)["doc"]["screen"]["title"] == "Berth, at the desk"
    page = _get(hub, "amara", "/define/screens/berth-create/edit?draft=2")
    assert 'name="begun_from" value="2"' in page and "neither of you is the second person" in page
    assert boot(page)["extra"]["begun_from"] == 2 and boot(page)["doc"]["screen"]["title"] == "Berth, at the desk"


def test_a_required_field_left_off_is_named_and_each_field_drawn_as_the_form_draws_it(hub):
    yard_of(hub)
    held_ = opened(hub)["doc"]
    all_ = checked(hub, held_)
    assert all_["problems"] == [] and 'name="name"' in all_["widgets"][0]["html"] and "<input" in all_["widgets"][0]["html"]
    held_["block"] = [b for b in held_["block"] if b["field"] != "name"]
    assert "name is required on Berth, so its create screen, Berth, new, shows it" in checked(hub, held_)["problems"]


def test_a_new_screen_that_is_meant_to_make_a_record_is_checked_for_it(hub):
    put(hub, "type", BERTH)
    got = boot(_get(hub, "rana", "/define/screens/new?for=Berth&use=create"))
    assert got["doc"]["screen"] == {"id": "berth-create", "title": "Berth: a new one", "for": "Berth", "shows": False}
    assert [b["field"] for b in got["doc"]["block"]] == ["name"]
    got["doc"]["block"] = [{"field": "depth", "tab": 0}]
    said = checked(hub, got["doc"], "", "Berth", use="create")["problems"]
    assert "name is required on Berth, so its create screen, Berth: a new one, shows it" in said


def test_a_problem_is_on_the_field_it_is_about_and_labels_are_escaped(hub):
    put(hub, "type", {**BERTH, "field": [{**BERTH["field"][0], "label": "<img src=x>"}, *BERTH["field"][1:]]})
    put(hub, "screen", SCREEN)
    held_ = opened(hub)["doc"]
    held_["block"].append({"field": "tide", "tab": 0})
    got = checked(hub, held_)
    assert got["widgets"][-1]["bad"] and "no field &#x27;tide" in got["widgets"][-1]["html"], got["widgets"][-1]
    assert "<img" not in got["widgets"][0]["html"] and "&lt;img" in got["widgets"][0]["html"]
    assert not got["widgets"][0]["bad"]
    page = _get(hub, "rana", "/define/screens/berth-create/edit")
    assert "<img src=x>" not in re.sub(r'<script type="application/json".*?</script>', "", page, flags=re.S)


def test_a_new_screen_asks_for_its_type_and_does_not_take_another_s_id(hub):
    put(hub, "type", BERTH)
    put(hub, "screen", SCREEN)
    asked = _get(hub, "rana", "/define/screens/new")
    assert '<option value="Berth">Berth</option>' in asked and "dz-boot" not in asked
    first = boot(_get(hub, "rana", "/define/screens/new?for=Berth"))
    assert first["new"] and first["doc"]["screen"]["id"] == "berth-screen" and first["doc"]["block"] == []
    assert list(first["fields"]) == [f["name"] for f in hub.record_type("Berth").fields]
    first["doc"]["screen"]["id"] = "berth-create"
    first["doc"]["block"] = [{"field": "depth", "tab": 0}]
    got = checked(hub, first["doc"], "", "Berth")
    assert got["problems"][0].startswith("screen berth-create: there is a screen of that id already"), got["problems"]
    code, _, said = saves(hub, screen="", **{"for": "Berth"}, source=got["source"], keep="1", note="")
    assert code == 200 and "there is a screen of that id already" in said
    assert len(hub.definition_versions("screen", "berth-create")) == 1
    first["doc"]["screen"]["id"] = "sound"
    source = checked(hub, first["doc"], "", "Berth")["source"]
    assert saves(hub, screen="", **{"for": "Berth"}, source=source, keep="1")[0] == 303
    assert remarks.raw(mine(hub, "sound")["source"])["for"] == "Berth"
    held_ = opened(hub, "sound")["doc"]
    held_["screen"]["id"] = "other"
    assert "its id stays" in str(checked(hub, held_, "sound")["problems"])


def test_what_a_type_adds_to_a_screen_it_takes_is_shown_locked_and_not_written(hub):
    yard_of(hub, OLD)
    put(hub, "type", SLIP)
    got = opened(hub, query="?for=Slip")
    added = [b for b in got["doc"]["block"] if b.get("added")]
    assert [b["field"] for b in added] == ["crane"] and added[0]["locked"] == "Added by Slip or Berth"
    assert saved_unchanged(hub, "berth-create", "Slip") == in_force(hub, "screen", "berth-create")
    held_ = got["doc"]
    held_["screen"]["title"] = "Berth, with the crane"
    assert '"crane"' not in checked(hub, held_, tid="Slip")["source"]


def test_old_addresses_answer_with_setup_s_screens(hub):
    put(hub, "type", BERTH)
    for method, path in (("GET", "/define/types/Berth/screens/create"), ("GET", "/define/types/Berth/new-screen"),
                         ("POST", "/define/types/Berth/screens")):
        code, head, _ = App(hub, dev=False).handle(method, path, _at(hub, "rana"), b"")
        assert (code, dict(head)["Location"]) == (303, "/define/screens"), path
    code, _, _ = App(hub, dev=False).handle("POST", "/api/define/types/Berth/screen-draft", _at(hub, "rana"), b"{}")
    assert code == 404


def test_without_the_script_the_canvas_leads_to_the_text_and_the_text_saves(hub):
    yard_of(hub)
    for address in ("/define/screens/berth-create/edit", "/define/screens/new?for=Berth"):
        link = re.search(r'<noscript><p>.*?<a href="([^"]+)">', _get(hub, "rana", address), re.S).group(1).replace("&amp;", "&")
        text = _get(hub, "rana", link)
        assert 'action="/define/screens/propose"' in text and '<textarea name="source"' in text, link
    mine_ = {**SCREEN, "title": "Berth, in words"}
    code, head, said = _post(hub, "rana", "/define/screens/propose", source=json.dumps(mine_), note="by text", did="berth-create")
    assert code == 303, said[:600]
    assert [json.loads(v["source"])["title"] for v in hub.definition_versions("screen", "berth-create") if v["status"] == "proposed"] == ["Berth, in words"]


def test_who_may_not_write_screens_is_refused_the_page_the_draft_and_the_save(yard):  # noqa: F811
    hub = yard
    for kind, doc in (("type", BERTH), ("screen", SCREEN)):
        version = hub.propose(kind, M(hub, "amara"), json.dumps(doc))["version"]
        hub.approve(M(hub, "rana"), kind, doc["id"], version)
    held_ = opened(hub)["doc"]
    version = hub.propose("type", M(hub, "amara"), json.dumps(NAMED))["version"]
    hub.approve(M(hub, "rana"), "type", "Berth", version)
    edit, new = "/define/screens/berth-create/edit", "/define/screens/new?for=Berth"
    assert edit in _get(hub, "noor", "/define/types/Berth")   # offered while noor may change it
    follow(hub, ask(IN_FORCE, DRAFT, groups=[MANAGERS]))
    who = "noor"
    assert hub.begin_refusal(M(hub, who), "screen", "berth-create")
    assert App(hub, dev=False).handle("GET", "/define/screens/berth-create/edit", _at(hub, who), b"")[0] == 403
    assert draft_said(hub, who, {"doc": held_, "screen": "berth-create", "for": "Berth"})[0] == 403
    code, _, said = App(hub, dev=False).handle("POST", "/define/screens/canvas", _at(hub, who, **{
        "content-type": "application/x-www-form-urlencoded"}),
        urlencode({"screen": "berth-create", "for": "Berth", "source": '{"id":"berth-create"}', "keep": "1"}).encode())
    assert code == 403, said[:600]
    assert hub.drafts("screen", "berth-create") == []
    page = _get(hub, who, "/define/types/Berth")   # the type's page no longer offers the change
    assert edit not in page and new in page   # (a new screen is anybody's to propose, as on the canvas)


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
def test_a_new_screen_to_make_a_record_starts_with_what_it_must_have(hub, which):
    put(hub, "type", KINDS[which])
    rt = hub.record_type(KINDS[which]["id"])
    got = boot(_get(hub, "rana", f"/define/screens/new?for={rt.id}&use=create"))
    must = {f["name"] for f in rt.fields if f["required"] and f["name"] != (rt.lifecycle or {}).get("field")}
    assert must and {b["field"] for b in got["doc"]["block"]} == must
    assert [n for n, f in got["fields"].items() if f["offered"]] == [f["name"] for f in rt.fields if f["show"] is not False]
    drawn = checked(hub, got["doc"], "", rt.id, use="create")
    assert drawn["problems"] == [], drawn["problems"]


def test_a_new_screen_to_make_a_record_leaves_out_the_state_the_lifecycle_gives(hub):
    job = {"id": "Job", "label": "Job", "plural": "Jobs", "scheme": "workshop-service", "key": "JOB", "field": [
        {"name": "title", "required": True}, {"name": "note"},
        {"name": "status", "type": "choice", "choices": ["open", "done"], "required": True}],
        "lifecycle": {"terminal": ["done"], "field": "status", "initial": "open", "transition": [{"from": ["open"], "to": "done"}]}}
    put(hub, "type", job, {"id": "Rush", "extends": "Job", "label": "Rush", "plural": "Rushes", "key": "RUSH",
                           "field": [{"name": "why", "required": True}, {"name": "note", "required": True}]})
    for tid, want in (("Job", ["title"]), ("Rush", ["title", "why", "note"])):
        got = boot(_get(hub, "rana", f"/define/screens/new?for={tid}&use=create"))["doc"]
        assert sorted(b["field"] for b in got["block"]) == sorted(want), tid


# ------------------------------------------------------------------------------------------------ for and shows
@pytest.fixture
def lending(hub):
    specs.lending(hub)
    return hub


LENT = {"id": "lent", "title": "What is lent", "for": "EquipmentLoan", "tab": [{"label": "Loan", "fields": ["item", "owned_by"]}]}


def row(tid, name, sid) -> dict:
    return {"type": tid, "action": name, "screen": sid}


def says_not(hub, *rows) -> str:
    from nova.hub import Invalid
    with pytest.raises(Invalid) as err:
        draft(hub, SCREENS, screens=list(rows))
    return str(err.value.problems)


def test_a_screen_for_a_type_is_given_to_that_type_and_those_under_it_alone(lending):
    hub = lending
    put(hub, "type", BERTH)
    put(hub, "screen", LENT, {**LENT, "id": "words", "for": "Berth", "tab": [{"fields": ["name"]}]})
    said = says_not(hub, row("EquipmentLoan", "create", "words"))
    assert "the screen What is lent is for Berth records, so Equipment loan cannot be given it" in said, said
    assert "is for EquipmentLoan records" in str(refused(hub, "type", {**BERTH, "id": "Jetty", "key": "JTTY", "screens": {"create": "lent"}}))
    put(hub, "type", SLIP, {**BERTH, "screens": {"create": "words"}})
    assert "there is no record type 'Nothing' in force" in str(refused(hub, "screen", {**LENT, "for": "Nothing"}))
    assert "Equipment loan has no field 'depth'" in str(refused(hub, "screen", {**LENT, "tab": [{"fields": ["depth"]}]}))


def test_only_a_page_is_picked_for_a_record_s_page_and_places_fields(lending):
    hub = lending
    placed = [{"fields": [{"field": "item", "at": {"x": 0, "y": 0, "w": 6, "h": 2}}]}]
    assert 'give it "shows": true' in str(refused(hub, "screen", {**LENT, "tab": placed}))
    put(hub, "screen", {**LENT, "id": "filled", "shows": False}, {**LENT, "id": "shown", "shows": True, "tab": placed},
        {**LENT, "id": "before"})
    said = says_not(hub, row("EquipmentLoan", "view", "filled"))
    assert "filled in, not shown, so it cannot be a record" in said, said
    said = says_not(hub, row("EquipmentLoan", "view", "before"))
    assert "is not one that is shown" in said, said
    assert "and it places fields" in says_not(hub, row("EquipmentLoan", "create", "shown"))
    form = _get(hub, "liam", f"/records/{SCREENS}/new")
    page = re.findall(r'aria-label="The screen of equipment loan: its page">(.*?)</select>', form)[0]
    assert re.findall(r'<option value="(\w+)"', page) == ["shown"]
    draft(hub, SCREENS, screens=[row("EquipmentLoan", "view", "shown"), row("EquipmentLoan", "create", "before")])


def test_a_screen_from_before_that_is_a_page_somewhere_counts_as_shown(hub):
    yard_of(hub, {**OLD, "id": "page"}, {**BERTH, "screens": {"view": "page"}})
    got = opened(hub, "page")
    assert got["page"] is True and "shows" not in got["doc"]["screen"]
    assert hub.can_be_page(hub.screen("page"))
    put(hub, "screen", {**OLD, "id": "form"})
    assert not hub.can_be_page(hub.screen("form")) and opened(hub, "form", query="?for=Berth")["page"] is False


# ------------------------------------------------------------------------------------------------ a field kept from somebody
def test_a_field_the_person_may_not_read_is_not_named_and_stays(hub):
    rana = M(hub, "rana")
    scheme = next(c["id"] for c in hub.data_classes() if not hub.allowed(rana, "view", ("scheme", c["id"])))
    kept = {**BERTH, "field": [*BERTH["field"], {"name": "mooring_fee", "label": "Mooring fee", "type": "number", "scheme": scheme}]}
    for doc_kind, doc in (("type", kept), ("screen", {**SCREEN, "tab": [{"label": "Main", "fields": ["name", {"field": "mooring_fee", "width": 6}]}]})):
        version = hub.propose(doc_kind, M(hub, "amara"), json.dumps(doc))["version"]
        other = next(m for m in ("liam", "amara", "rana", "noor") if m != "amara" and hub.is_policy_owner(M(hub, m)))
        hub.approve(M(hub, other), doc_kind, doc["id"], version)
    page = _get(hub, "rana", "/define/screens/berth-create/edit")
    got = boot(page)
    for words in ("mooring_fee", "Mooring fee"):
        assert words not in json.dumps(got)
    assert [b["field"] for b in got["doc"]["block"]] == ["name", "~0"] and "can't see" in got["doc"]["block"][1]["locked"]
    said = checked(hub, got["doc"])
    assert "mooring" not in json.dumps(said).lower() and "A field you can&#x27;t see" in said["widgets"][1]["html"]
    assert saved_unchanged(hub, "berth-create") == in_force(hub, "screen", "berth-create")
    held_ = got["doc"]
    held_["block"] = held_["block"][:1]   # taken off in what is sent: it stays all the same
    held_["screen"]["title"] = "Berth, changed"
    source = checked(hub, held_)["source"]
    assert "mooring" not in source
    assert saves(hub, screen="berth-create", **{"for": "Berth"}, source=source, keep="1")[0] == 303
    assert remarks.raw(mine(hub)["source"])["tab"][0]["fields"] == ["name", {"field": "mooring_fee", "width": 6}]


# ------------------------------------------------------------------------------------------------ from a space
def test_a_screen_made_for_a_space_is_picked_there_once_it_is_approved_and_not_before(lending):
    hub = lending
    ref = approve(hub, draft(hub, SCREENS, name="Shed"))
    page = _get(hub, "rana", f"/records/{ref}")
    link = f"/define/screens/new?for=EquipmentLoan&use=create&in={ref.replace('/', '%2F')}"
    assert link in page, re.findall(r'href="(/define/screens/new[^"]*for=EquipmentLoan[^"]*)"', page)
    got = boot(_get(hub, "rana", f"/define/screens/new?for=EquipmentLoan&use=create&in={ref}"))
    sid = got["doc"]["screen"]["id"]
    source = checked(hub, got["doc"], "", "EquipmentLoan", use="create")["source"]
    code, _, said = saves(hub, screen="", use="create", **{"for": "EquipmentLoan", "in": ref}, source=source, note="for the shed")
    assert code == 303, said[:2000]
    assert held(hub, ref)["status"] == "in-force" and not held(hub, ref).get("screens")
    waiting = f"/define/screens/{sid}"
    assert "once approved it is put there" in _get(hub, "amara", waiting)
    hub.approve(M(hub, "amara"), "screen", sid, 1)
    assert held(hub, ref)["status"] == "review" and held(hub, ref)["screens"] == [row("EquipmentLoan", "create", sid)]
    rec = {"resourceType": "EquipmentLoan", "owned_by": {"reference": space(hub, "Shed", screen_specification=ref)}}
    assert hub.screen_for(hub.record_type("EquipmentLoan"), "create", rec) is None   # its change still waits
    hub.approve_record(M(hub, "amara"), ref, "in-force")
    assert hub.screen_for(hub.record_type("EquipmentLoan"), "create", rec).id == sid


def test_nothing_is_picked_in_the_name_of_somebody_who_was_switched_off_since(lending):
    hub = lending
    ref = approve(hub, draft(hub, SCREENS, name="Shed"))
    got = boot(_get(hub, "rana", f"/define/screens/new?for=EquipmentLoan&use=create&in={ref}"))
    source = checked(hub, got["doc"], "", "EquipmentLoan", use="create")["source"]
    assert saves(hub, screen="", use="create", **{"for": "EquipmentLoan", "in": ref}, source=source, note="for the shed")[0] == 303
    hub.db.members.update({"_id": "rana"}, {"$set": {"status": "disabled"}})
    sid = got["doc"]["screen"]["id"]
    hub.approve(M(hub, "amara"), "screen", sid, 1)
    assert in_force(hub, "screen", sid) and held(hub, ref)["status"] == "in-force" and not held(hub, ref).get("screens")


# ------------------------------------------------------------------------------------------------ a screen written in a type
OWN = {"owner": ["Space"], "screen": [{"id": "create", "on": ["create"], "tab": [
    {"label": "Main", "fields": [{"field": "name", "width": 6}, {"field": "depth", "width": 6}]},
    {"label": "Dates", "fields": ["since", "owned_by"]}]}]}


def test_a_screen_written_in_a_type_made_one_of_its_own_draws_the_same_form(lending):
    hub = lending
    put(hub, "type", {**BERTH, **OWN})
    before = in_force(hub, "type", "Berth")
    form = _get(hub, "rana", "/define/types/Berth/edit")
    assert "make-screen" not in form and "new-screen" not in form   # Nova has made it already (a module's type keeps the button)
    code, head, said = _post(hub, "rana", "/define/types/Berth/make-screen", make="create")
    assert code == 303, said[:2000]
    assert dict(head)["Location"] == "/define/screens/berth-create"   # (made when the type came into force: ``screen_rows.follow``)
    assert remarks.raw(in_force(hub, "screen", "berth-create")) == {
        "id": "berth-create", "title": "Berth: create", "for": "Berth", "drawn": True, "shows": False, "tab": OWN["screen"][0]["tab"]}
    assert in_force(hub, "type", "Berth") == before
    home = space(hub, "Home")
    ref = approve(hub, draft(hub, SCREENS, screens=[row("Berth", "create", "berth-create")]))
    shed = space(hub, "Shed", screen_specification=ref)
    drawn = [re.search(r'<form method="post" action="/records/Berth".*?</form>', _get(hub, "amara", f"/records/Berth/new?owned_by={s}"), re.S).group(0)
             for s in (home, shed)]
    # (but for the list of spaces to choose from, which says which one the form was opened in, and the ids it numbers)
    same = lambda said: re.sub(r'-\d+\b', "", re.sub(r"<select.*?</select>", "", said, flags=re.S)).replace(home, "@").replace(shed, "@")
    assert same(drawn[0]) == same(drawn[1]) and same(drawn[0]).count("span 6") == 2
    assert _post(hub, "rana", "/define/types/Berth/make-screen", make="create")[1] == head or len(hub.definition_versions("screen", "berth-create")) == 1


# ------------------------------------------------------------------------------------------------ what the pages say
def test_a_type_s_page_says_which_screens_each_specification_shows_it_on(lending):
    hub = lending
    put(hub, "screen", LENT)
    ref = approve(hub, draft(hub, SCREENS, name="Shed", screens=[row("EquipmentLoan", "create", "lent")]))
    page = _get(hub, "rana", "/define/types/EquipmentLoan")
    assert f'href="/records/{ref}"' not in page   # no space follows it yet
    space(hub, "Shed", screen_specification=ref)
    page = _get(hub, "rana", "/define/types/EquipmentLoan")
    assert f'href="/records/{ref}"' in page and '<a href="/define/screens/lent">What is lent</a>' in page
    assert f'href="/records/{SCREENS}/standard"' in page
    said = _get(hub, "rana", f"/records/{ref}")
    assert 'href="/define/screens/lent/edit?for=EquipmentLoan"' in said
    # and from the type's page: the screen picked there is changed, another is made for that specification, or one for the type alone
    assert 'href="/define/screens/lent/edit?for=EquipmentLoan"' in page
    assert f'href="/define/screens/new?for=EquipmentLoan&use=create&in={SCREENS}%2F' in page
    assert '<a class="btn secondary" href="/define/screens/new?for=EquipmentLoan">New screen for an equipment loan</a>' in page
    assert "new-screen" not in _get(hub, "rana", "/define/types/EquipmentLoan/edit")


# ------------------------------------------------------------------------------------------------ when a widget is there
def widgeted(when: str | None = None) -> dict:
    said = {"widget": "details", "title": "Soundings", "fields": ["depth"], **({"when": when} if when else {})}
    return {**SCREEN, "shows": True, "tab": [{"label": "Main", "fields": ["name", said]}]}


def test_when_a_widget_is_there_is_set_changed_and_taken_off_on_the_canvas(hub):
    put(hub, "type", BERTH)
    put(hub, "screen", widgeted())
    held_ = opened(hub, query="?for=Berth")["doc"]
    assert "when" not in held_["block"][1]
    held_["block"][1]["when"] = " record.depth != null "
    assert remarks.raw(checked(hub, held_)["source"])["tab"][0]["fields"][1]["when"] == "record.depth != null"
    put(hub, "screen", widgeted("record.at_start"))
    got = opened(hub, query="?for=Berth")["doc"]
    assert got["block"][1]["when"] == "record.at_start"
    assert saved_unchanged(hub, "berth-create") == in_force(hub, "screen", "berth-create")
    got["block"][1]["when"] = ""
    assert "when" not in checked(hub, got)["source"]


def test_a_field_the_person_may_not_read_is_not_named_in_a_when_and_stays_there(hub):
    rana = M(hub, "rana")
    scheme = next(c["id"] for c in hub.data_classes() if not hub.allowed(rana, "view", ("scheme", c["id"])))
    kept = {**BERTH, "field": [*BERTH["field"], {"name": "mooring_fee", "label": "Mooring fee", "type": "number", "scheme": scheme}]}
    for doc_kind, doc in (("type", kept), ("screen", widgeted("record.mooring_fee != null"))):
        version = hub.propose(doc_kind, M(hub, "amara"), json.dumps(doc))["version"]
        other = next(m for m in ("liam", "amara", "rana", "noor") if m != "amara" and hub.is_policy_owner(M(hub, m)))
        hub.approve(M(hub, other), doc_kind, doc["id"], version)
    got = opened(hub, query="?for=Berth")
    assert "mooring" not in json.dumps(got).lower() and got["doc"]["block"][1]["when"] == "record.~p0 != null"
    said = checked(hub, got["doc"])
    assert "mooring" not in json.dumps(said).lower() and said["problems"] == []
    assert saved_unchanged(hub, "berth-create") == in_force(hub, "screen", "berth-create")
