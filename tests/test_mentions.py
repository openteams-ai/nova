"""Mentions: people and agents named with @ in a record's text or comments, and an agent answering in the thread."""

import re

import pytest

from conftest import M, item_for, dms_org, make_doc
from nova.engine import act_record_comment
from nova.hub import Denied, Invalid, member_ref
from nova.live import Live
from nova.mentions import mentioned_ids, mentions_of
from nova.web.server import App, Redirect
from notes import everyone_writes, named

AGENT = "scribe-agent"


@pytest.fixture
def notes(hub):
    dms_org(hub)
    everyone_writes(hub)
    hub._live = Live(hub)
    return hub


def _let_read(hub, mid=AGENT):
    hub.authz.write([("group:document-author", "member", member_ref(mid))])


def _page(hub, title):
    rec = named(hub, title)
    return f"Note/{rec['id']}", rec


def _mention_item(hub, mid):
    return next(i for i in hub.engine.inbox(M(hub, mid)) if (i.get("output") or {}).get("mention"))


def test_mentioning_an_agent_puts_the_page_the_passage_and_the_thread_in_its_inbox(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, rec = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} is this still right?", quote="17:00", before="from ", after=" to")
    assert c["mentions"] == [AGENT]
    row = hub.db.mentions.find_one({"anchor": c["id"]})
    assert row["who"] == member_ref(AGENT) and row["kind"] == "agent" and row["by"] == "jo"
    item = _mention_item(hub, AGENT)
    assert item["record"] == ref and item["kind"] == "notice"
    ctx = hub.engine.context(M(hub, AGENT), item["id"])["context"]["mention"]
    assert ctx["record"]["body"] == rec["body"] and ctx["mention"]["quote"] == "17:00"
    assert ctx["thread"]["id"] == c["id"] and "is this still right" in ctx["thread"]["body"]
    assert hub.db.events.find_one({"action": "mention.created", "data.who": AGENT})
    # a person mentioned is told the same way (a notice), and nobody else is
    hub._live.comment(jo, ref, "Thanks @noor")
    assert _mention_item(hub, "noor")["record"] == ref
    assert not [i for i in hub.engine.inbox(M(hub, "sam")) if (i.get("output") or {}).get("mention")]


def test_an_agent_answers_in_the_thread_marked_as_an_agent(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} please check")
    item = _mention_item(hub, AGENT)
    after = hub._live.reply(M(hub, AGENT), ref, c["id"], "It is still right.")
    r = after["replies"][-1]
    assert r["by"] == AGENT and r["agent"] is True
    assert hub.engine.item(item["id"])["status"] == "done"
    assert hub.db.events.find_one({"action": "mention.answered", "data.anchor": c["id"]})


