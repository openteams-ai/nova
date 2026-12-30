"""An agent edits a document live in Collabora, as tracked changes (``connectors/collabora/lib/coedit.py``, issue #193 phase P1).

These run against the test Collabora (``scripts/test-collabora.sh``, CODE on 127.0.0.1:19981) and real Mongo: the hub's own
WOPI endpoint is served over HTTP on a port the container can reach (``coedit_host.py``), the agent joins over Collabora's
websocket as a person's session may be open, and what is saved is read back from the record's file. Where Collabora is
expected (CI) one that does not answer fails the test; elsewhere they skip. Nothing here waits on a clock: each step waits
for the reply it is about, and an autosave is never waited for."""

import io
import json
import re
import time
import zipfile

import pytest

from conftest import M, make_doc, dms_org
from dmslib import coedit as ce, collabora as cool, coolws, lib, opened
from nova import office_write
from nova.hub import Denied, Invalid, member_ref
from nova.live import Live
from nova.mentions import mentions_of

import coedit_host as H

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
OLD, NEW = "approve each request within two days", "approve each request the same day"
TEXT = f"Visitors sign in at the front desk. The duty manager will {OLD}. Badges are returned on leaving."
AGENT, PERSON = "scribe-agent", "rana"


def staged(hub, blocks):
    """A draft Word document of ``blocks`` kept by rana, her comment mentions the agent, and Nova's WOPI endpoint is served to
    the test Collabora. Yields ``(hub, wopi, host, ref, mention)``."""
    H.require_collabora()

    dms_org(hub)
    rana = M(hub, PERSON)
    att = hub.add_file(rana, "Document", office_write.docx("Visitors", blocks), "Visitors.docx", DOCX)
    rec = make_doc(hub, rana, {"title": "Visitors", "number": "SOP-021", "status": "draft", "file": att})
    ref = f"Document/{rec['id']}"
    # the agent has the access any member of the author group has (the scheme's lists); it has no direct writes, and it is not
    # on the draft's edit list: what lets it edit is a person's comment that mentions it
    hub.authz.write([("group:document-author", "member", member_ref(AGENT))])
    assert not hub.writes_directly(M(hub, AGENT))
    hub._live = Live(hub)
    w = opened(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
    host = H.WopiHost(w, ref)
    try:
        yield hub, w, host, ref, asked(hub, ref)
    finally:
        host.stop()


@pytest.fixture
def stage(hub):
    yield from staged(hub, [("h1", "Visitors"), ("p", TEXT)])


TASKS = [["Build alpha", "Ann", "May"], ["Test beta", "Bo", "June"]]


@pytest.fixture
def stage_grid(hub):
    """The same, with a table of tasks (a header and two rows) between two paragraphs."""
    yield from staged(hub, [("h1", "Plan"), ("p", "Tasks follow."), ("table", ["Task", "Owner", "Due"], TASKS), ("p", "Closing words.")])


def asked(hub, ref, by=PERSON, text=f"@{AGENT} please change the two days to the same day"):
    c = hub._live.comment(M(hub, by), ref, text)
    return hub.db.mentions.find_one({"anchor": c["id"], "member": AGENT})


def docx_parts(hub, ref) -> dict[str, str]:
    rec = hub.read_record(M(hub, PERSON), ref)
    data, _ = hub.read_file(M(hub, PERSON), ref, rec["file"]["blob"])
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml")}


def versions(hub, ref):
    rtype, rid = ref.split("/", 1)
    return list(hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", 1)]))


def events(hub, action):
    return [e for e in hub.db.events.find({"action": action}, sort="seq")]


def replace(find=OLD, with_=NEW):
    return {"op": "replace", "find": find, "with": with_}


# ------------------------------------------------------------------------------------------------ the plan (no Collabora)
def test_a_plan_is_checked_against_its_schema_and_a_model_cannot_slip_in_a_command():
    ok = ce.check_plan({"steps": [replace(), {"op": "insert", "after": "a", "text": "b"}, {"op": "comment", "on": "a", "text": "why"}]})
    assert [s["op"] for s in ok] == ["replace", "insert", "comment"]
    assert ce.check_plan([replace()]) == [replace()]                                  # the list itself is a plan too
    for bad in ({}, {"steps": []}, {"steps": "x"}, {"steps": [{"op": "delete", "find": "a"}]},
                {"steps": [{"op": "replace", "find": "a"}]},                           # a text missing
                {"steps": [{"op": "replace", "find": "a", "with": "b", "uno": ".uno:Quit"}]},   # nothing else rides along
                {"steps": [{"op": "replace", "find": "two\nlines", "with": "b"}]},
                {"steps": [{"op": "replace", "find": "   ", "with": "b"}]},
                {"steps": [{"op": "replace", "find": "a" * (ce.MAX_QUOTE + 1), "with": "b"}]},
                {"steps": [{"op": "comment", "on": "a", "text": "x" * (ce.MAX_TEXT + 1)}]},
                {"steps": [replace()] * (ce.MAX_STEPS + 1)},
                {"steps": [replace()], "uno": "x"}):
        with pytest.raises(Invalid):
            ce.check_plan(bad)


def test_an_add_row_step_is_checked_and_a_model_cannot_slip_in_anything_else():
    row = {"op": "add_row", "after": "Build alpha", "cells": ["Docs", "Cy", "July"]}
    assert ce.check_plan({"steps": [row]}) == [row]
    assert ce.check_plan([{**row, "cells": ["", "Cy"]}])[0]["cells"] == ["", "Cy"]      # a cell may be left empty
    assert ce.check_plan([{**row, "cells": ["x"] * ce.MAX_CELLS}])
    for bad in ({**row, "cells": []},                                                     # no cells
                {**row, "cells": ["", "  "]},                                             # none with words
                {**row, "cells": ["x"] * (ce.MAX_CELLS + 1)},                              # too many
                {**row, "cells": ["two\nlines"]}, {**row, "cells": ["a\tb"]},              # one line, plain
                {**row, "cells": ["ok", 7]}, {**row, "cells": "Docs"}, {**row, "cells": None},   # text in a list
                {**row, "cells": ["x" * (ce.MAX_TEXT + 1)]},
                {**row, "after": "two\nlines"}, {**row, "after": "  "}, {**row, "after": 3},
                {"op": "add_row", "after": "a"},                                           # cells missing
                {**row, "text": "extra"}, {**row, "uno": ".uno:Quit"}):                    # nothing else rides along
        with pytest.raises(Invalid):
            ce.check_plan({"steps": [bad]})


def test_a_report_says_what_a_row_step_asked():
    plan = ce.check_plan([{"op": "add_row", "after": "Build alpha", "cells": ["Docs", "Cy"]}])
    said = ce.report_words(plan, {"steps": [{"n": 1, "applied": False, "why": "no table"}], "applied": 0, "saved": False, "stopped": ""})
    assert "add a row after \u201cBuild alpha\u201d with the cells \u201cDocs\u201d, \u201cCy\u201d: not applied: no table" in said


# ------------------------------------------------------------------------------------------------ the rules
def refused(hub, w, row, text):
    with pytest.raises(ce.EditRefused) as exc:
        ce.Coedit(w).edit(row["id"], {"steps": [replace()]})
    assert text in str(exc.value), str(exc.value)
    assert [e["data"]["mention"] for e in events(hub, "coedit.refused")] == [row["id"]]
    return exc.value


@pytest.mark.integration   # a real Collabora
def test_a_document_in_force_is_not_edited_and_nothing_is_joined(stage):
    hub, w, host, ref, _ = stage
    installer = {"id": "module:dms", "kind": "automation", "name": "Document control", "status": "active"}
    att = hub.add_file(M(hub, PERSON), "Document", office_write.docx("Visitors", [("p", TEXT)]), "Released.docx", DOCX)
    rel = f"Document/{make_doc(hub, installer, {'title': 'Released', 'status': 'released', 'file': att})['id']}"
    row = asked(hub, rel)
    refused(hub, w, row, "not a draft")
    assert not list(w.db.find({"ref": rel})) and len(versions(hub, rel)) == 1


@pytest.mark.integration   # a real Collabora
def test_a_comment_by_someone_who_may_not_edit_the_draft_cannot_ask_an_agent_to(stage):
    hub, w, host, ref, _ = stage
    assert hub.edit_by_refusal(M(hub, "jo"), hub.record_type("Document"), ref, hub.records.read(*ref.split("/", 1)))  # jo may only comment
    row = asked(hub, ref, by="jo")
    refused(hub, w, row, "Jo")
    assert len(versions(hub, ref)) == 1


@pytest.mark.integration   # a real Collabora
def test_an_agents_comment_gives_it_no_work_and_a_closed_mention_asks_nothing(stage):
    hub, w, host, ref, row = stage
    hub.db.mentions.update({"_id": row["id"]}, {"$set": {"answered": True}})
    refused(hub, w, row, "closed")


@pytest.mark.integration   # a real Collabora
def test_an_agent_has_no_standing_write_access_without_a_comment(stage):
    hub, w, host, ref, row = stage
    agent, rec = M(hub, AGENT), hub.read_record(M(hub, PERSON), ref)
    assert not hub.writes_directly(agent) and w.edit_by_refusal(agent, rec)             # not a direct writer, not on edit_by
    assert not w.may_edit(agent, rec, "file", name="Visitors.docx", ctype=DOCX)         # so its own token never writes
    with pytest.raises(Denied):
        hub.update_record(agent, ref, {"title": "mine"})


# ------------------------------------------------------------------------------------------------ the edit
@pytest.mark.integration   # a real Collabora
def test_an_agent_replaces_words_as_a_tracked_change_and_the_version_is_its_own(stage):
    hub, w, host, ref, row = stage
    res = ce.Coedit(w).edit(row["id"], {"steps": [replace(), {"op": "insert", "after": "front desk", "text": " (main)"},
                                                   {"op": "comment", "on": "Badges", "text": "The brief says same-day."}]})
    assert res["stopped"] == "" and res["applied"] == 3 and res["saved"], res
    doc = docx_parts(hub, ref)
    body, name = doc["word/document.xml"], hub.member(AGENT)["name"]
    assert len(re.findall(r"<w:ins\b", body)) >= 2 and len(re.findall(r"<w:del\b", body)) == 1       # tracked, not rewritten
    assert "within two days" in re.search(r"<w:del\b.*?</w:del>", body, re.S).group(0)
    assert set(re.findall(r'w:author="([^"]*)"', body + doc["word/comments.xml"])) == {name}
    assert "The brief says same-day." in doc["word/comments.xml"]
    # what an approval waits for (#491): the words that went, the words in their place and the words put in, each the agent's by its name here
    rec = hub.read_record(M(hub, PERSON), ref)
    assert lib.openchanges.changes_in(hub.db.get_file(rec["file"]["blob"])[0], "docx") == [name] * 3
    with pytest.raises(Invalid, match="3 tracked changes an agent made are still open in its file"):
        hub.update_record(M(hub, PERSON), ref, {"status": "review", "change_summary": "The day"})
    text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", re.sub(r"<w:del\b.*?</w:del>", "", body, flags=re.S)))
    assert "front desk (main)." in text and "approve each request the same day" in text
    # the version is the agent's, made in the mention's run, and the track names the mention on each step and on the save
    last = versions(hub, ref)[-1]
    assert (last["actor"], last["run_id"], last["version"]) == (AGENT, row["run"], res["version"])
    assert [(e["data"]["mention"], e["data"]["applied"], e["actor"]) for e in events(hub, "coedit.step")] == [(row["id"], True, AGENT)] * 3
    saved = events(hub, "coedit.saved")
    assert [(e["data"]["mention"], e["data"]["version"], e["data"]["edit"]) for e in saved] == [(row["id"], 2, res["edit"])]
    assert name in (last.get("comment") or "") or AGENT in (last.get("authors") or [])


@pytest.mark.integration   # a real Collabora
def test_the_agents_token_is_for_one_edit_and_ends_with_it(stage, monkeypatch):
    hub, w, host, ref, row = stage
    issued = []
    real = w.issue
    monkeypatch.setattr(w, "issue", lambda *a, **k: issued.append((a, k)) or real(*a, **k))
    ce.Coedit(w).edit(row["id"], {"steps": [replace()]})
    (args, kw), = issued
    token, _ = real(*args, **kw)
    sess = w.db.get(args[1])
    claims = w.verify(token, args[1])
    assert claims and claims["a"] == row["id"] and "coedit" not in sess or not sess.get("coedit")   # the edit is over
    with pytest.raises(Denied):
        w._acting(M(hub, AGENT), claims, sess)           # the token holds no more
    assert w.verify(token, "another-file") is None        # and it was never for another file


@pytest.mark.integration   # a real Collabora
def test_a_seat_that_has_left_releases_its_lock_and_does_nothing_else(stage):
    """Collabora unlocks with the seat's token after the seat has left, when the edit is over. Refused, the lock would stand and
    the next seat would be given the file read only. Undo: drop the ``UNLOCK`` answer in ``Wopi._seat_gone`` and this fails."""
    hub, w, host, ref, row = stage
    ed = ce.Coedit(w).allow(row["id"])
    w.db.update({"_id": ed.sess["_id"]}, {"$set": {f"coedit.{ed.id}": {"mention": row["id"], "by": AGENT}}})
    token, _ = w.issue(ed.agent, ed.sess["_id"], write=True, origin=w.cool.origin, mention=row["id"], edit=ed.id)
    path = f"/wopi/files/{ed.sess['_id']}"

    def call(override, contents=False, **headers):
        p = path + ("/contents" if contents else "")
        return w.handle("POST", p, {"access_token": token}, {"x-wopi-override": override, **headers}, b"", p)[0]
    w.cool.discovery = lambda: None        # (no proof keys: these calls are made here, not by Collabora)
    assert call("LOCK", **{"x-wopi-lock": "seat"}) == 200
    w.db.update({"_id": ed.sess["_id"]}, {"$unset": {f"coedit.{ed.id}": ""}})        # the seat has left
    assert [call(op, **{"x-wopi-lock": "seat"}) for op in ("LOCK", "REFRESH_LOCK", "PUT_USER_INFO")] == [403, 403, 403]
    assert call("PUT", contents=True) == 403
    held = lambda: w._lock_of(w.db.get(ed.sess["_id"]))  # noqa: E731
    assert call("UNLOCK", **{"x-wopi-lock": "another"}) == 409 and held()
    assert call("UNLOCK", **{"x-wopi-lock": "seat"}) == 200 and not held()
    # its last save is refused, and takes the lock with it: only the one it names, and only the save Collabora closes the file with
    lock = lambda: w.db.update({"_id": ed.sess["_id"]}, {"$set": {"lock": {"id": "seat", "exp": "9999", "by": AGENT}}})  # noqa: E731
    leaving = {"x-cool-wopi-isexitsave": "true", "x-wopi-lock": "seat"}
    lock()
    for kept in ({**leaving, "x-wopi-lock": "another"}, {**leaving, "x-cool-wopi-isexitsave": "false"}):
        assert call("PUT", contents=True, **kept) == 403 and held()
    assert call("PUT", contents=True, **leaving) == 403 and not held()
    # an agent switched off in the middle: the same, though nothing else is answered
    lock()
    hub.set_status(hub.member(hub.member(AGENT)["sponsor"]), AGENT, "disabled", "test")
    assert call("REFRESH_LOCK", **{"x-wopi-lock": "seat"}) == 401 and held()
    assert call("PUT", contents=True, **leaving) == 401 and not held()
    lock()
    assert call("UNLOCK", **{"x-wopi-lock": "seat"}) == 200 and not held()
    assert len(versions(hub, ref)) == 1


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("ends", ["nothing applied", "switched off"])
def test_an_edit_that_saved_nothing_leaves_the_file_free_for_the_next_person(stage, ends):
    """The seat leaves a session it has changed (track changes on and off, steps undone) and nobody else is in: Collabora saves it
    on the way out with the seat's token, is refused, and gives the file up without unlocking. Nova lets go of the lock itself; kept,
    whoever opened the file in the next half hour had it read only, and no move on the record's page went through (its save first
    failed). Undo: drop ``_seat_gone`` from ``Wopi.handle`` and this fails."""
    hub, w, host, ref, row = stage
    if ends == "switched off":
        res = Switch(w).edit(row["id"], {"steps": [replace(), {"op": "insert", "after": "Badges", "text": "!"}]})
        assert "switched off" in res["stopped"]
    else:
        res = ce.Coedit(w).edit(row["id"], {"steps": [replace("nothing like this", "x")]})
        assert res["applied"] == 0
    assert not res["saved"]
    sess = w.db.find({"ref": ref})[0]
    end = time.monotonic() + 30
    while w._lock_of(w.db.get(sess["_id"])) and time.monotonic() < end:
        time.sleep(0.1)
    assert not w._lock_of(w.db.get(sess["_id"]))
    text, track = words_now(w, hub, ref)              # the next person reads what was there, and can edit it
    assert OLD in text and track is False and len(versions(hub, ref)) == 1


@pytest.mark.integration   # a real Collabora
def test_a_step_that_does_not_match_is_reported_and_not_guessed(stage):
    hub, w, host, ref, row = stage
    steps = [replace("approve every request within a week", "x"), replace(), {"op": "insert", "after": "Visitors", "text": "!"},
             {"op": "comment", "on": "not there either", "text": "c"}]
    res = ce.Coedit(w).edit(row["id"], {"steps": steps})
    got = [(s["applied"], s["why"]) for s in res["steps"]]
    assert [a for a, _ in got] == [False, True, False, False] and res["applied"] == 1 and res["saved"]
    assert "not in the document" in got[0][1] and "2 times" in got[2][1]          # "Visitors" is in the heading and the body
    body = docx_parts(hub, ref)["word/document.xml"]
    assert len(re.findall(r"<w:del\b", body)) == 1 and "!" not in body            # only the one that matched was made
    assert [e["data"]["applied"] for e in events(hub, "coedit.step")] == [False, True, False, False]


@pytest.mark.integration   # a real Collabora
def test_a_plan_that_applies_nothing_saves_nothing_and_makes_no_version(stage):
    hub, w, host, ref, row = stage
    res = ce.Coedit(w).edit(row["id"], {"steps": [replace("nothing like this", "x")]})
    assert res["applied"] == 0 and not res["saved"] and res["stopped"] == "" and len(versions(hub, ref)) == 1
    assert not events(hub, "coedit.saved")


@pytest.mark.integration   # a real Collabora
def test_a_passage_is_found_only_as_written(stage):
    hub, w, host, ref, row = stage
    res = ce.Coedit(w).edit(row["id"], {"steps": [replace("Duty Manager", "x"), replace("duty manager", "Duty Manager")]})
    assert [s["applied"] for s in res["steps"]] == [False, True]
    assert "Duty Manager will" in "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", re.sub(
        r"<w:del\b.*?</w:del>", "", docx_parts(hub, ref)["word/document.xml"], flags=re.S)))


