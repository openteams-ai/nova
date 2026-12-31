"""The one question before a record goes to another space (``nova/move_space.py``, #510), wherever the move is made: by a drag or *Move to…* in
the tree, a Location on a form, the API, a chat and an import. In the boatyard with the module ``tasks`` (``tests/tasks_yard.py``) and, beside
its tasks, buoys: a record of a space whose form asks where it is kept."""
import json
import threading

import pytest

from conftest import M, notices_told
from nova import acting, importer, mcp
from nova import store as st
from nova.hub import Denied, Hub, Invalid, MoveAsks
from nova.web.server import App
from tasks_yard import a_yard, go, reviewed, space, stored, task
from test_module_added_pages import _at, _fields, _get, _post
from test_move_space import asked, in_force, options, ways

BUOY = {"id": "Buoy", "label": "Buoy", "plural": "Buoys", "owner": ["Space"], "scheme": "tasks", "key": {"from": "owner"}, "title": "{name}",
        "field": [{"name": "name", "label": "Name", "required": True}]}


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch)
    in_force(hub, "type", BUOY)
    return hub, space(hub, "Website"), space(hub, "Winter storage")


def buoy(hub, place, name="North buoy") -> str:
    return f"Buoy/{hub.create_record(M(hub, 'bo'), 'Buoy', {'name': name, 'owned_by': {'reference': place}})['id']}"


def moves(hub) -> int:
    return hub.db.events.count({"action": "record.moved"})


def api(hub, who, method, path, body, **headers):
    code, _, said = App(hub, dev=False).handle(method, path, _at(hub, who, **{"content-type": "application/json", **headers}), json.dumps(body).encode())
    return code, json.loads(said)


# ------------------------------------------------------------------------------------------------ on the pages
def test_the_tree_is_given_the_question_and_sends_its_mark_back(yard):
    hub, home, other = yard
    sign = task(hub, home, "Paint the sign")
    code, _, said = _post(hub, "bo", f"/records/{sign}/place", to=other)
    got = json.loads(said)
    assert (code, got["ok"], moves(hub)) == (409, False, 0)
    assert got["ask"]["title"] == "Move “Paint the sign” to the space “Winter storage”?" and got["ask"]["keep"] == "Website"
    code, _, said = _post(hub, "bo", f"/records/{sign}/place", to=other, agreed=got["ask"]["mark"], keep_listed="1")
    got = json.loads(said)
    assert code == 200 and (got["from"], got["to"], got["path"]) == (home, other, f"Winter storage ({hub.key_of(other)})")
    assert [hub.title(x["space"]) for x in hub.spaces_listing(M(hub, "bo"), sign)[0]] == ["Website"]
    code, _, said = _post(hub, "bo", f"/records/{sign}/place", to=home)   # Undo is a move, and asks too
    assert code == 409 and "Its key WS-1 becomes WEB-1" in " ".join(json.loads(said)["ask"]["says"])


def test_the_history_shows_both_places_and_both_keys_and_the_old_address_still_opens_it(yard):
    hub, home, other = yard
    sign = task(hub, home, "Paint the sign")
    post = task(hub, sign, "Dig the post in")
    hub.place(M(hub, "bo"), sign, other, agreed=True)
    lines = [f"Moved from Website ({hub.key_of(home)}) to Winter storage ({hub.key_of(other)})", "Key changed from WEB-1 to WS-1"]
    assert [r["text"] for r in hub.record_timeline(M(hub, "bo"), sign)][-2:] == lines
    stages = _get(hub, "bo", f"/records/{sign}?tab=history&hv=stages")
    assert all(x in stages for x in lines)
    assert ("Key", "WEB-2", "WS-2") in [(r["change"], r["before"], r["after"]) for r in hub.history_rows(M(hub, "bo"), post)]
    assert "Key changed from WEB-2 to WS-2" in [r["text"] for r in hub.record_timeline(M(hub, "bo"), post)]
    code, head, _ = App(hub, dev=False).handle("GET", "/WEB-1", _at(hub, "bo"), b"")
    assert code == 303 and head["Location"] == App(hub, dev=False).record_href(sign)


def test_a_location_in_another_space_is_asked_above_the_form_and_its_save_agrees(yard):
    hub, home, other = yard
    ref = buoy(hub, home)
    typed = {"_version": "1", "name": "South buoy", "owned_by": other}
    code, _, page = _post(hub, "bo", f"/records/{ref}/edit", **typed)
    assert code == 409 and "Move “North buoy” to the space “Winter storage”?" in page and "Its key WEB-1 becomes WS-1" in page
    assert 'value="South buoy"' in page and "“Website” goes on listing it" in page and hub.key_of(ref) == "WEB-1"
    mark = _fields(page, f"/records/{ref}/edit")["agreed"]
    code, _, _ = _post(hub, "bo", f"/records/{ref}/edit", **typed, agreed=mark)
    assert code == 303 and (hub.key_of(ref), stored(hub, ref)["name"], hub.direct_owner(stored(hub, ref))) == ("WS-1", "South buoy", other)


