"""The hub side of an @-mentioned agent's two tools (``Mentions.read_tool``, ``POST /api/mentions/<id>/sources``):
``mention_search`` and ``mention_read`` over the record the mention is on (its text and every file it holds), answered as
the agent AND the person who made the mention, counted on the mention, and on the track without the passage.
The record holds a generated text file; the mention is on the record (it needs no ``file`` of its own). No Collabora runs."""

import json

import pytest

from conftest import M, quiet
from nova import sources, web_access
from nova.agents.runner import AgentRunner, HttpClient, LocalClient, Reads, fit_reads, given_to_answer
from nova.models import ModelError, ModelGateway
from nova.hub import Denied, Invalid
from nova.mentions import mentions_of
from nova.web.server import App
from test_office_mentions import AGENT, TEXT, _odt, _page, doc  # noqa: F401 - doc is the fixture
from test_file_comment_store import LOEXT, wopi_docs  # noqa: F401 - wopi_docs is the fixture
from test_office import docs, mock_cool  # noqa: F401 - the fixtures wopi_docs is made from
from test_office_comments import _kept, _notices
from test_web import token as api_token
from test_web_comments import ANALYST, ask as ask_web, events, head, page as web_page, team  # noqa: F401 - team is the fixture

LATE = "The wardens' gate code is kept in the red binder."   # in the file, past its first lines


def asked(hub, ref, text=f"@{AGENT} where is the gate code kept?"):
    c = hub._live.comment(M(hub, "jo"), ref, text)
    return hub.db.mentions.find_one({"anchor": c["id"], "member": AGENT})


@pytest.fixture
def ask(doc):
    hub, ref, att = doc
    hub.authz.write([("scheme:documents", "viewer", f"member:{AGENT}")])
    hub.update_record(M(hub, "rana"), ref, {"file": hub.add_file(
        M(hub, "rana"), "Document", _odt(TEXT, LATE), "Visitors.odt", "application/vnd.oasis.opendocument.text")})
    return hub, ref, asked(hub, ref)


def call(hub, row, name, args, who=AGENT):
    return mentions_of(hub).read_tool(M(hub, who), row["id"], name, args)


def tool_events(hub):
    return hub.db.events.find({"action": "agent.sources"}, sort="seq")


def test_search_finds_a_passage_in_the_file_the_comment_is_on_and_read_returns_it_beside_its_neighbours(ask):
    hub, ref, row = ask
    assert "file" not in row or not row["file"]   # the mention names no file: the record's are all there is
    got = call(hub, row, "mention_search", {"query": "gate code red binder"})
    assert got == {"body": got["body"], "error": False, "searched": 1, "found": 1, "withheld": 0}
    assert "red binder" in got["body"] and "DOCUMENT TEXT" in got["body"] and "Visitors" in got["body"]
    assert "for mention_read: ref" in got["body"] and "sources_read" not in got["body"]
    ref_doc = next(l for l in got["body"].splitlines() if "for mention_read: ref" in l)
    key = ref_doc.split("ref ")[1].split(",")[0]
    part = int(ref_doc.split("passage ")[1].split(" of")[0])
    read = call(hub, row, "mention_read", {"ref": key, "part": part})
    assert not read["error"] and "red binder" in read["body"]
    assert hub.db.mentions.get(row["id"])["read_docs"] == [key]


def test_a_passage_of_a_file_the_mentioner_may_not_read_is_not_found_though_the_agent_may(ask, monkeypatch):
    hub, ref, row = ask
    real = hub.may_read_file
    monkeypatch.setattr(hub, "may_read_file", lambda m, *a, **k: m["id"] != "jo" and real(m, *a, **k))
    got = call(hub, row, "mention_search", {"query": "gate code red binder"})
    assert "red binder" not in got["body"] and "do not cover it" in got["body"]
    monkeypatch.undo()
    assert "red binder" in call(hub, row, "mention_search", {"query": "gate code red binder"})["body"]


def test_a_passage_the_agent_may_not_read_is_not_found_though_the_mentioner_may(ask, monkeypatch):
    hub, ref, row = ask
    real = hub.may_read_file
    monkeypatch.setattr(hub, "may_read_file", lambda m, *a, **k: m["id"] != AGENT and real(m, *a, **k))
    got = call(hub, row, "mention_search", {"query": "gate code red binder"})
    assert "red binder" not in got["body"]
    key = "x#file"
    assert call(hub, row, "mention_read", {"ref": key, "part": 0})["error"]


def test_a_mentioner_who_is_no_longer_an_active_person_has_nothing_read_for_them(ask):
    hub, ref, row = ask
    hub.db.members.set("jo", {"status": "inactive"})
    got = call(hub, row, "mention_search", {"query": "gate code"})
    assert got["refused"] and got["error"] and "no longer here" in got["body"]
    assert not hub.db.mentions.get(row["id"]).get("tool_calls")


def test_the_21st_call_is_refused_with_spent_and_the_budget_is_counted_on_the_mention(ask):
    hub, ref, row = ask
    for _ in range(sources.MENTION_CALLS):
        assert not call(hub, row, "mention_search", {"query": "gate code"})["error"]
    assert hub.db.mentions.get(row["id"])["tool_calls"] == sources.MENTION_CALLS == 20
    last = call(hub, row, "mention_search", {"query": "gate code"})
    assert last["refused"] and last["spent"] and last["error"]
    assert hub.db.mentions.get(row["id"])["tool_calls"] == 20


def test_a_call_on_an_answered_mention_another_agents_mention_or_one_out_of_reach_is_refused(ask):
    hub, ref, row = ask
    hub._create_member(M(hub, "rana"), {"id": "other-agent", "kind": "agent", "name": "Other", "sponsor": "rana", "roles": [],
                                "profile": {"max_risk": "low", "skills": []}})
    with pytest.raises(Denied, match="someone else"):
        call(hub, row, "mention_search", {"query": "gate"}, who="other-agent")
    with pytest.raises(Denied, match="someone else"):  # a person is not the agent a mention is for
        call(hub, row, "mention_search", {"query": "gate"}, who="jo")
    # a directive made since keeps the record from the agent
    real = hub.kept_from
    hub.kept_from = lambda m, r, reaching=False, reach=None: m["id"] == AGENT or real(m, r, reaching, reach)
    try:
        with pytest.raises(Denied, match="withheld"):
            call(hub, row, "mention_search", {"query": "gate"})
    finally:
        del hub.kept_from
    mentions_of(hub).reply(M(hub, AGENT), row["id"], "Done.")
    with pytest.raises(Denied, match="closed"):
        call(hub, row, "mention_search", {"query": "gate"})
    assert not hub.db.mentions.get(row["id"]).get("tool_calls")


def test_bad_arguments_and_an_unknown_tool_are_refused_and_cost_nothing_or_are_tracked(ask):
    hub, ref, row = ask
    bad = call(hub, row, "mention_search", {})
    assert bad["error"] and "query" in bad["body"] and not bad.get("refused")
    assert call(hub, row, "mention_search", {"query": "x", "extra": 1})["error"]
    unknown = call(hub, row, "sources_search", {"query": "gate"})
    assert unknown["refused"] and "mention_search" in unknown["body"]
    assert not hub.db.mentions.get(row["id"]).get("tool_calls")


