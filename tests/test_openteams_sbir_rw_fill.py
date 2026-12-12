"""Fixes of the re-walk of the SBIR submission, lane "fill": the analyst agent's skill (a missing fact is no reason to pass a chunk up),
the gaps comment of a person's hand-in, and the stand-in topic feed (a second month gets topics of its own)."""
import json
from datetime import datetime

from test_openteams_sbir import NOON, OVERLAY, batches, firm  # noqa: F401  (the fixture and helpers shared with the batch tests)
from test_openteams_sbir_submission import (  # noqa: F401
    _given_up, accepted, analyst_leaving, comments_on, fill_loop, running,
)


# ----------------------------------------------------------------------------------------------------------- the skill
def _instructions() -> str:
    skill = json.loads((OVERLAY / "skills" / "openteams-sbir-fill.json").read_text())
    return " ".join(skill["instructions"])


def test_the_fill_skill_says_missing_data_is_no_reason_to_escalate_and_a_field_carries_its_guidance():
    """The core prompt tells every agent to pass work up when data is missing; the skill must say that does not hold here, say what
    to do instead (leave the tag empty, list it in gaps), and name the guidance key of a field. Undo: take either
    "NOT A REASON TO ESCALATE" paragraph, or the word guidance, out of the skill and this fails."""
    text = _instructions()
    assert "MISSING DATA IS NOT A REASON TO ESCALATE" in text
    assert "TAG |" in text and "gaps" in text                                   # the empty value and where it is said
    assert "weak fit" in text                                                    # a topic that fits badly is no reason either
    assert "guidance key" in text and "template's own instructions" in text
    assert "A JUDGEMENT THE ORGANIZATION RESERVES TO ITS PEOPLE IS NOT A REASON TO ESCALATE EITHER" in text
    assert "a decision for the subject-matter expert" in text and "a price cap in the" in text   # left empty and named; a figure that is a fact is filled
    assert "only when the data contradicts itself or looks suspicious" in text                  # what a chunk is passed up for
    assert "only for these" not in text and "a price to quote, a claim about eligibility" in text.split("Escalate (set")[0]   # not in the escalate list


# ------------------------------------------------------------------------------------------------- the gaps comment
def test_a_hand_in_s_gaps_comment_does_not_name_the_agent(firm):
    """The SME hands in an escalated chunk with a gap: the comment says what is still not known and names no agent. Undo: write the
    agent's heading for a person's hand-in too and this fails."""
    ref, iid = _given_up(firm)
    run = running(firm, ref)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, run, None, firm.member("chloe"))
    answers = firm.pack.standins["openteams-sbir-fill"]({"context": {"provider:dms-next-to-fill": shown}})["answer"]["fields"]
    firm.engine.complete(firm.member("chloe"), iid, {"fields": answers, "gaps": "The second past project was not described."})
    handed = [n for n in comments_on(firm, ref) if "second past project" in n["body"]]
    assert len(handed) == 1 and "what is still not known" in handed[0]["body"]
    assert "agent" not in handed[0]["body"] and not handed[0].get("outside")                    # no agent's words: not marked as from outside
    assert handed[0]["by"].startswith("workflow:") and handed[0]["run"]                     # still written by the workflow


def test_the_analyst_agent_s_gaps_comment_still_names_the_agent_and_is_marked_as_from_outside(firm, monkeypatch):
    analyst_leaving(firm, monkeypatch, "pi_name", gaps="The principal investigator was not shown.")
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    fill_loop(firm, ref)
    said = [n for n in comments_on(firm, ref) if "principal investigator was not shown" in n["body"]]
    assert said and all("what the analyst agent could not establish" in n["body"] and n["outside"] for n in said)


# ------------------------------------------------------------------------------------------------- the stand-in feed
JANUARY = datetime(2027, 1, 1, 9, 0)


def collect_month(h, when):
    """The month's batch opened by the clock and collected from the stand-in; the batch's record."""
    h.engine._now = when
    h.engine.tick(when)
    h._lib.collect.collect(h, when)
    return [b for b in batches(h) if b["period"] == f"{when:%Y-%m}"][0]


def test_each_month_s_stand_in_topics_carry_their_own_numbers_so_a_second_month_is_not_empty(firm):
    """December keeps the bare numbers; January gets topics of its own, and the two the feed still offers from the month before are
    left out because December's batch holds them. Undo: give every month the same numbers and January comes out empty."""
    december = collect_month(firm, NOON)
    january = collect_month(firm, JANUARY)
    assert december["topic_count"] == 10 and december["left_out"] == 0
    assert january["topic_count"] == 8 and january["left_out"] == 2                    # this month's eight; the earlier two were held
    dec, jan = ({r["topic_number"] for r in b["topics"]} for b in (december, january))
    assert "DEMO-C01-01" in dec and not dec & jan                                         # no topic number is in both months
    assert all(n.startswith("DEMO-") for n in jan)
    sols = lambda b: {r["solicitation_number"] for r in b["topics"]}                      # noqa: E731
    assert not sols(december) & sols(january) - {"DEMO-DOE-2026-00"}


def test_a_feed_that_repeats_its_topics_from_month_to_month_still_leaves_out_what_an_earlier_batch_holds(firm, monkeypatch):
    """A real feed offers an open topic again every month: the second month's batch leaves it out, as it did before the stand-in
    numbered its months. Undo: stop leaving out what an earlier batch holds and the second batch is as full as the first."""
    same = firm._lib.standin.solicitations(NOON.date())
    monkeypatch.setattr(firm._lib.standin, "solicitations", lambda today: same)
    december = collect_month(firm, NOON)
    january = collect_month(firm, JANUARY)
    assert december["topic_count"] == 10 and january["topic_count"] == 0 and january["left_out"] == 10
