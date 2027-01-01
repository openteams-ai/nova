"""``own/check-fill`` and ``own/check-deep-research``, the checks of the answers to the fill and the deep research, held to the module's
guards: what the guard takes, the check takes, and what the guard refuses, it refuses, for good or once."""
import json

import pytest

import test_sbir_dossier as dossier
from nova.fields import ONCE
from test_sbir import AGENT, firm, quiet  # noqa: F401 - firm: the fixture
from test_sbir_rw_fill import chunks_of
from test_sbir_setup_own import own_action
from test_sbir_submission import WF, accepted_defined, running

ANALYST = {"id": AGENT, "kind": "agent"}
PERSON = {"id": "chloe", "kind": "person"}
PICTURE = {"kind": "dot", "source": "digraph { a -> b }", "caption": "How it goes"}


def theirs(hub, values, inputs, by, guard="sbir-fill", **ctx):
    """The module's verdict: None, "once" (an agent is told once) or "refused"."""
    said = hub.pack.guards[guard](values, {"context": inputs, "by": by, **ctx}, hub)
    return None if not said else "once" if all(p.startswith(ONCE) for p in said) else "refused"


def mine(hub, check, values, inputs, by, **given):
    said = hub.answer_refusal(check, by=by, answer=values, inputs=inputs, **given)
    return None if said is None else "once" if said.startswith(ONCE) else "refused"


def changed(out, tag, value):
    return {**out, "fields": [f"{tag} | {value}" if line.split("|")[0].strip() == tag else line for line in out["fields"]]}


def cases(shown, out):
    """Answers to one part: the good one, and each way of getting it wrong."""
    tags, first = shown["tags"], shown["tags"][0]
    yield "as the stand-in answers", out
    yield "a line is missing", {**out, "fields": out["fields"][1:]}
    yield "a tag twice", {**out, "fields": [*out["fields"], out["fields"][0]]}
    yield "a tag not shown", {**out, "fields": [*out["fields"], "made_up | words"]}
    yield "a line that does not read", {**out, "fields": [*out["fields"], "no bar here"]}
    for name, value in (("a placeholder", "TBD"), ("asks for input", "{REQUIRES INPUT}"), ("an address", "See https://example.invalid/x."),
                        ("HTML", "<b>bold</b>"), ("far too long", "word " * 1000), ("empty with no note", "")):
        yield name, changed(out, first, value)
    yield "empty with its note", {**changed(out, first, ""), "notes": [f"{first} | missing | Nothing shown says it."]}
    yield "a note for no field", {**out, "notes": ["nowhere | check | Look again."]}
    yield "a note with no words", {**out, "notes": [f"{first} | check |"]}
    yield "a note too long", {**out, "notes": [f"{first} | check | " + "x" * 801]}
    yield "a note with an address", {**out, "notes": [f"{first} | check | See www.example.invalid."]}
    yield "a note with an address opened", {**out, "notes": [f"{first} | check | See https://opened.example.invalid/page."]}
    yield "a note with HTML", {**out, "notes": [f"{first} | check | <b>Look</b>."]}
    yield "gaps too long", {**out, "gaps": "x" * 4001}
    yield "gaps with an address", {**out, "gaps": "www.example.invalid"}
    for tag, values in (("rate", ("many", "600", "1,00", "120", "-1")), ("start", ("tomorrow", "2027-01-31")),
                        ("budget_note", (" ".join(["time"] * 11), " ".join(["time"] * 10), " ".join(["**time**"] * 10)))):
        for value in values if tag in tags else ():
            yield f"{tag} is {value[:20]}", changed(out, tag, value)
    yield "a row for no table", {**out, "rows": ["nowhere | a | b"]}
    yield "a row that does not read", {**out, "rows": ["just words"]}
    yield "figures that are not JSON", {**out, "figures": "not JSON"}
    yield "figures that are a list", {**out, "figures": "[1]"}
    yield "a figure under no field", {**out, "figures": json.dumps({"nowhere": PICTURE})}
    yield "a figure and a missing line", {**out, "fields": out["fields"][1:], "figures": "not JSON"}
    yield "left blank", {"fields": [], "left_blank": "Not needed."}
    yield "a decision", {"outcome": "anything", "fields": ["no bar"]}