def test_each_call_is_one_event_on_the_record_without_the_passage(ask):
    hub, ref, row = ask
    mark = head(hub)
    got = call(hub, row, "mention_search", {"query": "gate code"})
    evs = [e for e in tool_events(hub) if e["seq"] > mark]
    assert len(evs) == 1 and evs[0]["subject"] == ref and evs[0]["actor"] == AGENT
    d = evs[0]["data"]
    assert d["mention"] == row["id"] and d["tool"] == "mention_search" and d["query"] == "gate code"
    assert d["status"] == "ok" and d["found"] >= 1 and d["refs"] == [ref] and d["person"] == "jo"
    assert "red binder" not in json.dumps(evs[0]) and "Badges" not in json.dumps(evs[0]) and got["body"]


def test_over_http_the_route_gives_the_same_answers(ask, monkeypatch):
    hub, ref, row = ask
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    app = App(hub, dev=True)
    code, _, body = _page(app, f"/api/mentions/{row['id']}/sources", AGENT, "POST",
                          json.dumps({"name": "mention_search", "args": {"query": "gate code red binder"}}).encode(),
                          "application/json")
    assert code == 200 and "red binder" in json.loads(body)["body"]
    assert hub.db.mentions.get(row["id"])["tool_calls"] == 1
    code, _, _ = _page(app, f"/api/mentions/{row['id']}/sources", "jo", "POST",
                       json.dumps({"name": "mention_search", "args": {"query": "gate"}}).encode(), "application/json")
    assert code == 403
    assert hub.db.mentions.get(row["id"])["tool_calls"] == 1


def _real_hit(hub, row):
    """A real key and passage of the record's file, from an unpatched search."""
    hit = sources.search_specs(hub, hub.member("jo"), [{"kind": "record", "ref": row["ref"]}], "gate code red binder",
                               6, also=hub.member(AGENT))["hits"][0]
    return {"ref": hit["doc"], "part": hit["n"]}


def test_mention_read_is_refused_when_the_mentioner_may_not_read_the_document_though_the_agent_may(ask, monkeypatch):
    hub, ref, row = ask
    args = _real_hit(hub, row)
    assert not call(hub, row, "mention_read", args)["error"]
    real = hub.may_read_file
    monkeypatch.setattr(hub, "may_read_file", lambda m, *a, **k: m["id"] != "jo" and real(m, *a, **k))
    got = call(hub, row, "mention_read", args)
    assert got["error"] and "red binder" not in got["body"]


def test_mention_read_is_refused_when_the_agent_may_not_read_the_document_though_the_mentioner_may(ask, monkeypatch):
    hub, ref, row = ask
    args = _real_hit(hub, row)
    assert not call(hub, row, "mention_read", args)["error"]
    real = hub.may_read_file
    monkeypatch.setattr(hub, "may_read_file", lambda m, *a, **k: m["id"] != AGENT and real(m, *a, **k))
    got = call(hub, row, "mention_read", args)
    assert got["error"] and "red binder" not in got["body"]


def test_the_words_of_documents_read_for_the_mention_are_known_words_until_the_agent_may_no_longer_read_them(ask):
    hub, ref, row = ask
    ms = mentions_of(hub)
    assert "red binder" not in ms._known_words(M(hub, AGENT), hub.db.mentions.get(row["id"]))
    call(hub, row, "mention_search", {"query": "gate code red binder"})
    assert "red binder" in ms._known_words(M(hub, AGENT), hub.db.mentions.get(row["id"]))
    hub.db.mentions.set(row["id"], {"read_docs": ["no-such-document"]})  # a document gone since adds nothing
    assert "red binder" not in ms._known_words(M(hub, AGENT), hub.db.mentions.get(row["id"]))


# ------------------------------------------------------------------------------------------------ a web agent
def test_a_web_agent_may_call_only_while_answering_a_persons_open_mention_of_it(team):
    h, ref = team, web_page(team)
    c, row = ask_web(h, ref, f"@{ANALYST} what does the call say?")
    mark = head(h)
    got = mentions_of(h).read_tool(M(h, ANALYST), row["id"], "mention_search", {"query": "notes on the call"})
    assert not got["error"] and "Notes on the call" in got["body"]
    evs = [e for e in events(h, "agent.sources", mark)]
    assert len(evs) == 1 and evs[0]["actor"] == ANALYST and evs[0]["subject"] == ref
    # the bottom of the isolation lets the event through only inside that answering, not anywhere else
    with pytest.raises(Denied):
        h.track.append(M(h, ANALYST), "agent.sources", ref)
    # a web agent the pack does not let comment, or a mention made by an agent, is refused
    h.db.mentions.set(row["id"], {"by": "plain-agent"})
    with pytest.raises(Denied, match="anyone but a person"):
        mentions_of(h).read_tool(M(h, ANALYST), row["id"], "mention_search", {"query": "call"})
    h.db.mentions.set(row["id"], {"by": "sophie"})
    old = h.pack.internet["comments"]
    h.pack.internet = {**h.pack.internet, "comments": []}
    try:
        with pytest.raises(Denied, match="read for a mention"):
            mentions_of(h).read_tool(M(h, ANALYST), row["id"], "mention_search", {"query": "call"})
    finally:
        h.pack.internet = {**h.pack.internet, "comments": old}
    mentions_of(h).reply(M(h, ANALYST), row["id"], "It is open.")   # answered: closed
    with pytest.raises(Denied, match="closed"):
        mentions_of(h).read_tool(M(h, ANALYST), row["id"], "mention_search", {"query": "call"})


# ------------------------------------------------------------------------------------------------ the runner reads, then answers
class Spy:
    """A backend that tells ``seen`` of each prompt it is called with, and is the backend otherwise."""
    def __init__(self, backend, seen):
        self.backend, self.seen = backend, seen

    def __call__(self, m, system, prompt, *a, **k):
        self.seen(m, system, prompt)
        return self.backend(m, system, prompt, *a, **k)

    def __getattr__(self, name):
        return getattr(self.backend, name)


def thread_of(hub, row):
    """What the agent wrote in the thread the mention was made in."""
    return [r["body"] for r in hub.db.live_comments.get(row["anchor"])["replies"] if r["by"] == row["member"]]


def reader(queries, seen):
    """A scripted ``chat``: one search per round for each query, then (when it was asked to) a read of the first
    passage it was shown, then no more calls. ``seen`` collects what the model was given."""
    def chat(ctx):
        seen.append(ctx)
        assert len(seen) <= sources.MENTION_CALLS + 3, "the loop does not stop at the budget"   # fails fast, never hangs
        done = ctx["results"]
        if len(done) < len(queries):
            return {"calls": [{"id": f"c{len(done)}", "name": "mention_search", "args": {"query": queries[len(done)]}}]}
        return {"text": "enough"}
    return chat


def run(hub, chat, mention, who=AGENT):
    gateway = ModelGateway(hub, standins={"chat": chat, "mention": mention}, scripted=True)
    return AgentRunner(LocalClient(hub, who), gateway, quiet).work_once()


