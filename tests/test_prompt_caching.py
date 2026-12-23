"""A loop step's prompt keeps what stays the same between visits first (``Prompt.held``), so Claude's cache reuses it
(#257). A provider says its answer is new at each visit (``per_visit``), the step's view lists those keys, ``build_prompt`` puts
them (and the sources and web results) after the held part, and ``Anthropic`` marks the held part for the cache. No model is
called and nothing leaves the machine."""
import json

from conftest import item_for
from nova import models
from nova.models import Anthropic, Prompt, build_prompt
import station
from station import AGENT, firm, run_of  # noqa: F401 - the fixture

AGENT_ROW = {"id": "bot", "name": "Bot"}


def ctx_of(**context) -> dict:
    return {"run": {"title": "A run", "record": "Thing/1"}, "step": {"title": "Fill", "kind": "agent", "risk": "low", "role": "r",
            "instructions": "Do it."}, "fields": [{"name": "a", "type": "text", "required": True}], "choices": {},
            "context": context, "per_visit": ["chunk"]}


def prompt_of(**context) -> Prompt:
    return build_prompt(AGENT_ROW, ctx_of(**context))[1]


def test_what_stays_the_same_between_visits_comes_first_and_is_the_held_part():
    one = prompt_of(chunk={"form": "FIRST-CHUNK"}, topic={"title": "KEPT-TOPIC"}, **{"sources:results": ["SOURCE-ONE"]})
    two = prompt_of(chunk={"form": "SECOND-CHUNK"}, topic={"title": "KEPT-TOPIC"}, **{"sources:results": ["SOURCE-TWO"]})
    assert one.held > 0 and one.held == two.held
    assert one[:one.held] == two[:two.held]                         # byte-identical across the two visits
    assert "KEPT-TOPIC" in one[:one.held] and "Fields to fill" in one[:one.held]
    assert "FIRST-CHUNK" not in one[:one.held] and "FIRST-CHUNK" in one[one.held:]
    assert "SOURCE-ONE" not in one[:one.held] and "SOURCE-ONE" in one[one.held:]
    assert one.index("FIRST-CHUNK") < one.index("SOURCE-ONE")       # the loop's piece, then the sources
    assert one[one.held:].startswith("\n\n<context>")


def test_the_held_part_still_has_a_context_block_when_nothing_else_is_kept():
    p = prompt_of(chunk={"form": "X"})
    assert p[:p.held].endswith("<context>\n{}\n</context>")


def test_without_a_per_visit_key_the_prompt_is_as_before_one_context_block_in_step_order():
    ctx = ctx_of(topic={"title": "T"}, chunk={"form": "F"})
    ctx["per_visit"] = ["not-there"]
    system, prompt = build_prompt(AGENT_ROW, ctx)
    assert prompt.held == 0 and isinstance(prompt, Prompt) and isinstance(prompt, str)
    body = json.dumps({"topic": {"title": "T"}, "chunk": {"form": "F"}}, indent=1)
    assert prompt == ("Workflow run: A run (record Thing/1)\n\nStep: Fill (agent, risk low)\n\nFor this step:\nDo it.\n\n"
                      "Fields to fill:\n- a (text, required)\n\n<context>\n" + body + "\n</context>")
    del ctx["per_visit"]
    assert build_prompt(AGENT_ROW, ctx)[1] == prompt and build_prompt(AGENT_ROW, ctx)[1].held == 0


def sent_body(monkeypatch, prompt) -> dict:
    claude = Anthropic(api_key="test")
    seen = {}

    def message(body, thinking=None):
        seen.update(body)
        return {"content": [{"type": "text", "text": '{"answer": {}, "escalate": false, "reason": ""}'}],
                "stop_reason": "end_turn", "usage": {}}

    monkeypatch.setattr(claude, "_message", message)
    claude(None, "system words", prompt, {"type": "object", "properties": {}}, {})
    return seen


def test_anthropic_marks_the_held_part_for_the_cache_and_sends_the_rest_after_it(monkeypatch):
    p = Prompt("HELD PART\n\nthe rest")
    p.held = len("HELD PART")
    blocks = sent_body(monkeypatch, p)["messages"][0]["content"]
    assert blocks == [{"type": "text", "text": "HELD PART", "cache_control": {"type": "ephemeral"}},
                      {"type": "text", "text": "the rest"}]


