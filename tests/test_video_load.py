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

import station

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
    cli.main(["--state", str(state), "init", "--force", "--overlay", str(station.OVERLAY), "--owner", "Olivia Owner"])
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
    tracked = subprocess.run(["git", "ls-files", "marketing/videos", "scripts"], cwd=ROOT, stdout=subprocess.PIPE,
                             text=True, check=True).stdout.split("\n")
    for name in filter(None, tracked):
        p = ROOT / name
        if p.is_file() and p.suffix in (".py", ".toml", ".md", ".sh", ".js", ".json"):
            if home.search(p.read_text(errors="ignore")):
                bad.append(name)
    assert bad == []


def test_a_rerun_leaves_a_revision_in_progress_alone(organization):
    assert run_template(organization) == 0
    hub = Hub(organization)
    (tpl,) = hub.records.search("Template", limit=None)
    hub.update_record(hub.member("kay"), f"Template/{tpl['id']}", {"status": "draft"})   # revised: back to a draft
    before = counts(organization)
    assert run_template(organization) == 0
    (tpl,) = Hub(organization).records.search("Template", limit=None)
    assert tpl["status"] == "draft" and tpl["revision"] == 1
    assert counts(organization) == before


def test_a_template_that_does_not_end_up_released_stops_the_load(organization, monkeypatch, capsys):
    loader = script("dms-template-load")
    monkeypatch.setattr(loader, "release", lambda hub, ref, starter, releaser: None)   # the release does not happen
    code = loader.main([str(loading.INVENTED["template"]), "--starter", "kay", "--release-by", "ced",
                        "--state", str(organization)])
    assert code == 1 and "not released" in capsys.readouterr().out


def test_the_loader_checks_its_people_are_in_the_right_groups(organization, capsys):
    code = script("dms-template-load").main([str(loading.INVENTED["template"]), "--starter", "ced", "--release-by", "kay",
                                             "--state", str(organization)])
    assert code == 1 and "document-author" in capsys.readouterr().out
    assert counts(organization)["Template"] == 0


def test_a_failing_loader_shows_no_file_names(tmp_path):
    sys.path.insert(0, str(VIDEOS / "pipeline"))
    import hubctl
    fake = tmp_path / "fake_loader.py"
    fake.write_text("import sys\nprint('refused: Secret Plan.docx: no')\nprint('  DOC-1  released  filed  Secret Plan')\n"
                    "print('3 file(s) in the folder: 2 filed, 1 refused')\nprint('Traceback ... Secret Plan.docx', file=sys.stderr)\n"
                    "sys.exit(1)\n")
    ok, said = hubctl.run_loader("documents", [str(fake)], dict(os.environ))
    assert ok is False and "Secret Plan" not in said and "Secret" not in said
    assert "documents" in said and "exit status 1" in said and "3 file(s) in the folder" in said


def test_a_rehearsal_loads_the_fixture_folder_a_template_names_and_a_final_build_still_wants_its_variable():
    """`fixture`: a folder under fixtures/ for the rehearsal's template, in place of invented-template; it never reaches the loader."""
    row = {**DIRECTIONS["load"]["template"], "fixture": "invented-sbir-template"}
    got = loading.plan({"load": {"template": row}}, rehearse=True)
    assert got["template"]["path"] == str(VIDEOS / "fixtures" / "invented-sbir-template") and "fixture" not in got["template"]
    assert (VIDEOS / "fixtures" / "invented-sbir-template").is_dir()
    with pytest.raises(SystemExit, match="VIDEO_TEST_TEMPLATE is not set"):
        loading.plan({"load": {"template": row}}, rehearse=False, environ={})


def test_the_page_verb_changes_the_stand_in_page_and_lets_the_next_tick_read_it(organization):
    # the clock reads watched pages at most every 15 minutes, and a scene reads one twice within a minute (its baseline, its change)
    import threading
    import urllib.request
    from pipeline import hub as kit
    spec = importlib.util.spec_from_file_location("watched_page", VIDEOS / "tools" / "watched_page.py")
    stand_in = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stand_in)
    srv = stand_in.make()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    h = Hub(organization)
    h.db.set_setting("tick_last", {"dms:watch-pages": "2026-12-08T13:00:00-04:00", "core:other": "2026-12-08T13:00:00-04:00"})
    video = object.__new__(kit.ScratchHub)   # what `page` uses of it, without starting a hub
    video.python, video.state, video.env, video.log = sys.executable, organization, dict(os.environ), lambda line: None
    video.page_port = srv.server_address[1]
    try:
        video.page("draft-rfp")
        with urllib.request.urlopen(f"http://127.0.0.1:{video.page_port}/", timeout=60) as answer:
            assert "Topic X: Draft RFP" in answer.read().decode()
    finally:
        srv.shutdown()
        srv.server_close()
    assert Hub(organization).db.get_setting("tick_last", {}) == {"core:other": "2026-12-08T13:00:00-04:00"}