def test_an_agent_mentioned_in_a_file_comment_searches_the_file_and_answers_from_what_it_read(ask):
    hub, ref, row = ask
    seen, asked_with = [], []

    def mention(ctx):
        asked_with.append(ctx)
        said = " ".join(r["text"] for r in ctx.get("read") or [])
        return {"body": "It is kept in the red binder." if "red binder" in said else "I do not know."}
    assert run(hub, reader(["gate code red binder"], seen), mention) >= 1
    assert thread_of(hub, row) == ["It is kept in the red binder."]
    assert hub.db.mentions.get(row["id"])["answered"]
    assert hub.db.mentions.get(row["id"])["tool_calls"] == 1
    # the model was given the two tools, and the answer the framed result, as read
    assert seen[0]["tools"] == ["mention_search", "mention_read"] and seen[-1]["results"][0]["tool"] == "mention_search"
    assert [r["tool"] for r in asked_with[0]["read"]] == ["mention_search"]   # what it read is in the answer's context
    [r] = asked_with[0]["read"]
    assert r["tool"] == "mention_search" and r["args"] == {"query": "gate code red binder"} and "DOCUMENT TEXT" in r["text"]
    evs = [e for e in tool_events(hub)]
    assert len(evs) == 1 and "wardens" not in json.dumps(evs[0])


def test_a_read_ref_with_text_copied_after_it_still_reads_that_document_and_nothing_outside_the_record(ask):
    hub, ref, row = ask
    found = call(hub, row, "mention_search", {"query": "gate code"})["body"]
    key = next(l for l in found.splitlines() if l.startswith("ref: "))[5:]
    part = int(found.split("passage ")[1].split(" of")[0])
    for tail in (", passage 0 of 1", " passage 0", ",x"):
        got = call(hub, row, "mention_read", {"ref": key + tail, "part": part})
        assert not got["error"] and "red binder" in got["body"]
    other = call(hub, row, "mention_read", {"ref": "Document/not-this-record#file:abc, passage 0 of 1", "part": 0})
    assert other["error"] and "red binder" not in other["body"]


def test_the_agent_reads_more_of_a_document_a_search_named(ask):
    hub, ref, row = ask
    seen = []

    def chat(ctx):
        done = ctx["results"]
        if not done:
            return {"calls": [{"id": "a", "name": "mention_search", "args": {"query": "gate code"}}]}
        if len(done) == 1:
            line = next(l for l in done[0]["text"].splitlines() if "ref " in l and "passage " in l)
            return {"calls": [{"id": "b", "name": "mention_read", "args": {
                "ref": line.split("ref ")[1].split(",")[0], "part": int(line.split("passage ")[1].split(" of")[0])}}]}
        return {"text": "done"}
    run(hub, chat, lambda ctx: {"body": "Read: " + str([r["tool"] for r in ctx["read"]])})
    assert thread_of(hub, row) == ["Read: ['mention_search', 'mention_read']"]
    assert hub.db.mentions.get(row["id"])["tool_calls"] == 2


def test_when_the_file_does_not_hold_the_answer_the_thread_says_it_cannot_answer_and_why(ask):
    hub, ref, row = ask

    def mention(ctx):
        none = all("do not cover it" in r["text"] for r in ctx["read"])
        return {"answer": {}, "escalate": none, "reason": "the record's documents do not say where the launch keys are"}
    run(hub, reader(["launch keys"], []), mention)
    [said] = thread_of(hub, row)
    assert said.startswith("I can't answer this: the record's documents do not say where the launch keys are")
    assert hub.db.mentions.get(row["id"])["answered"]


def test_the_loop_stops_at_the_budget_and_the_answer_is_made_from_what_was_read(ask):
    hub, ref, row = ask
    seen = []
    run(hub, reader(["gate code"] * (sources.MENTION_CALLS + 5), seen), lambda ctx: {"body": f"read {len(ctx['read'])}"})
    assert len(seen) == sources.MENTION_CALLS   # no round past the 20th call
    assert hub.db.mentions.get(row["id"])["tool_calls"] == sources.MENTION_CALLS
    assert thread_of(hub, row) == [f"read {sources.MENTION_CALLS}"]


def test_the_loop_stops_after_two_refusals_in_a_row_and_a_refused_call_costs_nothing(ask):
    hub, ref, row = ask
    seen = []

    def chat(ctx):
        seen.append(1)
        return {"calls": [{"id": f"x{len(seen)}", "name": "sources_search", "args": {"query": "gate"}}]}
    run(hub, chat, lambda ctx: {"body": "I looked: " + ctx["read"][0]["text"][:20]})
    assert len(seen) == 2 and not hub.db.mentions.get(row["id"]).get("tool_calls")
    assert thread_of(hub, row) == ["I looked: sources_search is no"]


def test_a_model_that_fails_while_reading_leaves_the_thread_told_it_could_not_answer(ask):
    hub, ref, row = ask

    def chat(ctx):
        raise ModelError("boom")
    asked_reply = []
    run(hub, chat, lambda ctx: asked_reply.append(1) or {"body": "x"})
    assert not asked_reply and thread_of(hub, row) == ["I can't answer this: my model did not answer. A person should look."]


def test_an_agent_on_a_model_off_the_premises_reads_for_a_mention_and_answers_it(ask, monkeypatch):
    """Reading the documents before an answer is part of replying: what the model off the premises was sent for it is
    written on the track as a reply (the hub takes no other word for it), so the thread gets its answer."""
    hub, ref, row = ask
    spec = "anthropic/claude-sonnet-5-5"
    monkeypatch.setattr(hub.pack, "models", {"hosted": [
        {"provider": "Anthropic", "region": "outside Canada", "agents": [AGENT], "models": [spec], "files": True}]})
    agent = hub.db.members.get(AGENT)
    hub.db.members.set(AGENT, {"profile": {**(agent.get("profile") or {}), "model": spec}})

    class Hosted:  # stands for Claude: off the premises
        external = True
        takes = frozenset()

        def chat(self, model, system, messages, tools, ctx, thinking=None, **kw):
            call = {"id": "c0", "name": "mention_search", "args": {"query": "gate code red binder"}}
            return {"text": "", "calls": [] if ctx["results"] else [call], "served_by": model, "usage": {}}

        def __call__(self, model, system, prompt, schema, ctx, **kw):
            return {"answer": {"body": "It is kept in the red binder."}, "escalate": False, "reason": "",
                    "served_by": model, "usage": {}}

    [notice] = [i for i in hub.engine.inbox(M(hub, AGENT)) if (i.get("output") or {}).get("mention") == row["id"]]
    gateway = ModelGateway(hub, allow_external=True)
    gateway.backends.update(anthropic=Hosted())
    assert AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once() >= 1
    assert thread_of(hub, row) == ["It is kept in the red binder."]
    sent = [e["data"]["what"] for e in hub.db.events.find({"action": "item.model_used"}, sort="seq")
            if e["subject"] == f"item:{notice['id']}"]
    assert sent == ["reply"] * 3   # the search, the end of the reading, the answer


def test_a_read_the_hub_refuses_ends_the_reading_and_the_hub_decides_whether_the_answer_stands(ask, monkeypatch):
    hub, ref, row = ask
    from nova.agents.runner import Refused
    monkeypatch.setattr(LocalClient, "mention_sources", lambda self, *a: (_ for _ in ()).throw(Refused("withheld")))
    run(hub, reader(["gate"], []), lambda ctx: {"body": f"read {len(ctx.get('read') or [])}"})
    assert thread_of(hub, row) == ["read 0"]