def test_anthropic_sends_a_plain_prompt_or_one_held_whole_as_one_block_with_no_mark(monkeypatch):
    assert sent_body(monkeypatch, "just words")["messages"][0]["content"] == [{"type": "text", "text": "just words"}]
    p = Prompt("all of it")
    p.held = len(p)
    assert sent_body(monkeypatch, p)["messages"][0]["content"] == [{"type": "text", "text": "all of it"}]
    assert sent_body(monkeypatch, Prompt("none held"))["messages"][0]["content"] == [{"type": "text", "text": "none held"}]


def test_a_step_whose_provider_says_per_visit_lists_it_and_another_step_has_no_such_key(firm):
    h = firm
    scout = h.member(AGENT)
    ref = station.pack(h)
    run = run_of(h, ref, "station-pack")
    fill = item_for(h, run, "fill")
    h.engine.claim(scout, fill)
    view = h.engine.context(scout, fill)
    assert view["per_visit"] == ["provider:dms-next-to-fill"]
    # a step that lists a provider that is not per visit, read as the same item's: no key at all
    wf = h.workflow("station-pack")[0]
    assert "provider:dms-still-to-fill" in wf.step("finish").context
    other = h.engine._step_view(scout, h.db.items.get(fill), h.db.runs.get(run["id"]), wf, wf.step("finish"))
    assert "per_visit" not in other


# ------------------------------------------------------------------------------------------ a conversation that grows (core 1.90)
def sent_over_http(monkeypatch) -> list:
    """What Claude's API is sent, the call itself stubbed: each answers with nothing."""
    bodies = []

    def sse(url, body, headers, timeout):
        bodies.append(json.loads(json.dumps(body)))
        yield from ({"type": "message_start", "message": {"usage": {}}}, {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
                    {"type": "message_stop"})
    monkeypatch.setattr(models, "_sse", sse)
    return bodies


def blocks(body) -> list:
    """Every block of a request in order, with its side of the conversation, and without the marks for the cache."""
    return [(m["role"], {k: v for k, v in b.items() if k != "cache_control"}) for m in body["messages"] for b in m["content"]]


def test_each_request_of_a_growing_reading_begins_with_the_whole_of_the_one_before_and_marks_its_end_for_the_cache(monkeypatch):
    """A cache is read back only for what is the same from the start: so a later call is never written in among earlier ones, and what
    was the end of the last request (its mark) is a block of the next, few blocks from its end."""
    bodies, claude = sent_over_http(monkeypatch), Anthropic(api_key="test")
    messages, n = [{"role": "person", "body": "Look it up."}], 0
    for calls in (1, 3, 1, 1):
        claude.chat(None, "system words", models.rounds(messages), [], {})
        at = len(messages)
        for _ in range(calls):
            messages.append({"role": "tool", "id": f"c{n}", "tool": "web_fetch", "args": {"n": n}, "body": f"page {n}", "error": False, "round": at})
            n += 1
    claude.chat(None, "system words", models.rounds(messages), [], {})
    assert len(bodies) == 5
    for before, after in zip(bodies, bodies[1:]):
        assert blocks(after)[:len(blocks(before))] == blocks(before) and len(blocks(after)) > len(blocks(before))
        assert before["system"] == after["system"]
    for body in bodies:
        marked = [b for m in body["messages"] for b in m["content"] if b.get("cache_control")]
        assert marked == [body["messages"][-1]["content"][-1]]
    assert [len(m["content"]) for m in bodies[-1]["messages"]] == [1, 1, 1, 3, 3, 1, 1, 1, 1]   # the three calls of one reply together


def test_messages_that_say_no_round_are_one_round_as_before():
    tool = lambda i: {"role": "tool", "id": f"c{i}", "tool": "t", "args": {}, "body": "x"}  # noqa: E731
    got = models.rounds([{"role": "person", "body": "a"}, tool(0), tool(1), {"role": "agent", "body": "b"}, tool(2)])
    assert [(r["role"], len(r.get("calls") or r.get("results") or [])) for r in got] == [
        ("user", 0), ("assistant", 2), ("results", 2), ("assistant", 1), ("results", 1)]
