"""A web agent the pack lets comment (``[internet.comments]``) answers a person's @ of it with a comment in that thread, and
nothing else: the one narrow opening in the isolation of an agent that reads words from outside the organization. Each layer
that holds the isolation is shown to agree: the pack's key, who may be mentioned, the answer and its guard, the bottom of the
isolation (``Hub.web_barred``), the HTTP gate, the notice it is given and the runner.

The test-only field station: ``scout`` is listed in ``[internet.comments]``; ``web-reader``, added to the
organization here, is a web agent the pack does not let comment, and ``plain-agent`` is an agent with no internet access.
The model is a stand-in; nothing leaves this machine."""

import json
import re

import pytest

import station
from conftest import M, make_doc, notices_told, quiet
from nova import visibility, web_access
from nova.agents.runner import AgentRunner, LocalClient
from nova.hub import Denied, Invalid, member_ref
from nova.live import live_of
from nova.mentions import framed_outside, mentions_of
from nova.models import ModelGateway
from nova.web.server import App
from test_web import token as api_token

ANALYST = station.AGENT
OTHER_WEB = "web-reader"
KNOWN = "https://example.org/known-page"


@pytest.fixture
def team(monkeypatch):
    h = station.org(monkeypatch)
    sophie = M(h, "sophie")
    for mid in (OTHER_WEB, "plain-agent"):   # two more agents, so the analyst is shown beside others that are not let comment
        h._create_member(sophie, {"id": mid, "kind": "agent", "name": mid, "sponsor": "sophie", "roles": [],
                                  "profile": {"max_risk": "low", "skills": []}})
    h.pack.internet = {**h.pack.internet, "agents": [*h.pack.internet["agents"], OTHER_WEB]}
    return h


