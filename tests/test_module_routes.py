"""What a module's pack.py may add to the web server, a record's page and the install's checks (``nova/hooks.py``), walked over
the stage module of tests/packs/hook-modules (invented and neutral): one route of each kind (``ROUTES``: an address with
its own access, a pass-through, a segment under a record), a viewer for the invented extension .nvw (``VIEWERS``), a
self-check (``SELFCHECKS``) and an environment variable (``ENV``). The office editor Nova ships is document control's, in the
same tables (tests/test_dms_editor.py)."""

import copy
import json
import re
import shutil
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import M, overlay_on
from nova import cli, hooks, selfcheck
from nova import pack as packmod
from nova.hub import Hub
from nova.integrations import tapas
from nova.web import prefix as prefixmod
from test_web import call, token

HERE = Path(__file__).parent / "packs"


@pytest.fixture(autouse=True)
def places(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", HERE / "hook-modules")


@pytest.fixture
def pier():
    """The root with the stage module installed; Lee leads it (and owns the organization)."""
    pack = overlay_on(str(HERE / "hook-root"))
    h = Hub(None, pack=pack)
    h.install(pack)
    return h


def serve(app, **kw):
    from nova.web.server import make_handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app, **kw))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


@pytest.fixture
def web(pier):
    from nova.web.server import App
    httpd = serve(App(pier, dev=False))
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def side(pier):
    """The extra listener (``nova serve --route-host``): only what a route marks ``side``."""
    from nova.web.server import App
    httpd = serve(App(pier, dev=False), only=True)
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def plate(h, name="Pier light", file=None):
    data = {"name": name, "status": "open"}
    if file is not None:
        data["file"] = h.add_file(M(h, "lee"), "Plate", *file)
    return f"Plate/{h.create_record(M(h, 'lee'), 'Plate', data)['id']}"


# ------------------------------------------------------------------------------------------------------ routes
def test_a_route_with_its_own_access_is_served_without_signing_in(web):
    assert call(web, "GET", "/stage-own/open-sesame") == (200, "own:GET")
    assert call(web, "GET", "/stage-own/wrong")[0] == 403


def test_a_pass_through_route_takes_the_connection(web):
    assert call(web, "GET", "/stage-pass/frame/1") == (200, "pass:/stage-pass/frame/1")


def test_a_record_segment_is_served_to_whoever_is_signed_in(pier, web):
    ref = plate(pier)
    code, page = call(web, "GET", f"/records/{ref}/stage-note/a/b", token(pier, "lee"))
    assert code == 200 and f"note of {ref}: a/b by lee" in page
    assert call(web, "GET", f"/records/{ref}/stage-note/a/b")[0] == 303   # nobody signed in: sent to /login
    assert call(web, "GET", f"/records/Plate/nothing/stage-note/x", token(pier, "lee"))[0] == 404   # the record is not there
    assert call(web, "POST", f"/records/{ref}/stage-note/a", token(pier, "lee"), form={})[0] == 405   # only the methods it names


def test_the_extra_listener_serves_only_what_a_route_marks_side(web, side):
    assert call(side, "GET", "/stage-own/open-sesame") == (200, "own:GET")
    for path in ("/stage-pass/frame/1", "/", "/records/Plate/1", "/api/me"):
        assert call(side, "GET", path)[0] == 404, path


def test_the_core_checks_the_reader_before_a_record_route_runs(pier, web, monkeypatch):
    """A handler that checks nothing still serves only a person who may read the record."""
    pier.add_member(M(pier, "lee"), {"id": "ana", "kind": "person", "name": "Ana Roy", "roles": []})
    ref = plate(pier)
    monkeypatch.setitem(pier.pack.routes["stage.note"], "handle", lambda app, req, rtype, rid, rest: "<p>open to all</p>")
    code, page = call(web, "GET", f"/records/{ref}/stage-note/a", token(pier, "ana"))
    assert code == 403 and "open to all" not in page
    assert call(web, "GET", f"/records/{ref}/stage-note/a", token(pier, "lee")) == (200, "<p>open to all</p>")


def test_a_record_withheld_whole_is_not_served_by_a_record_route(pier, web, monkeypatch):
    from nova import visibility
    ref = plate(pier)
    monkeypatch.setattr(visibility, "withheld", lambda rec: {"whole": True, "note": "", "fields": []})
    code, page = call(web, "GET", f"/records/{ref}/stage-note/a", token(pier, "lee"))
    assert code == 403 and "note of" not in page


def test_the_extra_listener_runs_a_pass_route_marked_side(pier, side, monkeypatch):
    monkeypatch.setitem(pier.pack.routes["stage.pass"], "side", True)
    assert call(side, "GET", "/stage-pass/frame/1") == (200, "pass:/stage-pass/frame/1")


