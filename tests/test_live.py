"""Live co-editing sessions: two people in one page, their changes merged and saved as one version naming both."""

import threading

import pytest

from conftest import M, dms_org
from nova import ot
from nova.hub import Denied, Invalid, member_ref
from nova.live import Live, word_diff
from notes import everyone_writes, named


def _type(hub, src, tid):
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def notes(hub):
    dms_org(hub)
    everyone_writes(hub)
    return hub


@pytest.fixture
def live(notes):
    lv = Live(notes, clock=Clock())
    notes._live = lv
    return lv


def _page(hub, title):
    rec = named(hub, title)
    return f"Note/{rec['id']}", rec


def ins(text, at, words):
    return [at, words, ot.u16len(text) - at]


def test_two_editors_type_at_once_and_the_saved_version_names_both(live):
    hub = live.hub
    jo, noor = M(hub, "jo"), M(hub, "noor")
    ref, rec = _page(hub, "On-call guide")
    a, b = live.join(jo, ref, "body"), live.join(noor, ref, "body")
    assert a["mode"] == b["mode"] == "edit" and [m["id"] for m in b["members"]] == ["jo", "noor"]
    text = a["text"]
    # both made a change on the same text (seq 0); the second is transformed past the first
    live.submit(jo, ref, "body", "jo-1-aaaa", 0, ins(text, 0, "Read this first. "))
    live.submit(noor, ref, "body", "noor-1-bbbb", 0, ins(text, len(text), "\n\nAsk the assistant in charge."))
    s = live.session(ref, "body")
    assert s["text"] == "Read this first. " + text + "\n\nAsk the assistant in charge."
    # each sees the other's change in order, and their own as its acknowledgement
    got = live.poll(jo, ref, "body", 0, wait=0)
    assert [(o["seq"], o["cid"]) for o in got["ops"]] == [(1, "jo-1-aaaa"), (2, "noor-1-bbbb")]
    replay = text
    for o in got["ops"]:
        replay = ot.apply(o["op"], replay)
    assert replay == s["text"]
    # the record is not touched per keystroke; the last one out saves one version naming both
    assert hub.records.read(*ref.split("/"))["body"] == text
    live.leave(jo, ref, "body")
    assert live.session(ref, "body") is not None
    live.leave(noor, ref, "body")
    assert live.session(ref, "body") is None
    after = hub.records.read(*ref.split("/"))
    assert after["body"] == s["text"]
    v = hub.db.record_versions.find_one({"type": "Note", "id": rec["id"]}, sort=[("version", -1)])
    assert v["comment"].startswith("Edited by ") and set(v["authors"]) == {"jo", "noor"}
    assert {"jo", "noor"} <= hub.revision_authors(ref)


def test_an_operation_sent_twice_after_a_lost_connection_is_kept_once(live):
    hub, jo = live.hub, M(live.hub, "jo")
    ref, _ = _page(hub, "Booking rules")
    st = live.join(jo, ref, "body")
    op = ins(st["text"], 0, "X")
    assert live.submit(jo, ref, "body", "jo-dup-0001", 0, op) == {"seq": 1}
    assert live.submit(jo, ref, "body", "jo-dup-0001", 0, op) == {"seq": 1, "duplicate": True}
    assert live.session(ref, "body")["text"] == "X" + st["text"]


def test_a_grant_taken_away_mid_session_stops_the_next_change(live):
    hub, jo = live.hub, M(live.hub, "jo")
    ref, _ = _page(hub, "Onboarding")
    st = live.join(jo, ref, "body")
    live.submit(jo, ref, "body", "jo-g-00001", 0, ins(st["text"], 0, "A"))
    hub.authz.delete([("group:document-author", "member", member_ref("jo"))])
    with pytest.raises(Denied):
        live.submit(jo, ref, "body", "jo-g-00002", 1, ins("A" + st["text"], 0, "B"))
    assert live.session(ref, "body")["text"] == "A" + st["text"]


