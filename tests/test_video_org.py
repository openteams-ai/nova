"""The video pipeline sets its organization up from the directions' [org] overlay, with no demo and no passphrase
command (#173)."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

import station

VIDEOS = Path(__file__).resolve().parent.parent / "marketing" / "videos"
sys.path.insert(0, str(VIDEOS))

from pipeline import hub as H  # noqa: E402
from pipeline.org import org  # noqa: E402

ORG = {"org": {"overlay": str(station.OVERLAY), "owner": {"id": "ana-ng", "name": "Ana Ng"}}}


def test_directions_without_org_are_refused_with_what_to_add():
    with pytest.raises(SystemExit) as e:
        org({"sign": ["ana"]})
    assert "no [org] table" in str(e.value) and "overlay" in str(e.value)


def test_org_is_read_and_checked():
    assert org(ORG) == {"overlay": str(station.OVERLAY), "owner": {"id": "ana-ng", "name": "Ana Ng"}}
    for bad in ({"overlay": "station"}, {"overlay": "", "owner": ORG["org"]["owner"]},
                {"overlay": "x", "owner": {"id": "Ana", "name": "Ana"}}, {"overlay": "x", "owner": {"id": "a"}}):
        with pytest.raises(SystemExit):
            org({"org": bad})


def test_nothing_in_the_pipeline_sets_passphrases_or_installs_a_demo():
    assert not hasattr(H.ScratchHub, "set_passphrases")
    for f in (VIDEOS / "build.py", VIDEOS / "pipeline" / "hub.py"):
        text = f.read_text()
        assert "set_passphrases" not in text and '"--pack"' not in text and '"--demo"' not in text, f


def _hub(tmp_path, **k):
    # its own database per test, so CI's shards (which run at once on one Mongo) never drop each other's
    name = f"scratch_pipe_org_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    return H.ScratchHub("pipe", str(station.OVERLAY), tmp_path / "out", db=name, state=tmp_path / "state",
                        model="standin", owner="Ana Ng", owner_id="ana-ng", log=lambda *_: None, **k)


def test_init_makes_the_organization_with_its_owner_and_the_overlay_s_agent(tmp_path):
    hub = _hub(tmp_path)
    try:
        assert hub.init() is True
        members = {m["id"]: m for m in __import__("json").loads(_members(hub))}
        assert members["ana-ng"]["kind"] == "person"
        assert members[station.AGENT]["kind"] == "agent" and members[station.AGENT]["sponsor"] == "ana-ng"
    finally:
        hub.stop()


def test_init_stops_when_the_owner_id_is_not_the_directions(tmp_path):
    hub = _hub(tmp_path)
    hub.owner_id = "someone-else"
    try:
        with pytest.raises(SystemExit) as e:
            hub.init()
        assert "ana-ng" in str(e.value) and "someone-else" in str(e.value)
    finally:
        hub.stop()


def test_init_runs_overlay_and_owner_and_nothing_else(tmp_path, monkeypatch):
    hub = _hub(tmp_path)
    calls = []
    monkeypatch.setattr(hub, "_cli", lambda *a, **k: calls.append(a) or "done")
    monkeypatch.setattr(hub, "ctl", lambda *a: "ana-ng")
    hub.init()
    assert calls == [("init", "--force", "--overlay", str(station.OVERLAY), "--owner", "Ana Ng")]


def _members(hub):
    import subprocess
    code = ("import json,sys;from pathlib import Path;from nova.hub import Hub;h=Hub(Path(sys.argv[1]));"
            "print(json.dumps([{'id':m['id'],'kind':m['kind'],'sponsor':m.get('sponsor')} for m in h.members()]))")
    return subprocess.run([hub.python, "-c", code, str(hub.state)], env=hub.env, cwd=H.ROOT, text=True,
                          stdout=subprocess.PIPE, check=True).stdout.strip().splitlines()[-1]


def test_org_checks_a_theme_with_the_shared_list_in_a_venv_without_nova():
    """The build's video venv has no `nova`: pipeline.org checks a theme with pipeline/themes.py alone."""
    code = ("import sys;sys.modules['nova']=None;sys.path.insert(0,sys.argv[1])\n"
            "from pipeline.org import theme\nfrom pipeline import themes\n"
            "assert theme('light')=='light' and theme(None) is None\n"
            "try:\n theme('blue')\nexcept SystemExit as e:\n assert 'blue' in str(e) and 'light' in str(e)\n"
            "else:\n raise AssertionError('blue was accepted')\nprint(','.join(themes.THEMES))")
    p = subprocess.run([sys.executable, "-I", "-c", code, str(VIDEOS)], text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    assert p.returncode == 0 and "light" in p.stdout, p.stderr[-1500:]