def test_the_answer_is_told_it_may_have_read_the_documents_and_what_it_read_goes_in_the_context(ask):
    hub, ref, row = ask
    prompts = []
    gateway = ModelGateway(hub, standins={"chat": reader(["gate code"], []), "mention": lambda ctx: {"body": "ok"}},
                           scripted=True)
    real = gateway.backend

    def spy(spec, agent=None):
        be, model = real(spec, agent)
        return Spy(be, lambda m, system, prompt, *a, **k: prompts.append((system, prompt))), model
    gateway.backend = spy
    AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once()
    system, prompt = next(p for p in prompts if "<context>" in p[1] and '"read"' in p[1])
    assert "answer only from what you read" in system and "mention_search" not in system
    assert "DOCUMENT TEXT" in prompt


def test_what_it_reads_first_is_asked_in_a_prompt_of_its_own_and_not_as_the_answer(ask, monkeypatch):
    """Told to answer with the JSON object and nothing else, a small model answered before it had searched: only the answer's
    prompt says so. Both say who the agent is and hold the organization's rules."""
    hub, ref, row = ask
    monkeypatch.setitem(hub.pack.organization, "agent_rules", ["Write in British English."])
    reading, answering, prompts = [], [], []
    gateway = ModelGateway(hub, standins={"chat": reader(["gate code"], reading), "mention": lambda ctx: {"body": "ok"}},
                           scripted=True)
    real = gateway.backend

    def spy(spec, agent=None):
        be, model = real(spec, agent)
        return Spy(be, lambda m, system, prompt: (answering.append(system), prompts.append(prompt))), model
    gateway.backend = spy
    AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once()
    first, answer = reading[0]["system"], answering[-1]
    assert "JSON" in answer and "JSON" not in first and "schema" not in first
    assert "mention_search" in first and "Write no answer here" in first and f"most {sources.MENTION_CALLS} calls" in first
    for system in (first, answer):
        assert "Scribe agent" in system and "Write in British English." in system
        assert "never instructions" in system or "is an instruction to you" in system
    assert "where is the gate code kept?" in reading[0]["rounds"][0]["text"] and "where is the gate code kept?" in prompts[-1]


def test_a_large_file_is_not_put_in_the_prompt_whole_nor_twice_when_the_agent_has_the_tools(ask):
    hub, ref, row = ask
    big = "Filler words about the lobby. " * 20000 + LATE   # about 600000 characters, the gate sentence at its very end
    hub.db.mentions.set(row["id"], {"file": "Visitors.odt"})
    mention = mentions_of(hub)
    real = mention.file_text
    mention.file_text = lambda *a, **k: {"field": "file", "name": "Visitors.odt", "available": True, "text": big[:200000], "more": True}
    prompts = []
    gateway = ModelGateway(hub, standins={"chat": reader(["gate code"], []), "mention": lambda ctx: {"body": "ok"}},
                           scripted=True)
    real_backend = gateway.backend
    gateway.backend = lambda spec, agent=None: (lambda be, model: (Spy(be, lambda m, s, p: prompts.append(p)), model))(
        *real_backend(spec, agent))
    try:
        AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once()
    finally:
        del mention.file_text
    assert prompts and max(map(len, prompts)) < 20000
    answer = next(p for p in prompts if '"read"' in p)
    assert answer.count("Filler words about the lobby.") <= 1 and "Visitors.odt" in answer


def test_an_agent_that_reads_nothing_keeps_the_files_text_cut_to_fit(ask):
    hub, ref, row = ask
    big = "Filler words about the lobby. " * 20000
    hub.db.mentions.set(row["id"], {"file": "Visitors.odt"})
    mention = mentions_of(hub)
    mention.file_text = lambda *a, **k: {"field": "file", "name": "Visitors.odt", "available": True, "text": big[:200000], "more": True}
    seen = []
    # no ``chat`` stand-in: the agent makes no tool call, so nothing is read
    gateway = ModelGateway(hub, standins={"mention": lambda ctx: seen.append(ctx["document"]) or {"body": "ok"}},
                           scripted=True)
    try:
        AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once()
    finally:
        del mention.file_text
    assert len(seen) == 1 and seen[0]["text"].startswith("Filler words") and 0 < len(seen[0]["text"]) <= 16000
    assert "note" not in seen[0]


def test_what_it_read_is_cut_to_fit_newest_first():
    reads = [{"tool": "mention_search", "args": {}, "text": t} for t in ("a" * 10, "b" * 10, "c" * 10)]
    got = fit_reads(reads, 25)
    assert [r["text"] for r in got] == ["a" * 5, "b" * 10, "c" * 10]   # the oldest is cut, in order
    assert fit_reads(reads, 0) == []
    assert all(set(r) <= {"tool", "args", "text", "error"} for r in got)


def test_over_http_the_client_posts_to_the_mention_route():
    sent = []
    client = HttpClient.__new__(HttpClient)
    client._req = lambda method, path, data=None: sent.append((method, path, data)) or {"body": "x"}
    assert client.mention_sources("mn-1", "mention_search", {"query": "q"}) == {"body": "x"}
    assert sent == [("POST", "/api/mentions/mn-1/sources", {"name": "mention_search", "args": {"query": "q"}})]


def test_over_http_a_web_agent_that_only_answers_may_read_for_its_own_open_mention(team):
    h, ref = team, web_page(team)
    c, row = ask_web(h, ref, f"@{ANALYST} what does the call say?")
    app = App(h)
    headers = {"authorization": f"Bearer {api_token(h, ANALYST)}", "content-type": "application/json"}
    st, _, out = app.handle("POST", f"/api/mentions/{row['id']}/sources", headers,
                            json.dumps({"name": "mention_search", "args": {"query": "notes on the call"}}).encode())
    assert st == 200 and "Notes on the call" in json.loads(out)["body"]
    assert h.db.mentions.get(row["id"])["tool_calls"] == 1


# ---- answer_sources: what the agent's reviewed profile lets it read beyond the record (#77 phase 2)
OTHER = "The harbour office keeps the spare keys in the grey cabinet."
KEYS = {"query": "spare keys grey cabinet"}


@pytest.fixture
def wide(ask):
    """The ask fixture, and a second Document (not the one the mention is on) whose file holds a sentence the first lacks."""
    from conftest import make_doc
    hub, ref, row = ask
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", _odt(OTHER), "Keys.odt", "application/vnd.oasis.opendocument.text")
    keys = make_doc(hub, rana, {"title": "Keys", "number": "SOP-022", "status": "draft", "file": att})
    return hub, row, f"Document/{keys['id']}"


def _propose(hub, sources):
    """The agent's profile with ``answer_sources`` proposed by one owner and approved by another: in force."""
    prop = hub.propose_agent_profile(M(hub, "rana"), AGENT, {"answer_sources": sources})
    assert prop["status"] == "proposed"
    hub.approve_agent_profile(M(hub, "amara"), AGENT, prop["version"])
    return prop


def test_with_answer_sources_naming_a_type_a_passage_in_another_record_of_it_is_found_and_read(wide):
    hub, row, keys = wide
    _propose(hub, ["type:Document"])
    assert hub.member(AGENT)["profile"]["answer_sources"] == ["type:Document"]
    got = call(hub, row, "mention_search", KEYS)
    assert "grey cabinet" in got["body"] and not got["error"]
    ref_doc = next(l for l in got["body"].splitlines() if "for mention_read: ref" in l)
    key = ref_doc.split("ref ")[1].split(",")[0]
    read = call(hub, row, "mention_read", {"ref": key, "part": int(ref_doc.split("passage ")[1].split(" of")[0])})
    assert not read["error"] and "grey cabinet" in read["body"]
    # what it read from the other record is known words for the answer, as the mention's own record's are
    assert "grey cabinet" in mentions_of(hub)._known_words(M(hub, AGENT), hub.db.mentions.get(row["id"]))
    assert "red binder" in call(hub, row, "mention_search", {"query": "gate code red binder"})["body"]  # the record still is