def test_an_agents_suggestion_changes_nothing_until_a_person_accepts_it(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    agent = M(hub, AGENT)
    ref, rec = _page(hub, "Backups")
    c = hub._live.comment(jo, ref, f"@{AGENT} tidy this?", quote="IT only")
    after = hub._live.suggest(agent, ref, c["id"], "body", "IT only", "the IT contractor only", "Clearer.")
    sug = after["replies"][-1]
    assert sug["agent"] and sug["suggestion"]["status"] == "open"
    assert hub.records.read("Note", rec["id"])["body"] == rec["body"]  # nothing changed yet
    with pytest.raises(Denied):  # an agent never accepts one, its own included
        hub._live.decide_suggestion(agent, ref, c["id"], sug["id"], True)
    hub._live.decide_suggestion(jo, ref, c["id"], sug["id"], True)
    now = hub.records.read("Note", rec["id"])["body"]
    assert "the IT contractor only" in now and "by IT only" not in now
    assert hub.record_history(jo, ref)[0]["comment"] == "Accepted a suggestion from Scribe agent"
    ev = hub.db.events.find_one({"action": "suggestion.accepted"})
    assert ev and ev["data"]["proposed_by"] == AGENT
    with pytest.raises(Invalid):
        hub._live.decide_suggestion(jo, ref, c["id"], sug["id"], False)
    other = hub._live.suggest(agent, ref, c["id"], "body", "every night", "every night at 02:00")["replies"][-1]
    hub._live.decide_suggestion(jo, ref, c["id"], other["id"], False)
    assert "02:00" not in hub.records.read("Note", rec["id"])["body"]
    assert hub.db.events.find_one({"action": "suggestion.rejected"})


def test_an_agent_that_may_not_read_the_page_is_not_mentioned(notes):
    hub, jo = notes, M(notes, "jo")
    ref, _ = _page(hub, "On-call guide")
    before = hub.db.live_comments.count({"ref": ref})
    with pytest.raises(Invalid) as exc:
        hub._live.comment(jo, ref, f"@{AGENT} what do you think?")
    assert "may not read this" in str(exc.value)
    assert hub.db.live_comments.count({"ref": ref}) == before
    assert not hub.engine.inbox(M(hub, AGENT)) or not [i for i in hub.engine.inbox(M(hub, AGENT))
                                                        if (i.get("output") or {}).get("mention")]
    assert hub.db.events.find_one({"action": "mention.refused"})
    cands = {c["id"]: c for c in mentions_of(hub).candidates(jo, ref)}
    assert cands[AGENT]["kind"] == "agent" and not cands[AGENT]["may_read"] and cands["noor"]["may_read"]


def _off(hub, *mids):
    for mid in mids:
        hub.set_status(M(hub, "rana"), mid, "disabled", "left the practice")
    return hub.track.head()["seq"]


def _left_out(hub, after):
    return [e["data"] for e in hub.db.events.find({"action": "mention.refused"}, sort="seq") if e["seq"] > after]


def test_a_member_who_is_switched_off_is_not_offered_and_one_named_by_hand_is_refused_in_words(notes):
    """Only an active member is told of a mention, so nobody else can be mentioned: they are not on the ``@`` list (the
    document editor asks the same one), and a comment or a reply with their ``@id`` typed by hand is refused, saying who, with
    nothing saved and the refusal on the track. Taking the name out is all it needs."""
    hub, jo = notes, M(notes, "jo")
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, "Who keeps this now, @liam?")
    assert c["mentions"] == ["liam"]   # active when it was written: it keeps its words, whatever becomes of them
    offered = lambda: {m["id"] for m in mentions_of(hub).candidates(jo, ref)}  # noqa: E731
    assert {"liam", "noor"} <= offered()
    seq = _off(hub, "liam")
    assert "liam" not in offered() and "noor" in offered()
    liam, comments = M(hub, "liam")["name"], hub.db.live_comments.count({"ref": ref})
    says = f"{liam} is no longer active here, so cannot be mentioned. Take the mention out."
    for write in (lambda t: hub._live.comment(jo, ref, t), lambda t: hub._live.reply(jo, ref, c["id"], t)):
        with pytest.raises(Invalid) as exc:
            write("@noor and @liam, please look")
        assert str(exc.value) == says
    assert hub.db.live_comments.count({"ref": ref}) == comments and hub.db.live_comments.get(c["id"])["replies"] == []
    assert not hub.db.mentions.find_one({"member": "noor"}) and _left_out(hub, seq) == [{"who": ["liam"], "inactive": ["liam"]}] * 2
    assert hub._live.comment(jo, ref, "@noor, please look")["mentions"] == ["noor"]
    assert hub.db.live_comments.get(c["id"])["body"] == "Who keeps this now, @liam?"


def test_each_reason_a_mention_is_refused_is_said_and_an_agents_name_in_an_agents_words_stays_a_word(notes):
    hub, jo = notes, M(notes, "jo")
    ref, _ = _page(hub, "On-call guide")
    _off(hub, "liam", "billing-agent")
    with pytest.raises(Invalid) as exc:   # the scribe may not read the page: another reason, said beside this one
        hub._live.comment(jo, ref, f"@{AGENT}, @liam and @billing-agent: is this right?")
    first, _, second = str(exc.value).partition("read it. ")
    assert "may not read this, so cannot be mentioned here" in first
    names = f'{M(hub, "liam")["name"]}, {M(hub, "billing-agent")["name"]}'
    assert second == f"{names} are no longer active here, so cannot be mentioned. Take the mentions out."
    _let_read(hub)
    said = hub._live.comment(M(hub, AGENT), ref, "The @billing-agent wrote this.")   # an agent brings in no agent, on or off
    assert said["mentions"] == []