class Switch(ce.Coedit):
    """The agent is switched off by its sponsor as its first step has been made."""
    def _apply(self, sock, who, st):
        got = super()._apply(sock, who, st)
        agent = self.hub.member(AGENT)
        self.hub.set_status(self.hub.member(agent["sponsor"]), AGENT, "disabled", "test")
        return got


def words_now(w, hub, ref):
    """The words of the document as a person who joins now reads them (a fresh view of the session), and track changes."""
    rec = hub.read_record(M(hub, PERSON), ref)
    sess = w.open(M(hub, PERSON), ref, "file", rec["file"]["blob"])
    token, ttl = w.issue(M(hub, PERSON), sess["_id"], write=True, origin=w.cool.origin)
    sock = ce.CoolSocket(w.cool.discovery_url.rsplit("/hosting/discovery", 1)[0], w.cool.origin, deadline=time.monotonic() + 60)
    try:
        sock.join(f"{w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={token}&access_token_ttl={ttl}")
        return ce.Coedit(w)._words(sock), ce.Coedit._read_state(sock)["track"]
    finally:
        sock.leave()


@pytest.mark.integration   # a real Collabora
def test_a_switched_off_agent_stops_at_the_next_check_and_what_it_made_is_taken_back(stage):
    hub, w, host, ref, row = stage
    person = ce.CoolSocket(w.cool.discovery_url.rsplit("/hosting/discovery", 1)[0], w.cool.origin, deadline=time.monotonic() + 120)
    sess = w.open(M(hub, PERSON), ref, "file", hub.read_record(M(hub, PERSON), ref)["file"]["blob"])
    tok, ttl = w.issue(M(hub, PERSON), sess["_id"], write=True, origin=w.cool.origin)
    person.join(f"{w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={tok}&access_token_ttl={ttl}")  # a person's session is open
    try:
        res = Switch(w).edit(row["id"], {"steps": [replace(), {"op": "insert", "after": "Badges", "text": "!"}]})
        assert "switched off" in res["stopped"] and not res["saved"] and [s["applied"] for s in res["steps"]] == [True]
        assert len(versions(hub, ref)) == 1                                  # no version, the agent's or another's
        assert [e["data"]["kind"] for e in events(hub, "coedit.stopped")] == ["switched off"]
        assert [e["data"]["applied"] for e in events(hub, "coedit.stopped")] == [1] and res["applied"] == 1   # the one step made before it stopped
        assert not events(hub, "coedit.saved")
        text, track = words_now(w, hub, ref)
        assert OLD in text and NEW not in text and track is False            # the person's session holds the words as they were
    finally:
        person.leave()


