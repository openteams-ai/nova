"""A loop step's prompt keeps what stays the same between visits first (``Prompt.held``), so Claude's cache reuses it
(#257). A provider says its answer is new at each visit (``per_visit``), the step's view lists those keys, ``build_prompt`` puts
them (and the sources and web results) after the held part, and ``Anthropic`` marks the held part for the cache. No model is
called and nothing leaves the machine."""
import json

from conftest import item_for
from nova import models
from nova.models import Anthropic, Prompt, build_prompt
from test_openteams_sbir import accept, assign_topics, firm, kept, released_submission_template, run_of  # noqa: F401 - the fixture
from test_step_sources import AGENT, analyst_profile, submission_of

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
    analyst_profile(h)
    released_submission_template(h)
    ref = kept(h)
    assign_topics(h, ref, {"DEMO-C01-01": "ethan", "DEMO-N02-01": "chloe"})
    accept(h, ref)
    analyst = h.member(AGENT)
    run = run_of(h, submission_of(h, "ethan"), "openteams-sbir-submission")
    fill = item_for(h, run, "fill")
    h.engine.claim(analyst, fill)
    view = h.engine.context(analyst, fill)
    assert view["per_visit"] == ["provider:dms-next-to-fill"]
    # a step that lists no such provider, read as the same item's: no key at all
    wf = h.workflow("openteams-sbir-batch")[0]
    other = h.engine._step_view(analyst, h.db.items.get(fill), h.db.runs.get(run["id"]), wf, wf.step("review"))
    assert "per_visit" not in other
