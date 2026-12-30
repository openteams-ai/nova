"""The Create list of a type alone says who makes a record of it, whichever way it is made and with all that is given with it, and the Edit
list alone who changes one (core 1.225). In this yard the dock office makes haul tickets and changes none, the shipwrights change them
and make none, and the yard lead does both. All of it is invented."""
import json
from pathlib import Path

import pytest
from conftest import M, notices_told
from gates_yard import a_yard
from test_core_is_neutral import NEUTRAL
from test_gates_asked import a_job, api, form, ok, other_flow, stored
from test_web import _multipart, call, raw, server, token  # noqa: F401 - server is a fixture

from nova import cli, importer, mcp
from nova.hub import Denied, Hub, Invalid

TICKET = {
    "id": "Ticket", "key": "TKT", "label": "Haul ticket", "plural": "Haul tickets", "scheme": "tickets", "title": "{what}", "strict": True,
    "field": [{"name": "what", "label": "What to haul", "type": "string", "required": True}, {"name": "note", "label": "Note", "type": "string"},
              {"name": "job", "label": "Job", "type": "reference", "target": ["Job"]}, {"name": "file", "label": "Photo", "type": "attachment"},
              {"name": "times", "label": "Times", "type": "table", "column": [{"name": "part", "type": "string"}, {"name": "hours", "type": "number"}]},
              {"name": "stage", "label": "Stage", "type": "choice", "choices": ["draft", "out", "over"]}],
    "unique": [["what"]], "link": [{"rel": "beside", "label": "Beside", "to": ["Ticket"]}],
    "lifecycle": {"field": "stage", "initial": "draft", "in_use": "out", "terminal": ["over"], "transition": [
        {"from": ["draft"], "to": "out", "label": "Send it out"}, {"from": ["out"], "to": "draft", "label": "Revise it"},
        {"from": ["out"], "to": "over", "label": "End it"}]}}
RUSH = {"id": "RushTicket", "key": "RSH", "label": "Rush ticket", "plural": "Rush tickets", "extends": "Ticket"}
STRAP = {"id": "Strap", "key": "STR", "label": "Strap", "plural": "Straps", "scheme": "tickets", "title": "{what}", "part_of": "ticket",
         "field": [{"name": "what", "label": "What", "type": "string", "required": True},
                   {"name": "ticket", "label": "Haul ticket", "type": "reference", "target": ["Ticket"], "required": True}]}
LOCKER = {"id": "Locker", "key": "LKR", "label": "Locker", "plural": "Lockers", "scheme": "tickets", "title": "{name}",
          "members": {"field": "people", "restricted": "private"},
          "field": [{"name": "name", "label": "Name", "type": "string", "required": True},
                    {"name": "people", "label": "People", "type": "member", "list": True}, {"name": "private", "label": "Private", "type": "boolean"}]}
STUB = {"id": "Stub", "key": "STB", "label": "Stub", "plural": "Stubs", "scheme": "stubs", "title": "{what}",
        "field": [{"name": "what", "label": "What", "type": "string", "required": True}]}
VESSEL = json.loads(Path(NEUTRAL, "types", "Vessel.json").read_text())   # one of the yard's own files, private where it says so
VESSEL = {**VESSEL, "members": LOCKER["members"], "field": [*VESSEL["field"], *LOCKER["field"][1:]]}
POST = {**STUB, "id": "Post", "key": "PST", "label": "Post", "plural": "Posts", "scheme": "posts"}
OFFICE, WRIGHTS, LEAD = "dock-office", "shipwright", "yard-lead"
MAKES, CHANGES = "mel", "bo"   # who is on Create alone, and on Edit alone


def lists(create, edit):
    return {"create": create, "edit": edit, "delete": [LEAD], "move": [LEAD]}