def test_the_extra_listener_never_reaches_the_core(side, monkeypatch):
    """Even when the listener's first look lets a path through (a module taken out in between, say)."""
    monkeypatch.setattr(hooks, "on_side", lambda pack, path: True)
    for path in ("/", "/records/Plate/1", "/api/me", "/login"):
        assert call(side, "GET", path) == (404, ""), path


def test_a_pass_routes_wants_takes_nothing_outside_its_prefixes(pier, monkeypatch):
    monkeypatch.setitem(pier.pack.routes["stage.pass"], "wants", lambda path: True)
    assert hooks.pass_route(pier.pack, "/records/Plate/1") is None
    assert hooks.pass_route(pier.pack, "/stage-pass")["handle"] and hooks.pass_route(pier.pack, "/stage-pass/x")


def test_without_the_module_the_paths_are_not_there():
    from nova.web.server import App
    pack = overlay_on(str(HERE / "sailing-school"))
    h = Hub(None, pack=pack)
    h.install(pack)
    httpd = serve(App(h, dev=False))
    try:
        base = f"http://127.0.0.1:{httpd.server_port}"
        for path in ("/stage-own/open-sesame", "/stage-pass/frame/1", "/records/Certificate/1/stage-note/x"):
            assert call(base, "GET", path)[0] in (303, 401, 404) and "own:GET" not in call(base, "GET", path)[1], path
        assert call(base, "GET", "/stage-own/open-sesame")[0] == 404
        assert call(base, "GET", "/stage-pass/frame/1")[0] == 404
    finally:
        httpd.shutdown()
        httpd.server_close()


# ----------------------------------------------------------------------------------------------------- clashes
def stage_copy(tmp_path, old: str, new: str) -> Path:
    """The stage module with its pack.py changed (``old`` said as ``new``), as a module of its own directory."""
    dest = tmp_path / "stage"
    shutil.copytree(HERE / "hook-modules" / "stage", dest, ignore=shutil.ignore_patterns("__pycache__"))
    code = (dest / "pack.py").read_text()
    assert old in code
    (dest / "pack.py").write_text(code.replace(old, new))
    return dest


@pytest.mark.parametrize("old, new, words", [
    ('"/stage-own/"', '"/records/"', "an address of the hub's own"),
    ('"/stage-own/"', '"/Stage/"', "an address like /name/"),
    ('"stage.note"', '"other.note"', "must start with the module's id"),
    ('"segment": "stage-note"', '"segment": "Stage Note"', "segment is one word"),
    ('"extensions": ["nvw"]', '"extensions": [".nvw"]', "extensions is a list of file extensions"),
    ('"NOVA_STAGE_URL"', '"STAGE_URL"', "names start with NOVA_"),
    ('"kind": "pass"', '"kind": "tunnel"', "kind is one of"),
    ('"segment": "stage-note"', '"segment": "files"', "an address of the hub's own"),
    ('"segment": "stage-note"', '"segment": "workflow"', "an address of the hub's own"),
])
def test_a_route_a_viewer_or_a_name_that_is_not_allowed_is_refused_at_install(tmp_path, old, new, words):
    with pytest.raises(ValueError, match=re.escape(words)):
        packmod.load_module(str(stage_copy(tmp_path, old, new)))


def test_a_module_may_not_take_what_another_part_serves(pier):
    stage = next(m for m in pier.pack.modules if m.id == "stage")
    before = {k: dict(getattr(pier.pack, k)) for k in packmod.CODE_TABLES}

    def other(**tables):
        m = copy.copy(stage)
        m.id = "stage2"
        for k in ("routes", "viewers", "selfchecks", "env", "actions", "providers", "standins", "guards", "checks", "writes",
                  "ticks", "outside", "unread", "panels", "pages", "upgrades"):
            setattr(m, k, tables.get(k, {}))
        return m

    own = stage.routes["stage.own"]
    for tables, words in [
        ({"routes": {"stage2.x": {**own, "prefix": ["/stage-own/more/"]}}}, "clashes with /stage-own/"),    # under another's
        ({"routes": {"stage2.x": {**own, "prefix": ["/stage/"]}}}, None),                                        # its own, free
        ({"routes": {"stage2.x": {"kind": "record", "segment": "stage-note", "handle": own["handle"], "methods": ["GET"]}}},
         "stage-note is already served"),
        ({"viewers": {"stage2.v": {**stage.viewers["stage.viewer"]}}}, ".nvw is already shown by stage.viewer"),
    ]:
        m = other(**tables)
        if words is None:
            continue
        with pytest.raises(ValueError, match=re.escape(words)):
            packmod.add_module(pier.pack, m)
        assert {k: dict(getattr(pier.pack, k)) for k in packmod.CODE_TABLES} == before   # a refused module changes nothing


