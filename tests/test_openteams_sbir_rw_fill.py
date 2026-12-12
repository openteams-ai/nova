"""Fixes of the re-walk of the SBIR submission, lane "fill": the analyst agent's skill (a missing fact is no reason to pass a chunk up),
the gaps comment of a person's hand-in, and the stand-in topic feed (a second month gets topics of its own)."""
import json
from datetime import date

from test_openteams_sbir import AGENT, NOON, OVERLAY, firm, kept  # noqa: F401  (the fixtures and helpers shared with the batch tests)
from test_openteams_sbir_submission import (  # noqa: F401
    _given_up, accepted, analyst_leaving, comments_on, fill_loop, running,
)


# ----------------------------------------------------------------------------------------------------------- the skill
def _instructions() -> str:
    skill = json.loads((OVERLAY / "skills" / "openteams-sbir-fill.json").read_text())
    return " ".join(skill["instructions"])


def test_the_fill_skill_says_missing_data_is_no_reason_to_escalate_and_a_field_carries_its_guidance():
    """The core prompt tells every agent to pass work up when data is missing; the skill must say that does not hold here, say what
    to do instead (leave the tag empty, list it in gaps), and name the guidance key of a field. Undo: take the
    "NOT A REASON TO ESCALATE" paragraph, or the word guidance, out of the skill and this fails."""
    text = _instructions()
    assert "MISSING DATA IS NOT A REASON TO ESCALATE" in text
    assert "TAG |" in text and "gaps" in text                                   # the empty value and where it is said
    assert "weak fit" in text                                                    # a topic that fits badly is no reason either
    assert "guidance key" in text and "template's own instructions" in text
    assert "only for these" in text and "contradicts itself" in text            # what a chunk is passed up for