def the_yard(doc):
    doc["schemes"] += [{"id": "tickets", "name": "Haul tickets", "record_types": ["Ticket", "RushTicket", "Strap", "Locker"]},
                       {"id": "stubs", "name": "Stubs", "record_types": ["Stub"]}, {"id": "posts", "name": "Posts", "record_types": ["Post"]}]
    schemes = doc["access"]["schemes"]
    schemes["tickets"] = schemes["berths"] = lists([LEAD, OFFICE], [LEAD, WRIGHTS])
    schemes["stubs"] = {"view": [LEAD], "create": [], "edit": [], "delete": [], "move": []}
    schemes["posts"] = lists(["everyone"], [OFFICE])
    agent = next(m for m in doc["members"] if m["id"] == "yard-agent")
    agent["groups"], agent["profile"]["max_risk"] = [OFFICE], "high"
    doc["members"].append({**agent, "id": "desk-agent", "name": "Desk agent", "profile": {**agent["profile"], "direct_writes": True}})
    doc["access"]["workflows"]["yard-issue"] = {"start": [LEAD]}


FILES = {**{f"types/{t['id']}.json": t for t in (TICKET, RUSH, STRAP, LOCKER, STUB, POST, VESSEL)},
         "workflows/yard-issue.json": other_flow("yard-issue", "record.create", {"type": "Stub", "data": {"what": "Kept by the yard"}})}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "makes", monkeypatch, key="create-makes", edit=the_yard, files=FILES)


def tickets(hub) -> list[str]:
    return sorted(r["what"] for r in hub.records.search("Ticket", limit=None))


def a_ticket(hub, what="Crane", **data) -> str:
    return f"Ticket/{hub.create_record(M(hub, 'una'), 'Ticket', {'what': what, **data})['id']}"


# ------------------------------------------------------------------------------------------------- whichever way it is made
def by_code(hub, base, who):
    hub.create_record(M(hub, who), "Ticket", {"what": "Mast"})


def by_the_api(hub, base, who):
    api(hub, base, None, who, "POST", "/api/records/Ticket", {"what": "Mast"})


def by_the_form(hub, base, who):
    form(hub, base, None, who, "/records/Ticket", what="Mast")


def by_the_form_with_a_file(hub, base, who):
    body, ctype = _multipart({"what": "Mast"}, ("mast.pdf", "application/pdf", b"%PDF-1.4 a mast"))
    code, _, page = raw(base, "POST", "/records/Ticket", token(hub, who), body, {"Content-Type": ctype})
    ok((code, page.decode()))


def by_the_box(hub, base, who):
    form(hub, base, None, who, "/records/Ticket/add", _title="Mast")


def by_an_import(hub, base, who):
    got = imported(hub, who, "what\nMast\n")
    if got["problems"]:
        raise Invalid("; ".join(got["problems"]))


def by_a_tool(hub, base, who):
    ok(mcp.call_tool(hub, "organization", M(hub, who), "create_ticket", {"what": "Mast"}))


def imported(hub, who, text, **more):
    spec = {"type": "Ticket", "format": "csv", "match": "what", "on_match": "update",
            "columns": {n: n for n in text.split("\n", 1)[0].split(",")}, **more}
    return importer.run(hub, M(hub, who), json.dumps(spec), text.encode())


WAYS = {"code": by_code, "the API": by_the_api, "a form": by_the_form, "a form with a file": by_the_form_with_a_file, "a box": by_the_box,
        "an import": by_an_import, "a tool": by_a_tool}


@pytest.mark.parametrize("way", WAYS)
def test_who_is_on_create_makes_one_and_who_is_on_edit_alone_does_not(hub, server, way):  # noqa: F811
    with pytest.raises((Denied, Invalid)) as e:
        WAYS[way](hub, server, CHANGES)
    says = {"a box": "may not add haul tickets", "a tool": "create_ticket"}.get(way, "may not make haul tickets")   # (a tool not offered is none)
    assert tickets(hub) == [] and says in str(e.value), str(e.value)[-400:]
    WAYS[way](hub, server, MAKES)
    assert tickets(hub) == ["Mast"]
    [rec] = hub.records.search("Ticket")
    assert (rec.get("file") or {}).get("name") == ("mast.pdf" if way == "a form with a file" else None)


