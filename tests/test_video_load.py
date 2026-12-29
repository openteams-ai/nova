"""The video pipeline's `[load]` step: local documents and a template loaded into the video's own hub, generically.

The loaders are ``scripts/laptop-dms-load.py`` and ``scripts/dms-template-load.py`` (both hold no content); the step is
``hubctl load`` with the paths ``pipeline/loading.py`` resolves from the directions. Everything here runs on the invented
fixtures under ``marketing/videos/fixtures/`` and on a ``scratch_pipe_*`` database."""
import importlib.util
import json
import os
import shutil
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


def installed(tmp_path, monkeypatch, overlay):
    """``overlay`` on a scratch_pipe_* database with a document author (kay) and a document controller (ced)."""
    name = f"scratch_pipe_load_{os.getpid()}"
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    state = tmp_path / "state"
    cli.main(["--state", str(state), "init", "--force", "--overlay", str(overlay), "--owner", "Olivia Owner"])
    hub = Hub(state)
    for mid, groups in (("kay", ["document-author"]), ("ced", ["document-controller"])):
        hub._create_member({"id": "test", "kind": "installer"}, {"id": mid, "kind": "person", "name": mid.title(),
                                                                "roles": groups})
    yield state
    from conftest import TEST_URI
    from nova.store import client_for
    client_for(TEST_URI).drop_database(name)


@pytest.fixture
def organization(tmp_path, monkeypatch):
    yield from installed(tmp_path, monkeypatch, station.OVERLAY)


SITE_TEMPLATE = {
    "id": "SiteTemplate", "extends": "Template", "key": "SITT", "label": "Site template", "plural": "Site templates",
    "summary": "A template for the packs of one site, for one season.",
    "field": [{"name": "site", "label": "Site", "type": "reference", "target": ["Site"], "required": True,
               "rel": "template for", "back": "Templates for it"},
              {"name": "season", "label": "Season", "type": "choice", "choices": ["summer", "winter"], "required": True}]}


@pytest.fixture
def typed(tmp_path, monkeypatch):
    """The station, with a kind of Template of its own (the shipped test overlay has none)."""
    overlay = tmp_path / "station"
    shutil.copytree(station.OVERLAY, overlay)
    (overlay / "types" / "SiteTemplate.json").write_text(json.dumps(SITE_TEMPLATE))
    yield from installed(tmp_path, monkeypatch, overlay)


def counts(state) -> dict:
    hub = Hub(state)
    return {t: len(hub.records.search(t, limit=None))
            for t in ("Template", "DocumentFolder", "Document", "Space")} | {"runs": len(list(hub.db.runs.find({})))}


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