@pytest.mark.integration   # a real Collabora
def test_an_edit_that_runs_out_of_time_stops_the_same_way(stage):
    hub, w, host, ref, row = stage
    class Slow(ce.Coedit):
        def _apply(self, sock, who, st):
            got = super()._apply(sock, who, st)
            sock.deadline = time.monotonic()      # the time allowed has run out as the first step is made
            return got
    res = Slow(w).edit(row["id"], {"steps": [replace(), {"op": "comment", "on": "Badges", "text": "c"}]})
    assert "time" in res["stopped"] and not res["saved"] and len(versions(hub, ref)) == 1
    assert [e["data"]["kind"] for e in events(hub, "coedit.stopped")] == ["time"]


def test_a_file_collabora_is_just_closing_is_asked_for_again_until_it_has_closed(monkeypatch):
    """The last who had the file open left a moment ago: Collabora refuses whoever joins until it has closed it (its own page asks
    again), and an agent asked as someone closes their tab is that quick. Undo: join only once and the first half fails."""
    asked, closing = [], [2]
    class Clock:                       # the module's own clock: only its sleeps move it
        now = 0.0
        def monotonic(self):
            return self.now
        def sleep(self, seconds):
            self.now += seconds
    class Cool:
        def __init__(self, url, **_):
            asked.append(url)
            self.says = ["error: cmd=load kind=docunloading"] if closing[0] else ['status: {"type":"spreadsheet"}']
            closing[0] = max(0, closing[0] - 1)
        def send(self, line):
            pass
        def recv(self, seconds):
            if not self.says:
                raise coolws.Closed("closed by the other side")
            return self.says.pop(0)
        def close(self):
            pass
    monkeypatch.setattr(coolws, "Socket", Cool)
    monkeypatch.setattr(ce, "time", Clock())
    sock = ce.CoolSocket("http://cool.example", "http://nova.example", deadline=600)
    sock.join("http://nova.example/wopi/files/f?access_token=t")
    assert len(asked) == 3 and len(set(asked)) == 1 and sock.kind == "spreadsheet" and ce.time.now == 2 * ce.JOIN_AGAIN
    closing[0] = 10 ** 9                        # one that never closes is given up when the time to join has run out, in words
    with pytest.raises(ce.Stopped) as exc:
        ce.CoolSocket("http://cool.example", "http://nova.example", deadline=600).join("http://nova.example/wopi/files/f")
    assert "still closing the document" in exc.value.why and ce.time.now == 2 * ce.JOIN_AGAIN + ce.JOIN_SECONDS