def test_the_api_answers_with_the_question_and_takes_its_mark(yard):
    hub, home, other = yard
    ref = buoy(hub, home)
    body, version = {"owned_by": {"reference": other}}, {"if-match": "1"}
    code, got = api(hub, "bo", "PATCH", f"/api/records/{ref}", body, **version)
    assert code == 409 and got["ask"]["says"] == got["problems"] and hub.key_of(ref) == "WEB-1"
    code, got = api(hub, "bo", "PATCH", f"/api/records/{ref}", {**body, "_agreed": got["ask"]["mark"], "_keep_listed": True}, **version)
    assert code == 200 and got["meta"]["key"] == "WS-1" and len(hub.spaces_listing(M(hub, "bo"), ref)[0]) == 1


# ------------------------------------------------------------------------------------------------ in a chat
def chat(hub, tool, args, who="bo"):
    with acting.acting_for(hub, M(hub, who), "desk-model") as me:
        return mcp.call_tool(hub, mcp.ALL, me, tool, args, ts=mcp.all_tools(hub, me, ["core", "spaces", "tasks", "organization"]))


def test_a_chat_is_answered_with_the_question_and_moves_it_when_the_person_agreed(yard):
    hub, home, other = yard
    sign = task(hub, home, "Paint the sign")
    move = {"ref": "Paint the sign", "to": "Winter storage"}
    res = chat(hub, "tasks__move_to_place", move)
    said, text = res["structuredContent"], res["content"][0]["text"]
    assert not res["isError"] and said["moved"] is False and hub.key_of(sign) == "WEB-1"
    assert text.startswith("Move “Paint the sign” to the space “Winter storage”? Its key WEB-1 becomes WS-1") and "ask them" in text
    assert "Nothing has moved yet" in text and repr(said["confirm"]) in text and "With keep_listed, “Website” goes on listing it." in text
    task(hub, sign, "Dig the post in")   # more goes with it by then: asked again
    again = chat(hub, "tasks__move_to_place", {**move, "confirm": said["confirm"]})["structuredContent"]
    assert again["moved"] is False and again["confirm"] != said["confirm"]
    res = chat(hub, "tasks__move_to_place", {**move, "confirm": again["confirm"]})
    assert not res["isError"] and res["structuredContent"]["key"] == "WS-1" and hub.direct_owner(stored(hub, sign)) == other


def test_a_chat_is_given_the_choices_and_says_the_states(yard):
    hub, home, _ = yard
    sign = task(hub, reviewed(hub, "Slip"), "Paint the sign")
    go(hub, "bo", sign, "begin", "send")
    move = {"ref": "Paint the sign", "to": "Website"}
    got = chat(hub, "tasks__move_to_place", move)["structuredContent"]
    (one,) = got["states"]
    assert one["key"] == "Task|tasks-review|in-review" and one["chosen"] == "" and not got["moved"]
    res = chat(hub, "tasks__move_to_place", {**move, "confirm": got["confirm"]})
    assert res["isError"] and "say which state" in res["content"][0]["text"] and hub.direct_owner(stored(hub, sign)) != home
    res = chat(hub, "tasks__move_to_place", {**move, "confirm": got["confirm"], "states": {one["key"]: "to-do"}})
    assert not res["isError"] and hub.direct_owner(stored(hub, sign)) == home and stored(hub, sign)["status"] == "to-do"