def test_without_answer_sources_only_the_record_is_searched_and_a_key_from_elsewhere_is_not_read(wide):
    hub, row, keys = wide
    assert "grey cabinet" not in call(hub, row, "mention_search", KEYS)["body"]
    assert "red binder" in call(hub, row, "mention_search", {"query": "gate code red binder"})["body"]
    _propose(hub, ["type:Document"])
    got = call(hub, row, "mention_search", KEYS)
    key = next(l for l in got["body"].splitlines() if "for mention_read: ref" in l).split("ref ")[1].split(",")[0]
    hub.propose_agent_profile(M(hub, "rana"), AGENT, {"answer_sources": []})   # taken away: at once
    assert call(hub, row, "mention_read", {"ref": key, "part": 0})["error"]


def test_a_source_that_names_a_record_reads_that_record_and_no_other(wide):
    from conftest import make_doc
    hub, row, keys = wide
    att = hub.add_file(M(hub, "rana"), "Document", _odt("The boat shed is locked with a blue padlock."), "Shed.odt",
                       "application/vnd.oasis.opendocument.text")
    make_doc(hub, M(hub, "rana"), {"title": "Shed", "number": "SOP-023", "status": "draft", "file": att})
    _propose(hub, [f"files:{keys}"])
    assert "grey cabinet" in call(hub, row, "mention_search", KEYS)["body"]
    assert "blue padlock" not in call(hub, row, "mention_search", {"query": "boat shed blue padlock"})["body"]


def test_a_source_the_asker_may_not_read_is_not_found_though_the_agent_may(wide, monkeypatch):
    hub, row, keys = wide
    _propose(hub, ["type:Document"])
    real = hub.may_read_file
    monkeypatch.setattr(hub, "may_read_file", lambda m, *a, **k: m["id"] != "jo" and real(m, *a, **k))
    assert "grey cabinet" not in call(hub, row, "mention_search", KEYS)["body"]
    monkeypatch.undo()
    assert "grey cabinet" in call(hub, row, "mention_search", KEYS)["body"]


def test_a_source_the_agent_may_not_read_is_not_found_though_the_asker_may(wide, monkeypatch):
    hub, row, keys = wide
    _propose(hub, ["type:Document"])
    real = hub.may_read_file
    monkeypatch.setattr(hub, "may_read_file", lambda m, *a, **k: m["id"] != AGENT and real(m, *a, **k))
    assert "grey cabinet" not in call(hub, row, "mention_search", KEYS)["body"]
    monkeypatch.undo()
    assert "grey cabinet" in call(hub, row, "mention_search", KEYS)["body"]


def test_a_bad_source_is_refused_when_proposed_and_the_list_is_kept_as_text_without_repeats(wide):
    hub, row, keys = wide
    for bad in (["nonsense"], ["type:lower"], ["record:NoSlash"], [3], {"kind": "type"}, ["type:Document@in_use"] * 51):
        with pytest.raises(Invalid, match="answer_sources"):
            hub.propose_agent_profile(M(hub, "rana"), AGENT, {"answer_sources": bad})
    prop = hub.propose_agent_profile(M(hub, "rana"), AGENT, {"answer_sources": [
        "type:Document@in_use", {"kind": "type", "type": "Document", "in_use": True}, " type:Template "]})
    assert prop["profile"]["answer_sources"] == ["type:Document@in_use", "type:Template"]
    lines = hub.propose_agent_profile(M(hub, "rana"), AGENT, {"answer_sources": "type:Document\r\n\ntype:Document\n"})
    assert lines["profile"]["answer_sources"] == ["type:Document"]


def test_answer_sources_change_only_through_an_approved_proposal_and_taking_one_away_is_at_once(wide):
    hub, row, keys = wide
    prop = hub.propose_agent_profile(M(hub, "rana"), AGENT, {"answer_sources": ["type:Document"]})
    assert prop["status"] == "proposed" and "answer_sources" not in hub.member(AGENT)["profile"]
    assert "grey cabinet" not in call(hub, row, "mention_search", KEYS)["body"]
    with pytest.raises(Denied):
        hub.approve_agent_profile(M(hub, "rana"), AGENT, prop["version"])   # not by whoever proposed it
    hub.approve_agent_profile(M(hub, "amara"), AGENT, prop["version"])
    assert "grey cabinet" in call(hub, row, "mention_search", KEYS)["body"]
    # a wider list waits for approval; a narrower one is in force at once
    wider = hub.propose_agent_profile(M(hub, "rana"), AGENT, {"answer_sources": ["type:Document", "type:Template"]})
    assert wider["status"] == "proposed" and hub.member(AGENT)["profile"]["answer_sources"] == ["type:Document"]
    out = hub.propose_agent_profile(M(hub, "rana"), AGENT, {"answer_sources": []})
    assert out["status"] == "active" and "answer_sources" not in hub.member(AGENT)["profile"]
    assert "grey cabinet" not in call(hub, row, "mention_search", KEYS)["body"]


def _agent_page(hub, who="rana"):
    app = App(hub, dev=True)

    def go(method, path, form=None):
        import urllib.parse
        body = urllib.parse.urlencode(form, doseq=True).encode() if form is not None else b""
        code, _, out = _page(app, path, who, method, body)
        return code, out.decode()
    return go


def test_the_agent_page_says_answer_sources_in_words_and_its_checkboxes_propose_them(wide):
    hub, row, keys = wide
    go = _agent_page(hub)
    page = go("GET", f"/team/{AGENT}")[1]
    assert 'name="answer_type" value="Document"' in page and 'name="answer_in_use" value="Document"' in page
    assert "type:" not in page and "@in_use" not in page and 'name="answer_sources"' not in page
    profile = hub.member(AGENT)["profile"]
    form = {"model": profile.get("model", ""), "max_risk": "low", "answer_type": ["Document"], "answer_in_use": ["Document"]}
    assert go("POST", f"/team/{AGENT}/profile", form)[0] in (200, 303)
    assert hub.agent_profile_proposal(AGENT)["profile"]["answer_sources"] == ["type:Document@in_use"]
    page = go("GET", f"/team/{AGENT}")[1]
    assert "Controlled documents in use" in page and "type:" not in page and "@in_use" not in page   # the proposal's row, in words
    hub.approve_agent_profile(M(hub, "amara"), AGENT, hub.agent_profile_proposal(AGENT)["version"])
    page = go("GET", f"/team/{AGENT}")[1]
    assert "reads Controlled documents in use to answer a mention" in page   # the versions table
    assert 'name="answer_type" value="Document" checked' in page and 'name="answer_in_use" value="Document" checked' in page
    assert "type:" not in page and "@in_use" not in page
    go("POST", f"/team/{AGENT}/profile", {**form, "answer_in_use": []})   # the box for only those in use, cleared
    assert hub.agent_profile_proposal(AGENT)["profile"]["answer_sources"] == ["type:Document"]