def open_person(hub, w, ref, turn_track_on=False):
    """A person's view of the session, kept open (its socket), with track changes turned on by them if asked."""
    sock = ce.CoolSocket(w.cool.discovery_url.rsplit("/hosting/discovery", 1)[0], w.cool.origin, deadline=time.monotonic() + 120)
    sess = w.open(M(hub, PERSON), ref, "file", hub.read_record(M(hub, PERSON), ref)["file"]["blob"])
    tok, ttl = w.issue(M(hub, PERSON), sess["_id"], write=True, origin=w.cool.origin)
    sock.join(f"{w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={tok}&access_token_ttl={ttl}")
    if turn_track_on:
        ce.Coedit(w)._set_track(sock, True)
    return sock


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("was", [False, True])
def test_track_changes_are_put_back_as_they_were(stage, was):
    hub, w, host, ref, row = stage
    person = open_person(hub, w, ref, turn_track_on=was)
    try:
        assert ce.Coedit._read_state(person)["track"] is False or was                 # the person's own setting
        res = ce.Coedit(w).edit(row["id"], {"steps": [replace()]})
        assert res["saved"]
        assert words_now(w, hub, ref)[1] is was
    finally:
        person.leave()


@pytest.mark.integration   # a real Collabora
def test_a_person_with_the_file_open_sees_the_agents_change_arrive_and_the_saved_file_names_the_agent(stage):
    """The spike's scene: a person's browser has the draft open, the agent joins, and the person's view is told of the tracked
    change and the comment; the saved file holds both, by the agent."""
    import tempfile
    from chrome_helper import _DevTools, find_chrome
    hub, w, host, ref, row = stage
    exe = find_chrome()
    if not exe:
        pytest.skip("no headless Chrome here")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        chrome = _DevTools(exe, tmp, time.monotonic() + 240)
        try:
            tab = chrome.call("Target.attachToTarget", {"targetId": chrome.call("Target.createTarget", {"url": "about:blank"})["targetId"],
                                                        "flatten": True})["sessionId"]
            chrome.call("Page.enable", session=tab)
            chrome.call("Runtime.enable", session=tab)
            chrome.call("Page.navigate", {"url": f"http://127.0.0.1:{host.port}/host?who={PERSON}"}, tab)

            def run(script, ctx=None):
                got = chrome.call("Runtime.evaluate", {"expression": script, "awaitPromise": True, "returnByValue": True,
                                                       **({"contextId": ctx} if ctx else {})}, tab)
                assert "exceptionDetails" not in got, got["exceptionDetails"]
                return got["result"].get("value")
            until = lambda cond: ("new Promise((go, no) => { const t0 = Date.now(); const look = () => { if (" + cond + ") go(true); "
                                  "else if (Date.now() - t0 > 90000) no(new Error('timed out')); else setTimeout(look, 25); }; look(); })")
            run(until("window.loaded"))                                           # the person's document is open
            frame = chrome.event("Runtime.executionContextCreated", lambda p: p["context"]["origin"] == H.CODE_URL and p["context"].get("auxData", {}).get("isDefault", True))["context"]["id"]
            run("window.__told = []; app.socket.socket.addEventListener('message', e => { if (typeof e.data === 'string') "
                "window.__told.push(e.data.slice(0, 300)); }); true", frame)
            res = ce.Coedit(w).edit(row["id"], {"steps": [replace(), {"op": "comment", "on": "Badges", "text": "The brief says same-day."}]})
            assert res["saved"] and res["applied"] == 2
            # what the person's view was told: tracked changes now exist, and a comment by the agent
            run(until("window.__told.some(m => m.startsWith('statechanged: .uno:AcceptAllTrackedChanges=enabled'))"), frame)
            run(until("window.__told.some(m => m.startsWith('comment:') && m.includes('Add'))"), frame)
            name = hub.member(AGENT)["name"]
            assert name in run("window.__told.find(m => m.startsWith('comment:'))", frame)
            run(until("[...document.querySelectorAll('.cool-annotation-author')].some(e => e.innerText === " + json.dumps(name) + ")"), frame)
        finally:
            chrome.close()
    doc = docx_parts(hub, ref)
    body = doc["word/document.xml"]
    assert re.search(r"<w:ins\b", body) and re.search(r"<w:del\b", body) and "The brief says same-day." in doc["word/comments.xml"]
    assert set(re.findall(r'w:author="([^"]*)"', body + doc["word/comments.xml"])) == {name}
    assert versions(hub, ref)[-1]["actor"] == AGENT