def test_all_that_is_given_with_it_is_part_of_making_it_and_what_comes_later_is_a_change(hub, server):  # noqa: F811
    mel, bo = M(hub, MAKES), M(hub, CHANGES)
    other, job = a_ticket(hub), a_job(hub)
    photo = hub.add_file(mel, "Ticket", b"%PDF-1.4 a photo", "photo.pdf", "application/pdf")
    made = hub.create_record(mel, "Ticket", {"what": "Mast", "file": photo, "job": {"reference": job}, "times": [{"part": "Boom", "hours": 2}]})
    ref = f"Ticket/{made['id']}"
    strap = hub.create_record(mel, "Strap", {"what": "Webbing", "ticket": {"reference": ref}})   # and one kept under it
    assert (stored(hub, ref)["file"]["name"], stored(hub, ref)["times"][0]["part"], hub.owner_of(strap)) == ("photo.pdf", "Boom", ref)
    before = stored(hub, ref)
    body, ctype = _multipart({"field": "file", "_version": "1"}, ("later.pdf", "application/pdf", b"%PDF-1.4 later"))
    later = lambda who: raw(server, "POST", f"/records/{ref}/attach", token(hub, who), body, {"Content-Type": ctype})[0]  # noqa: E731
    for change in (lambda: hub.update_record(mel, ref, {"note": "By the slip"}), lambda: hub.link(mel, ref, "beside", other),
                   lambda: hub.update_record(mel, ref, {"file": photo}), lambda: hub.update_record(mel, ref, {"times": []})):
        with pytest.raises(Denied, match="may not (write|link) haul tickets"):
            change()
    assert later(MAKES) == 403 and stored(hub, ref) == before and not hub.hand_links(M(hub, "una"), ref)
    assert later(CHANGES) == 303 and stored(hub, ref)["file"]["name"] == "later.pdf"
    hub.link(bo, ref, "beside", other)
    assert hub.update_record(bo, ref, {"note": "By the slip"})["note"] == "By the slip"


def test_an_agent_makes_one_only_where_its_profile_lets_it_write_directly(hub):
    with pytest.raises(Denied, match="does not allow direct writes"):
        hub.create_record(M(hub, "yard-agent"), "Ticket", {"what": "Mast"})
    [event] = hub.db.events.find({"action": "access.denied", "actor": "yard-agent"})
    assert event["data"]["relation"] == "creator" and tickets(hub) == []
    hub.create_record(M(hub, "desk-agent"), "Ticket", {"what": "Mast"})
    assert tickets(hub) == ["Mast"]


def test_a_time_is_booked_by_who_is_on_create(hub, server):  # noqa: F811
    holder = f"Holder/{hub.create_record(M(hub, MAKES), 'Holder', {'name': 'Ida Rafuse', 'berth': 'C14', 'phone': '902 555 0142'})['id']}"
    at = {"with": "bo", "at": "2030-01-07T09:00", "subject": holder}
    page = f"/schedule/new?with=bo&at={at['at']}"
    opens = lambda who: call(server, "GET", page, token(hub, who))[0]  # noqa: E731
    offered = lambda who: "/schedule/new" in call(server, "GET", "/schedule?date=2030-01-07", token(hub, who))[1]  # noqa: E731
    assert (opens(CHANGES), offered(CHANGES), opens(MAKES), offered(MAKES)) == (403, False, 200, True)
    assert call(server, "POST", "/schedule/new", token(hub, CHANGES), form=at)[0] == 403 and not hub.records.search("Haulout")
    form(hub, server, None, MAKES, "/schedule/new", **at)
    assert [r["holder"]["reference"] for r in hub.records.search("Haulout")] == [holder]


def test_a_workflows_step_makes_one_that_nobody_is_on_the_list_to_make(hub):
    with pytest.raises(Denied, match="may not make stubs"):
        hub.create_record(M(hub, "una"), "Stub", {"what": "By hand"})
    run = hub.engine.run(hub.engine.start(M(hub, "una"), "yard-issue", record=a_job_of(hub))["id"])
    assert run["steps"]["go"]["state"] == "done" and [r["what"] for r in hub.records.search("Stub")] == ["Kept by the yard"]


