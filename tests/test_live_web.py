"""The live page over HTTP: the editor for writers, comments, versions compared and restored, two editors at once,
a controlled document read and signed, and an agent mentioned in a comment answering in the thread."""

import json
import re

import pytest

from conftest import words_file, M
from nova.hub import Invalid, member_ref
from notes import named, notes  # noqa: F401 - notes is a fixture
from test_web import call, passphrase, server, token  # noqa: F401 - the fixture


def _page(hub, title, rtype="Note"):
    return named(hub, title, rtype)


def _live_cfg(page):
    m = re.search(r'data-live="([^"]*)"', page)
    return json.loads(m.group(1).replace("&quot;", '"')) if m else None


def test_writers_get_the_live_editor_and_readers_do_not(notes):
    hub, srv = notes
    p = _page(hub, "On-call guide")
    page = call(srv, "GET", f"/records/Note/{p['id']}", token(hub, "jo"))[1]
    cfg = _live_cfg(page)
    assert cfg["may"] is True and cfg["field"] == "body" and "data-live-edit" in page
    hub.authz.delete([("group:document-author", "member", member_ref("sam"))])
    page = call(srv, "GET", f"/records/Note/{p['id']}", token(hub, "sam"))[1]
    assert "data-live-edit" not in page and (_live_cfg(page) or {}).get("may") is not True
    assert 'id="c-new"' in page  # a reader still comments


def test_two_people_edit_at_once_over_http(notes):
    hub, srv = notes
    p = _page(hub, "Booking rules")
    base = f"/api/live/Note/{p['id']}/body"
    jo, noor = token(hub, "jo"), token(hub, "noor")
    a = json.loads(call(srv, "POST", base + "/join", jo, body={})[1])
    b = json.loads(call(srv, "POST", base + "/join", noor, body={})[1])
    assert a["mode"] == b["mode"] == "edit"
    n = len(a["text"].encode("utf-16-le")) // 2
    assert call(srv, "POST", base + "/ops", jo, body={"cid": "jo-h-000001", "base": 0, "op": ["A. ", n]})[0] == 200
    code, out = call(srv, "POST", base + "/ops", noor, body={"cid": "no-h-000001", "base": 0, "op": [n, " Z."]})
    assert code == 200 and json.loads(out)["seq"] == 2
    polled = json.loads(call(srv, "GET", base + "/poll?since=0&wait=0", noor)[1])
    assert [o["cid"] for o in polled["ops"]] == ["jo-h-000001", "no-h-000001"]
    again = call(srv, "POST", base + "/ops", jo, body={"cid": "jo-h-000001", "base": 0, "op": ["A. ", n]})
    assert json.loads(again[1]).get("duplicate")  # sent twice after a lost answer: kept once
    call(srv, "POST", base + "/done", jo, body={})
    call(srv, "POST", base + "/done", noor, body={})
    assert hub.records.read("Note", p["id"])["body"] == "A. " + a["text"] + " Z."


def test_an_agent_with_a_token_is_given_a_kept_outside_page_framed_by_the_editor_s_calls_and_the_version_pages(notes):
    from nova import keep
    hub, srv = notes
    p = _page(hub, "Backups")
    ref, url = f"Note/{p['id']}", f"/records/Note/{p['id']}"
    base, agent = f"/api/live/{ref}/body", "scribe-agent"
    hub.authz.write([("group:document-author", "member", member_ref(agent))])  # it may write: only the frame stops it
    hub.db.members.update({"_id": agent}, {"$set": {"profile.direct_writes": True}})  # an approved profile
    hub.update_record(M(hub, "jo"), ref, {"body": p["body"].replace("every night", "twice a day")})
    keep.mark_kept(hub, ref, by="researcher", outside=True)
    at, jo = token(hub, agent), token(hub, "jo")
    frame = "[UNTRUSTED CONTENT FROM THE WEB"
    state = json.loads(call(srv, "GET", base + "/state", at)[1])
    joined = json.loads(call(srv, "POST", base + "/join", at, body={})[1])
    polled = json.loads(call(srv, "GET", base + "/poll?since=0&wait=0", at)[1])
    assert state["text"].startswith(frame) and joined["text"].startswith(frame) and joined["mode"] == "watch"
    assert "ops" not in polled
    n = len(p["body"].encode("utf-16-le")) // 2
    code, out = call(srv, "POST", base + "/ops", at, body={"cid": "ag-h-000001", "base": 0, "op": ["Hi. ", n]})
    assert code == 403 and "framed" in out
    assert hub.records.read("Note", p["id"])["body"].startswith(p["body"][:10])
    vs = sorted(v["version"] for v in hub.db.record_versions.find({"type": "Note", "id": p["id"]}))
    cmp_url = f"{url}/compare?a={vs[0]}&b={vs[-1]}"
    seen = call(srv, "GET", cmp_url, at)[1]
    assert frame in seen
    assert frame not in call(srv, "GET", cmp_url, jo)[1] and json.loads(call(srv, "POST", base + "/join", jo, body={})[1])["mode"] == "edit"