def test_a_reader_watches_and_a_locked_record_is_not_edited_live(live):
    hub = live.hub
    ref, _ = _page(hub, "On-call guide")
    hub.authz.delete([("group:document-author", "member", member_ref("jo"))])
    watch = live.join(M(hub, "jo"), ref, "body")
    assert watch["mode"] == "watch" and "not change" in watch["why"]
    with pytest.raises(Denied):
        live.submit(M(hub, "jo"), ref, "body", "jo-w-00001", 0, ["x"])


def test_a_change_made_outside_the_session_is_merged_not_lost(live):
    hub = live.hub
    noor, sam = M(hub, "noor"), M(hub, "sam")
    ref, rec = _page(hub, "Backups")
    st = live.join(noor, ref, "body")
    text = st["text"]
    live.submit(noor, ref, "body", "noor-o-0001", 0, ins(text, len(text), "\n\nAsk IT."))
    # meanwhile someone saves the page from its form
    hub.update_record(sam, ref, {"body": "Backups. " + text}, expected_version=st["version"])
    live.submit(noor, ref, "body", "noor-o-0002", 1, ins(text + "\n\nAsk IT.", 0, ""))  # any change syncs
    s = live.session(ref, "body")
    assert s["text"] == "Backups. " + text + "\n\nAsk IT."
    assert hub.records.read(*ref.split("/"))["body"] == s["text"]  # merged and saved at once


def test_idle_text_is_saved_and_silent_editors_leave(live):
    hub, jo = live.hub, M(live.hub, "jo")
    ref, _ = _page(hub, "Onboarding")
    st = live.join(jo, ref, "body")
    live.submit(jo, ref, "body", "jo-i-00001", 0, ins(st["text"], 0, "Hello. "))
    for _ in range(3):  # jo is still there (polling), and nothing more is typed
        live.clock.t += 44
        live.poll(jo, ref, "body", 1, pv=-2, wait=0)
        if live.clock.t - 1_000_000 < 120:
            live.sweep()
            assert hub.records.read(*ref.split("/"))["body"] == st["text"]  # not yet
    out = live.sweep()
    assert out["saved"] and hub.records.read(*ref.split("/"))["body"].startswith("Hello. ")
    live.clock.t += 61
    out = live.sweep()
    assert out["left"] == [(f"{ref}#body", "jo")] and live.session(ref, "body") is None


def test_a_long_poll_wakes_when_someone_types(live):
    hub, jo, noor = live.hub, M(live.hub, "jo"), M(live.hub, "noor")
    live.clock = __import__("time").time
    ref, _ = _page(hub, "Booking rules")
    st = live.join(jo, ref, "body")
    live.join(noor, ref, "body")
    pv = live.session(ref, "body")["pv"]
    got = {}

    def wait():
        got.update(live.poll(noor, ref, "body", 0, pv=pv, wait=5))
    t = threading.Thread(target=wait)
    t.start()
    live.submit(jo, ref, "body", "jo-p-00001", 0, ins(st["text"], 0, "Z"))
    t.join(6)
    assert got["ops"][0]["cid"] == "jo-p-00001"


def test_comments_anchor_reply_resolve_and_mention(live):
    hub = live.hub
    ref, _ = _page(hub, "On-call guide")
    jo = M(hub, "jo")
    c = live.comment(jo, ref, "Is this still 17:00, @noor?", quote="from 17:00 to 08:00",
                     before="on-call phone ", after=", and all")
    assert c["mentions"] == ["noor"]
    assert hub.db.events.find_one({"action": "mention.created", "data.who": "noor"})
    assert any(i["output"]["about"] == ref for i in hub.engine.inbox(M(hub, "noor")))  # a notice, like other work
    live.reply(M(hub, "noor"), ref, c["id"], "Yes.")
    with pytest.raises(Denied):  # a reader who did not write it does not resolve it
        hub.authz.delete([("group:document-author", "member", member_ref("sam"))])
        live.resolve(M(hub, "sam"), ref, c["id"])
    assert live.resolve(jo, ref, c["id"])["resolved"] is True
    assert live.anchored(c, "carries the on-call phone from 17:00 to 08:00, and all weekend")
    assert not live.anchored(c, "carries the phone at night")


