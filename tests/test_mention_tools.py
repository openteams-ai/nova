"""The hub side of an @-mentioned agent's two tools (``Mentions.read_tool``, ``POST /api/mentions/<id>/sources``):
``mention_search`` and ``mention_read`` over the record the mention is on (its text and every file it holds), answered as
the agent AND the person who made the mention, counted on the mention, and on the track without the passage.
The record holds a generated text file; the mention is on the record (it needs no ``file`` of its own). No Collabora runs."""

import json

import pytest

from conftest import M
from nova import sources, web_access
from nova.hub import Denied
from nova.mentions import mentions_of
from nova.web.server import App
from test_office_mentions import AGENT, TEXT, _odt, _page, doc  # noqa: F401 - doc is the fixture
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
    assert got == {"body": got["body"], "error": False}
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


def test_over_http_a_web_agent_that_only_answers_may_read_for_its_own_open_mention(team):
    h, ref = team, web_page(team)
    c, row = ask_web(h, ref, f"@{ANALYST} what does the call say?")
    app = App(h)
    headers = {"authorization": f"Bearer {api_token(h, ANALYST)}", "content-type": "application/json"}
    st, _, out = app.handle("POST", f"/api/mentions/{row['id']}/sources", headers,
                            json.dumps({"name": "mention_search", "args": {"query": "notes on the call"}}).encode())
    assert st == 200 and "Notes on the call" in json.loads(out)["body"]
    assert h.db.mentions.get(row["id"])["tool_calls"] == 1