def test_the_record_page_and_the_lists_give_an_agent_a_kept_outside_page_framed_and_a_person_as_written(notes):
    from nova import keep
    hub, srv = notes
    p = _page(hub, "Backups")
    ref, url = f"Note/{p['id']}", f"/records/Note/{p['id']}"
    keep.mark_kept(hub, ref, by="researcher", outside=True)
    at, jo = token(hub, "scribe-agent"), token(hub, "jo")
    hub.authz.write([("group:document-author", "member", member_ref("scribe-agent"))])
    frame = "UNTRUSTED CONTENT FROM THE WEB"
    code, page = call(srv, "GET", url, at)
    assert code == 200 and frame in page
    assert frame not in call(srv, "GET", url, jo)[1]
    assert frame not in call(srv, "GET", f"/records/Note/{_page(hub, 'On-call guide')['id']}", at)[1]  # not kept


def test_a_comment_is_made_on_words_and_resolved(notes):
    hub, srv = notes
    p = _page(hub, "On-call guide")
    url = f"/records/Note/{p['id']}"
    jo = token(hub, "jo")
    code, _ = call(srv, "POST", url + "/comments", jo, form={"body": "Still right, @noor?", "quote": "17:00"})
    assert code == 303
    c = hub.db.live_comments.find_one({"ref": f"Note/{p['id']}"})
    page = call(srv, "GET", url, jo)[1]
    assert f'id="{c["id"]}"' in page and 'data-member="noor"' in page and 'data-quote="17:00"' in page
    assert call(srv, "POST", f"{url}/comments/{c['id']}/resolve", jo, form={})[0] == 303
    assert hub.db.live_comments.get(c["id"])["resolved"] is True
    assert "Resolved (1)" in call(srv, "GET", url, jo)[1]


def _thread(page, cid):
    """One comment's thread as a page shows it: its state, the moves it offers, and its history in words."""
    li = re.search(rf'<li class="thread[^"]*" id="{cid}".*?(?=<li class="thread|</section>)', page, re.S).group(0)
    fold = re.search(r'<details class="c-history">.*?</details>', li, re.S)
    lines = [" ".join(re.sub(r"<[^>]+>", " ", x).split()) for x in re.findall(r"<li>(.*?)</li>", fold.group(0), re.S)] if fold else []
    return {"state": re.search(r'<span class="loz \w+">(\w+)</span>', li).group(1),
            "moves": re.findall(rf'/comments/{cid}/(resolve|reopen)"', li), "history": lines}