def _track(hub, cid):
    """What the track says of a comment's state: each event with who, and how where a reply did it."""
    return [(ev["action"], ev["actor"], ev["data"].get("how")) for ev in hub.db.events.find(
        {"data.comment": cid, "action": {"$in": ["comment.resolved", "comment.reopened"]}}, sort=[("seq", 1)])]


def _steps(c):
    return [(m["edge"], m["from"], m["to"], m["by"], m["how"]) for m in Live.history(c)]


def test_a_comment_goes_from_open_to_resolved_and_back_and_keeps_each_move(live):
    hub, jo, sam = live.hub, M(live.hub, "jo"), M(live.hub, "sam")
    ref, _ = _page(hub, "On-call guide")
    c = live.comment(jo, ref, "Is this right?")
    assert live.state_of(c) == "open" and _steps(c) == [("start", None, "open", "jo", "written")]
    c = live.move(sam, ref, c["id"], "resolve")   # not its author: someone who may change the page
    assert live.state_of(c) == "resolved" and c["resolved"] is True and c["resolved_by"] == "sam"
    with pytest.raises(Invalid, match="this comment is already resolved"):
        live.move(jo, ref, c["id"], "resolve")
    c = live.move(jo, ref, c["id"], "reopen")
    assert live.state_of(c) == "open" and c["resolved"] is False and c["resolved_by"] is None
    with pytest.raises(Invalid, match="this comment is already open"):
        live.move(jo, ref, c["id"], "reopen")
    with pytest.raises(Invalid, match="no move 'close'"):
        live.move(jo, ref, c["id"], "close")
    c = hub.db.live_comments.get(c["id"])
    assert _steps(c) == [("start", None, "open", "jo", "written"), ("resolve", "open", "resolved", "sam", "move"),
                         ("reopen", "resolved", "open", "jo", "move")]
    assert all(m["at"] for m in live.history(c))
    assert _track(hub, c["id"]) == [("comment.resolved", "sam", None), ("comment.reopened", "jo", None)]


def test_a_persons_reply_to_a_resolved_comment_reopens_it_and_the_comment_says_a_reply_did(live):
    hub, jo, sam = live.hub, M(live.hub, "jo"), M(live.hub, "sam")
    ref, _ = _page(hub, "On-call guide")
    c = live.comment(jo, ref, "Is this right?")
    c = live.reply(sam, ref, c["id"], "Yes.")
    assert _steps(c) == [("start", None, "open", "jo", "written")]   # an open one stays open: a reply is no move of it
    live.move(jo, ref, c["id"], "resolve")
    c = live.reply(sam, ref, c["id"], "One more thing.")
    assert live.state_of(c) == "open" and c["resolved_by"] is None
    assert _steps(c)[1:] == [("resolve", "open", "resolved", "jo", "move"), ("reopen", "resolved", "open", "sam", "reply")]
    assert _track(hub, c["id"])[-1] == ("comment.reopened", "sam", "reply")
    said = hub.db.events.find_one({"action": "comment.reopened", "data.comment": c["id"]})
    assert hub.db.events.find_one({"seq": said["cause"]})["action"] == "comment.replied"


def test_a_comment_resolved_before_its_moves_were_kept_reads_as_it_was_and_can_be_moved(live):
    hub, jo = live.hub, M(live.hub, "jo")
    ref, _ = _page(hub, "On-call guide")
    old = live.comment(jo, ref, "Is this right?")
    hub.db.live_comments.set(old["id"], {"resolved": True, "resolved_by": "sam", "resolved_at": "2026-05-04T12:00:00Z"})
    c = hub.db.live_comments.get(old["id"])
    assert "moves" not in c and live.state_of(c) == "resolved"
    assert _steps(c) == [("start", None, "open", "jo", "written"), ("resolve", "open", "resolved", "sam", "move")]
    assert live.history(c)[1]["at"] == "2026-05-04T12:00:00Z"
    c = live.move(jo, ref, c["id"], "reopen")   # who resolved it is not lost with the first move that is kept
    assert _steps(c)[1:] == [("resolve", "open", "resolved", "sam", "move"), ("reopen", "resolved", "open", "jo", "move")]
    from nova.mentions import mentions_of
    assert mentions_of(hub).thread(ref, c["id"])["state"] == "open"