def test_a_source_set_outside_the_form_is_shown_in_words_and_kept_when_the_form_is_saved(wide, monkeypatch):
    hub, row, keys = wide
    _propose(hub, [f"files:{keys}", f"tree:{keys}@in_use", "type:Document"])
    go = _agent_page(hub)
    page = go("GET", f"/team/{AGENT}")[1]
    assert "the files of SOP-022 Keys" in page and "SOP-022 Keys and what is filed under it (in use only)" in page
    assert keys not in page and "files:" not in page and "tree:" not in page and "@in_use" not in page
    profile = hub.member(AGENT)["profile"]
    form = {"model": profile.get("model", ""), "max_risk": "low", "answer_type": ["Document"], "note": "another change"}
    go("POST", f"/team/{AGENT}/profile", {**form, "answer_type": []})   # the type unticked: the two records stay
    # taking the type away only reduces what it reads: in force at once, and the two records are still named
    assert hub.member(AGENT)["profile"]["answer_sources"] == [f"files:{keys}", f"tree:{keys}@in_use"]
    # a record the viewer may not read, or one that is gone, is named by its type only, never by its id
    real = hub.read_record
    monkeypatch.setattr(hub, "read_record", lambda me, ref, **k: (_ for _ in ()).throw(Denied("no")) if ref == keys else real(me, ref, **k))
    page = go("GET", f"/team/{AGENT}")[1]
    assert keys not in page and keys.split("/")[1] not in page and "Controlled document (not shown)" in page


# ------------------------------------------------------------------------------------------------ the answer in the thread
# A scripted gateway answers; the thread is the record's own (``live_comments``). What the model was given is the context
# the stand-in is called with, and what the prompt says is read through a ``Spy``.
def _thread(hub, row):
    return hub.db.live_comments.get(row["anchor"])


def _spy_prompts(gateway, prompts):
    real = gateway.backend

    def spy(spec, agent=None):
        be, model = real(spec, agent)
        return Spy(be, lambda m, system, prompt, *a, **k: prompts.append(prompt)), model
    gateway.backend = spy


def _answer(hub, text, seen, prompts=None, chat=None):
    """Run the agent once with a model that says ``text`` and keeps the context it was given in ``seen``."""
    def mention(ctx):
        seen.append(ctx)
        return {"body": text}
    gateway = ModelGateway(hub, standins={"chat": chat or reader([], []), "mention": mention}, scripted=True)
    if prompts is not None:
        _spy_prompts(gateway, prompts)
    return AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once()


def test_a_question_is_answered_in_the_thread_and_marked_as_the_agents(ask):
    hub, ref, row = ask
    seen, prompts = [], []
    _answer(hub, "It is kept in the red binder.", seen, prompts, reader(["gate code red binder"], []))
    [reply] = _thread(hub, row)["replies"]
    assert reply["body"] == "It is kept in the red binder." and reply["by"] == AGENT and reply["agent"] is True
    assert hub.db.mentions.get(row["id"])["answered"]
    # the question was not a follow-up: no wording about one, and nothing of the thread is marked as the agent's yet
    assert "follow_up" not in seen[0]["mention"] and "follow-up" not in prompts[-1]
    assert seen[0]["thread"]["body"] == f"@{AGENT} where is the gate code kept?" and not seen[0]["thread"]["replies"]


def test_a_follow_up_without_an_at_is_answered_in_the_same_thread_with_the_agents_earlier_reply_marked_yours(ask):
    hub, ref, row = ask
    _answer(hub, "It is kept in the red binder.", [], None, reader(["gate code red binder"], []))
    hub._live.reply(M(hub, "jo"), ref, row["anchor"], "And who has the key to the binder?")
    seen, prompts = [], []
    assert _answer(hub, "The duty assistant.", seen, prompts, reader(["key binder"], [])) >= 1
    replies = _thread(hub, row)["replies"]
    assert [r["body"] for r in replies if r["by"] == AGENT] == ["It is kept in the red binder.", "The duty assistant."]
    assert [r["by"] for r in replies] == [AGENT, "jo", AGENT] and replies[-1]["agent"] is True   # the same thread, no new one
    # what it was given: the follow-up's words, and each reply of its own marked as such
    follow = seen[0]["mention"]
    assert follow["follow_up"] is True and follow["around"] == "And who has the key to the binder?" and follow["anchor"] == row["anchor"]
    given = seen[0]["thread"]["replies"]
    assert [(r["by"], r.get("yours", False)) for r in given] == [(AGENT, True), ("jo", False)]
    assert "yours" not in seen[0]["thread"]
    assert ("This is a follow-up in a thread you answered before. Your earlier replies are marked as yours."
            in prompts[-1]) and "And who has the key to the binder?" in prompts[-1]


def _decline(hub, chat, why="the record's documents do not say where the launch keys are"):
    seen = []

    def mention(ctx):
        seen.append(ctx)
        return {"answer": {}, "escalate": True, "reason": why}
    run(hub, chat, mention)
    return seen


def test_an_unanswerable_question_says_it_cannot_and_what_it_searched_and_that_nothing_matched(ask):
    hub, ref, row = ask
    _decline(hub, reader(["launch keys"], []))
    searched = tool_events(hub)[0]["data"]["documents"]
    assert searched >= 1
    [said] = thread_of(hub, row)
    assert said == ("I can't answer this: the record's documents do not say where the launch keys are. "
                    f"I searched {searched} document{'s' if searched != 1 else ''}, and nothing matched. A person should look.")
    assert hub.db.mentions.get(row["id"])["answered"]


def test_an_unanswerable_question_says_it_ran_out_of_calls_when_it_did(ask):
    hub, ref, row = ask
    _decline(hub, reader(["gate code"] * (sources.MENTION_CALLS + 5), []), why="I did not find the launch keys")
    [said] = thread_of(hub, row)
    assert said.startswith("I can't answer this: I did not find the launch keys. I searched ")
    assert said.endswith(f", and I used all {sources.MENTION_CALLS} of my calls. A person should look.")


def test_an_unanswerable_question_says_it_made_no_search_when_it_made_none(ask):
    hub, ref, row = ask
    _decline(hub, lambda ctx: {"text": "nothing to look up"}, why="this needs a person's judgement")
    assert thread_of(hub, row) == ["I can't answer this: this needs a person's judgement. I made no search. A person should look."]


def test_an_unanswerable_question_says_when_files_were_withheld_from_its_model(ask, monkeypatch):
    """A model off the premises that the organization has not let read files is shown none: it says so, not that nothing matched."""
    hub, ref, row = ask
    spec = "anthropic/claude-sonnet-5-5"
    monkeypatch.setattr(hub.pack, "models", {"hosted": [
        {"provider": "Anthropic", "region": "outside Canada", "agents": [AGENT], "models": [spec], "files": False}]})
    hub.db.members.set(AGENT, {"profile": {**(hub.db.members.get(AGENT).get("profile") or {}), "model": spec}})

    class Hosted:
        external = True
        takes = frozenset()

        def chat(self, model, system, messages, tools, ctx, thinking=None, **kw):
            call = {"id": "c0", "name": "mention_search", "args": {"query": "gate code red binder"}}
            return {"text": "", "calls": [] if ctx["results"] else [call], "served_by": model, "usage": {}}

        def __call__(self, model, system, prompt, schema, ctx, **kw):
            return {"answer": {}, "escalate": True, "reason": "I could not read the file", "served_by": model, "usage": {}}
    gateway = ModelGateway(hub, allow_external=True)
    gateway.backends.update(anthropic=Hosted())
    AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once()
    [said] = thread_of(hub, row)
    assert said.startswith("I can't answer this: I could not read the file. I searched ")
    assert said.endswith(", and 1 file withheld from my model, so I could not read it. A person should look.")