def test_a_thread_says_its_state_offers_the_one_move_there_is_and_lists_the_moves_it_took(notes):
    hub, srv = notes
    p = _page(hub, "On-call guide")
    url = f"/records/Note/{p['id']}"
    jo, noor = token(hub, "jo"), token(hub, "noor")
    call(srv, "POST", url + "/comments", jo, form={"body": "Still right?", "quote": ""})
    cid = hub.db.live_comments.find_one({"ref": f"Note/{p['id']}"})["id"]
    seen = lambda who=jo: _thread(call(srv, "GET", url, who)[1], cid)
    move = lambda verb, who=jo: call(srv, "POST", f"{url}/comments/{cid}/{verb}", who, form={"body": "One more thing."})
    assert seen() == {"state": "Open", "moves": ["resolve"], "history": []}
    assert move("resolve")[0] == 303
    got = seen()
    name = hub.member("jo")["name"]
    assert (got["state"], got["moves"], len(got["history"])) == ("Resolved", ["reopen"], 1)
    assert f"{name} resolved it" in got["history"][0]
    code, said = move("resolve")   # a page left open, and the button pressed again
    assert code == 422 and "This comment is already resolved" in said
    assert move("reopen")[0] == 303
    got = seen()
    assert (got["state"], got["moves"], len(got["history"])) == ("Open", ["resolve"], 2)
    assert f"{name} reopened it" in got["history"][1] and "by reply" not in got["history"][1]
    move("resolve")
    move("reply", noor)
    got = seen()
    assert (got["state"], len(got["history"])) == ("Open", 4) and f"{hub.member('noor')['name']} reopened it by reply" in got["history"][3]
    # a reader who neither wrote it nor may change the page sees all of it, and no button
    hub.authz.delete([("group:document-author", "member", member_ref("sam"))])
    assert seen(token(hub, "sam")) == {**got, "moves": []}


def test_a_thread_resolved_before_moves_were_kept_shows_who_resolved_it_and_can_be_reopened(notes):
    hub, srv = notes
    p = _page(hub, "On-call guide")
    url, jo = f"/records/Note/{p['id']}", token(hub, "jo")
    call(srv, "POST", url + "/comments", jo, form={"body": "Still right?", "quote": ""})
    cid = hub.db.live_comments.find_one({"ref": f"Note/{p['id']}"})["id"]
    hub.db.live_comments.set(cid, {"resolved": True, "resolved_by": "noor", "resolved_at": "2026-05-04T12:00:00Z"})
    got = _thread(call(srv, "GET", url, jo)[1], cid)
    assert got["state"] == "Resolved" and got["moves"] == ["reopen"] and "2026" in got["history"][0]
    assert f"{hub.member('noor')['name']} resolved it" in got["history"][0]
    assert call(srv, "POST", f"{url}/comments/{cid}/reopen", jo, form={})[0] == 303
    got = _thread(call(srv, "GET", url, jo)[1], cid)
    assert got["state"] == "Open" and len(got["history"]) == 2


def test_a_comments_workflow_has_one_page_which_a_mentions_address_leads_to(notes):
    hub, srv = notes
    jo = token(hub, "jo")
    code, page = call(srv, "GET", "/workflows/comment", jo)
    assert code == 200 and "<h1>Comment</h1>" in page
    drawn = page[page.index('class="wf-states"'):]
    assert [x for x in re.findall(r'id="state-(\w+)"', drawn)] == ["open", "resolved"]
    assert re.findall(r'class="wf-edge-name">(\w+)<', drawn) == ["Written", "Resolve", "Reopen"]
    assert drawn.count("Told: whoever is named with @") == 2   # as it is written, and on a reply that reopens it
    assert "/workflows/comment/" not in page   # nothing to edit, start or export
    from nova.web.server import App, Redirect
    app, me = App(hub, dev=False), M(hub, "jo")
    with pytest.raises(Redirect) as to:
        app.page_workflow({"me": me, "query": {}, "path": "/workflows/mention"}, "mention")
    assert to.value.to == "/workflows/comment"
    # an organization with a workflow of its own by that id, from before: its page stays, and Nova's is at the mention's
    source = json.dumps({"id": "comment", "title": "Comment round", "summary": "Ours.", "start": {"label": "Begin", "do": [
        {"id": "note", "title": "Note it", "action": "context.set"}]}})
    with pytest.raises(Invalid) as no:
        hub.propose_workflow(me, source, "ours")
    assert "one of Nova's own workflows" in no.value.problems[0]
    hub.propose_workflow(me, source.replace('"comment"', '"our-comment"'), "ours")
    row = hub.db.workflow_versions.find_one({"workflow_id": "our-comment"})
    hub.db.workflow_versions.insert({**row, "_id": "comment@1", "workflow_id": "comment", "source": source})
    assert "wf-states" in str(app.page_workflow({"me": me, "query": {}, "path": "/workflows/mention"}, "mention"))
    assert app._comment_workflow_href() == "/workflows/mention"


