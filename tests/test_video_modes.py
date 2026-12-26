"""What a video's directions do in a rehearsal and in a final build (marketing/videos/pipeline/directions.py): the steps and the
organization settings of each mode, and the export a rehearsal finds among the invented fixtures."""
from types import SimpleNamespace

import pytest

from test_video_nested_strip import D  # noqa: F401 - D is a fixture: the directions' module without a browser

DIRECTIONS = {"final_org": {"feed": {"stand_in": False}}, "rehearsal_org": {"feed": {"stand_in": False, "api": "https://feed.invalid"}},
              "scene": {"4": {"prep": [{"clock": True}, {"agents": True, "only": "final"}],
                              "steps": [{"box": 1, "on": "A", "only": "rehearsal"}, {"cut": [{"reload": True, "only": "final"}, {"wait": 1}]}]}}}


def test_each_mode_gets_its_own_organization_settings_and_steps(D):   # noqa: F811
    final, rehearsal = D.for_mode(DIRECTIONS, False), D.for_mode(DIRECTIONS, True)
    assert final["final_org"] == DIRECTIONS["final_org"] and rehearsal["final_org"] == DIRECTIONS["rehearsal_org"]   # what the build merges
    assert "rehearsal_org" not in final and "rehearsal_org" not in rehearsal
    assert final["scene"]["4"] == {"prep": [{"clock": True}, {"agents": True}], "steps": [{"cut": [{"reload": True}, {"wait": 1}]}]}
    assert rehearsal["scene"]["4"] == {"prep": [{"clock": True}], "steps": [{"box": 1, "on": "A"}, {"cut": [{"wait": 1}]}]}
    alone = {k: v for k, v in DIRECTIONS.items() if k != "rehearsal_org"}
    assert "final_org" not in D.for_mode(alone, True)   # a rehearsal with none of its own takes none of the final's


def actor(D, tmp_path, standin):   # noqa: F811
    asked = []
    hub = SimpleNamespace(base="http://127.0.0.1:1", ctl=lambda *a: asked.append(a) or {})
    rec = SimpleNamespace(slow=1, split_names=None, page=None, sentence=0)
    return asked, D.Actor(rec, hub, SimpleNamespace(n=5, callouts=[]), {}, log=lambda *_: None, standin=standin, files=tmp_path)


def test_a_rehearsal_finds_its_invented_export_and_a_final_build_never_does(D, tmp_path, monkeypatch):   # noqa: F811
    invented, files = tmp_path / "fixtures", tmp_path / "files"
    for d in (invented, files):
        d.mkdir()
    (invented / "export.csv").write_text("invented")
    monkeypatch.setattr(D, "FIXTURES", invented)
    step = {"export": {"batch": "B-1", "file": "export.csv"}}
    asked, a = actor(D, files, standin=True)
    a.run(step)
    assert asked == [("export", "B-1", str(invented / "export.csv"))]
    asked, a = actor(D, files, standin=False)
    with pytest.raises(D.Failed, match="no such file"):
        a.run(step)
    assert asked == []
    (files / "export.csv").write_text("given")   # one given for the take is the one used, in a rehearsal too
    asked, a = actor(D, files, standin=True)
    a.run(step)
    assert asked == [("export", "B-1", str(files / "export.csv"))]


def test_a_take_over_is_asked_of_the_hub_for_the_submission_s_own_sme(D, tmp_path):   # noqa: F811
    asked, a = actor(D, tmp_path, standin=False)
    a.run({"take": {"submission": "S-1", "sme": "kay"}})
    assert asked == [("take", "S-1", "kay")]