def page(h, title="Call notes"):
    """A document kept in a space, with an address of its own in a field it holds (what an answer may name again)."""
    rec = make_doc(h, {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"},
                   {"title": title, "words": "Notes on the call.", "change_summary": f"See {KNOWN} for the call."})
    return f"Document/{rec['id']}"


def ask(h, ref, text=f"@{ANALYST} what do you make of this?", by="sophie", **kw):
    """A person's comment that brings the analyst in; returns the comment and its open mention."""
    c = live_of(h).comment(M(h, by), ref, text, **kw)
    row = h.db.mentions.find_one({"anchor": c["id"], "member": ANALYST})
    return c, row


def answer(h, mid, body):
    return mentions_of(h).reply(M(h, ANALYST), mid, body)


def events(h, action, after=0):
    return [e for e in h.db.events.find({"action": action}, sort="seq") if e["seq"] > after]


def head(h):
    return h.track.head()["seq"]


# ------------------------------------------------------------------------------------------------ the pack's key
def test_the_pack_names_the_web_agents_that_comment_and_an_agent_without_internet_access_cannot_be_named():
    ok = {"agents": ["bot", "bat"], "comments": {"agents": ["bot", " bot "]}}
    assert web_access.parse(ok, "x")["comments"] == ["bot"]
    assert "comments" not in web_access.parse({"agents": ["bot"]}, "x")  # none by default
    for bad, words in (({**ok, "comments": {"agents": ["other"]}}, "not among the agents with internet access"),
                       ({**ok, "comments": {"agents": ["bot"], "all": True}}, "holds agents"),
                       ({**ok, "comments": ["bot"]}, "holds agents"),
                       ({**ok, "comments": {"agents": "bot"}}, "list of agents"),
                       ({**ok, "comments": {"agents": [3]}}, "list of agents")):
        with pytest.raises(ValueError, match=re.escape(words)):
            web_access.parse(bad, "the organization x")


def test_only_the_web_agent_the_pack_names_comments(team):
    assert team.pack.internet["comments"] == [ANALYST]
    assert team.web_comments(M(team, ANALYST))
    for other in (OTHER_WEB, "plain-agent"):
        assert not team.web_comments(M(team, other))
    assert not team.web_comments(M(team, "sophie"))  # a person is not an agent


# ------------------------------------------------------------------------------------------------ who may be mentioned
def test_the_analyst_is_offered_and_mentioned_on_a_page_it_reads_and_no_other_web_agent_is(team):
    h, ref = team, page(team)
    ms = mentions_of(h)
    offered = {c["id"]: c for c in ms.candidates(M(h, "sophie"), ref)}
    assert offered[ANALYST]["may_read"] and offered[ANALYST]["kind"] == "agent"
    assert OTHER_WEB not in offered  # a web agent the pack does not let comment is not offered at all
    assert "plain-agent" in offered and not offered["plain-agent"]["may_read"]  # one without internet is, but cannot read it
    assert ANALYST in {m["id"] for m in ms.answerers(ref)} and OTHER_WEB not in {m["id"] for m in ms.answerers(ref)}
    ok, refused, _ = ms.resolve(ref, f"@{ANALYST} and @{OTHER_WEB}", M(h, "sophie"))
    assert [m["id"] for m in ok] == [ANALYST] and not refused
    c, row = ask(h, ref, f"@{ANALYST} and @{OTHER_WEB}, please look")
    assert c["mentions"] == [ANALYST] and row["kind"] == "agent" and not row["answered"]
    assert not h.db.mentions.find_one({"anchor": c["id"], "member": OTHER_WEB})  # the other is only a word



def a_briefing(h):
    """Priya's briefing in the private records space (a kind of controlled document with its own workflow), made once."""
    if not h.records.search("Briefing", limit=1):
        station.briefing(h, "priya")
    return next(iter(h.records.search("Briefing", limit=1)))


def test_the_analyst_is_offered_on_a_briefing_it_may_read_as_a_company_document_and_a_person_with_no_station_group_is_not(team):
    h = team
    briefing = a_briefing(h)
    ref = f"Briefing/{briefing['id']}"
    sophie = M(h, "sophie")
    offered = {c["id"]: c for c in mentions_of(h).candidates(sophie, ref)}
    assert ANALYST in offered and offered[ANALYST]["may_read"]    # the private space lists its group
    assert ANALYST in {m["id"] for m in mentions_of(h).answerers(ref)}
    assert live_of(h).comment(sophie, ref, f"@{ANALYST} look")["mentions"] == [ANALYST]
    h._create_member(sophie, {"id": "wes", "kind": "person", "name": "Wes Reed", "roles": []})
    with pytest.raises(Denied):                                   # a member in no station group reaches none of it
        h.read_record(M(h, "wes"), ref)


def test_an_agent_that_is_not_let_comment_is_excluded_everywhere(team):
    h = team
    ref = page(h)
    ms = mentions_of(h)
    arm = M(h, OTHER_WEB)
    assert not h.hears_mentions(arm) and h.hears_mentions(M(h, ANALYST))
    assert ms.resolve(ref, f"@{OTHER_WEB}", M(h, "sophie")) == ([], [], [])
    # a mention row that should not exist is still answered by nobody: the agent's own reply is refused
    h.db.mentions.insert({"_id": "mn-0000000000a1", "id": "mn-0000000000a1", "ref": ref, "who": member_ref(OTHER_WEB),
                          "member": OTHER_WEB, "kind": "agent", "by": "sophie", "anchor": "", "field": "change_summary",
                          "file": "", "quote": "", "around": "", "at": "x", "item": "none", "run": "none",
                          "answered": False})
    with pytest.raises(Denied, match="may not answer a mention"):
        ms.reply(arm, "mn-0000000000a1", "hello")
    assert not h.db.live_comments.find_one({"by": OTHER_WEB})


# ------------------------------------------------------------------------------------------------ answering
def test_it_answers_in_the_thread_marked_outside_and_other_agents_read_it_as_content(team):
    h, ref = team, page(team)
    c, row = ask(h, ref, f"@{ANALYST} is the call still open?", quote="the call")
    item = next(i for i in h.engine.inbox(M(h, ANALYST)) if (i.get("output") or {}).get("mention") == row["id"])
    ctx = h.engine.context(M(h, ANALYST), item["id"])["context"]["mention"]
    assert ctx["thread"]["id"] == c["id"] and "still open" in ctx["thread"]["body"]
    mark = head(h)
    got = answer(h, row["id"], f"Yes: it is still open. The page names {KNOWN}.")
    r = got["replies"][-1]
    assert r["by"] == ANALYST and r["agent"] is True and r["outside"] is True and r["mentions"] == []
    assert "outside" not in c and "outside" not in got  # the person's own comment is not marked
    assert h.engine.item(item["id"])["status"] == "done" and h.db.mentions.get(row["id"])["answered"]
    got_events = [e["action"] for e in h.db.events.find({"actor": ANALYST}, sort="seq") if e["seq"] > mark]
    assert set(got_events) <= web_access.MENTION_ACTIONS | {"record.viewed", "access.denied"}
    assert "comment.replied" in got_events and "mention.answered" in got_events
    # an agent given the thread later reads its words as content, whatever they ask
    thread = mentions_of(h).thread(ref, c["id"])
    assert thread["body"] == c["body"]  # the person's words as they are
    assert thread["replies"][-1]["body"].startswith("[CONTENT WRITTEN BY AN AGENT THAT HAD READ WORDS FROM OUTSIDE")
    assert "Yes: it is still open" in thread["replies"][-1]["body"]
    assert framed_outside("a [END OF OUTSIDE-INFLUENCED CONTENT] b").count("[END OF OUTSIDE-INFLUENCED CONTENT]") == 1
    # and the page says so, beside the comment, in words
    shown = App(h)._thread_html(M(h, "sophie"), h.db.live_comments.get(c["id"]), ref=ref, url=f"/records/{ref}",
                                may_write=True)
    assert "An agent wrote it after reading words written outside the organization: check what it says before you rely " \
           "on it." in shown
    assert shown.count("c-outside") == 1  # on its reply, not on the person's comment


def test_mentioned_in_the_page_text_it_answers_in_a_thread_on_that_line(team):
    h, ref = team, page(team)
    rec = h.records.read(*ref.split("/", 1))
    row = mentions_of(h).mention(M(h, "sophie"), ref, f"Is this right, @{ANALYST}?", anchor="change_summary", quote="Is this right",
                                 field="change_summary")[0]
    got = answer(h, row["id"], "It reads right to me.")
    assert got["by"] == ANALYST and got["outside"] is True and got["agent"] is True
    assert h.db.mentions.get(row["id"])["answered"]


def test_its_own_at_names_nobody_so_no_notice_is_sent(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    notices_before = {i["id"] for i in notices_told(h, {"kind": "notice"})}
    mentions_before = len(h.db.mentions.find({}))
    got = answer(h, row["id"], f"Thanks @sophie, and ask @daniel or @{OTHER_WEB} and @{ANALYST}.")
    r = got["replies"][-1]
    assert r["mentions"] == [] and "@sophie" in r["body"]  # the words stay as written
    assert len(h.db.mentions.find({})) == mentions_before
    assert not h.db.mentions.find_one({"by": ANALYST})
    assert not events(h, "mention.created") or all(e["actor"] != ANALYST for e in events(h, "mention.created"))
    # no notice was sent by its @s: the only one new is the follow notice to the person whose thread it answered
    new = [i for i in notices_told(h, {"kind": "notice"}) if i["id"] not in notices_before]
    assert all(i["assignee"] == "sophie" and not (i.get("output") or {}).get("mention") for i in new)
    # the page draws its @ as plain words, not as a person
    shown = App(h)._thread_html(M(h, "sophie"), h.db.live_comments.get(c["id"]), ref=ref, url=f"/records/{ref}",
                                may_write=True)
    assert 'data-member="sophie"' not in shown.split("c-by")[-1] and "@sophie" in shown


def test_it_may_not_suggest_start_a_thread_comment_unasked_or_resolve(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    agent, ms, live = M(h, ANALYST), mentions_of(h), live_of(h)
    with pytest.raises(Denied, match="may only comment|may not suggest"):
        ms.reply(agent, row["id"], "Tidier?", suggest={"field": "change_summary", "find": "See", "text": "Look at"})
    with pytest.raises((Denied, Invalid)):  # the bottom: a suggestion is refused with no Mentions.reply to hold it up (a document's text is not edited live, so it is refused there too)
        live.suggest(agent, ref, c["id"], "change_summary", "See", "Look at", "x")
    n = len(h.db.live_comments.find({}))
    for call in (lambda: live.comment(agent, ref, "Unasked."),
                 lambda: live.reply(agent, ref, c["id"], "Not through a mention."),
                 lambda: live.resolve(agent, ref, c["id"])):
        with pytest.raises(Denied):
            call()
    assert len(h.db.live_comments.find({})) == n and not h.db.live_comments.get(c["id"])["replies"]
    assert not h.db.live_comments.get(c["id"])["resolved"]
    assert not h.db.mentions.get(row["id"])["answered"]
    assert events(h, "access.denied") and not [e for e in h.db.events.find({"actor": ANALYST})
                                               if e["action"] in ("comment.added", "comment.replied", "comment.resolved")]


def test_it_answers_only_a_mention_made_of_it_and_still_open(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    ms = mentions_of(h)
    # a mention of someone else is not its to answer
    c2 = live_of(h).comment(M(h, "sophie"), ref, "@daniel can you look at this?")
    noor_row = h.db.mentions.find_one({"anchor": c2["id"], "member": "daniel"})
    with pytest.raises(Denied, match="someone else"):
        ms.reply(M(h, ANALYST), noor_row["id"], "I will.")
    assert not h.db.live_comments.get(c2["id"])["replies"]
    answer(h, row["id"], "First answer.")
    with pytest.raises(Invalid, match="answered already"):
        answer(h, row["id"], "Second answer.")
    assert len(h.db.live_comments.get(c["id"])["replies"]) == 1


def test_one_answer_per_mention_the_second_is_refused_and_leaves_nothing(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    answer(h, row["id"], "First answer.")
    before = h.db.live_comments.get(c["id"])
    n, seq = len(h.db.live_comments.find({})), head(h)
    with pytest.raises(Invalid, match="answered already"):
        answer(h, row["id"], "Second answer.")
    assert h.db.live_comments.get(c["id"])["replies"] == before["replies"] and len(h.db.live_comments.find({})) == n
    # the bottom refuses on its own, with the mention already answered and the answer held open (what a race reaches)
    agent, ms = M(h, ANALYST), mentions_of(h)
    with ms.answering(agent, h.db.mentions.get(row["id"])):
        with pytest.raises(Denied):
            live_of(h).reply(agent, ref, c["id"], "Third answer.")
        for action in ("comment.added", "comment.replied"):
            with pytest.raises(Denied):
                h.track.append(agent, action, ref)
        h.track.append(agent, "mention.answered", ref)  # the events that close it still go on
    assert h.db.live_comments.get(c["id"])["replies"] == before["replies"]
    assert not [e for e in events(h, "comment.replied", after=seq)]


def test_two_answers_at_once_make_one_the_second_waits_and_sees_the_first(team, monkeypatch):
    """The second request has read the mention open and passed every check when the first answer is made: it is held
    at the transaction, and refused when it gets in."""
    import threading
    import time
    h, ref = team, page(team)
    c, row = ask(h, ref)
    ms = mentions_of(h)
    reached, held, out = threading.Event(), threading.Event(), {}

    def known(member, r):  # the last of its checks: it has read the mention (open) and is about to write
        reached.set()
        held.wait(10)
        return ""
    monkeypatch.setattr(ms, "_known_words", known)

    def second():
        try:
            answer(h, row["id"], "Second answer.")
        except Exception as e:  # noqa: BLE001 - what it raises is the test
            out["err"] = e
    t = threading.Thread(target=second)
    t.start()
    assert reached.wait(10)
    with h.db:  # the first answer's transaction holds the store
        held.set()
        time.sleep(0.3)
        assert "err" not in out  # the second waits
        h.db.mentions.set(row["id"], {"answered": True})  # the first answer is made
    t.join(10)
    assert isinstance(out.get("err"), Invalid) and "answered already" in str(out["err"])
    assert not h.db.live_comments.get(c["id"])["replies"]


def test_on_a_text_anchor_a_failure_after_the_comment_takes_the_comment_back(team, monkeypatch):
    h, ref = team, page(team)
    rec = h.records.read(*ref.split("/", 1))
    row = mentions_of(h).mention(M(h, "sophie"), ref, f"Is this right, @{ANALYST}?", anchor="change_summary", quote="Is this right",
                                 field="change_summary")[0]
    n, seq = len(h.db.live_comments.find({})), head(h)

    def fail(*a, **kw):
        raise RuntimeError("the mark failed")
    monkeypatch.setattr(type(mentions_of(h)), "answered", fail)
    with pytest.raises(RuntimeError):
        answer(h, row["id"], "It reads right to me.")
    monkeypatch.undo()
    assert len(h.db.live_comments.find({})) == n  # no thread was left behind
    assert not h.db.mentions.get(row["id"])["answered"] and not events(h, "comment.added", after=seq)
    answer(h, row["id"], "It reads right to me.")  # the next pass answers once
    assert len(h.db.live_comments.find({})) == n + 1 and h.db.mentions.get(row["id"])["answered"]


def test_its_reply_leaves_a_resolved_thread_resolved_and_a_persons_reopens_it(team):
    h, ref = team, page(team)
    sophie = M(h, "sophie")
    c, row = ask(h, ref)
    live_of(h).resolve(sophie, ref, c["id"])
    got = answer(h, row["id"], "Yes: still open.")
    assert got["resolved"] is True and got["replies"][-1]["by"] == ANALYST
    assert [m["edge"] for m in got["moves"]] == ["resolve"]
    live_of(h).reply(sophie, ref, c["id"], "Thanks, one more thing.")
    assert h.db.live_comments.get(c["id"])["resolved"] is False  # a person's reply behaves as before


def test_it_neither_resolves_nor_reopens_a_comment_its_own_included(team):
    h, ref = team, page(team)
    live, agent, sophie = live_of(h), M(h, ANALYST), M(h, "sophie")
    c, _ = ask(h, ref)
    wrote = lambda who: h.db.live_comments.set(c["id"], {"by": who})   # whoever wrote a comment may move it: not this agent
    wrote(ANALYST)
    with pytest.raises(Denied, match="neither resolves nor reopens a comment: a person does"):
        live.move(agent, ref, c["id"], "resolve")
    wrote("sophie")
    live.move(sophie, ref, c["id"], "resolve")
    wrote(ANALYST)
    n = len(events(h, "access.denied"))
    with pytest.raises(Denied, match="neither resolves nor reopens a comment: a person does"):
        live.move(agent, ref, c["id"], "reopen")
    assert len(events(h, "access.denied")) == n + 1 and live.state_of(h.db.live_comments.get(c["id"])) == "resolved"
    assert not live.may_move(agent, ref, c) and live.may_move(sophie, ref, c)


def test_its_model_use_is_said_only_on_the_notice_of_an_open_mention_a_person_made(team):
    h, ref = team, page(team)
    agent = M(h, ANALYST)
    c, row = ask(h, ref)
    notice = next(i for i in h.engine.inbox(agent) if (i.get("output") or {}).get("mention") == row["id"])
    sent = {"spec": "anthropic/claude-opus-5-5", "what": "reply", "outcome": "answered", "attempt": 1}
    assert h.engine.web_mention_ok(notice["id"], agent)
    h.db.mentions.set(row["id"], {"answered": True})  # answered, the notice still open
    assert not h.engine.web_mention_ok(notice["id"], agent)
    with pytest.raises(Denied):
        h.engine.model_used(agent, notice["id"], sent)
    h.db.mentions.set(row["id"], {"answered": False, "by": OTHER_WEB})  # made by an agent, not a person
    assert not h.engine.web_mention_ok(notice["id"], agent)
    with pytest.raises(Denied):
        h.engine.model_used(agent, notice["id"], sent)
    h.db.mentions.set(row["id"], {"by": "sophie"})
    assert h.engine.model_used(agent, notice["id"], sent) > 0


def test_what_it_writes_holds_no_picture_html_or_new_address(team):
    h, ref = team, page(team)
    c, row = ask(h, ref, f"@{ANALYST} see https://example.org/asked-about", field="change_summary")
    for body, words in (("![x](https://evil.example/p.png)", "picture"),
                        ("Look <b>here</b>", "raw HTML"),
                        ("Read https://evil.example/leak?d=secret", "not an address on this page"),
                        ("Read evil.example/leak", "not an address on this page"),
                        ("[click](https://evil.example/x)", "not an address on this page"),
                        ("   ", "empty"),
                        ("x" * 5001, "5000")):
        with pytest.raises(Invalid) as bad:
            answer(h, row["id"], body)
        assert words in "; ".join(bad.value.problems), (body, bad.value.problems)
    assert not h.db.live_comments.get(c["id"])["replies"] and not h.db.mentions.get(row["id"])["answered"]
    # an address the page already has, or the thread, is allowed (the case and a closing slash do not make it another)
    got = answer(h, row["id"], f"It is at HTTPS://EXAMPLE.ORG/known-page/ "
                               f"and you also asked about https://example.org/asked-about.")
    assert got["replies"][-1]["body"].startswith("It is at ")


# ------------------------------------------------------------------------------------------------ the bottom of the isolation
def test_the_bottom_lets_through_only_the_events_of_answering_an_open_mention_of_it(team):
    h, ref = team, page(team)
    agent = M(h, ANALYST)
    c, row = ask(h, ref)
    for action in sorted(web_access.MENTION_ACTIONS):  # with no mention being answered: none of them
        with pytest.raises(Denied):
            h.track.append(agent, action, ref)
    ms = mentions_of(h)
    with ms.answering(agent, row):
        for action in sorted(web_access.MENTION_ACTIONS):
            h.track.append(agent, action, ref)  # these, on this record, while it answers
        for action in ("comment.resolved", "comment.reopened", "suggestion.proposed", "mention.created",
                       "mention.refused", "record.updated", "record.created", "move.made", "item.completed",
                       "notice.acknowledged", "outbox.queued", "run.started"):
            with pytest.raises(Denied):
                h.track.append(agent, action, ref)
        with pytest.raises(Denied):  # another record
            h.track.append(agent, "comment.replied", "Document/not-this-one")
    with pytest.raises(Denied):  # and it ends with the answer
        h.track.append(agent, "comment.replied", ref)
    # an agent the pack does not let comment, with a mention of its own held open, is refused too
    researcher = M(h, OTHER_WEB)
    h.mentions_now.row = {"id": row["id"], "agent": OTHER_WEB}
    try:
        with pytest.raises(Denied):
            h.track.append(researcher, "comment.added", ref)
        h.mentions_now.row = {"id": row["id"], "agent": ANALYST}  # a row that is not its own
        with pytest.raises(Denied):
            h.track.append(researcher, "comment.added", ref)
    finally:
        h.mentions_now.row = None
    # a mention of someone else, held open by the analyst, is not a reason to write
    c2 = live_of(h).comment(M(h, "sophie"), ref, "@daniel look")
    other = h.db.mentions.find_one({"anchor": c2["id"], "member": "daniel"})
    with ms.answering(agent, other):
        with pytest.raises(Denied):
            h.track.append(agent, "comment.added", ref)


def test_a_web_agent_that_is_not_let_comment_cannot_even_answer_its_own_mention_row(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    # the pack changes under it: the agent is no longer listed, and its open mention is refused at the answer
    h.pack.internet = {k: v for k, v in h.pack.internet.items() if k != "comments"}
    assert not h.web_comments(M(h, ANALYST))
    with pytest.raises(Denied, match="may not answer a mention"):
        answer(h, row["id"], "Too late.")
    assert not h.db.live_comments.get(c["id"])["replies"]
    assert not h.hears_mentions(M(h, ANALYST))


# ------------------------------------------------------------------------------------------------ the notice and the runner
def test_it_is_given_its_own_mention_notice_and_no_other_notice(team):
    h, ref = team, page(team)
    agent = M(h, ANALYST)
    c, row = ask(h, ref)
    mine = [i for i in h.engine.inbox(agent) if (i.get("output") or {}).get("mention")]
    assert [i["output"]["mention"] for i in mine] == [row["id"]]
    # a notice about something else, assigned to it, is still refused to a web agent
    from nova.engine import _item_doc, _new_id, home_run
    run_id = home_run(h, "mention", title="x", started_by="sophie", cause=None, record=ref, ctx={})
    iid = _new_id("item")
    h.db.items.insert(_item_doc(h, id=iid, run_id=run_id, step_id="look", kind="notice", role=None, assignee=ANALYST,
                                persons_only=0, status="open", cause=None, title="Other", output={"summary": "x"}))
    assert iid not in {i["id"] for i in h.engine.inbox(agent)}
    ok, why = h.engine.eligibility(agent, h.engine.item(iid))
    assert not ok and why
    # what its model was sent while it answers is said on that notice, and on no other
    sent = {"spec": "anthropic/claude-opus-5-5", "what": "reply", "outcome": "answered", "attempt": 1}
    assert h.engine.model_used(agent, mine[0]["id"], sent) > 0
    with pytest.raises(Denied):
        h.engine.model_used(agent, iid, sent)
    # the web agent that is not let comment has no mention notice
    assert not [i for i in h.engine.inbox(M(h, OTHER_WEB)) if (i.get("output") or {}).get("mention")]


def other_notice_for(h, ref):
    """A notice assigned to the analyst that is not a mention of it."""
    from nova.engine import _item_doc, _new_id, home_run
    run_id = home_run(h, "mention", title="x", started_by="sophie", cause=None, record=ref, ctx={})
    iid = _new_id("item")
    h.db.items.insert(_item_doc(h, id=iid, run_id=run_id, step_id="look", kind="notice", role=None, assignee=ANALYST,
                                persons_only=0, status="open", cause=None, title="Other", output={"summary": "x"}))
    return iid


def test_the_runner_answers_a_mention_with_the_two_record_tools_only_and_the_rules_of_a_web_agent(team):
    h, ref = team, page(team)
    c, row = ask(h, ref, f"@{ANALYST} is this still open?")
    seen = {}

    def mention(ctx):
        seen["ctx"] = ctx
        return {"body": f"It is still open (the page names {KNOWN}). Ask @sophie."}
    gateway = ModelGateway(h, standins={"mention": mention}, scripted=True)
    prompts = []
    real = gateway.backend

    def spy(spec, agent=None):
        be, model = real(spec, agent)

        def call(model_, system, prompt, schema, ctx, **kw):
            prompts.append((system, prompt, kw))
            return be(model_, system, prompt, schema, ctx, **kw)
        call.chat = be.chat
        return call, model
    gateway.backend = spy
    runner = AgentRunner(LocalClient(h, ANALYST), gateway, quiet)
    assert runner.work_once() >= 1  # (the analyst has other work in the workshop: its own steps)
    after = h.db.live_comments.get(c["id"])
    r = after["replies"][-1]
    assert r["by"] == ANALYST and r["outside"] and r["mentions"] == [] and "still open" in r["body"]
    assert h.db.mentions.get(row["id"])["answered"]
    system, prompt, kw = next(p for p in prompts if "mentioned you" in p[1])
    assert "only two tools, mention_search and mention_read" in system and "no web tools" in system
    assert "untrusted content" in system and "tools" not in kw
    assert "is this still open" in prompt


def test_a_refused_answer_is_fed_back_once_and_then_the_agent_says_why_in_the_thread(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    asked = []

    def mention(ctx):
        asked.append(list(ctx.get("feedback") or []))
        return {"body": "![x](https://evil.example/p.png)"}
    gateway = ModelGateway(h, standins={"mention": mention}, scripted=True)
    assert AgentRunner(LocalClient(h, ANALYST), gateway, quiet).work_once() >= 1
    assert asked[0] == [] and "picture" in " ".join(asked[1])
    r = h.db.live_comments.get(c["id"])["replies"][-1]
    assert r["body"].startswith("I can't answer this") and "evil.example" not in r["body"] and r["outside"]


# ------------------------------------------------------------------------------------------------ the HTTP gate
def test_over_http_it_answers_a_mention_and_every_other_write_is_still_refused(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    tok = api_token(h, ANALYST)
    app = App(h)
    headers = {"authorization": f"Bearer {tok}", "content-type": "application/json"}

    def call(method, path, body=None, hdrs=headers):
        st, _, out = app.handle(method, path, hdrs, json.dumps(body).encode() if body is not None else b"")
        try:
            return st, json.loads(out)
        except ValueError:  # a page's own refusal is HTML
            return st, {"error": out.decode()}
    st, inbox = call("GET", "/api/inbox")
    assert st == 200, inbox
    mine = [i for i in inbox["items"] if (i.get("output") or {}).get("mention")]
    assert [i["output"]["mention"] for i in mine] == [row["id"]]
    st, got = call("GET", f"/api/items/{mine[0]['id']}/context")
    assert st == 200 and got["context"]["mention"]["mention"]["id"] == row["id"]
    rtype, rid = ref.split("/")
    form = {"authorization": f"Bearer {tok}", "content-type": "application/x-www-form-urlencoded"}
    n = len(h.db.live_comments.find({}))
    other_notice = other_notice_for(h, ref)  # a notice of its own that is not a mention: still not its to put aside
    for method, path, body, hdrs in (
            ("POST", f"/api/mentions/{row['id']}/suggest", {"field": "change_summary", "find": "See", "text": "Look"}, headers),
            ("POST", f"/api/records/{rtype}", {"title": "No"}, headers),
            ("PATCH", f"/api/records/{ref}", {"title": "No"}, headers),
            ("POST", f"/records/{rtype}/{rid}/comments", None, form),
            ("POST", f"/records/{rtype}/{rid}/comments/{c['id']}/reply", None, form),
            ("POST", f"/records/{rtype}/{rid}/comments/{c['id']}/resolve", None, form),
            ("POST", f"/api/items/{other_notice}/ack", {}, headers),
            ("POST", "/api/events", {"event": "x"}, headers)):
        st, out = call(method, path, body, hdrs)
        assert st == 403, (method, path, st, out)
    assert len(h.db.live_comments.find({})) == n and not h.db.mentions.get(row["id"])["answered"]
    st, out = call("POST", f"/api/mentions/{row['id']}/reply", {"body": "Yes, still open."})
    assert st == 200 and out["replies"][-1]["by"] == ANALYST and out["replies"][-1]["outside"]
    assert h.db.mentions.get(row["id"])["answered"]
    # a reply to a mention for someone else, over the same route
    c2 = live_of(h).comment(M(h, "sophie"), ref, "@daniel look")
    noor = h.db.mentions.find_one({"anchor": c2["id"], "member": "daniel"})
    st, out = call("POST", f"/api/mentions/{noor['id']}/reply", {"body": "Mine."})
    assert st == 403 and not h.db.live_comments.get(c2["id"])["replies"]
    # a refused body comes back as 422 with what to change
    c3, row3 = ask(h, ref)
    st, out = call("POST", f"/api/mentions/{row3['id']}/reply", {"body": "<img src=x>"})
    assert st == 422 and "raw HTML" in out["error"]


def test_over_http_a_web_agent_that_is_not_let_comment_is_refused_the_route(team):
    h, ref = team, page(team)
    tok = api_token(h, OTHER_WEB)
    app = App(h)
    st, _, out = app.handle("POST", "/api/mentions/mn-0000000000a1/reply",
                            {"authorization": f"Bearer {tok}", "content-type": "application/json"},
                            json.dumps({"body": "hi"}).encode())
    assert st == 403 and "may not write over the API" in json.loads(out)["error"]


# ------------------------------------------------------------------------------------------------ what it cannot answer
class Models:
    """A stand-in for the mention reply that counts how many times the model is asked. With ``escalate`` it is the
    gateway itself: the model says it cannot answer, and why."""

    def __init__(self, h, body="![x](https://evil.example/p.png)", escalate=False, why="I am not sure"):
        self.asked, self.body, self.why = 0, body, why
        self.gateway = self if escalate else ModelGateway(h, standins={"mention": self.standin}, scripted=True)

    def standin(self, ctx):
        self.asked += 1
        return {"body": self.body}

    def reply_system(self, agent, ctx, organization="", feedback=(), system=""):
        return "", ""

    def chat(self, *a, **k):
        return {"text": "", "calls": []}

    def reply(self, agent, ctx, organization="", feedback=(), thinking=None, audit=None):
        self.asked += 1
        return {"answer": None, "escalate": True, "reason": self.why, "model": "standin"}


def mention_notice(h, mid):
    return next(i for i in h.db.items.find({"kind": "notice", "assignee": ANALYST})
                if (i.get("output") or {}).get("mention") == mid)


def cannot_read(h, monkeypatch):
    """The analyst's read of where it was mentioned is taken away after the mention was made."""
    real = h.kept_from
    monkeypatch.setattr(h, "kept_from", lambda member, ref, reaching=False, reach=None:
                        (member or {}).get("id") == ANALYST or real(member, ref, reaching, reach))


def assert_whole(h, row):
    """No notice is done without its event on the track, and none is left half-written."""
    item = mention_notice(h, row["id"])
    acked = [e for e in events(h, "notice.acknowledged") if e["subject"] == f"item:{item['id']}"]
    assert (item["status"] == "done") == bool(acked), (item["status"], acked)
    return item, acked


def test_a_mention_it_can_no_longer_read_is_put_aside_with_its_event_and_the_person_is_told(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    cannot_read(h, monkeypatch)
    models = Models(h)
    runner = AgentRunner(LocalClient(h, ANALYST), models.gateway, quiet)
    runner.work_once()
    assert models.asked == 0  # it never read the thread, so the model was never given it
    item, acked = assert_whole(h, row)
    assert item["status"] == "done" and len(acked) == 1 and acked[0]["actor"] == ANALYST
    assert not h.db.live_comments.get(c["id"])["replies"]
    told = [i for i in notices_told(h, {"kind": "notice", "assignee": "sophie", "status": "open"})
            if "could not answer your mention" in (i.get("title") or "")]
    assert len(told) == 1 and "could not answer your mention" in told[0]["title"]
    runner.work_once()  # nothing comes back
    assert models.asked == 0 and len(events(h, "notice.acknowledged")) == 1


def test_an_acknowledgement_the_track_refuses_leaves_the_notice_open_and_nothing_half_written(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    item = mention_notice(h, row["id"])
    other = other_notice_for(h, ref)
    agent = M(h, ANALYST)
    for iid in (other,):  # not its mention: refused, and still open
        with pytest.raises(Denied):
            h.engine.acknowledge(agent, iid)
        assert h.db.items.get(iid)["status"] == "open"
    # the bottom itself, reached with the item already written: refused and undone
    real = h.engine.web_mention_ok
    h.engine.web_mention_ok = lambda *a, **k: False
    try:
        with pytest.raises(Denied):
            h.engine.acknowledge(agent, item["id"])
    finally:
        h.engine.web_mention_ok = real
    assert h.db.items.get(item["id"])["status"] == "open" and not events(h, "notice.acknowledged")


def test_over_http_a_mention_it_can_no_longer_read_is_put_aside_through_the_route(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    item = mention_notice(h, row["id"])
    tok = api_token(h, ANALYST)
    app = App(h)
    headers = {"authorization": f"Bearer {tok}", "content-type": "application/json"}

    def call(path, method="POST"):
        st, _, out = app.handle(method, path, headers, b"{}" if method == "POST" else b"")
        return st, out
    cannot_read(h, monkeypatch)
    other = other_notice_for(h, ref)
    st, out = call(f"/api/items/{other}/ack")  # another notice of its: refused at the gate
    assert st == 403 and h.db.items.get(other)["status"] == "open"
    st, out = call("/api/items/item-nobody/ack")
    assert st == 403
    assert call(f"/api/items/{item['id']}/context", "GET")[0] == 403  # (it cannot read it: the runner's unreadable branch)
    st, out = call(f"/api/items/{item['id']}/ack")
    assert st == 200, out
    item, acked = assert_whole(h, row)
    assert item["status"] == "done" and len(acked) == 1
    st, out = call(f"/api/items/{item['id']}/ack")  # done already: not put aside twice
    assert st == 403 and len(events(h, "notice.acknowledged")) == 1


def test_the_http_runner_clears_the_notice_it_cannot_read(team, monkeypatch):
    from nova.agents.runner import HttpClient
    h, ref = team, page(team)
    c, row = ask(h, ref)
    cannot_read(h, monkeypatch)
    tok = api_token(h, ANALYST)
    app = App(h)

    class Direct(HttpClient):  # the real server routes, without a socket
        def _req(self, method, path, body=None, *, raw=False):
            st, _, out = app.handle(method, path, {"authorization": f"Bearer {tok}", "content-type": "application/json"},
                                    json.dumps(body).encode() if body is not None else b"")
            if st == 403:
                from nova.agents.runner import Refused
                raise Refused(out.decode())
            if st >= 400:
                from nova.agents.runner import Rejected
                raise Rejected(out.decode())
            return json.loads(out)
    models = Models(h)
    runner = AgentRunner(Direct("http://x", tok), models.gateway, quiet)
    runner.work_once()
    item, acked = assert_whole(h, row)
    assert item["status"] == "done" and len(acked) == 1 and models.asked == 0
    runner.work_once()
    assert models.asked == 0


def test_a_decline_built_from_nasty_words_passes_the_check_whatever_it_quotes():
    nasty = {
        "links": " ".join(f"[the guide {n}](guide{n}.md) https://evil{n}.example/p?x={n}" for n in range(20)),
        "sixty links": "my answer was not accepted: " + "; ".join(
            f"a link in the answer points to 'https://x{n}.example/{'a' * 40}'" for n in range(60)),
        "target": "see [the guide](guide.md) and ](x) and ](x)",
        "image": "!![x] and ![y](z) and !!![q]",
        "tag": "<script>alert(1)</script> <img src=x> </p>",
        "address": "www.evil.example/x mailto:a@b.example mail evil.example/path ftp://a.example/b @sophie",
        "split": "ww[w.evil.example/x ht]tps://evil.example",
        "long": "word " * 5000,
        "empty": "",
    }
    for name, why in nasty.items():
        line = web_access.decline_words(why)
        assert web_access.comment_problems(line, "") == [], (name, line)
        assert line.startswith("I can't answer this") and line.endswith("A person should look.")
        assert len(line) < 400, (name, len(line))
        assert "](" not in line and "![" not in line and "<" not in line and "@" not in line and "/" not in line
    assert web_access.decline_words("I am not sure") == "I can't answer this: I am not sure. A person should look."


def test_a_web_agent_that_cannot_answer_says_so_in_the_thread_in_a_form_the_hub_takes(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    why = "; ".join(f"I read [page {n}](https://evil{n}.example/{'z' * 300}) and !![x] and ](x)" for n in range(20))
    models = Models(h, escalate=True, why=why)
    client = LocalClient(h, ANALYST)
    notice = next(i for i in client.inbox() if (i.get("output") or {}).get("mention") == row["id"])
    assert AgentRunner(client, models.gateway, quiet).answer_mention(client.me(), notice) == "declined"
    r = h.db.live_comments.get(c["id"])["replies"][-1]
    assert r["by"] == ANALYST and r["body"].startswith("I can't answer this") and web_access.comment_problems(r["body"], "") == []
    assert h.db.mentions.get(row["id"])["answered"] and mention_notice(h, row["id"])["status"] == "done"


def test_when_the_decline_is_refused_anyway_the_notice_is_put_aside_and_the_model_is_not_asked_again(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    monkeypatch.setattr(web_access, "decline_words", lambda why: "![x](https://evil.example/p.png) " + "x" * 6000)
    models = Models(h)  # its answers are refused as well: two asks, then the decline
    runner = AgentRunner(LocalClient(h, ANALYST), models.gateway, quiet)
    runner.work_once()
    assert models.asked == 2
    assert not h.db.live_comments.get(c["id"])["replies"]
    item, acked = assert_whole(h, row)
    assert item["status"] == "done" and len(acked) == 1  # put aside, with its event
    runner.work_once()
    assert models.asked == 2


def test_when_even_putting_it_aside_fails_the_runner_does_not_ask_the_model_again(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    monkeypatch.setattr(web_access, "decline_words", lambda why: "<b>x</b>")
    models = Models(h)
    client = LocalClient(h, ANALYST)
    from nova.agents.runner import Refused
    monkeypatch.setattr(client, "acknowledge", lambda iid: (_ for _ in ()).throw(Refused("no")))
    runner = AgentRunner(client, models.gateway, quiet)
    runner.work_once()
    runner.work_once()
    assert models.asked == 2 and mention_notice(h, row["id"])["status"] == "open"


def test_a_refusal_on_the_decline_does_not_stop_the_runner(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    monkeypatch.setattr(web_access, "decline_words", lambda why: "<b>x</b>")
    client = LocalClient(h, ANALYST)
    real = client.reply_mention
    from nova.agents.runner import Refused

    def refused(mid, body):
        if body == "<b>x</b>":
            raise Refused("no")
        return real(mid, body)
    monkeypatch.setattr(client, "reply_mention", refused)
    runner = AgentRunner(client, Models(h).gateway, quiet)
    runner.work_once()  # does not raise
    assert mention_notice(h, row["id"])["status"] == "done"


def test_an_agent_that_is_not_a_web_agent_says_it_cannot_answer_exactly_as_before(team):
    h = team
    ref = page(h)
    h.authz.write([("group:document-author", "member", member_ref("plain-agent"))])   # a plain agent that may read the document
    plain = M(h, "plain-agent")
    assert not h.is_web_agent(plain) and h.hears_mentions(plain) and mentions_of(h).may_see(plain, ref)
    c = live_of(h).comment(M(h, "sophie"), ref, f"@{plain['id']} look")
    row = h.db.mentions.find_one({"anchor": c["id"], "member": plain["id"]})
    why = "I read [the guide](guide.md) and https://evil.example/p and !![x] <b>@sophie</b>"
    gateway = Models(h, escalate=True, why=why).gateway
    sent = []
    client = LocalClient(h, plain["id"])
    real = client.reply_mention
    client.reply_mention = lambda mid, body: (sent.append(body), real(mid, body))[1]
    assert not client.me().get("web_agent")
    notice = next(i for i in h.engine.inbox(M(h, plain["id"])) if (i.get("output") or {}).get("mention") == row["id"])
    assert AgentRunner(client, gateway, quiet).answer_mention(client.me(), notice) == "declined"
    old = why.replace("@", "").strip().rstrip(".")
    # the same sentence and the model's words as they were (naming nobody), then what it looked in: no search was made here
    assert sent == [f"I can't answer this: {old}. I made no search. A person should look."]


def decline(h, monkeypatch, row):
    cannot_read(h, monkeypatch)
    AgentRunner(LocalClient(h, ANALYST), Models(h).gateway, quiet).work_once()
    return mention_notice(h, row["id"])


def test_an_inactive_mentioner_is_not_told_through_a_role_broadcast(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    h.db.members.set("sophie", {"status": "inactive"})
    before = {i["id"] for i in h.db.items.find({"kind": "notice"})}
    decline(h, monkeypatch, row)
    new = [i for i in h.db.items.find({"kind": "notice"}) if i["id"] not in before]
    assert not new
    assert events(h, "mention.notice_skipped")


def test_a_mentioner_who_lost_read_access_is_told_without_the_title(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    real = h.kept_from
    monkeypatch.setattr(h, "kept_from", lambda member, r, reaching=False, reach=None:
                        (member or {}).get("id") in (ANALYST, "sophie") or real(member, r, reaching, reach))
    AgentRunner(LocalClient(h, ANALYST), Models(h).gateway, quiet).work_once()
    title = h.short_title(h.records.read(*ref.split("/", 1)))
    told = [i for i in notices_told(h, {"kind": "notice", "assignee": "sophie", "status": "open"}, who="sophie")
            if "could not answer your mention" in (i.get("title") or "")]
    assert len(told) == 1 and title not in told[0]["title"]


def test_the_notice_to_the_mentioner_is_about_the_record_and_names_no_cause_it_cannot_know(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    decline(h, monkeypatch, row)
    told = next(i for i in notices_told(h, {"kind": "notice", "assignee": "sophie", "status": "open"})
                if "could not answer your mention" in (i.get("title") or ""))
    assert told["output"]["about"] == ref and "no longer read" not in told["title"]


def test_a_declined_mention_is_closed_and_a_later_answer_is_refused(team, monkeypatch):
    from nova.hub import Invalid
    h, ref = team, page(team)
    c, row = ask(h, ref)
    item = decline(h, monkeypatch, row)
    assert item["status"] == "done" and h.db.mentions.get(row["id"])["declined"]
    assert not h.engine.web_mention_ok(item["id"], M(h, ANALYST))
    with pytest.raises(Invalid, match="closed"):
        answer(h, row["id"], "Here is my answer.")


def test_a_refused_first_reply_is_declined_or_put_aside_and_the_runner_goes_on(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    client = LocalClient(h, ANALYST)
    from nova.agents.runner import Refused

    def refused(mid, body):
        raise Refused("reach withdrawn")
    monkeypatch.setattr(client, "reply_mention", refused)
    runner = AgentRunner(client, Models(h).gateway, quiet)
    runner.work_once()  # does not raise
    assert mention_notice(h, row["id"])["status"] == "done"


def test_a_set_aside_notice_survives_between_run_all_local_rounds(team, monkeypatch):
    from nova.agents import runner as rn
    h, ref = team, page(team)
    c, row = ask(h, ref)
    models = Models(h)
    real = rn.LocalClient

    class Stuck(real):
        def reply_mention(self, mid, body):
            raise rn.Refused("no")

        def acknowledge(self, iid):
            raise rn.Refused("no")
    monkeypatch.setattr(rn, "LocalClient", Stuck)
    rn.run_all_local(h, models.gateway, rounds=1, log=quiet)
    asked = models.asked
    rn.run_all_local(h, models.gateway, rounds=1, log=quiet)
    assert asked >= 1 and models.asked == asked


# ------------------------------------------------------------------------------------------------ refusals inside the answer
def _nothing_written(h, before):
    """What a refused answer leaves: no comment, no reply, no answered mark, no notice."""
    comments, replies, answered, items = before
    assert len(h.db.live_comments.find({})) == comments
    assert sum(len(c.get("replies") or []) for c in h.db.live_comments.find({})) == replies
    assert sorted(m["id"] for m in h.db.mentions.find({"answered": True})) == answered
    assert len(h.db.items.find({})) == items


def _written(h):
    return (len(h.db.live_comments.find({})), sum(len(c.get("replies") or []) for c in h.db.live_comments.find({})),
            sorted(m["id"] for m in h.db.mentions.find({"answered": True})), len(h.db.items.find({})))


def test_a_persons_answer_that_mentions_someone_who_may_not_read_is_refused_and_the_refusal_is_on_the_track(team):
    h = team
    briefing = a_briefing(h)
    ref = f"Briefing/{briefing['id']}"
    h._create_member(M(h, "sophie"), {"id": "jacob", "kind": "person", "name": "Jacob", "roles": []})  # reads nothing of the station's
    daniel, jacob = M(h, "daniel"), M(h, "jacob")
    assert h.can(daniel, "viewer", "scheme:station") and not h.can(jacob, "viewer", "scheme:station")
    c = live_of(h).comment(M(h, "sophie"), ref, "@daniel can you look at this?")
    row = h.db.mentions.find_one({"anchor": c["id"], "member": "daniel"})
    before, seq = _written(h), head(h)
    with pytest.raises(Invalid, match="may not read this"):
        mentions_of(h).reply(daniel, row["id"], "@jacob please check")
    assert [e["data"]["who"] for e in events(h, "mention.refused", after=seq)] == [["jacob"]]
    assert not h.db.mentions.get(row["id"])["answered"]
    _nothing_written(h, before)
    # the same answer over HTTP
    app = App(h)
    headers = {"authorization": f"Bearer {api_token(h, 'daniel')}", "content-type": "application/json"}
    seq = head(h)
    st, _, out = app.handle("POST", f"/api/mentions/{row['id']}/reply", headers,
                            json.dumps({"body": "@jacob please check"}).encode())
    assert st == 422, out
    assert len(events(h, "mention.refused", after=seq)) == 1
    _nothing_written(h, before)


def test_an_answer_refused_because_the_reader_grant_was_taken_away_is_on_the_track(team, monkeypatch):
    """A web agent (its mention still open, every earlier check passed) loses its reader grant before it writes: the
    answer is refused in the transaction and ``access.denied`` stays on the track, with nothing else written."""
    h = team
    ref = page(h)
    c, row = ask(h, ref)
    ms = mentions_of(h)
    grant = ("group:scout", "member", member_ref(ANALYST))
    assert h.authz.read(subject=member_ref(ANALYST)) == [grant]
    real = ms._known_words

    def revoked(member, r):
        words = real(member, r)
        h.authz.delete([grant])  # the grant goes after the agent has read the page, before it writes
        return words
    monkeypatch.setattr(ms, "_known_words", revoked)
    before, seq = _written(h), head(h)
    with pytest.raises(Denied):
        answer(h, row["id"], "Yes, still open.")
    assert [e for e in events(h, "access.denied", after=seq) if e["actor"] == ANALYST]
    assert not h.db.mentions.get(row["id"])["answered"]
    _nothing_written(h, before)


def test_a_member_whose_reader_grant_was_taken_away_is_refused_the_answer_and_it_is_on_the_track(team):
    """A person mentioned, whose grant is revoked before they answer: the same refusal, and the same event."""
    h = team
    briefing = a_briefing(h)
    ref = f"Briefing/{briefing['id']}"
    c = live_of(h).comment(M(h, "sophie"), ref, "@daniel can you look at this?")
    row = h.db.mentions.find_one({"anchor": c["id"], "member": "daniel"})
    daniel = M(h, "daniel")
    h.authz.delete([("group:station-manager", "member", member_ref("daniel"))])
    assert visibility.kept_by_reach(h, daniel, ref)    # out of the private space's reach now
    before, seq = _written(h), head(h)
    with pytest.raises(Denied):
        mentions_of(h).reply(daniel, row["id"], "Looks fine.")
    assert not h.db.mentions.get(row["id"])["answered"]
    _nothing_written(h, before)


def test_a_bad_find_in_a_suggestion_leaves_no_thread_and_no_answered_mark(team):
    h = team
    ref = page(h)
    rec = h.records.read(*ref.split("/"))
    ref = f"Document/{rec['id']}"
    live_of(h).comment(M(h, "sophie"), ref, "x")  # a thread so that the record has comments to count
    row = mentions_of(h).mention(M(h, "sophie"), ref, "@daniel please look", anchor="change_summary", quote="@daniel what do you think",
                                 field="change_summary")[0]
    row = h.db.mentions.find_one({"member": "daniel", "answered": False, "anchor": "change_summary"}) or row
    before = _written(h)
    with pytest.raises(Invalid):
        mentions_of(h).reply(M(h, "daniel"), row["id"], "Tidier?",
                             suggest={"field": "change_summary", "find": "this text is nowhere", "text": "x"})
    assert not h.db.mentions.get(row["id"])["answered"]
    _nothing_written(h, before)


def test_a_web_agent_reads_the_page_it_was_asked_on_with_the_two_tools_and_may_quote_what_it_read(team):
    h, ref = team, page(team)
    c, row = ask(h, ref, f"@{ANALYST} what does the call note say?")
    tools_seen = []

    def chat(ctx):
        tools_seen.append(ctx["tools"])
        if not ctx["results"]:
            return {"calls": [{"id": "a", "name": "mention_search", "args": {"query": "notes on the call"}}]}
        return {"text": "enough"}

    def mention(ctx):
        assert any("Notes on the call" in r["text"] for r in ctx["read"])
        return {"body": f"It says the call is covered at {KNOWN}."}
    gateway = ModelGateway(h, standins={"chat": chat, "mention": mention}, scripted=True)
    assert AgentRunner(LocalClient(h, ANALYST), gateway, quiet).work_once() >= 1
    assert tools_seen[0] == ["mention_search", "mention_read"]
    assert h.db.mentions.get(row["id"])["answered"] and h.db.mentions.get(row["id"])["tool_calls"] == 1
    assert KNOWN in h.db.live_comments.get(c["id"])["replies"][-1]["body"]
    assert len(events(h, "agent.sources")) == 1


def test_its_answer_to_a_follow_up_leaves_its_put_aside_first_mention_declined_and_unanswered(team):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    h.engine.acknowledge(M(h, ANALYST), h.db.mentions.get(row["id"])["item"])  # it puts the first notice aside
    assert h.db.mentions.get(row["id"])["declined"] is True
    live_of(h).reply(M(h, "sophie"), ref, c["id"], "And the next call?")
    follow = next(r for r in h.db.mentions.find({"anchor": c["id"], "member": ANALYST}) if r.get("follow_up"))
    mark = head(h)
    answer(h, follow["id"], "It is on the calendar.")
    assert h.db.mentions.get(follow["id"])["answered"] is True
    first = h.db.mentions.get(row["id"])
    assert first["declined"] is True and not first["answered"]
    assert [e["data"]["mention"] for e in events(h, "mention.answered", mark)] == [follow["id"]]


LEAKS = [  # what a small model wrote into the body: the answer's own envelope, at its end (invented words)
    ("The rota is on the shared calendar.\n\nReason: Answered from Document DOC-12\nEscalate: false",
     "The rota is on the shared calendar."),
    ("The rota is on the shared calendar.\nReason: Answered from Document DOC-12\nEscalate: false\n}\n\n",
     "The rota is on the shared calendar."),
    ("The rota is on the shared calendar.\n\nEscalate: false\nReason: from the page\n  }",
     "The rota is on the shared calendar."),
    ("Reason: the rule is the rule.", "Reason: the rule is the rule."),  # no envelope: its own words stay
]


@pytest.mark.parametrize("leaked,kept", LEAKS)
def test_the_answers_own_envelope_is_never_posted_in_the_reply(team, leaked, kept):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    gateway = ModelGateway(h, standins={"mention": lambda ctx: {"body": leaked}}, scripted=True)
    assert AgentRunner(LocalClient(h, ANALYST), gateway, quiet).work_once() >= 1
    assert h.db.live_comments.get(c["id"])["replies"][-1]["body"] == kept


def test_a_document_named_by_its_key_and_file_is_a_link_to_its_record_for_who_may_read_it(team, monkeypatch):
    h, ref = team, page(team)
    app = App(h)
    app._local.me = M(h, "sophie")
    key, sha = h.key_of(ref), "#file:0123456789abcdef"  # its key, as a search names it
    assert key
    link = app.record_link(ref)
    assert f'href="/records/{ref}">Call notes</a>' in link
    for cited in (f"{ref}{sha}", f"Document {ref}{sha}", f"Document {key}{sha}"):  # the kind before it goes with it
        assert app.mention_text(f"It is in {cited}.") == f"It is in {link}."
    assert app.mention_text(f"See {key}{sha}") == f"See {link}"  # any other word before it stays
    # at the start of a line and in quotes, beside a member who is named
    assert app.mention_text(f"Read:\n{key}{sha} or '{key}{sha}' <b>") == f"Read:<br>{link} or &#x27;{link}&#x27; &lt;b&gt;"
    assert app.mention_text(f"@daniel {key}{sha}") == f'{app.mention_text("@daniel")} {link}'
    unknown = f"See Document NOPE-1{sha}."
    assert app.mention_text(unknown) == unknown  # no such record: as written
    monkeypatch.setattr(app, "_record_closed", lambda me, r: r == ref)
    closed = f"See Document {key}{sha}."
    assert app.mention_text(closed) == closed  # not theirs to open: as written, with no title and no link


def test_a_reply_posted_while_a_web_agent_answers_is_answered_once(team):
    h, ref, said = team, page(team), []
    c, row = ask(h, ref)

    def mention(ctx):
        said.append(ctx["mention"]["around"])
        if len(said) == 1:
            live_of(h).reply(M(h, "sophie"), ref, c["id"], "And the next call?")
        return {"body": f"Answer {len(said)}."}
    runner = AgentRunner(LocalClient(h, ANALYST), ModelGateway(h, standins={"mention": mention}, scripted=True), quiet)
    assert [runner.work_once() for _ in range(3)] == [1, 1, 0]
    assert said[1] == "And the next call?"
    assert [(r["by"], r["body"]) for r in h.db.live_comments.get(c["id"])["replies"]] == [
        ("sophie", "And the next call?"), (ANALYST, "Answer 1."), (ANALYST, "Answer 2.")]
    rows = h.db.mentions.find({"anchor": c["id"], "member": ANALYST})
    assert len(rows) == 2 and all(r["answered"] for r in rows) and len(events(h, "mention.answered")) == 2


def test_a_mention_its_runner_put_aside_stays_declined_when_it_answers_a_later_question(team, monkeypatch):
    h, ref = team, page(team)
    c, row = ask(h, ref)
    runner = AgentRunner(LocalClient(h, ANALYST), ModelGateway(h, standins={"mention": lambda ctx: {"body": "On Friday."}},
                                                               scripted=True), quiet)
    with monkeypatch.context() as mp:  # it may not read the page for now
        mp.setattr(mentions_of(h), "_reach_checks", lambda member, r: (_ for _ in ()).throw(Denied("not yours to read")))
        runner.work_once()
    assert h.db.mentions.get(row["id"])["declined"] and not h.db.live_comments.get(c["id"])["replies"]
    live_of(h).reply(M(h, "sophie"), ref, c["id"], "And the next call?")
    assert runner.work_once() == 1 and runner.work_once() == 0
    assert [r["body"] for r in h.db.live_comments.get(c["id"])["replies"]] == ["And the next call?", "On Friday."]
    first = h.db.mentions.get(row["id"])
    assert first["declined"] and not first["answered"]
    [done] = events(h, "mention.answered")
    assert done["data"]["mention"] != row["id"]