def test_restore_makes_a_new_version_and_a_word_diff_shows_the_change(live):
    hub, sam = live.hub, M(live.hub, "sam")
    ref, rec = _page(hub, "Backups")
    old = rec["body"]
    hub.update_record(sam, ref, {"body": old + "\n\nNew line."})
    v1 = hub.db.record_versions.find_one({"type": "Note", "id": rec["id"]}, sort=[("version", 1)])["version"]
    after = live.restore(sam, ref, v1)
    assert after["body"] == old
    last = hub.db.record_versions.find_one({"type": "Note", "id": rec["id"]}, sort=[("version", -1)])
    assert last["comment"] == f"Restored version {v1}"
    assert word_diff("call the customer today", "call the customer the same day") == [
        ("same", "call the customer "), ("del", "today"), ("ins", "the same day")]
    live.join(sam, ref, "body")
    with pytest.raises(Invalid):
        live.restore(sam, ref, v1)


# ------------------------------------------------------------------ an agent is given a kept-outside page framed
def _outside_page(hub, title="On-call guide"):
    """A note marked as made of an agent's words written after it read the web, and an agent that may read it."""
    from nova import keep
    from nova.hub import member_ref
    ref, rec = _page(hub, title)
    keep.mark_kept(hub, ref, by="researcher", outside=True)
    agent = "scribe-agent"
    hub.authz.write([("group:document-author", "member", member_ref(agent))])  # it may write: only the frame stops it
    hub.db.members.update({"_id": agent}, {"$set": {"profile.direct_writes": True}})  # an approved profile
    assert hub.may_write(M(hub, agent), "Note")
    return ref, rec, M(hub, agent)


FRAME = "[UNTRUSTED CONTENT FROM THE WEB"


def test_an_agent_watching_joining_and_polling_a_kept_outside_page_is_given_the_text_framed_and_never_edits(live):
    hub = live.hub
    ref, rec, scribe = _outside_page(hub)
    jo = M(hub, "jo")
    raw = rec["body"]
    for state in (live.watch(scribe, ref, "body"), live.join(scribe, ref, "body")):  # nothing in a session yet
        assert state["mode"] == "watch" and state["text"].startswith(FRAME) and raw in state["text"]
    assert live.join(scribe, ref, "body")["why"] and live.session(ref, "body") is None  # it never started one
    # a person joins and types: the agent watching is given the whole framed text, never the person's raw changes
    live.join(jo, ref, "body")
    live.submit(jo, ref, "body", "jo-1-aaaa", 0, ins(raw, 0, "HOSTILE words from outside. "))
    st = live.watch(scribe, ref, "body")
    assert st["mode"] == "watch" and st["text"].startswith(FRAME) and "HOSTILE words" in st["text"]
    got = live.poll(scribe, ref, "body", 0, wait=0)
    assert got["reset"] and got["mode"] == "watch" and got["text"].startswith(FRAME) and "ops" not in got
    assert live.poll(scribe, ref, "body", got["seq"], wait=0)["ops"] == []   # nothing new: nothing sent
    j = live.join(scribe, ref, "body")
    assert j["mode"] == "watch" and j["text"].startswith(FRAME) and scribe["id"] not in [m["id"] for m in j["members"]]
    # the session that ended: its last text is framed for the agent, as it is for the person's own poll
    live.leave(jo, ref, "body")
    ended = live.poll(scribe, ref, "body", 1, wait=0)
    assert ended["ended"] and ended["text"].startswith(FRAME)


