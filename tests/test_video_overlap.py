"""The voice against the timeline (marketing/videos/pipeline/overlap.py): pieces that speak at once, and voice where
no sentence is planned, are faults."""
import importlib.util
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

_spec = importlib.util.spec_from_file_location("video_overlap", Path(__file__).parent.parent / "marketing" / "videos" / "pipeline" / "overlap.py")
OV = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(OV)


def said(seconds):
    return OV.voiced(np.full(int(seconds * 48000), 0.3, np.float32), 48000)


def test_pieces_laid_one_after_another_where_their_sentences_are_have_no_fault():
    assert OV.faults([(1.0, said(2)), (4.0, said(1))], [(1.0, 3.0), (4.0, 5.0)]) == []


def test_a_piece_that_runs_on_into_the_next_sentences_is_found():
    # the first piece was cut too long: it says the second sentence too, which also has its own piece
    found = OV.faults([(0.0, said(9)), (4.0, said(1))], [(0.0, 2.0), (4.0, 5.0)])
    assert ("two pieces speak at once", 4.0, 5.0) in found
    assert [what for what, _, _ in found].count("voice where no sentence is planned") == 2


def test_voice_in_the_film_s_own_sound_with_no_sentence_is_found():
    assert OV.faults([], [(0.0, 1.0)], said(4)) == [("voice where no sentence is planned", 1.6, 4.0)]