# ------------------------------------------------------------------------------------------------ rows added to a table
def add_row(after, *cells):
    return {"op": "add_row", "after": after, "cells": list(cells)}


def table_rows(hub, ref):
    """The saved file's table as ``[(cells, row is a tracked insertion)]``."""
    body = docx_parts(hub, ref)["word/document.xml"]
    out = []
    for tr in re.findall(r"<w:tr\b.*?</w:tr>", body, re.S):
        cells = ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", c)).replace("\u200d", "") for c in re.findall(r"<w:tc>.*?</w:tc>", tr, re.S)]
        out.append((cells, bool(re.search(r"<w:trPr>.*?<w:ins\b.*?</w:trPr>", tr, re.S))))
    return out


@pytest.mark.integration   # a real Collabora
def test_an_agent_adds_rows_to_a_table_as_tracked_changes(stage_grid):
    hub, w, host, ref, row = stage_grid
    res = ce.Coedit(w).edit(row["id"], {"steps": [add_row("Build alpha", "Docs", "Cy", "July"),
                                                   add_row("Docs", "Release", "Di"),            # after the row just added
                                                   add_row("Test beta", "Review", "Ed", "Aug")]})
    assert res["stopped"] == "" and res["applied"] == 3 and res["saved"], res
    rows = table_rows(hub, ref)
    assert [c for c, _ in rows] == [["Task", "Owner", "Due"], ["Build alpha", "Ann", "May"], ["Docs", "Cy", "July"],
                                    ["Release", "Di", ""], ["Test beta", "Bo", "June"], ["Review", "Ed", "Aug"]]
    assert [new for _, new in rows] == [False, False, True, True, False, True]            # the three new rows are tracked
    assert [(e["data"]["op"], e["data"]["applied"]) for e in events(hub, "coedit.step")] == [("add_row", True)] * 3