def test_the_check_of_a_filled_part_takes_and_refuses_what_the_module_s_guard_does(firm):  # noqa: F811
    own_action(firm, "check-fill")
    ref = accepted_defined(firm)["DEMO-C01-01"]
    seen, differ = set(), []
    for shown, _, out in chunks_of(firm, ref):
        inputs = {"provider:dms-next-to-fill": shown}
        opened = [{"url": "https://opened.example.invalid/page", "final": "", "title": "Opened"}]
        for name, values in cases(shown, out):
            for by in (ANALYST, PERSON):
                step = {}
                if name == "a note with an address opened":   # the guard reads what was opened from the run, which this one has not
                    want = None if by is ANALYST else "refused"
                else:
                    want = theirs(firm, values, inputs, by, **step)
                got = mine(firm, "check-fill", values, inputs, by, read=opened if by is ANALYST else [])
                seen.add(got)
                if got != want:
                    differ.append((shown["document_key"], name, by["kind"], want, got))
    assert not differ, differ
    assert seen == {None, "once", "refused"}


def test_a_figure_is_taken_where_the_field_takes_one_and_told_once_what_is_wrong_with_it(firm):  # noqa: F811
    own_action(firm, "check-fill")
    shown = {"tags": ["plan", "name"], "figure_tags": ["plan"], "form": "Document D: 2 of its fields to fill."}
    answer = {"fields": ["plan | words", "name | words"]}
    said = lambda figures: firm.answer_refusal("check-fill", by=ANALYST, answer={**answer, "figures": figures},   # noqa: E731
                                               inputs={"provider:dms-next-to-fill": shown})
    assert said("") is None and said("{}") is None and said("```json\n" + json.dumps({"plan": PICTURE}) + "\n```") is None
    for spec, why in (({"name": PICTURE}, "cannot take a figure"), ({"plan": {**PICTURE, "kind": "photo"}}, "one of dot, chart, svg"),
                      ({"plan": {**PICTURE, "size": 2}}, "kind, source and caption"), ({"plan": {**PICTURE, "caption": "c" * 301}}, "caption"),
                      ({"plan": "a picture"}, "give {kind, source, caption}")):
        got = said(json.dumps(spec))
        assert got.startswith(ONCE) and why in got, (spec, got)


# ------------------------------------------------------------------------------------------------ the deep research
SUMMARY = {"argument": "It is sound.", "risks": "Few.", "contradictions": "None.", "decisions": "Nothing."}


def test_the_check_of_the_deep_research_tells_an_agent_once_what_the_module_s_guard_does(firm, monkeypatch):  # noqa: F811
    team = dossier.team.__wrapped__(firm, monkeypatch)
    own_action(team, "check-deep-research")
    ref = dossier.started(team)
    run = {"id": running(team, ref)["id"]}
    for values in (SUMMARY, {**SUMMARY, "risks": ""}, {**SUMMARY, "argument": "x" * 3001}, {**SUMMARY, "risks": "See https://never.example.invalid/a."},
                   {**SUMMARY, "decisions": "As [[DOC-999]] says."}, {}, {"outcome": "research-again"}):
        for by in (ANALYST, PERSON):
            want = theirs(team, values, {}, by, guard="sbir-dossier", run=run)
            assert mine(team, "check-deep-research", values, {}, by) == want, (values, by["kind"])
    # what it opened, what the areas it was shown name and what it was shown of the documents may be named
    said = lambda words, **given: team.answer_refusal("check-deep-research", by=ANALYST, answer={**SUMMARY, "risks": words},   # noqa: E731
                                                     inputs=given.pop("inputs", {}), **given)
    page = "See https://www.opened.example.invalid/a/."
    assert "which you did not open" in said(page)
    assert said(page, read=[{"url": "https://opened.example.invalid/a#part", "final": "", "title": "A"}]) is None
    assert said(page, inputs={"action:own.research-areas": {"parts": [{"text": "Link: http://opened.example.invalid/a"}]}}) is None
    assert "which you were not shown" in said("See [[DOC-7]].") and said("See [[DOC-7]].", documents=[{"key": "DOC-7", "title": "A plan"}]) is None
    assert said("See [[a  plan]].", documents=[{"key": "DOC-7", "title": "A plan"}]) is None
    notes = [{"section": "dossier: need", "parts": {"findings": "As https://never.example.invalid/b says, in [[DOC-9]].", "pages": "https://never.example.invalid/c"}}]
    got = said("Fine.", kept=notes)
    assert got.startswith(ONCE) and "your notes on dossier: need (findings) name https://never.example.invalid/b" in got and "(findings) cite [[DOC-9]]" in got
    assert "/c" not in got                                            # the pages it keeps for the next area are not in the document
    many = said(" ".join(f"https://never.example.invalid/{n}" for n in range(8)))
    assert "and 3 more like these" in many and "/6" not in many