def test_a_state_behind_a_check_about_the_record_is_not_offered_nor_taken_when_sent_by_hand(yard):
    """Naming a state on a move passes no check: only the start and what is reached with none on the way may be named, and the state of
    the same name, where the record stands already."""
    hub, _, _ = yard
    doc = ways("yard-checked", "Checked", {"id": "look", "title": "Look at it", "kind": "task", "assign_to": "{{record.meta.assignee}}"})
    doc["state"] += [{"id": "parked", "label": "Parked"}, {"id": "costed", "label": "Costed"}]
    due = {"gate": "field-value", "field": "due", "is": "filled"}
    doc["edge"] += [{"id": "park", "label": "Park", "from": "to-do", "to": "parked", "by_hand": True, "gates": [{"gate": "a-person"}]},
                    {"id": "cost", "label": "Cost it", "from": "to-do", "to": "costed", "by_hand": True, "gates": [due]},
                    {"id": "back", "label": "Back", "from": "parked", "to": "to-do"},
                    {"id": "again", "label": "Again", "from": "costed", "to": "to-do"}]
    in_force(hub, "workflow", doc)
    home = reviewed(hub, "Slip")
    sign = task(hub, home, "Paint the sign")
    go(hub, "bo", sign, "begin")
    there = reviewed(hub, "Loft", workflow="yard-checked")
    ask = asked(hub, "bo", sign, there)
    key = "Task|tasks-review|in-progress"
    # “Parked” asks nothing but a person; “In progress” is where it stands; “Costed” wants a date first, the rest work
    assert options(ask) == {key: ("in-progress", ["to-do", "in-progress", "parked"])}
    refused = "cannot be taken up in 'costed' there"
    _, _, said = _post(hub, "bo", f"/records/{sign}/place", to=there, agreed=ask["mark"], **{f"to:{key}": "costed"})
    assert refused in said
    code, got = api(hub, "bo", "PATCH", f"/api/records/{sign}", {"owned_by": {"reference": there}, "_agreed": ask["mark"],
                                                               "_states": {key: "costed"}}, **{"if-match": stored(hub, sign)["meta"]["versionId"]})
    assert code >= 400 and refused in " ".join(got["problems"])
    res = chat(hub, "tasks__move_to_place", {"ref": "Paint the sign", "to": "Loft", "confirm": ask["mark"], "states": {key: "costed"}})
    assert res["isError"] and refused in res["content"][0]["text"]
    assert hub.direct_owner(stored(hub, sign)) == home and stored(hub, sign)["status"] == "in-progress"


def test_a_move_among_several_changes_is_asked_about_before_any_is_saved(yard):
    hub, home, other = yard
    sign = task(hub, home, "Paint the sign")
    due = {"tool": "tasks__update_task", "arguments": {"id": "WEB-1", "version": "1", "due": "2027-03-04"}}
    move = {"tool": "tasks__move_to_place", "arguments": {"ref": "WEB-1", "to": "Winter storage"}}
    res = chat(hub, "all__change_several", {"changes": [due, move]})
    said = res["structuredContent"]
    (asks,) = said["changes"]
    assert res["isError"] and said["error"] == "asks" and asks["change"] == 2 and "Its key WEB-1 becomes WS-1" in res["content"][0]["text"]
    assert "due" not in stored(hub, sign) and hub.key_of(sign) == "WEB-1"
    move["arguments"]["confirm"] = asks["confirm"]
    res = chat(hub, "all__change_several", {"changes": [due, move]})
    assert not res["isError"], res["content"][0]["text"]
    assert stored(hub, sign)["due"] == "2027-03-04" and hub.key_of(sign) == "WS-1"


def test_a_tool_that_changes_a_record_takes_its_place_with_the_same_question(yard):
    hub, home, other = yard
    ref = buoy(hub, home)
    change = {"id": ref.split("/")[1], "version": "1", "owned_by": other}
    got = chat(hub, "organization__update_buoy", change)
    assert not got["isError"] and got["structuredContent"]["moved"] is False and hub.key_of(ref) == "WEB-1"
    got = chat(hub, "organization__update_buoy", {**change, "confirm": got["structuredContent"]["confirm"]})
    assert not got["isError"] and hub.key_of(ref) == "WS-1"


# ------------------------------------------------------------------------------------------------ from a file
def test_an_import_asks_about_all_its_moves_at_once_and_writes_nothing_before_that(yard):
    hub, home, other = yard
    north, south = buoy(hub, home), buoy(hub, home, "South buoy")
    spec = 'type = "Buoy"\nformat = "csv"\nmatch = ["id"]\non_match = "update"\n[columns]\nid = "Id"\nname = "Name"\nowned_by = "Place"\n'
    rows = "Id,Name,Place\n" + "".join(f"{r.split('/')[1]},{n},{other}\n" for r, n in ((north, "North buoy"), (south, "Old buoy"))) + f",New buoy,{home}\n"
    run = lambda **how: importer.run(hub, M(hub, "bo"), spec, rows.encode(), name="buoys.csv", **how)   # noqa: E731
    first, dry = run(), run(dry_run=True)
    assert not first["written"] and [a["title"] for a in first["asks"]] == [
        "Move “North buoy” to the space “Winter storage”?", "Move “South buoy” to the space “Winter storage”?"] and not first["problems"]
    assert dry["confirm"] == first["confirm"] and hub.records.count("Buoy") == 2 and moves(hub) == 0
    assert not run(agreed="no such mark")["written"] and moves(hub) == 0
    done = run(agreed=first["confirm"])
    assert done["written"] and len(done["updated"]) == 2 and len(done["created"]) == 1
    assert [hub.key_of(r) for r in (north, south)] == ["WS-1", "WS-2"] and stored(hub, south)["name"] == "Old buoy"
    (event,) = hub.db.events.find({"action": "record.moved", "subject": north})
    assert event["data"]["import"]["import"] == done["import"]   # (each move says which import and row made it)