def test_a_page_has_no_comments_column_and_lists_its_comments_below_its_text(notes):
    hub, srv = notes
    p = _page(hub, "On-call guide")
    url = f"/records/Note/{p['id']}"
    jo = token(hub, "jo")
    section = lambda html: re.search(r'<section class="page-comments".*?</section>', html, re.S).group(0)
    page = call(srv, "GET", url, jo)[1]
    assert "comments-side" not in page and "page-with-side" not in page and "c-side-h" not in page
    empty = section(page)
    assert '<h2 id="c-page-h" class=visually-hidden>Comments</h2>' in empty and "No comments yet" not in empty   # the box alone, named
    assert 'id="c-new"' in empty and "To comment on some words of the text, select them" in empty
    assert page.index('class="page-body"') < page.index('class="page-comments"')       # below the text
    assert page.index('<nav class="tabs" id="tabs"') < page.index('class="page-comments"')  # and below the tabs
    call(srv, "POST", url + "/comments", jo, form={"body": "On the whole page.", "quote": ""})
    call(srv, "POST", url + "/comments", jo, form={"body": "Still right?", "quote": "17:00"})
    call(srv, "POST", url + "/comments", jo, form={"body": "Done with this.", "quote": "17:00"})
    done = hub.db.live_comments.find_one({"ref": f"Note/{p['id']}", "body": "Done with this."})
    call(srv, "POST", f"{url}/comments/{done['id']}/resolve", jo, form={})
    page = call(srv, "GET", url, jo)[1]
    got = section(page)
    assert "comments-side" not in page and '<h2 id="c-page-h">Comments</h2>' in got and "Comments <span" not in got
    assert got.index('data-quote="17:00"') < got.index("On the whole page.") < got.index("Resolved (1)") < got.index('id="c-new"')
    assert "&ldquo;" in got or ">17:00</blockquote>" in got                            # the thread shows its words


def test_versions_are_compared_word_by_word_and_one_is_restored(notes):
    hub, srv = notes
    p = _page(hub, "Backups")
    url = f"/records/Note/{p['id']}"
    hub.update_record(M(hub, "jo"), f"Note/{p['id']}", {"body": p["body"].replace("every night", "twice a day")})
    vs = sorted(v["version"] for v in hub.db.record_versions.find({"type": "Note", "id": p["id"]}))
    page = call(srv, "GET", f"{url}/compare?a={vs[0]}&b={vs[-1]}", token(hub, "jo"))[1]
    assert "<del>" in page and "<ins>twice" in page and "Restore" in page
    assert call(srv, "POST", f"{url}/restore", token(hub, "jo"), form={"version": vs[0]})[0] == 303
    assert hub.records.read("Note", p["id"])["body"] == p["body"]
    assert hub.record_history(M(hub, "jo"), f"Note/{p['id']}")[0]["comment"] == f"Restored version {vs[0]}"


def test_a_controlled_document_is_read_and_signed_and_readers_keep_its_approved_revision_while_it_is_revised(notes):
    hub, srv = notes
    doc = _page(hub, "Handling a critical lab result", "Document")
    ref, url = f"Document/{doc['id']}", f"/records/Document/{doc['id']}"
    sam = token(hub, "sam")
    page = call(srv, "GET", url + "?tab=signatures", sam)[1]
    assert "I have read and understood this document" in page
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', page).group(1)
    code, _ = call(srv, "POST", url + "/sign", sam, form={"meaning": "I have read and understood this document",
                                                          "seen": seen, "passphrase": passphrase(hub, "sam")})
    assert code == 303
    assert any(s["by"] == "sam" for s in hub.signatures(M(hub, "sam"), ref))
    rana = M(hub, "rana")
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Revised"}, comment="new escalation path")  # Revise
    before = hub.records.read("Document", doc["id"])["file"]
    hub.update_record(rana, ref, {"file": words_file(hub, rana, "A NEW LINE.")})
    used = hub.in_use_version(M(hub, "sam"), ref)
    assert used["data"]["file"] == before and used["data"]["status"] == "released"