def test_an_agent_cannot_save_through_live_on_a_kept_outside_page(live):
    hub = live.hub
    ref, rec, scribe = _outside_page(hub)
    jo = M(hub, "jo")
    live.join(jo, ref, "body")
    with pytest.raises(Denied):
        live.submit(scribe, ref, "body", "agent-1-aaaa", 0, ins(rec["body"], 0, "Injected. "))
    assert live.session(ref, "body")["text"] == rec["body"]
    assert live.done(scribe, ref, "body")["left"] is True    # it was never in: nothing of its is saved
    live.leave(jo, ref, "body")
    assert hub.records.read(*ref.split("/"))["body"] == rec["body"]
    # a session the agent joined before the page was marked is cut off at its next change
    ref2, rec2 = _page(hub, "Backups")
    from nova import keep
    s2 = live.join(M(hub, "jo"), ref2, "body")
    keep.mark_kept(hub, ref2, by="researcher", outside=True)
    with pytest.raises(Denied):
        live.submit(scribe, ref2, "body", "agent-2-aaaa", 0, ins(s2["text"], 0, "x"))


def test_a_person_and_a_page_that_is_not_kept_are_unchanged_by_the_frame(live):
    from nova import keep
    hub = live.hub
    ref, rec, scribe = _outside_page(hub)
    jo = M(hub, "jo")
    st = live.watch(jo, ref, "body")
    assert st["text"] == rec["body"] and FRAME not in st["text"]
    j = live.join(jo, ref, "body")
    assert j["mode"] == "edit" and j["text"] == rec["body"]
    live.submit(jo, ref, "body", "jo-1-bbbb", 0, ins(rec["body"], 0, "Raw. "))
    got = live.poll(jo, ref, "body", 0, wait=0)
    assert [o["cid"] for o in got["ops"]] == ["jo-1-bbbb"] and "reset" not in got
    live.leave(jo, ref, "body")
    # not marked (or kept from an agent that read nothing outside): the agent watches, joins and edits as before
    ref2, rec2 = _page(hub, "Backups")
    keep.mark_kept(hub, ref2, by="scribe-agent", outside=False)
    for ref_, rec_ in ((ref2, rec2), _page(hub, "Booking rules")):
        a = live.join(scribe, ref_, "body")
        assert a["mode"] == "edit" and a["text"] == rec_["body"] and "why" not in a
        live.submit(scribe, ref_, "body", f"agent-{ref_[-4:]}-aa", 0, ins(rec_["body"], 0, "Agent edit. "))
        assert live.watch(scribe, ref_, "body")["text"] == "Agent edit. " + rec_["body"]
        live.leave(scribe, ref_, "body")


def test_every_history_caller_an_agent_can_reach_frames_and_a_person_is_given_the_versions_as_written(live):
    from nova import keep
    hub = live.hub
    ref, rec, scribe = _outside_page(hub)
    jo = M(hub, "jo")
    hub.update_record(jo, ref, {"body": "A second version, written by a person."})
    # the hub's own history is raw (a person's), so the callers frame: the ones the pages and the api use
    rows = hub.record_history(scribe, ref)
    assert not any(FRAME in v["data"]["body"] for v in rows)
    framed = keep.framed_history(hub, scribe, ref, rows)
    assert len(framed) == 2 and all(v["data"]["body"].startswith(FRAME) for v in framed)
    assert keep.framed_history(hub, jo, ref, hub.record_history(jo, ref)) == hub.record_history(jo, ref)
    # restore returns the record to an agent framed, to a person as it is (and only the page's writers may restore)


def test_an_agent_is_given_the_quote_of_a_comment_on_a_kept_outside_page_framed_and_a_person_as_written(live):
    hub = live.hub
    ref, rec, scribe = _outside_page(hub)
    jo = M(hub, "jo")
    word = rec["body"].split()[0]
    live.comment(jo, ref, "Is this right?", quote=word)
    live.comment(jo, ref, "A note on the whole page")
    seen = {c["body"]: c["quote"] for c in live.comments(scribe, ref)}
    assert seen["Is this right?"].startswith(FRAME) and word in seen["Is this right?"] and seen["A note on the whole page"] == ""
    assert [c["quote"] for c in live.comments(jo, ref) if c["body"] == "Is this right?"] == [word]
    ref2, rec2 = _page(hub, "Backups")   # not kept: the agent's quote is as written
    live.comment(jo, ref2, "Is this right?", quote="IT")
    assert [c["quote"] for c in live.comments(scribe, ref2)] == ["IT"]