def test_no_id_starts_with_the_cores_name(tmp_path):
    dest = stage_copy(tmp_path, '"stage.note"', '"core.office"')
    with pytest.raises(ValueError, match="are no module's"):
        packmod.load_module(str(dest))
    with pytest.raises(ValueError, match="are no module's"):
        hooks.read_viewers({"core.office": {}}, None, "x")


def test_an_organization_brings_no_pack_py_so_none_of_the_tables(tmp_path):
    """An overlay has no owner to check an id by and no clash check: it may bring no pack.py at all, so no ROUTES."""
    root = tmp_path / "hook-root"
    shutil.copytree(HERE / "hook-root", root)
    (root / "pack.py").write_text("ROUTES = {}\n")
    with pytest.raises(ValueError, match="an overlay brings no pack.py"):
        packmod.load(str(root))


def test_a_module_may_not_take_a_subjects_address_or_a_part_types_word(pier):
    stage = next(m for m in pier.pack.modules if m.id == "stage")
    org = copy.copy(pier.pack)
    org.subjects = [{"type": "Plate", "path": "stage-own"}]
    with pytest.raises(ValueError, match="subjects are"):
        hooks.check_clash(org, stage, "module stage")
    part = copy.copy(stage)
    part.type_sources = {"Note": json.dumps({"id": "Note", "plural": "Stage note", "part_of": "of"})}
    with pytest.raises(ValueError, match="by a record route and by a part type"):
        hooks.check_clash(pier.pack, part, "module stage")
    other = copy.copy(stage)
    other.routes, other.viewers = {}, {}
    other.type_sources = {"Note": json.dumps({"id": "Note", "slug": "stage-note", "owner": "Plate", "hidden": True})}
    with pytest.raises(ValueError, match="by a record route and by a part type"):
        hooks.check_clash(pier.pack, other, "module other")


# ------------------------------------------------------------------------------------------------------ viewers
def test_the_viewer_frames_its_file_on_the_record_page(pier, web):
    ref = plate(pier, file=(b"x", "light.nvw", "application/octet-stream"))
    rid = ref.split("/", 1)[1]
    code, page = call(web, "GET", f"/records/{ref}", token(pier, "lee"))
    assert code == 200
    blob = next(re.finditer(rf"/stage-pass/frame/{rid}/([0-9a-f]{{64}})", page)).group(1)
    assert f'src="/stage-pass/frame/{rid}/{blob}"' in page and "Open in the stage" in page and "doc-office" in page
    other = plate(pier, "Plain", file=(b"x", "light.txt", "text/plain"))
    code, page = call(web, "GET", f"/records/{other}", token(pier, "lee"))
    assert code == 200 and "/stage-pass/frame/" not in page and "Open in the stage" not in page   # not its extension


def test_a_viewer_with_nothing_to_frame_says_so_in_its_words(pier, web, monkeypatch):
    ref = plate(pier, file=(b"x", "light.nvw", "application/octet-stream"))
    monkeypatch.setitem(pier.pack.viewers["stage.viewer"], "embed", lambda app, rec, a: "")
    code, page = call(web, "GET", f"/records/{ref}", token(pier, "lee"))
    assert code == 200 and "The stage is not set up." in page and "/stage-pass/frame/" not in page


def test_a_released_revision_is_shown_by_the_viewers_read_only_address(pier):
    from nova.web.server import App
    ref = plate(pier, file=(b"x", "light.nvw", "application/octet-stream"))
    rtype, rid = ref.split("/")
    data = pier.read_record(M(pier, "lee"), ref)
    html = App(pier, dev=False)._revision_files(pier.record_type(rtype), rtype, rid, data, [], 3)
    assert f'href="/records/{ref}/stage-note/file?revision=3"' in html and "Open read only" in html
    assert f'src="/records/{ref}/stage-note/file?revision=3&amp;embed=1"' in html


def _broken(*args):
    raise RuntimeError("the stage is broken")


@pytest.mark.parametrize("name", ["extension", "embed", "ways", "buttons", "refused"])
def test_a_viewer_that_raises_does_not_take_the_record_page_down(pier, web, monkeypatch, name):
    ref = plate(pier, file=(b"x", "light.nvw", "application/octet-stream"))
    monkeypatch.setitem(pier.pack.viewers["stage.viewer"], name, _broken)
    code, page = call(web, "GET", f"/records/{ref}", token(pier, "lee"))
    assert code == 200 and "light.nvw" in page and "Download" in page
    if name == "embed":
        assert "/stage-pass/frame/" not in page and "The stage is not set up." not in page


def test_a_viewer_that_answers_nonsense_is_passed_over(pier, web, monkeypatch):
    ref = plate(pier, file=(b"x", "light.nvw", "application/octet-stream"))
    monkeypatch.setitem(pier.pack.viewers["stage.viewer"], "embed", lambda app, rec, a: 7)
    code, page = call(web, "GET", f"/records/{ref}", token(pier, "lee"))
    assert code == 200 and "Download" in page and "doc-office" not in page