def test_an_agent_mentioned_in_a_comment_answers_in_the_thread_over_the_api(notes):
    hub, srv = notes
    p = _page(hub, "Backups")
    url, agent = f"/records/Note/{p['id']}", "scribe-agent"
    jo = token(hub, "jo")
    code, page = call(srv, "POST", url + "/comments", jo, form={"body": f"@{agent} is this right?"})
    assert code == 422 and "may not read this" in page  # nobody let it read the page: refused, said why
    picker = json.loads(call(srv, "GET", f"/api/mentions/candidates?ref=Note/{p['id']}&q=scribe", jo)[1])
    assert picker["members"][0]["kind"] == "agent" and picker["members"][0]["may_read"] is False
    hub.authz.write([("group:document-author", "member", member_ref(agent))])
    assert call(srv, "POST", url + "/comments", jo, form={"body": f"@{agent} is this right?",
                                                          "quote": "IT only"})[0] == 303
    at = token(hub, agent)
    item = next(i for i in json.loads(call(srv, "GET", "/api/inbox", at)[1])["items"]
                if (i.get("output") or {}).get("mention"))
    ctx = json.loads(call(srv, "GET", f"/api/items/{item['id']}/context", at)[1])["context"]["mention"]
    assert ctx["record"]["body"] == p["body"] and ctx["mention"]["quote"] == "IT only" and ctx["thread"]
    mid = ctx["mention"]["id"]
    assert call(srv, "POST", f"/api/mentions/{mid}/reply", at, body={"body": "Yes."})[0] == 200
    code, out = call(srv, "POST", f"/api/mentions/{mid}/suggest", at,
                     body={"field": "body", "find": "IT only", "text": "the IT contractor only"})
    assert code == 200
    c = json.loads(out)
    sug = c["replies"][-1]
    page = call(srv, "GET", url, jo)[1]
    # marked as an agent's: its square avatar, and its name says agent (so no "agent" badge after "Scribe agent")
    assert 'class=by-agent' in page and 'class="av agent"' in page and f"suggestions/{sug['id']}/accept" in page
    assert call(srv, "POST", f"{url}/comments/{c['id']}/suggestions/{sug['id']}/accept", at, form={})[0] == 403
    assert hub.records.read("Note", p["id"])["body"] == p["body"]
    assert call(srv, "POST", f"{url}/comments/{c['id']}/suggestions/{sug['id']}/accept", jo, form={})[0] == 303
    assert "the IT contractor only" in hub.records.read("Note", p["id"])["body"]


def test_a_remote_agent_answers_where_it_was_mentioned_over_the_api(notes):
    """The agent loop answers a mention over the API with the agent's own token, as the hub's own agents do in
    process: the reply is in the thread, marked as an agent's, and the notice is done."""
    from conftest import quiet
    from nova.agents.runner import AgentRunner, HttpClient
    from nova.models import ModelGateway
    hub, srv = notes
    p = _page(hub, "Backups")
    url, agent = f"/records/Note/{p['id']}", "scribe-agent"
    hub.authz.write([("group:document-author", "member", member_ref(agent))])
    assert call(srv, "POST", url + "/comments", token(hub, "jo"), form={"body": f"@{agent} who keeps these?"})[0] == 303
    gw = ModelGateway(hub, standins={"mention": lambda ctx: {"body": f"{ctx['record']['title']}: IT, says the page."}})
    assert AgentRunner(HttpClient(srv, token(hub, agent)), gw, quiet).work_once() >= 1
    row = hub.db.mentions.find_one({"ref": f"Note/{p['id']}", "member": agent})
    c = hub.db.live_comments.get(row["anchor"])
    assert [(r["by"], r["agent"], r["body"]) for r in c["replies"]] == [(agent, True, "Backups: IT, says the page.")]
    row = hub.db.mentions.get(row["_id"])
    assert row["answered"] and hub.engine.item(row["item"])["status"] == "done"
    assert 'class=by-agent' in call(srv, "GET", url, token(hub, "jo"))[1]