@pytest.mark.integration   # a real Collabora
def test_a_row_after_words_outside_a_table_is_not_applied_and_the_document_is_as_it_was(stage_grid):
    hub, w, host, ref, row = stage_grid
    res = ce.Coedit(w).edit(row["id"], {"steps": [add_row("Tasks follow.", "x"),                 # a paragraph, not a table
                                                   add_row("Ann", "x"),                           # a table, but not its first cell
                                                   add_row("Build alpha", "a", "b", "c", "d"),    # more cells than the row has
                                                   add_row("no such words", "x")]})
    assert [s["applied"] for s in res["steps"]] == [False] * 4 and not res["saved"] and len(versions(hub, ref)) == 1
    assert [s["why"] for s in res["steps"]][1:3] == ["the passage is not in the first cell of a row", "the row has 3 cells, and 4 were given"]
    assert "not in a table" in res["steps"][0]["why"]
    assert not any(new for _, new in table_rows(hub, ref)) and len(table_rows(hub, ref)) == 3


@pytest.mark.integration   # a real Collabora
def test_a_switched_off_agent_has_its_rows_taken_back(stage_grid):
    hub, w, host, ref, row = stage_grid
    res = Switch(w).edit(row["id"], {"steps": [add_row("Build alpha", "Docs", "Cy", "July"), add_row("Test beta", "Review", "Ed")]})
    assert "switched off" in res["stopped"] and not res["saved"] and [s["applied"] for s in res["steps"]] == [True]
    assert len(versions(hub, ref)) == 1
    text, _ = words_now(w, hub, ref)
    assert "Docs" not in text and "Cy" not in text and text.count("\t") == 6      # the person's session: the table as it was