@pytest.mark.integration   # a process of its own on the database
def test_the_load_step_files_the_fixture_documents_in_the_named_space(organization):
    plan = loading.plan(DIRECTIONS, rehearse=True)
    env = {**os.environ, "NOVA_STATE": str(organization)}
    p = subprocess.run([sys.executable, str(VIDEOS / "pipeline" / "hubctl.py"), "--state", str(organization), "load",
                        json.dumps(plan)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert p.returncode == 0, p.stdout
    assert json.loads(p.stdout.strip().splitlines()[-1]) == {"loaded": ["documents", "template"]}
    hub = Hub(organization)
    (space,) = [s for s in hub.records.search("Space", limit=None) if s["name"] == "Invented space"]
    docs = [d for d in hub.records.search("Document", limit=None) if d["title"] in ("Handbook", "Safety plan", "Site visit")]
    assert sorted(d["title"] for d in docs) == ["Handbook", "Safety plan", "Site visit"]
    assert {d["status"] for d in docs} == {"released"}
    handbook = next(d for d in docs if d["title"] == "Handbook")
    assert handbook["owned_by"]["reference"] == f"Space/{space['id']}"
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
    hub.update_record(hub.member("kay"), f"Template/{tpl['id']}", {"status": "draft"}, comment="A new edition")   # revised: back to a draft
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


# ---- a typed template with values, and plain records made first ----

RECORDS = [{"type": "Site", "by": "lea", "values": {"name": "North Camp", "identifier": "NC"}},
           {"type": "Site", "by": "lea", "values": {"name": "North Ridge", "identifier": "NR",
                                                    "part_of": "Site:name=North Camp"}}]
VALUES = ("site=Site:name=North Ridge", "season=winter")


def make_lea(state):
    Hub(state)._create_member({"id": "test", "kind": "installer"}, {"id": "lea", "kind": "person", "name": "Lea",
                                                                    "roles": ["station-lead", "document-author"]})


def hubctl_load(state, plan):
    env = {**os.environ, "NOVA_STATE": str(state)}
    return subprocess.run([sys.executable, str(VIDEOS / "pipeline" / "hubctl.py"), "--state", str(state), "load",
                           json.dumps(plan)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def sites(state) -> dict:
    return {a["name"]: a for a in Hub(state).records.search("Site", limit=None)}


def run_typed(state, *values, extra=()):
    return script("dms-template-load").main([str(loading.INVENTED["template"]), "--starter", "lea", "--release-by", "ced",
                                            "--state", str(state), "--type", "SiteTemplate",
                                            *[x for v in values for x in ("--value", v)], *extra])


@pytest.mark.integration   # a process of its own on the database
def test_records_are_made_once_and_one_site_is_part_of_the_other(organization):
    make_lea(organization)
    for _ in range(2):   # the second load changes nothing
        p = hubctl_load(organization, {"records": RECORDS})
        assert p.returncode == 0, p.stdout
        assert json.loads(p.stdout.strip().splitlines()[-1]) == {"loaded": ["records"]}
        got = sites(organization)
        assert sorted(got) == ["North Camp", "North Ridge"]
    assert got["North Ridge"]["part_of"]["reference"] == f"Site/{got['North Camp']['id']}"
    assert got["North Ridge"]["identifier"] == "NR"


@pytest.mark.integration   # a process of its own on the database
def test_a_record_the_organization_already_has_is_left_alone(organization):
    make_lea(organization)
    hub = Hub(organization)
    hub.create_record(hub.member("lea"), "Site", {"name": "North Camp", "identifier": "NC", "responsible": "lea"})
    assert hubctl_load(organization, {"records": RECORDS[:1]}).returncode == 0
    assert len(sites(organization)) == 1


@pytest.mark.integration   # a process of its own on the database
def test_a_record_value_that_names_no_record_stops_the_load_in_words(organization):
    make_lea(organization)
    p = hubctl_load(organization, {"records": RECORDS[1:]})   # the ridge before the camp it is part of
    assert p.returncode != 0 and "there is no Site whose name is North Camp" in p.stdout
    assert sites(organization) == {}


@pytest.mark.integration   # a process of its own on the database
def test_the_template_loader_makes_a_typed_template_with_its_values(typed):
    make_lea(typed)
    assert hubctl_load(typed, {"records": RECORDS}).returncode == 0
    assert run_typed(typed, *VALUES) == 0
    hub = Hub(typed)
    (tpl,) = hub.records.search("SiteTemplate", limit=None)
    ridge = sites(typed)["North Ridge"]
    assert tpl["status"] == "released" and tpl["revision"] == 1 and tpl["season"] == "winter" and tpl["keeper"] == "lea"
    assert tpl["site"]["reference"] == f"Site/{ridge['id']}"
    assert hub.key_of(f"SiteTemplate/{tpl['id']}").startswith("SITT-")
    before = counts(typed) | {"typed": len(hub.records.search("SiteTemplate", limit=None))}
    assert run_typed(typed, *VALUES) == 0   # idempotent
    after = counts(typed) | {"typed": len(Hub(typed).records.search("SiteTemplate", limit=None))}
    assert after == before


def test_a_reference_value_that_names_none_or_several_stops_the_template_load(typed, capsys):
    make_lea(typed)
    assert run_typed(typed, *VALUES) == 1
    assert "there is no Site whose name is North Ridge" in capsys.readouterr().out
    hub = Hub(typed)
    for ident in ("A", "B"):
        hub.create_record(hub.member("lea"), "Site", {"name": "North Ridge", "identifier": ident})
    assert run_typed(typed, *VALUES) == 1
    assert "2 Site records have name North Ridge" in capsys.readouterr().out
    assert counts(typed)["Template"] == 0


def test_the_template_loader_refuses_a_type_that_is_not_a_template_and_a_bad_value(typed, capsys):
    loader = script("dms-template-load")
    assert loader.main([str(loading.INVENTED["template"]), "--starter", "kay", "--type", "Site", "--state", str(typed)]) == 1
    assert "Site is not a kind of template" in capsys.readouterr().out
    assert run_typed(typed, "season") == 1
    assert "--value is field=value" in capsys.readouterr().out


def test_loading_reads_the_typed_template_and_the_records_and_passes_them_on(tmp_path):
    sys.path.insert(0, str(VIDEOS / "pipeline"))
    import hubctl
    row = {**DIRECTIONS["load"]["template"], "type": "SiteTemplate", "values": {"site": "Site:name=North Ridge", "season": "winter"}}
    got = loading.plan({"load": {"template": row, "records": RECORDS}}, rehearse=True)
    assert got["records"] == RECORDS and got["template"]["type"] == "SiteTemplate"
    ((kind, argv),) = hubctl.load_commands({"template": got["template"]})
    assert kind == "template" and argv[argv.index("--type") + 1] == "SiteTemplate"
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "--value"] == list(VALUES)
    for bad in ({"type": "Site", "values": {"name": "x"}}, {"type": "Site", "by": "lea"},
                {"type": "Site", "by": "lea", "values": {"name": ""}}, {"type": "Site", "by": "lea", "values": {"n": "x"}, "x": "y"}):
        with pytest.raises(SystemExit, match="records"):
            loading.plan({"load": {"records": [bad]}}, rehearse=True)
    with pytest.raises(SystemExit, match="values is a table"):
        loading.plan({"load": {"template": {**DIRECTIONS["load"]["template"], "values": {"season": ""}}}}, rehearse=True)


# ---- a setup kept as a seed (build.py --seed-cache) ----

SETUP = {"org": {"overlay": str(station.OVERLAY), "owner": {"id": "olivia-owner", "name": "Olivia Owner"}}, "theme": "light",
         "people": [{"id": "kay", "name": "Kay", "groups": ["document-author"]}, {"id": "ced", "name": "Ced", "groups": ["document-controller"]}],
         **DIRECTIONS}


def scratch_hub(tmp_path, name):
    from pipeline import hub as H
    return H.ScratchHub("pipe", str(station.OVERLAY), tmp_path / "out", db=f"scratch_pipe_{name}_{os.getpid()}", state=tmp_path / name,
                        model="standin", owner="Olivia Owner", owner_id="olivia-owner", log=lambda *_: None)


def holds(hub) -> dict:
    """The people, the documents (their files' bytes too) and the template a scratch hub holds."""
    code = ("import json,sys;from pathlib import Path;from nova.hub import Hub;h=Hub(Path(sys.argv[1]))\n"
            "docs=[{**{k:d.get(k) for k in ('title','status','number','revision','keeper')},'file':(d.get('file') or {}).get('blob'),"
            "'there':bool(d.get('file')) and len(h.db.get_file(d['file']['blob'])[0])} for t in ('Document','Template') for d in h.records.search(t,limit=None)]\n"
            "print(json.dumps({'people':sorted([m['id'],m['name'],sorted(m['roles']),h.preferences(m['id']).get('theme')] for m in h.members('person')),"
            "'documents':sorted(docs,key=lambda d:(d['title'],d['number'] or ''))}))")
    out = subprocess.run([hub.python, "-c", code, str(hub.state)], env=hub.env, cwd=ROOT, text=True, stdout=subprocess.PIPE, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.integration   # a process of its own on the database
def test_a_setup_kept_as_a_seed_gives_the_same_people_documents_and_template(tmp_path):
    from pipeline import seedcache
    plan = loading.plan(SETUP, rehearse=True)
    first, second = scratch_hub(tmp_path, "one"), scratch_hub(tmp_path, "two")
    try:
        first.init()
        first.people(SETUP["people"], "light")
        first.load(plan)
        cache = seedcache.Cache(tmp_path / "seeds", SETUP, plan, str(station.OVERLAY))
        assert cache.found() is None
        cache.keep(first)
        made = holds(first)
        found = seedcache.Cache(tmp_path / "seeds", SETUP, plan, str(station.OVERLAY)).found()
        assert found and cache.dir.stat().st_mode & 0o077 == 0
        second.init(seed=found)
        got = holds(second)
        assert got == made
        assert [d["status"] for d in got["documents"] if d["title"] in ("Handbook", "Safety plan", "Site visit")] == ["released"] * 3
        assert any(d["revision"] == 1 and d["status"] == "released" and d["keeper"] == "kay" for d in got["documents"])
        assert ["kay", "Kay", ["document-author"], "light"] in got["people"]
    finally:
        first.stop()
        second.stop()


def test_a_kept_setup_fits_only_what_it_was_made_from_and_never_stays_in_a_repository(tmp_path):
    from pipeline import seedcache
    plan = loading.plan(SETUP, rehearse=True)
    of = lambda d, p: seedcache.key(d, p, str(station.OVERLAY))   # noqa: E731
    same = of(SETUP, plan)
    assert of({**SETUP, "scene": {"4": {}}, "pace": 1.2}, plan) == same   # what changes no setup
    moved = tmp_path / "elsewhere"
    shutil.copytree(plan["documents"]["path"], moved)
    there = {**plan, "documents": {**plan["documents"], "path": str(moved)}}
    assert of(SETUP, there) == same
    (moved / "Handbook.docx").write_bytes(b"another file")
    assert of(SETUP, there) != same
    assert of({**SETUP, "people": SETUP["people"][:1]}, plan) != same
    with pytest.raises(SystemExit, match="git repository"):
        seedcache.Cache(ROOT / "out-of-the-way", SETUP, plan, str(station.OVERLAY))
    assert not (ROOT / "out-of-the-way").exists()
    cut = seedcache.Cache(tmp_path / "seeds", SETUP, plan, str(station.OVERLAY))
    (cut.dir / "seed").mkdir(parents=True)   # a save that was cut short, with no pin
    assert cut.found() is None


@pytest.mark.integration   # a process of its own on the database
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