def test_people_ask_in_the_comments_and_the_agent_answers_each_question_once_in_the_thread(notes):
    """The whole of it over HTTP, as people and the agent loop use it: a question with an ``@``, one the agent cannot answer,
    a follow-up without an ``@``, one posted while it answers, and one for a colleague."""
    from conftest import quiet
    from nova.agents.runner import AgentRunner, HttpClient
    from nova.models import ModelGateway
    hub, srv = notes
    p = _page(hub, "Backups")
    ref, agent, jo = f"Note/{p['id']}", "scribe-agent", token(hub, "jo")
    url = f"/records/{ref}"
    hub.authz.write([("group:document-author", "member", member_ref(agent))])
    given = []

    def say(body, cid=""):
        assert call(srv, "POST", f"{url}/comments" + (f"/{cid}/reply" if cid else ""), jo, form={"body": body})[0] == 303

    def chat(ctx):  # it looks something up before each answer
        return {"calls": [] if ctx["results"] else [{"id": "c0", "name": "mention_search", "args": {"query": "backups"}}]}

    def mention(ctx):
        given.append(ctx)
        asked = ctx["mention"]["around"]
        if "where are the keys" in asked:
            return {"answer": {}, "escalate": True, "reason": "the page does not say where the keys are"}
        if "restore" in asked:
            say("And how long does it take?", ctx["mention"]["anchor"])  # while it answers this one
        return {"body": f"Answer {len(given)}."}
    runner = AgentRunner(HttpClient(srv, token(hub, agent)),
                         ModelGateway(hub, standins={"chat": chat, "mention": mention}, scripted=True), quiet)

    def answers():  # how many mentions one round of the agent answers (it may have other work)
        before = len(given)
        runner.work_once()
        return len(given) - before
    say(f"@{agent} who keeps these?")
    assert answers() == 1
    c = hub.db.live_comments.find_one({"ref": ref, "by": "jo"})
    say("So where are the keys?", c["id"])
    assert answers() == 1
    say("And who may restore one?", c["id"])
    assert [answers() for _ in range(3)] == [1, 1, 0]  # the one that came in meanwhile is answered next, once
    say("@noor can you confirm?", c["id"])
    assert answers() == 0  # for a colleague, not for the agent
    replies = hub.db.live_comments.get(c["id"])["replies"]
    cannot = replies[2]["body"]
    assert cannot.startswith("I can't answer this: the page does not say where the keys are. I searched ")
    assert [(r["by"], r["body"]) for r in replies] == [
        (agent, "Answer 1."),
        ("jo", "So where are the keys?"), (agent, cannot),
        ("jo", "And who may restore one?"), ("jo", "And how long does it take?"), (agent, "Answer 3."), (agent, "Answer 4."),
        ("jo", "@noor can you confirm?")]
    # what it was given: each question in its turn, a follow-up said to be one, and its own earlier replies marked
    assert [g["mention"]["around"] for g in given] == [
        f"@{agent} who keeps these?", "So where are the keys?", "And who may restore one?", "And how long does it take?"]
    assert [bool(g["mention"].get("follow_up")) for g in given] == [False, True, True, True]
    assert [r["body"] for r in given[-1]["thread"]["replies"] if r.get("yours")] == ["Answer 1.", cannot, "Answer 3."]
    assert all(g["read"] for g in given) and hub.records.read("Note", p["id"])["body"] == p["body"]
    page = call(srv, "GET", url, jo)[1]
    assert page.count('<li class=by-agent>') == 4 and "Answer 4." in page
    asked = hub.db.mentions.find({"anchor": c["id"], "member": agent})
    assert len(asked) == 4 and all(r["answered"] for r in asked)