@pytest.mark.integration   # a real Collabora
def test_a_dropped_row_command_is_sent_again_and_the_row_is_still_added(stage_grid, monkeypatch):
    """The editor drops a table command that follows a selection too soon (as on a loaded machine); the step sends it again
    after a longer wait. Here the first one is dropped for certain, and the waits before the first try are none."""
    hub, w, host, ref, row = stage_grid
    monkeypatch.setattr(ce, "SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(ce, "CELL_SECONDS", 0.0)
    sent, dropped = [], []
    real = ce.CoolSocket.send_uno

    def send_uno(self, command, args=None):
        sent.append(command)
        if command == ".uno:InsertRowsAfter" and not dropped:
            dropped.append(command)
            return self.mark()
        return real(self, command, args)
    monkeypatch.setattr(ce.CoolSocket, "send_uno", send_uno)
    res = ce.Coedit(w).edit(row["id"], {"steps": [add_row("Build alpha", "Docs", "Cy", "July")]})
    assert sent.count(".uno:InsertRowsAfter") == 2 and res["applied"] == 1 and res["saved"], res
    assert [c for c, _ in table_rows(hub, ref)][2] == ["Docs", "Cy", "July"]


@pytest.mark.integration   # a real Collabora
def test_a_row_the_editor_never_adds_is_reported_as_dropped_and_a_paragraph_as_not_a_table(stage_grid, monkeypatch):
    hub, w, host, ref, row = stage_grid
    monkeypatch.setattr(ce, "ROW_SETTLES", (0.0, 0.0, 0.0))
    real = ce.CoolSocket.send_uno
    monkeypatch.setattr(ce.CoolSocket, "send_uno", lambda self, c, a=None: self.mark() if c == ".uno:InsertRowsAfter" else real(self, c, a))
    res = ce.Coedit(w).edit(row["id"], {"steps": [add_row("Build alpha", "x"), add_row("Tasks follow.", "x")]})
    assert [s["applied"] for s in res["steps"]] == [False, False] and not res["saved"]
    assert "dropped the command" in res["steps"][0]["why"] and "not in a table row" in res["steps"][1]["why"]