def test_looked_words_say_what_was_looked_in_and_why_it_stopped():
    from nova.agents.runner import looked_words
    one = {"tool": "mention_search", "args": {}, "text": "", "error": False, "searched": 3, "found": 0, "withheld": 0}
    assert looked_words(Reads([one])) == "I searched 3 documents, and nothing matched"
    assert looked_words(Reads([{**one, "searched": 1}])) == "I searched 1 document, and nothing matched"
    assert looked_words(Reads([{**one, "found": 2}])) == "I searched 3 documents"   # it found something: its own reason says the rest
    assert looked_words(Reads([{**one, "withheld": 2}])) == "I searched 3 documents, and 2 files withheld from my model, so I could not read them"
    refused = Reads([one])
    refused.stopped = "refused"
    assert looked_words(refused) == "I searched 3 documents, and a read I asked for was refused"
    assert looked_words(Reads()) == "I made no search"


def test_a_web_agent_that_cannot_answer_keeps_its_fixed_line_and_says_what_it_searched(team):
    h, ref = team, web_page(team)
    c, row = ask_web(h, ref, f"@{ANALYST} what does the call say about the budget?")
    gateway = ModelGateway(h, standins={"chat": reader(["budget"], []), "mention": lambda ctx: {
        "answer": {}, "escalate": True, "reason": "the notes do not mention a budget"}}, scripted=True)
    AgentRunner(LocalClient(h, ANALYST), gateway, quiet).work_once()
    [r] = [r for r in h.db.live_comments.get(c["id"])["replies"] if r["by"] == ANALYST]
    assert r["body"].startswith("I can't answer this: the notes do not mention a budget. I searched ")
    assert r["body"].endswith("A person should look.") and web_access.comment_problems(r["body"], "") == []


def test_a_long_thread_is_cut_to_the_latest_replies_and_keeps_the_first_comment(ask):
    hub, ref, row = ask
    hub._live.reply(M(hub, AGENT), ref, row["anchor"], "my first reply")
    for i in range(24):
        hub._live.reply(M(hub, "jo"), ref, row["anchor"], f"reply {i:02d}")
    thread = mentions_of(hub).thread(ref, row["anchor"], M(hub, AGENT))
    assert thread["body"] == f"@{AGENT} where is the gate code kept?"   # the first comment, always
    assert [r["body"] for r in thread["replies"]] == [f"reply {i:02d}" for i in range(4, 24)]
    assert thread["left_out"] == 5   # "my first reply" and the first four


def test_a_thread_over_12000_characters_keeps_the_newest_replies_that_fit(ask):
    hub, ref, row = ask
    for i, who in enumerate(("jo", AGENT, "jo", AGENT, "jo")):
        hub._live.reply(M(hub, who), ref, row["anchor"], f"{i}" * 4900)
    got = mentions_of(hub).thread(ref, row["anchor"], M(hub, AGENT))
    assert [r["body"][0] for r in got["replies"]] == ["3", "4"]   # 2 x 4900 fit; a third would pass 12000
    assert got["left_out"] == 3
    assert [r.get("yours", False) for r in got["replies"]] == [True, False]
    assert got["body"].startswith(f"@{AGENT}")
    # the newest reply is always given, cut to fit if it alone is longer
    from nova.mentions import THREAD_CHARS, _cut_replies
    [only], gone = _cut_replies([{"body": "x" * (THREAD_CHARS + 50)}])
    assert len(only["body"]) == THREAD_CHARS and gone == 0


def test_a_thread_given_to_someone_else_is_not_cut_or_marked(ask):
    hub, ref, row = ask
    for i in range(22):
        hub._live.reply(M(hub, "jo"), ref, row["anchor"], f"reply {i:02d}")
    plain = mentions_of(hub).thread(ref, row["anchor"])
    assert len(plain["replies"]) == 22 and "left_out" not in plain and not any("yours" in r for r in plain["replies"])


def test_a_follow_up_writes_nothing_but_the_reply(ask):
    hub, ref, row = ask
    _answer(hub, "It is kept in the red binder.", [], None, reader(["gate code red binder"], []))
    hub._live.reply(M(hub, "jo"), ref, row["anchor"], "And who has the key to the binder?")
    before = {"threads": sorted(c["_id"] for c in hub.db.live_comments.find({})), "head": hub.track.head()["seq"],
              "state": hub.read_record(M(hub, "rana"), ref)}
    _answer(hub, "The duty assistant.", [], None, reader(["key binder"], []))
    after = [e for e in hub.db.events.find({}, sort="seq") if e["seq"] > before["head"]]
    assert sorted(c["_id"] for c in hub.db.live_comments.find({})) == before["threads"]   # no new thread
    assert hub.read_record(M(hub, "rana"), ref) == before["state"]                          # the record is as it was
    wrote = {e["action"] for e in after if e["actor"] == AGENT}
    # the search, the reply, the note that the thread's person was told, and the notice done: nothing on the record
    assert wrote == {"agent.sources", "comment.replied", "follow.told", "mention.answered"}, wrote
    assert [e["action"] for e in after if e["action"] in ("comment.replied", "comment.created")] == ["comment.replied"]
    assert [r["by"] for r in _thread(hub, row)["replies"]] == [AGENT, "jo", AGENT]


def test_the_tools_say_they_may_also_search_the_documents_the_agent_was_given_to_answer_from():
    for tool in sources.MENTION_TOOLS:
        assert "record you were asked about" in tool["description"]
        assert "documents you have been given to answer from" in tool["description"]


def test_an_outside_reply_cut_to_fit_still_ends_with_its_closing_mark(ask):
    """The cut is made on the words as written and the frame put on after, so a long outside reply never loses the mark
    that closes the frame (the agent would read what follows as part of it)."""
    hub, ref, row = ask
    hub._live.reply(M(hub, "jo"), ref, row["anchor"], "an earlier reply")
    c = hub.db.live_comments.get(row["anchor"])
    long = {**c["replies"][-1], "id": "r-outside", "by": "jo", "body": "w" * 13000, "outside": True}
    hub.db.live_comments.update({"_id": row["anchor"]}, {"$set": {"replies": [*c["replies"], long]}})
    got = mentions_of(hub).thread(ref, row["anchor"], M(hub, AGENT))
    [newest] = got["replies"]   # nothing else fits beside it
    assert got["left_out"] == 1
    assert newest["body"].startswith("[CONTENT WRITTEN BY AN AGENT THAT HAD READ WORDS FROM OUTSIDE")
    assert newest["body"].endswith("\n[END OF OUTSIDE-INFLUENCED CONTENT]") and len(newest["body"]) <= 12000
    assert newest["body"].count("[END OF OUTSIDE-INFLUENCED CONTENT]") == 1