# ------------------------------------------------------------------------------------------------ a workflow's own write
def test_a_workflow_that_gives_a_record_to_another_space_asks_nobody_and_the_keys_follow(yard):
    hub, home, other = yard
    sign = task(hub, home, "Paint the sign")
    post = task(hub, sign, "Dig the post in")
    nova = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
    hub.update_record(nova, sign, {"owned_by": {"reference": other}}, run_id="a-run")
    assert [hub.key_of(r) for r in (sign, post)] == ["WS-1", "WS-2"] and hub.find_key(M(hub, "bo"), "WEB-2")["ref"] == post


# ------------------------------------------------------------------------------------------------ more than people wait for
def test_a_move_of_very_much_is_a_policy_owner_s_and_says_that_everyone_is_locked_out(yard, monkeypatch):
    hub, home, other = yard
    monkeypatch.setattr(Hub, "ONE_STEP", 2)
    sign = task(hub, home, "Paint the sign")
    for _ in range(2):
        task(hub, sign)
    with pytest.raises(Invalid, match="A policy owner moves it, with “Move to…” in the tree, and everyone is locked out") as no:
        hub.place(M(hub, "bo"), sign, other)
    assert not isinstance(no.value, MoveAsks)
    with pytest.raises(MoveAsks) as asks:
        hub.place(M(hub, "una"), sign, other)
    ask = asks.value.ask
    assert ask["lock_out"] and any("These are 3 records" in s and "you included" in s for s in ask["says"])
    with pytest.raises(MoveAsks):   # agreed to, and nobody is locked out: it does not begin
        hub.place(M(hub, "una"), sign, other, agreed=ask["mark"])
    res = chat(hub, "tasks__move_to_place", {"ref": "WEB-1", "to": "Winter storage"}, who="una")
    assert res["isError"] and "everyone is locked out" in res["content"][0]["text"]
    with pytest.raises(Denied, match="only a policy owner locks everyone out"):
        hub.move_locked_out(M(hub, "bo"), sign, other, agreed=ask["mark"])
    assert moves(hub) == 0


@pytest.mark.integration   # MongoDB's own copies of whole collections, put in place by it
def test_it_moves_with_everyone_locked_out_whole_or_not_at_all(yard, monkeypatch):
    hub, home, other = yard
    monkeypatch.setattr(st, "WAIT_SECONDS", 0)
    monkeypatch.setattr(Hub, "ONE_STEP", 2)
    sign = task(hub, home, "Paint the sign")
    under = [task(hub, sign, n) for n in ("Dig the post in", "Mark the hole")]
    ask = json.loads(_post(hub, "una", f"/records/{sign}/place", to=other)[2])["ask"]
    seen, real = [], Hub._moved_over

    def at_it(self, *a, **k):
        code, _, page = App(hub, dev=False).handle("GET", "/", {"host": "nova.localhost"}, b"")
        seen.append((code, b"Records are being moved to another space, since " in page))
        if len(seen) == 1:
            raise Invalid("The tide is out.")
        return real(self, *a, **k)
    monkeypatch.setattr(Hub, "_moved_over", at_it)
    sent = {"to": other, "agreed": ask["mark"], "lock_out": "1"}

    def through():
        code, _, said = _post(hub, "una", f"/records/{sign}/place", **sent)
        assert (code, json.loads(said)["locked"]) == (200, True)
        for t in [t for t in threading.enumerate() if t.name == "move"]:
            t.join()
        hub.sync_modules()
    through()   # it fails: everything is as it was, and whoever started it is told why
    assert hub.key_of(sign) == "WEB-1" and moves(hub) == 0
    assert any("WEB-1 was not moved." in i["title"] and "The tide is out." in i["output"]["summary"]
               for i in notices_told(hub, {"kind": "notice", "assignee": "una"}, who="una"))
    through()
    assert [hub.key_of(r) for r in (sign, *under)] == ["WS-1", "WS-2", "WS-3"] and moves(hub) == 1 and hub.track.verify()["ok"]
    assert seen == [(503, True)] * 2
