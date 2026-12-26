"""The directions of the openteams-ceo video (marketing/videos/directions/openteams-ceo.toml), checked on Nova as it is today, with nothing
recorded. The month is walked as the video walks it, on an organization made as the video's kit makes it: at each point the page a scene
opens must hold what that scene clicks, boxes and reads. The agents are the stand-ins, the topics and the template are the invented
fixtures, and nothing leaves this machine. What only a rehearsal can prove is listed by name (``ONLY_A_REHEARSAL``)."""
import sys
from pathlib import Path

import pytest

from test_openteams_sbir import drop_downs, firm, kept  # noqa: F401 - firm is a fixture

VIDEOS = Path(__file__).resolve().parents[1] / "marketing" / "videos"
sys.path[:0] = [str(VIDEOS), str(VIDEOS / "pipeline")]
import hubctl  # noqa: E402


def test_the_kit_picks_a_topics_sme_in_the_batchs_word_file(firm):  # noqa: F811
    ref = kept(firm)
    key, before = firm.key_of(ref), drop_downs(firm, ref)
    first, second = list(before)[:2]
    who = next(value for _, value in before[first]["items"] if value)
    hubctl.assign_topics(firm, key, [f"1={who}", f"{second.split('/')[-1]}={who}"])   # by its place, and by its number
    after = drop_downs(firm, ref)
    assert after[first]["value"] == who and after[second]["value"] == who
    assert {t: f["value"] for t, f in after.items() if t not in (first, second)} == {t: f["value"] for t, f in before.items() if t not in (first, second)}
    with pytest.raises(SystemExit, match="no topic '99'"):
        hubctl.assign_topics(firm, key, [f"99={who}"])