def test_a_revision_viewer_that_raises_leaves_the_download(pier, monkeypatch):
    from nova.web.server import App
    ref = plate(pier, file=(b"x", "light.nvw", "application/octet-stream"))
    rtype, rid = ref.split("/")
    data = pier.read_record(M(pier, "lee"), ref)
    monkeypatch.setitem(pier.pack.viewers["stage.viewer"], "revision", _broken)
    html = App(pier, dev=False)._revision_files(pier.record_type(rtype), rtype, rid, data, [], 3)
    assert "light.nvw" in html and "Download" in html and "Open read only" not in html


def test_every_viewer_commits_before_a_record_moves(pier):
    committed = pier.pack.viewers["stage.viewer"]["commit"].__globals__["COMMITTED"]
    committed.clear()
    ref = plate(pier)
    lee = M(pier, "lee")
    pier.update_record(lee, ref, {"name": "Pier lamp"})          # no move: nothing to commit
    assert committed == []
    pier.update_record(lee, ref, {"status": "closed"})           # a move: the viewer's commit is asked first
    assert committed == [("lee", ref)]


def test_a_viewers_saves_are_the_ones_a_form_that_moves_a_record_may_follow(pier):
    assert "Edited on the stage by " in hooks.edited_by(pier.pack)


# ------------------------------------------------------------------------------------- checks and environment
def test_a_modules_selfchecks_run_with_the_others(pier, monkeypatch):
    monkeypatch.setattr(selfcheck, "CHECKS", [])
    got = selfcheck.run_checks(env={}, modules=pier.pack.modules)
    assert [(r.name, r.ok, r.detail) for r in got] == [("stage answers", True, "the stage answers")]


def served(monkeypatch, modules):
    """``/api/selfcheck`` answering with ``modules``."""
    monkeypatch.setattr(selfcheck, "CHECKS", [])
    monkeypatch.setattr(selfcheck.Context, "status", lambda self: {"modules": modules})


def test_the_server_names_the_modules_it_runs_by_their_digests(pier):
    from nova.web.server import App
    stage = next(m for m in pier.pack.modules if m.id == "stage")
    app = App(pier, dev=False)
    app.tapas = True
    app.selfcheck_token = "t"
    got = app.api_selfcheck({"headers": {tapas.SELFCHECK_HEADER: "t", prefixmod.PEER_HEADER: "127.0.0.1"}})
    assert set(got["modules"]) == {"spaces", "stage"}   # the base organization's own, and the one here
    assert got["modules"]["stage"] == {"digest": stage.digest, "sha256": stage.module_sha256, "folder": str(stage.dir)}


def test_a_modules_checks_are_loaded_only_from_the_files_the_server_runs(pier, monkeypatch):
    stage = next(m for m in pier.pack.modules if m.id == "stage")
    served(monkeypatch, {"stage": {"digest": stage.digest, "sha256": stage.module_sha256}})
    assert [(r.name, r.ok) for r in selfcheck.run_checks(env={})] == [("stage answers", True)]
    for seal in ({"digest": "0" * 64, "sha256": stage.module_sha256}, {"digest": stage.digest, "sha256": "0" * 64},
                 {"digest": "", "sha256": stage.module_sha256}):
        served(monkeypatch, {"stage": seal})
        got = selfcheck.run_checks(env={})
        assert [(r.name, r.ok) for r in got] == [("module stage", False)], seal


def test_a_modules_passing_note_is_scrubbed(pier, monkeypatch):
    monkeypatch.setattr(selfcheck, "CHECKS", [])
    stage = copy.copy(next(m for m in pier.pack.modules if m.id == "stage"))
    stage.selfchecks = {"stage url": lambda ctx: "reached http://lee:hunter2@stage.test/ with k-123456789"}
    got = selfcheck.run_checks(env={"STAGE_TOKEN": "k-123456789"}, modules=[stage])
    assert got[0].ok and "hunter2" not in got[0].detail and "k-123456789" not in got[0].detail


def test_a_modules_environment_is_listed_in_the_help(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert "NOVA_STAGE_URL  where the stage answers" in out
    assert "NOVA_COLLABORA_CONVERT_URL" in out and "NOVA_COLLABORA_URL " not in out   # the core's converter; the editor is no module here


def test_an_edited_by_that_raises_is_left_out(pier, monkeypatch):
    monkeypatch.setitem(pier.pack.viewers["stage.viewer"], "edited_by", lambda: _broken())
    monkeypatch.setitem(pier.pack.viewers, "pit.viewer", {"extensions": ["nvq"], "edited_by": "Edited in the pit by "})
    assert hooks.edited_by(pier.pack) == ["Edited in the pit by "]