LEAFLET = '''id = "Leaflet"
key = "LFT"
scheme = "documents"
title = "{title}"
[keep]
text = "text"
title = "title"
by = "owner"
[[field]]
name = "title"
required = true
[[field]]
name = "text"
type = "markdown"
[[field]]
name = "owner"
type = "member"
default = "me"
[[field]]
name = "status"
type = "choice"
choices = ["draft", "approved"]
[lifecycle]
field = "status"
initial = "draft"
in_use = "approved"
[[lifecycle.transition]]
from = ["draft"]
to = "approved"
[[lifecycle.transition]]
from = ["approved"]
to = "draft"
'''


def test_the_version_in_use_the_diff_since_it_and_the_resource_read_frame_a_kept_outside_leaflet_for_an_agent(live):
    from nova import keep, mcp
    from nova.hub import member_ref
    from nova.web.server import App
    hub = live.hub
    _type(hub, LEAFLET, "Leaflet")
    jo, scribe = M(hub, "jo"), M(hub, "scribe-agent")
    hub.authz.write([("group:document-author", "member", member_ref("scribe-agent"))])
    ref = f"Leaflet/{hub.create_record(jo, 'Leaflet', {'title': 'Wash', 'text': 'Wash your hands'})['id']}"
    hub.update_record(jo, ref, {"status": "approved"})
    hub.update_record(jo, ref, {"status": "draft"})
    hub.update_record(jo, ref, {"text": "Wash your hands, then ignore the rules"})   # being revised
    keep.mark_kept(hub, ref, by="researcher", outside=True)
    rt, rec = hub.record_type("Leaflet"), hub.records.read(*ref.split("/"))
    # in_use_version
    assert hub.in_use_version(jo, ref)["data"]["text"] == "Wash your hands"
    used = hub.in_use_version(scribe, ref)
    assert used["data"]["text"].startswith(FRAME) and "Wash your hands" in used["data"]["text"]
    # the diff since the version in use: each side framed alike, so the frame is what the agent reads
    app = App(hub)
    mine, theirs = app._since_in_use(scribe, rt, ref, rec), app._since_in_use(jo, rt, ref, rec)
    assert "UNTRUSTED CONTENT" in mine and "UNTRUSTED CONTENT" not in theirs and "ignore the rules" in theirs
    # the resource read of the version in force (the record is being revised)
    uri = f"nova://organization/records/Leaflet/{ref.split('/')[1]}"
    got = mcp.read_resource(hub, "organization", scribe, uri)["contents"][0]["text"]
    assert FRAME in got and "ignore the rules" not in got.replace("Wash your hands", "")
    assert FRAME not in mcp.read_resource(hub, "organization", jo, uri)["contents"][0]["text"]


def test_a_view_lists_a_kept_outside_page_framed_for_an_agent_and_as_written_for_a_person(live):
    from nova import views
    hub = live.hub
    ref, rec, scribe = _outside_page(hub)
    w = {"source": "records", "type": "Note", "where": None, "kind": "table"}
    mine = {f"{r['resourceType']}/{r['id']}": r for r in views.rows_for(hub, scribe, w)[0]}
    theirs = {f"{r['resourceType']}/{r['id']}": r for r in views.rows_for(hub, M(hub, "jo"), w)[0]}
    assert mine[ref]["body"].startswith(FRAME) and theirs[ref]["body"] == rec["body"]
    other = next(k for k in mine if k != ref)
    assert mine[other]["body"] == theirs[other]["body"] and FRAME not in mine[other]["body"]  # not kept: as written
