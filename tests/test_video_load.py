"""The video pipeline's `[load]` step: local documents and a template loaded into the video's own hub, generically.

The loaders are ``scripts/laptop-dms-load.py`` and ``scripts/dms-template-load.py`` (both hold no content); the step is
``hubctl load`` with the paths ``pipeline/loading.py`` resolves from the directions. Everything here runs on the invented
fixtures under ``marketing/videos/fixtures/`` and on a ``scratch_pipe_*`` database."""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from nova import cli
from nova.hub import Hub

ROOT = Path(__file__).resolve().parent.parent
VIDEOS = ROOT / "marketing" / "videos"
sys.path.insert(0, str(VIDEOS))
from pipeline import loading  # noqa: E402

DIRECTIONS = {"load": {
    "documents": {"env": "VIDEO_TEST_DOCS", "space": "Invented space", "keeper": "kay", "approver": "ced"},
    "template": {"env": "VIDEO_TEST_TEMPLATE", "starter": "kay", "release_by": "ced"}}}


def script(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def organization(tmp_path, monkeypatch):
    """An organization on a scratch_pipe_* database with a document author (kay) and a document controller (ced)."""
    name = f"scratch_pipe_load_{os.getpid()}"
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    state = tmp_path / "state"
    cli.main(["--state", str(state), "init", "--force", "--overlay", "openteams", "--owner", "Olivia Owner"])
    hub = Hub(state)
    for mid, groups in (("kay", ["document-author"]), ("ced", ["document-controller"])):
        hub._create_member({"id": "test", "kind": "installer"}, {"id": mid, "kind": "person", "name": mid.title(),
                                                                "roles": groups})
    yield state
    from conftest import TEST_URI
    from nova.store import client_for
    client_for(TEST_URI).drop_database(name)


def counts(state) -> dict:
    hub = Hub(state)
    return {t: len(hub.records.search(t, limit=None))
            for t in ("Template", "DocumentFolder", "Document", "DocumentSpace")} | {"runs": len(list(hub.db.runs.find({})))}


def run_template(state, extra=()):
    return script("dms-template-load").main([str(loading.INVENTED["template"]), "--starter", "kay", "--release-by", "ced",
                                            "--state", str(state), *extra])


def test_the_template_loader_loads_the_fixture_template_released_at_revision_1(organization, capsys):
    assert run_template(organization) == 0, capsys.readouterr()
    hub = Hub(organization)
    (tpl,) = hub.records.search("Template", limit=None)
    assert tpl["status"] == "released" and tpl["revision"] == 1 and tpl["keeper"] == "kay"
    assert counts(organization)["DocumentFolder"] == 2 and counts(organization)["Document"] == 2


def test_running_the_template_loader_twice_changes_nothing(organization):
    assert run_template(organization) == 0
    before = counts(organization)
    assert run_template(organization) == 0
    assert counts(organization) == before


def test_the_load_step_files_the_fixture_documents_in_the_named_space(organization):
    plan = loading.plan(DIRECTIONS, rehearse=True)
    env = {**os.environ, "NOVA_STATE": str(organization)}
    p = subprocess.run([sys.executable, str(VIDEOS / "pipeline" / "hubctl.py"), "--state", str(organization), "load",
                        json.dumps(plan)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert p.returncode == 0, p.stdout
    assert json.loads(p.stdout.strip().splitlines()[-1]) == {"loaded": ["documents", "template"]}
    hub = Hub(organization)
    (space,) = [s for s in hub.records.search("DocumentSpace", limit=None) if s["name"] == "Invented space"]
    docs = [d for d in hub.records.search("Document", limit=None) if d["title"] in ("Handbook", "Safety plan", "Site visit")]
    assert sorted(d["title"] for d in docs) == ["Handbook", "Safety plan", "Site visit"]
    assert {d["status"] for d in docs} == {"released"}
    handbook = next(d for d in docs if d["title"] == "Handbook")
    assert handbook["owned_by"]["reference"] == f"DocumentSpace/{space['id']}"
    (tpl,) = hub.records.search("Template", limit=None)
    assert tpl["status"] == "released" and tpl["revision"] == 1


def test_a_final_build_without_the_variable_refuses_and_a_rehearsal_uses_the_fixtures():
    with pytest.raises(SystemExit) as exc:
        loading.plan(DIRECTIONS, rehearse=False, environ={})
    assert "VIDEO_TEST_DOCS" in str(exc.value)
    with pytest.raises(SystemExit) as exc:
        loading.plan(DIRECTIONS, rehearse=False, environ={"VIDEO_TEST_DOCS": str(VIDEOS), "VIDEO_TEST_TEMPLATE": "/no/such"})
    assert "VIDEO_TEST_TEMPLATE" in str(exc.value)
    got = loading.plan(DIRECTIONS, rehearse=False,
                       environ={"VIDEO_TEST_DOCS": str(VIDEOS), "VIDEO_TEST_TEMPLATE": str(VIDEOS)})
    assert got["documents"]["path"] == str(VIDEOS) and got["documents"]["keeper"] == "kay" and "env" not in got["documents"]
    rehearsal = loading.plan(DIRECTIONS, rehearse=True, environ={})
    assert Path(rehearsal["documents"]["path"]).is_relative_to(VIDEOS / "fixtures")


def test_the_pipeline_and_the_scripts_hold_no_absolute_home_path():
    home = re.compile(r"/home/[A-Za-z]|/Users/[A-Za-z]|/root/")
    bad = []
    for base in (VIDEOS, ROOT / "scripts"):
        for p in base.rglob("*"):
            if p.is_file() and "out" not in p.relative_to(base).parts[:1] and p.suffix in (".py", ".toml", ".md", ".sh", ".js", ".json"):
                if home.search(p.read_text(errors="ignore")):
                    bad.append(str(p.relative_to(ROOT)))
    assert bad == []