def a_job_of(hub):
    holder = hub.create_record(M(hub, "una"), "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    return f"Job/{hub.create_record(M(hub, 'una'), 'Job', {'holder': {'reference': f'Holder/{holder['id']}'}, 'what': 'Antifoul'})['id']}"


# ------------------------------------------------------------------------------------------- an import: each row asks its own
def test_each_row_of_an_import_asks_the_list_for_what_it_does(hub):
    crane = a_ticket(hub, note="Old")
    rows = "what,note\nCrane,New\nMast,\nBoom,\n"
    denied = lambda: hub.db.events.count({"action": "access.denied"})  # noqa: E731
    for who, told in ((MAKES, ["row 2: Mel Tanner may not change haul tickets"]),
                      (CHANGES, ["row 3: Bo Zwicker may not make haul tickets", "row 4: Bo Zwicker may not make haul tickets"])):
        n = denied()
        got = imported(hub, who, rows)
        assert not got["written"] and [p[:len(t)] for p, t in zip(got["problems"], told, strict=True)] == told, got["problems"]
        assert tickets(hub) == ["Crane"] and stored(hub, crane)["note"] == "Old" and denied() == n + 1   # said once on the track
    assert imported(hub, MAKES, "what,note\nCrane,Old\nMast,\n")["written"]   # a row that changes nothing asks nothing
    assert imported(hub, CHANGES, "what,note\nCrane,New\n")["written"]
    assert tickets(hub) == ["Crane", "Mast"] and stored(hub, crane)["note"] == "New"
    assert imported(hub, "una", "what,note\nCrane,Newer\nBoom,\n")["written"]


# --------------------------------------------------------------------------------------------------- what is offered is what is allowed
@pytest.mark.parametrize("who, makes, changes", [(MAKES, True, False), (CHANGES, False, True), ("una", True, True),
                                                 ("yard-agent", False, False), ("desk-agent", True, False)])
def test_what_is_offered_is_what_is_allowed(hub, server, who, makes, changes):  # noqa: F811
    a_ticket(hub)
    me = M(hub, who)
    assert (hub.may_create(me, "Ticket"), bool(hub.may(me, "create", "Ticket")), hub.may_write(me, "Ticket")) == (makes, makes, changes)
    tools = {t["name"] for t in mcp.tools(hub, "organization", me)}
    assert ("create_ticket" in tools, "update_ticket" in tools, "change_kind_ticket" in tools) == (makes, changes, changes)
    if me["kind"] != "person":
        return
    code, page = call(server, "GET", "/records/Ticket?as=list", token(hub, who))
    assert code == 200 and ('href="/records/Ticket/new' in page) == makes and 'href="/records/Ticket/import"' in page
    code, page = call(server, "GET", "/records/Ticket/new?kind=Ticket", token(hub, who))
    assert (code == 200) == makes and (makes or code == 403 and "may not add haul tickets" in page)


def test_a_change_of_kind_is_a_change_on_both_types(hub):
    ref = a_ticket(hub)
    with pytest.raises(Denied):
        hub.change_kind(M(hub, MAKES), ref, "RushTicket")
    assert stored(hub, ref)["what"] == "Crane"
    hub.change_kind(M(hub, CHANGES), ref, "RushTicket")
    assert [r["what"] for r in hub.records.search("RushTicket")] == ["Crane"]


# ------------------------------------------------------------------------------------------------------- after it is made
def test_who_made_one_and_may_not_change_it_lands_on_its_page_and_reads_the_draft(hub, server):  # noqa: F811
    code, _, _ = raw(server, "POST", "/records/Ticket", token(hub, MAKES), b"what=Mast", {"Content-Type": "application/x-www-form-urlencoded"})
    [rec] = hub.records.search("Ticket")
    assert code == 303 and rec["stage"] == "draft"
    code, page = call(server, "GET", f"/records/Ticket/{rec['id']}", token(hub, MAKES))
    assert code == 200 and "Mast" in page and hub.read_record(M(hub, MAKES), f"Ticket/{rec['id']}")["what"] == "Mast"
    assert f'/records/Ticket/{rec["id"]}/edit' not in page


def test_who_made_one_they_may_not_open_is_told_its_key_and_gets_no_refusal(hub, server):  # noqa: F811
    denied = hub.db.events.count({"action": "access.denied"})
    code, page = call(server, "POST", "/records/Locker", token(hub, MAKES), form={"name": "Winter gear", "people": "una", "private": "true"})
    [rec] = hub.records.search("Locker")
    key = hub.key_of(f"Locker/{rec['id']}")
    assert code == 200 and f"<b>{key}</b> was created. You may not open it." in page and "Winter gear" not in page
    assert hub.db.events.count({"action": "access.denied"}) == denied
    assert call(server, "GET", f"/records/Locker/{rec['id']}", token(hub, MAKES))[0] == 403
    for name, make in (("Oars", lambda: api(hub, server, None, MAKES, "POST", "/api/records/Locker", {"name": "Oars", "people": ["una"], "private": True})),
                       ("Sails", lambda: ok(mcp.call_tool(hub, "organization", M(hub, MAKES), "create_locker",
                                                          {"name": "Sails", "people": ["una"], "private": True})))):
        make()   # (refused, it raises)
        assert name in [r["name"] for r in hub.records.search("Locker")]


def test_a_file_is_registered_by_who_is_on_create_and_one_they_may_not_open_is_told_of(hub, server):  # noqa: F811
    offered = {who: 'id="register"' in call(server, "GET", "/vessels", token(hub, who))[1] for who in (MAKES, CHANGES)}
    register = lambda who, **boat: call(server, "POST", "/vessels", token(hub, who), form=boat)  # noqa: E731
    assert offered == {MAKES: True, CHANGES: False} and register(CHANGES, name="Osprey")[0] == 403 and not hub.records.search("Vessel")
    assert register(MAKES, name="Osprey")[0] == 303
    code, page = register(MAKES, name="Heron", people="una", private="true")
    assert code == 200 and "was created. You may not open it." in page and "Heron" not in page
    assert sorted(r["name"] for r in hub.records.search("Vessel")) == ["Heron", "Osprey"]


# ------------------------------------------------------------------------------------------------ an organization that was in use
def test_an_organization_in_use_is_told_once_who_edits_and_makes_none_and_no_list_is_changed(tmp_path, tmp_path_factory, monkeypatch, hub):
    said = lambda h: [e["data"]["warnings"] for e in h.db.events.find({"action": "access.warned"}) if "on Edit and not on Create" in str(e["data"])]  # noqa: E731
    assert hub.upgrade_note is None and hub.tell_of_making() is None and said(hub) == []   # one that starts on this Nova
    was = {s: hub.scheme_lists(s) for s in ("tickets", "berths", "yardwork")}
    hub.db.del_setting(hub.MAKING_TOLD)
    note = hub.tell_of_making()
    assert "Haul ticket: Shipwright" in note and "Rush ticket: Shipwright" in note and "Berth holder: Shipwright" in note
    assert not [x for x in ("Yard job", "Stub", "Post", "Dock office") if x in note]   # both lists are the same, name nobody, or everyone makes one
    assert said(hub) == [[note]] and {s: hub.scheme_lists(s) for s in was} == was
    told = notices_told(hub, {"title": "Some groups can no longer make records"}, who="each")
    assert sorted(i["assignee"] for i in told) == ["finn", "una"] and all(i["output"]["summary"] == note for i in told)
    assert hub.tell_of_making() is None and len(said(hub)) == 1 and hub.verify()["ok"]


def test_it_is_told_when_it_first_opens(tmp_path, monkeypatch, capsys):
    a_yard(tmp_path, monkeypatch, edit=the_yard, files=FILES)   # (for its folder)
    folder = tmp_path / "yard"
    first = Hub(tmp_path / "state", pack=str(folder))
    first.install(str(folder))
    assert Hub(tmp_path / "state").upgrade_note is None
    first.db.del_setting(first.MAKING_TOLD)
    assert "Haul ticket: Shipwright" in Hub(tmp_path / "state").upgrade_note
    assert Hub(tmp_path / "state").upgrade_note is None
    first.db.del_setting(first.MAKING_TOLD)
    for lines in (1, 0):   # and whoever starts Nova reads it, once
        cli.main(["--state", str(tmp_path / "state"), "verify"])
        assert capsys.readouterr().err.count("note: The Create list of a record type now says by itself who makes its records") == lines