def test_words_saved_for_several_people_or_with_a_move_are_kept_and_the_inactive_member_is_left_out_on_the_track(notes):
    """A record's text and a workflow's note of a person's move are not held up by a name in them: nobody is there to take it
    out. The words are kept, the others named are told, and who was left out is on the track."""
    hub, jo = notes, M(notes, "jo")
    ref, rec = _page(hub, "Onboarding")
    seq = _off(hub, "liam")
    lv = hub._live
    st = lv.join(jo, ref, "body")
    lv.submit(jo, ref, "body", "jo-m-000001", 0, [len(st["text"].encode("utf-16-le")) // 2, "\n\nAsk @liam or @noor."])
    lv.leave(jo, ref, "body")
    assert "Ask @liam or @noor." in hub.records.read("Note", rec["id"])["body"]
    assert [m["member"] for m in hub.db.mentions.find({"ref": ref})] == ["noor"]
    assert _left_out(hub, seq) == [{"who": ["liam"], "inactive": ["liam"], "field": "body"}]
    seq = hub.track.head()["seq"]
    done = act_record_comment(hub.engine, {"id": "run-1", "record": ref}, {}, {"by": "jo", "body": "Sent back: ask @liam or @noor."}, jo)
    note = hub.db.live_comments.get(done["comment"])
    assert note["body"] == "Sent back: ask @liam or @noor." and note["mentions"] == ["noor"]
    assert _left_out(hub, seq) == [{"who": ["liam"], "inactive": ["liam"], "field": ""}]


def test_a_name_written_in_the_page_text_is_a_mention_too(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, rec = _page(hub, "Onboarding")
    lv = hub._live
    st = lv.join(jo, ref, "body")
    n = len(st["text"].encode("utf-16-le")) // 2
    lv.submit(jo, ref, "body", "jo-m-000001", 0, [n, f"\n\nAsk @{AGENT} and @nobody-here."])
    lv.leave(jo, ref, "body")
    row = hub.db.mentions.find_one({"ref": ref, "member": AGENT})
    assert row and row["anchor"] == "field:body" and "Ask @" in row["quote"]
    assert mentioned_ids("mail a@b.ca, then @noor") == ["noor"]


def test_an_agent_never_approves_a_controlled_document(notes):
    hub = notes
    rana = M(hub, "rana")
    hub.authz.write([("group:document-controller", "member", member_ref(AGENT))])  # even holding the role
    assert "document-controller" in M(hub, AGENT)["roles"]
    from dmstree import office, MIME
    word = hub.add_file(rana, "Document", office("docx"), "Sharps.docx", MIME["docx"])   # a document is its file: no review of an empty page
    d = make_doc(hub, rana, {"title": "Sharps", "number": "SOP-090", "keeper": "rana", "file": word})
    hub.update_record(rana, f"Document/{d['id']}", {"status": "review"})
    run = next(r for r in hub.engine.runs(status="running") if r["workflow_id"] == "dms-document"
               and r["record"] == f"Document/{d['id']}")
    i = item_for(hub, run, "approve")
    ok, why = hub.engine.eligibility(M(hub, AGENT), hub.engine.item(i))
    assert not ok and "person" in why
    with pytest.raises(Denied):
        hub.engine.claim(M(hub, AGENT), i)


def test_a_records_work_tab_leaves_out_the_notice_that_tells_someone_they_were_mentioned(notes):
    """The notice is the mentioned person's own, in their inbox: not work about the page, for them or anyone."""
    hub, jo = notes, M(notes, "jo")
    ref, _ = _page(hub, "On-call guide")
    hub._live.comment(jo, ref, "Thanks @noor")
    assert _mention_item(hub, "noor")["record"] == ref
    assert any(r["workflow_id"] == "mention" for r in hub.engine.runs(mentions=ref))
    app, rtype, rid = App(hub, dev=False), *ref.split("/", 1)
    for who in ("jo", "noor"):
        page = str(app.page_record({"me": M(hub, who), "query": {"tab": "work"}, "path": "/records/" + ref}, rtype, rid))
        assert "You were mentioned" not in page


def test_a_mentions_notice_leads_to_the_comment_and_links_only_workflows_that_have_a_page(notes):
    hub, jo, noor = notes, M(notes, "jo"), M(notes, "noor")
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, "Thanks @noor")
    item = _mention_item(hub, "noor")
    app = App(hub, dev=False)
    at = f"/records/{ref}#{c['id']}"
    page = str(app.page_item({"me": noor, "query": {}, "path": f"/items/{item['id']}"}, item["id"]))
    assert page.count(f'href="{at}"') == 3 and "tab=work" not in page   # above the title, beside "Mentioned in" and "Work"
    linked = re.findall(r'href="/workflows/([\w-]+)"', page)
    assert linked and '<a href="/workflows/comment">Comment</a> · Told' in page
    assert f'<dt>Mentioned in</dt><dd><a href="{at}">a comment</a></dd>' in page
    for wid in linked:
        assert app.page_workflow({"me": noor, "query": {}, "path": f"/workflows/{wid}"}, wid)
    with pytest.raises(Redirect) as gone:   # the run's own address
        app.page_run({"me": noor, "query": {}, "path": "/"}, item["run_id"])
    assert gone.value.to == at


def test_a_notice_made_in_no_comment_leads_to_the_record(notes):
    hub, noor = notes, M(notes, "noor")
    ref, _ = _page(hub, "On-call guide")
    mentions_of(hub).mention(M(hub, "jo"), ref, "Ask @noor.", anchor="body", field="body")
    app, item = App(hub, dev=False), _mention_item(hub, "noor")
    assert app.run_href(item["run_id"]) == f"/records/{ref}"
    page = str(app.page_item({"me": noor, "query": {}, "path": f"/items/{item['id']}"}, item["id"]))
    assert f'<dt>Mentioned in</dt><dd><a href="/records/{ref}">its text</a></dd>' in page
    hub.following.follow(noor, ref)
    hub._live.comment(M(hub, "jo"), ref, "It moved.")
    run = next(r for r in hub.engine.runs(record=ref) if r["workflow_id"] == "follow-notice")
    assert App(hub, dev=False).run_href(run) == f"/records/{ref}"


def test_the_at_list_puts_those_whose_name_starts_with_the_letters_first(notes):
    """``@han`` lists Hannah (her first name starts with it) before Ethan (it is inside his): Enter picks the
    first, so it is Hannah. A last name or an id that starts with it ranks as high; a word inside a name or an id
    next; letters elsewhere last. What is offered stays the same: only the order changes."""
    from nova.mentions import match_rank
    hub, rana = notes, M(notes, "rana")
    for mid, name in (("ethan", "Ethan Clarke"), ("hannah", "Hannah Ward"), ("dr-hanley", "Owen Price"),
                      ("mhan", "Mara Hanson-Lee")):
        hub.add_member(rana, {"id": mid, "kind": "person", "name": name, "roles": ["document-author"]})
    ref, _ = _page(hub, "On-call guide")
    got = [c["id"] for c in mentions_of(hub).candidates(M(hub, "jo"), ref, "han")]
    assert got.index("hannah") < got.index("mhan") < got.index("ethan")  # first name, last name; inside a name last
    assert got.index("dr-hanley") < got.index("ethan")  # a word of the id
    assert set(got) >= {"ethan", "hannah", "dr-hanley", "mhan"}
    assert match_rank("han", "Hannah Ward", "hannah") == 0 and match_rank("war", "Hannah Ward", "hannah") == 0
    assert match_rank("han", "Owen Price", "dr-hanley") == 1 and match_rank("mar", "Anne Marie Roy", "anne") == 1
    assert match_rank("han", "Ethan Clarke", "ethan") == 2 and match_rank("", "Ethan Clarke", "ethan") == 0


# ------------------------------------------------------------------------------------------------ follow-ups in a thread
OTHER = "checker-agent"


def _second_agent(hub):
    hub._create_member(M(hub, "rana"), {"id": OTHER, "kind": "agent", "name": "Checker agent", "sponsor": "rana",
                                          "roles": [], "profile": {"max_risk": "low", "skills": []}})
    _let_read(hub, OTHER)


def _rows(hub, mid, anchor):
    return hub.db.mentions.find({"member": mid, "anchor": anchor})


def _answered_thread(hub, text=f"@{AGENT} please check"):
    """A person's comment that brings the agent in, and the agent's answer (its notice is done)."""
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(M(hub, "jo"), ref, text)
    hub._live.reply(M(hub, AGENT), ref, c["id"], "It is still right.")
    return ref, c


def test_a_reply_without_an_at_reaches_the_agent_that_answered_in_the_thread_once(notes):
    hub, jo = notes, M(notes, "jo")
    ref, c = _answered_thread(hub)
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    rows = _rows(hub, AGENT, c["id"])
    assert len(rows) == 2 and sum(1 for r in rows if not r["answered"]) == 1
    assert not [i for i in hub.engine.inbox(M(hub, "noor")) if (i.get("output") or {}).get("mention")]


def test_a_second_reply_before_the_agent_answers_adds_no_second_notice(notes):
    hub, jo = notes, M(notes, "jo")
    ref, c = _answered_thread(hub)
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    hub._live.reply(jo, ref, c["id"], "Also the holidays?")
    assert len(_rows(hub, AGENT, c["id"])) == 2


def test_a_reply_that_names_a_person_tells_only_that_person(notes):
    hub, jo = notes, M(notes, "jo")
    ref, c = _answered_thread(hub)
    hub._live.reply(jo, ref, c["id"], "@noor can you check the weekend rota?")
    assert len(_rows(hub, AGENT, c["id"])) == 1  # only the first, answered, notice
    assert len(_rows(hub, "noor", c["id"])) == 1


def test_an_agents_reply_reaches_no_other_agent_in_the_thread(notes):
    hub, jo = notes, M(notes, "jo")
    _second_agent(hub)
    ref, c = _answered_thread(hub, f"@{AGENT} and @{OTHER} please check")
    hub._live.reply(M(hub, OTHER), ref, c["id"], "Looks fine to me.")
    hub._live.reply(M(hub, AGENT), ref, c["id"], f"Agreed, @{OTHER}.")
    assert len(_rows(hub, OTHER, c["id"])) == 1 and not [r for r in _rows(hub, OTHER, c["id"]) if r.get("follow_up")]
    assert len(_rows(hub, AGENT, c["id"])) == 1


def test_a_web_agent_not_let_comment_is_not_told_of_a_follow_up(notes):
    hub, jo = notes, M(notes, "jo")
    ref, c = _answered_thread(hub)
    hub.pack.internet = {"agents": [AGENT], "comments": []}  # it has since been made a web agent, not let comment
    assert not hub.web_comments(M(hub, AGENT))
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    assert len(_rows(hub, AGENT, c["id"])) == 1
    hub.pack.internet = {"agents": [AGENT], "comments": [AGENT]}  # let comment: it is told
    hub._live.reply(jo, ref, c["id"], "And the holidays?")
    assert len(_rows(hub, AGENT, c["id"])) == 2


def test_an_agent_that_lost_read_access_is_not_told_and_the_refusal_is_on_the_track(notes):
    hub, jo = notes, M(notes, "jo")
    ref, c = _answered_thread(hub)
    hub.authz.delete([("group:document-author", "member", member_ref(AGENT))])
    before = hub.track.head()["seq"]
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    assert len(_rows(hub, AGENT, c["id"])) == 1
    ev = [e for e in hub.db.events.find({"action": "mention.refused"}, sort="seq") if e["seq"] > before]
    assert ev and ev[-1]["data"]["who"] == [AGENT] and ev[-1]["data"]["follow_up"] is True


def test_a_follow_up_notice_says_who_replied_and_carries_the_follow_up_fields(notes):
    hub, jo = notes, M(notes, "jo")
    ref, c = _answered_thread(hub)
    after = hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    row = next(r for r in _rows(hub, AGENT, c["id"]) if r.get("follow_up"))
    assert row["follow_up"] is True and row["around"] == "And the weekend rota?"
    assert row["source"] == after["replies"][-1]["id"] and row["by"] == "jo" and row["anchor"] == c["id"]
    item = hub.engine.item_told(M(hub, AGENT), hub.db.items.get(row["item"]))
    assert item["title"] == f"{jo['name']} replied in a thread you are in on “{hub.short_title(hub.records.read(*ref.split('/', 1)))}”"
    assert hub.db.events.find_one({"action": "mention.created", "data.mention": row["id"]})["data"]["follow_up"] is True
    first = next(r for r in _rows(hub, AGENT, c["id"]) if not r.get("follow_up"))
    assert "follow_up" not in first


def _agent_notice(hub, mid, anchor):
    return hub.db.items.get(next(r for r in _rows(hub, mid, anchor))["item"])


def test_a_notice_acknowledged_without_an_answer_does_not_silence_the_agent_in_the_thread(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} please check")
    hub.engine.acknowledge(M(hub, AGENT), _agent_notice(hub, AGENT, c["id"])["id"])
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    rows = _rows(hub, AGENT, c["id"])
    assert len(rows) == 2 and sum(1 for r in rows if r.get("follow_up")) == 1


def test_a_notice_a_web_agent_put_aside_does_not_silence_it_in_the_thread(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    hub.pack.internet = {"agents": [AGENT], "comments": [AGENT]}
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} please check")
    hub.engine.acknowledge(M(hub, AGENT), _agent_notice(hub, AGENT, c["id"])["id"])
    assert next(iter(_rows(hub, AGENT, c["id"])))["declined"] is True
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    assert sum(1 for r in _rows(hub, AGENT, c["id"]) if r.get("follow_up")) == 1
    hub.authz.delete([("group:document-author", "member", member_ref(AGENT))])  # access gone: the refusal path applies
    hub._live.reply(jo, ref, c["id"], "And the holidays?")
    assert sum(1 for r in _rows(hub, AGENT, c["id"]) if r.get("follow_up")) == 1


def test_an_agent_that_started_the_thread_gets_a_follow_up(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(M(hub, AGENT), ref, "I checked the rota.")  # started by the agent, naming no one
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    assert [r.get("follow_up") for r in _rows(hub, AGENT, c["id"])] == [True]


def test_an_agent_that_replied_without_being_mentioned_gets_a_follow_up(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, "Is the rota right?")
    hub._live.reply(M(hub, AGENT), ref, c["id"], "Yes.")
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    assert [r.get("follow_up") for r in _rows(hub, AGENT, c["id"])] == [True]


def test_a_person_in_the_thread_gets_no_follow_up_row(notes):
    hub, jo = notes, M(notes, "jo")
    ref, c = _answered_thread(hub, f"@{AGENT} and @noor please check")
    hub.engine.acknowledge(M(hub, "noor"), _agent_notice(hub, "noor", c["id"])["id"])  # her notice is closed: nothing else bars her
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    assert len(_rows(hub, "noor", c["id"])) == 1 and not [r for r in _rows(hub, "noor", c["id"]) if r.get("follow_up")]


def test_a_notice_the_agent_has_claimed_is_still_open_so_a_reply_adds_no_second_notice(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} please check")
    notice = _agent_notice(hub, AGENT, c["id"])
    hub.db.items.set(notice["id"], {"status": "claimed", "claimed_by": AGENT})  # as the runner has it mid-answer
    assert hub.db.items.get(notice["id"])["status"] == "claimed"
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    assert len(_rows(hub, AGENT, c["id"])) == 1


def _answering(hub, during=None, body="Yes, it is right."):
    """One round of the agent with a scripted model; ``during`` runs between the agent being given the thread and its answer."""
    from conftest import quiet
    from nova.agents.runner import AgentRunner, LocalClient
    from nova.models import ModelGateway

    def mention(ctx):
        if during:
            during()
        return {"body": body}
    return AgentRunner(LocalClient(hub, AGENT), ModelGateway(hub, standins={"mention": mention}, scripted=True), quiet).work_once()


def _open_notices(hub, anchor):
    return [r for r in _rows(hub, AGENT, anchor) if hub.db.items.get(r["item"])["status"] in ("open", "claimed")]


def test_a_reply_posted_while_the_agent_answers_is_told_to_it_again_and_answered_next_round(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} is this still right?")
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")  # a notice is open: no second one
    assert len(_rows(hub, AGENT, c["id"])) == 1
    _answering(hub, during=lambda: hub._live.reply(jo, ref, c["id"], "Also, who covers Friday?"))
    left = _open_notices(hub, c["id"])
    assert len(left) == 1 and left[0]["follow_up"] and "Friday" in left[0]["around"]
    assert [r["body"] for r in hub.db.live_comments.get(c["id"])["replies"]][-2:] == ["Also, who covers Friday?", "Yes, it is right."]
    assert _answering(hub, body="Dana does.") == 1  # the second round answers it
    assert not _open_notices(hub, c["id"])
    assert hub.db.live_comments.get(c["id"])["replies"][-1]["body"] == "Dana does."


def test_nothing_is_told_again_when_nothing_new_came_in_or_only_a_colleague_was_named(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} is this still right?")
    _answering(hub)  # its own reply is not a person's: nothing to answer again
    assert not _open_notices(hub, c["id"]) and len(_rows(hub, AGENT, c["id"])) == 1
    hub._live.reply(jo, ref, c["id"], "And the weekend rota?")
    _answering(hub, during=lambda: hub._live.reply(jo, ref, c["id"], "@noor can you check?"))  # for a colleague, not for it
    assert not _open_notices(hub, c["id"])


def test_an_at_posted_while_the_agent_answers_stays_open_and_is_answered_once(notes):
    hub, jo = notes, M(notes, "jo")
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} is this still right?")

    def two_more():  # one that names it and one that names nobody: the open notice covers both
        hub._live.reply(jo, ref, c["id"], f"@{AGENT} and who covers Friday?")
        hub._live.reply(jo, ref, c["id"], "And Saturday?")
    _answering(hub, during=two_more)
    [left] = _open_notices(hub, c["id"])  # what it had not read when it answered is not answered
    assert "Friday" in left["around"] and not left.get("follow_up") and not left["answered"]
    assert len(_rows(hub, AGENT, c["id"])) == 2
    assert _answering(hub, body="Dana does, both days.") == 1
    assert not _open_notices(hub, c["id"]) and hub.db.mentions.get(left["id"])["answered"]
    assert _answering(hub, body="Again?") == 0
    assert [r["body"] for r in hub.db.live_comments.get(c["id"])["replies"] if r["by"] == AGENT] == ["Yes, it is right.", "Dana does, both days."]


def test_the_mention_an_agent_answers_is_closed_though_it_never_asked_for_the_thread(notes):
    """A remote agent may answer a mention by its id without asking what it is given: that one is answered all the same, and
    the first, whose thread it was given before the second came in, too."""
    hub, jo, agent = notes, M(notes, "jo"), M(notes, AGENT)
    _let_read(hub)
    ref, _ = _page(hub, "On-call guide")
    c = hub._live.comment(jo, ref, f"@{AGENT} is this still right?")
    hub.engine.context(agent, _agent_notice(hub, AGENT, c["id"])["id"])
    hub._live.reply(jo, ref, c["id"], f"@{AGENT} and who covers Friday?")
    second = next(r for r in _rows(hub, AGENT, c["id"]) if "Friday" in r["around"])
    mentions_of(hub).reply(agent, second["id"], "Dana does.")
    assert not _open_notices(hub, c["id"]) and all(r["answered"] for r in _rows(hub, AGENT, c["id"]))