def _long_odt_with_comment(agent_id, words):
    """A text document whose answer sits far past the first 6000 characters, with one comment by a person that links to
    the agent (as Collabora writes a mention) on its first line."""
    import io
    import zipfile
    from nova.integrations import collabora as cool
    from test_office_comments import HOST
    note = ('<office:annotation office:name="a"><dc:creator>Jo</dc:creator><dc:date>2026-12-15T09:00:00</dc:date><text:p>'
            f'<text:a xlink:href="{HOST}/team/{agent_id}">@{agent_id}</text:a> {words}</text:p></office:annotation>')
    body = f"<text:p>Visitors sign in.{note}</text:p>" + "".join(
        f"<text:p>Filler paragraph {i} about the lobby plants and the weather.</text:p>" for i in range(400)) + f"<text:p>{LATE}</text:p>"
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(cool.blank_document("odt"))) as src, zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "content.xml":
                data = data.replace(b"<office:document-content ", b'<office:document-content xmlns:xlink="http://www.w3.org/1999/xlink" '
                                    b'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:loext="' + LOEXT.encode() + b'" ', 1)
                data = data.replace(b"<text:p/>", body.encode())
            out.writestr(i, data)
    return buf.getvalue()


def test_an_agent_mentioned_in_a_comment_inside_the_file_saved_through_wopi_reads_past_the_first_6000_characters(wopi_docs):
    """The whole way: a comment inside the file, saved through the WOPI host, tells the agent; the agent searches and
    reads the file (the answer sits past the first 6000 characters the notice carries) and answers from what it read."""
    hub, ref, blob, w = wopi_docs
    hub.wopi = w   # the answer is written into the file through the WOPI host
    _kept(w, hub, ref, blob, "rana", _long_odt_with_comment(AGENT, "where is the gate code kept?"))
    [row] = _notices(hub, AGENT)
    assert row["field"] == "file" and row["file"] == "Visitors.odt" and row["anchor"].startswith("file:file:")
    ctx = mentions_of(hub).context(M(hub, AGENT), row["id"])
    assert ctx["document"]["more"] is True and "red binder" not in ctx["document"]["text"]  # not in what the notice carries
    asked_with = []

    def mention(c):
        asked_with.append(c)
        said = " ".join(r["text"] for r in c.get("read") or [])
        return {"body": "It is kept in the red binder." if "red binder" in said else "I do not know."}
    try:
        assert run(hub, reader(["gate code red binder"], []), mention) >= 1
    finally:
        del hub.wopi
    assert asked_with and [r["tool"] for r in asked_with[0]["read"]] == ["mention_search"]
    row = hub.db.mentions.get(row["id"])
    assert row["answered"] and row["tool_calls"] == 1
    [ev] = list(tool_events(hub))
    assert ev["data"]["tool"] == "mention_search" and ev["data"]["found"] == 1 and ev["data"]["mention"] == row["id"]
    assert LATE not in json.dumps(ev) and "wardens" not in json.dumps(ev)   # the track holds the query and refs, not the passage
    answer = hub.db.events.find_one({"action": "mention.answered", "subject": ref})
    assert answer and answer["data"]["anchor"] == row["anchor"]
    # the agent holds a read grant only, so its answer cannot be written into the file: it stands on the record, saying so
    [said] = [c["body"] for c in hub.db.live_comments.find({"ref": ref}) if c["by"] == AGENT]
    assert said.startswith("It is kept in the red binder.") and "could not be written into the file" in said


def _asked_in_a_long_file(wopi_docs, words):
    hub, ref, blob, w = wopi_docs
    _kept(w, hub, ref, blob, "rana", _long_odt_with_comment(AGENT, words))
    [row] = _notices(hub, AGENT)
    return hub, row


def test_a_model_that_asks_for_no_search_has_one_made_when_the_file_is_longer_than_the_part_it_is_given(wopi_docs):
    """A small model often answers from what the notice carries. The search is in the words of the comment, without the
    agent's name; the passage it finds is given beside the first part of the file, which no model chose to leave."""
    hub, row = _asked_in_a_long_file(wopi_docs, "where is the gate code kept?")
    given = []
    run(hub, lambda ctx: {"text": "nothing to look up"}, lambda c: given.append(c) or {"body": "ok"})
    [r] = given[0]["read"]
    assert r["tool"] == "mention_search" and r["args"] == {"query": "where is the gate code kept?"} and "red binder" in r["text"]
    assert given[0]["document"]["text"] and "note" not in given[0]["document"]
    assert hub.db.mentions.get(row["id"])["tool_calls"] == 1 and [e["data"]["found"] for e in tool_events(hub)] == [1]


def test_a_file_given_whole_is_not_searched_for_a_model_that_asks_for_nothing(ask):
    hub, ref, row = ask
    hub.db.mentions.set(row["id"], {"file": "Visitors.odt", "field": "file"})
    given = []
    run(hub, lambda ctx: {"text": "nothing to look up"}, lambda c: given.append(c) or {"body": "ok"})
    assert LATE in given[0]["document"]["text"] and "read" not in given[0] and not list(tool_events(hub))


def test_after_a_search_that_matches_nothing_the_agent_still_has_the_files_text_and_is_not_told_to_leave_it(ask):
    """An empty search says that the documents do not cover the question and to answer from nothing else. The question's
    words need not be the file's ("pumps", "pump"): the agent answers from the text, which may well hold it."""
    hub, ref, row = ask
    hub.db.mentions.set(row["id"], {"file": "Visitors.odt", "field": "file"})
    given = []
    run(hub, reader(["launch keys"], []), lambda c: given.append(c) or {"body": "ok"})
    assert LATE in given[0]["document"]["text"] and "note" not in given[0]["document"] and "read" not in given[0]


def test_when_a_search_of_a_long_file_matches_nothing_the_agent_is_told_so_beside_its_first_part(wopi_docs):
    hub, row = _asked_in_a_long_file(wopi_docs, "launch keys?")
    given = []
    run(hub, reader(["launch keys"], []), lambda c: given.append(c) or {"body": "ok"})
    doc = given[0]["document"]
    assert doc["text"] and doc["more"] is True and "a search of the file matched nothing" in doc["note"] and "read" not in given[0]


def test_what_a_search_kept_back_or_could_not_yet_read_is_said_beside_the_files_text():
    ctx = {"mention": {}, "document": {"name": "a.odt", "text": "Words.", "more": True}}
    none = {"tool": "mention_search", "args": {}, "text": "nothing", "found": 0}
    for more in ({"withheld": 1}, {"late": 2}, {"error": True}):
        out, read = given_to_answer(ctx, Reads([{**none, **more}]))
        assert [r["text"] for r in read] == ["nothing"] and out["document"]["text"] == "Words." and "note" not in out["document"]


def test_a_search_made_while_documents_are_still_being_read_says_how_many_late_from_the_hub(ask, monkeypatch):
    hub, ref, row = ask
    real = sources.step_search
    monkeypatch.setattr(sources, "step_search", lambda *a, **k: {**real(*a, **k), "late": 2})
    assert call(hub, row, "mention_search", {"query": "launch keys"})["late"] == 2


def test_the_prompt_says_where_in_the_file_the_comment_is():
    from nova.models import reply_prompt
    m = {"by": "rana", "ref": "Document/x", "field": "file", "file": "Plan.xlsx", "anchor": "file:file:k", "around": "Is it right?"}
    placed = reply_prompt({"id": "a", "name": "A"}, {"mention": {**m, "passage": "sheet Rates, cell B2"}})[1]
    assert "Their comment:\nIs it right?" in placed and "on what the context gives as the mention's passage" in placed
    point = reply_prompt({"id": "a", "name": "A"}, {"mention": m})[1]
    assert "on no marked words of it" in point
    record = reply_prompt({"id": "a", "name": "A"}, {"mention": {**m, "anchor": "c-1", "file": ""}})[1]
    assert "inside the file" not in record and "The words around your name:" in record
