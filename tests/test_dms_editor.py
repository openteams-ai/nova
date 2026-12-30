"""The office editor is the Collabora connector's (``connectors/collabora/lib/editor.py``, #771): what it registers in the
tables of ``nova/hooks.py``, that it comes and goes with the connector, that a file left open goes on when it is loaded
anew, and what an organization without it sees. What the editor does is in tests/test_office*.py and tests/test_coedit*.py."""

import json
import re
import shutil
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import defs
import nova
from conftest import M, dms_org, make_doc, overlay_on, remove_module, workshop_overlay
from dmslib import SCRIPT, collabora as cool, of
from nova import cli, connectors, hooks, schema, selfcheck
from nova import pack as packmod
from nova.hub import Hub, Invalid
from nova.mentions import mentions_of
from nova.web.server import App
from nova.workflows import DefinitionError
from test_office import _open, _page, _save, _versions, _words, docs, mock_cool  # noqa: F401 - docs and mock_cool are fixtures

HERE = Path(__file__).parent
MODULES = packmod.MODULES_DIR


@pytest.fixture(scope="module")
def dms():
    """The connector as its files give it, in no organization."""
    return packmod.load_module(str(connectors.SHIPPED_DIR / "collabora"))


# ------------------------------------------------------------------------------------------- what it registers
def test_the_addresses_are_the_ones_collabora_and_open_pages_know(dms):
    """Collabora, the pages people have open and the settings of a deployment hold these: none of them moves."""
    pack = SimpleNamespace(routes=dms.routes)
    assert {k: (s["kind"], s.get("prefix") or s["segment"], s.get("side", False)) for k, s in dms.routes.items()} == {
        "collabora.wopi": ("own", ["/wopi/"], True), "collabora.cool": ("pass", ["/cool/"], False),
        "collabora.script": ("own", ["/dms/"], False), "collabora.office": ("record", "office", False)}
    assert [hooks.on_side(pack, p) for p in ("/wopi/files/x/contents", "/cool/cool/ws", SCRIPT)] == [True, False, False]
    assert {m for m, _, _ in hooks.record_routes(pack, "/records/Document/d1/office/file/new")} == {"GET", "POST"}
    assert dms.editing["collabora.office"]["page"]("Document", "d1", "file", "ab") == "/records/Document/d1/office/file/ab"


@pytest.mark.parametrize("tables, words", [
    ({"routes": {"x.a": {"kind": "own", "prefix": ["/wopi/"]}}}, "/wopi/ clashes with /wopi/, which collabora.wopi serves"),
    ({"routes": {"x.a": {"kind": "pass", "prefix": ["/cool/"]}}}, "/cool/ clashes with /cool/, which collabora.cool serves"),
    ({"routes": {"x.a": {"kind": "record", "segment": "office"}}}, "office is already served (collabora.office)"),
    ({"viewers": {"x.a": {"extensions": ["docx"]}}}, ".docx is already shown by collabora.office"),   # (one that edits may)
])
def test_no_other_part_takes_what_the_editor_holds(dms, tables, words):
    pack = SimpleNamespace(routes=dms.routes, viewers=dms.viewers, editing=dms.editing, subjects=[])
    with pytest.raises(ValueError) as no:
        hooks.check_clash(pack, SimpleNamespace(**tables), "module x")
    assert words in str(no.value)


def test_a_part_type_made_on_the_web_may_not_be_named_for_the_editors_pages(hub):
    """``office`` follows a record's address for the editor's pages while the module is there: a part type with that slug would
    stand in their way (``Hub.check_type``). It was a word of the core's before."""
    part = json.dumps({"id": "Office", "label": "Office", "plural": "Offices", "scheme": "workshop-service", "slug": "office",
                       "part_of": "customer", "title": "{name}",
                       "field": [{"name": "name", "type": "string"},
                                 {"name": "customer", "type": "reference", "target": ["Customer"], "required": True}]})

    def said():
        try:
            schema.parse(part, hub)
        except DefinitionError as exc:
            return exc.problems
        return []
    assert said() == []
    dms_org(hub)
    assert said() == ["slug: 'office' already follows a record's address here (pages a module answers): give this part another one"]


def test_the_settings_keep_their_names_and_are_listed_in_the_help(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    for name, words in [("NOVA_COLLABORA_URL", "office documents (Collabora): the address of the editor"),
                        ("NOVA_WOPI_BASE", "the address Collabora calls Nova back on"),
                        ("NOVA_COLLABORA_DISCOVERY_URL", "Collabora's discovery, as Nova reaches it"),
                        ("NOVA_COLLABORA_CONVERT_URL", "Collabora as the hub reaches it, to read office files for agents")]:
        assert f"  {name}  {words}" in out, name


def test_the_self_check_asks_collabora_when_the_server_says_it_runs_the_module(dms, monkeypatch):
    """The modules whose checks run are those the running server names, read from the files it runs."""
    monkeypatch.setattr(selfcheck, "CHECKS", [])
    monkeypatch.setattr(selfcheck.Context, "status",
                        lambda self: {"modules": {"collabora": {"digest": dms.digest, "sha256": dms.module_sha256}}})
    [got] = selfcheck.run_checks(env={"NOVA_COLLABORA_OFF": "no room"})
    assert (got.name, got.ok, got.detail) == ("collabora", True, "Collabora is off in this pod: no room")
    [got] = selfcheck.run_checks(env={"NOVA_COLLABORA_LOCAL": "10.0.0.5:9982"})
    assert (got.name, got.ok) == ("collabora", False) and "is not a loopback address" in got.detail


# ------------------------------------------------------------------------------------------- the editor page's script
def test_the_editor_page_takes_its_script_from_the_module_and_nothing_else_is_there(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    for frame in ("", "?embed=1"):
        page = _page(app, f"/records/{ref}/office/file/{blob}{frame}")[2].decode()
        assert f'<script src="{SCRIPT}" defer></script>' in page and "/static/office.js" not in page
    code, headers, body = app.handle("GET", SCRIPT, {"host": "127.0.0.1:8204"}, b"")   # nobody signed in, as for any script
    assert (code, headers) == (200, {"Content-Type": "text/javascript; charset=utf-8"}) and b"office-frame" in body
    for method, path in (("POST", SCRIPT), ("GET", "/dms/"), ("GET", "/dms/other.js"), ("GET", "/dms/office.js/")):
        assert app.handle(method, path, {"host": "127.0.0.1:8204"}, b"")[0] == 404, (method, path)


# ------------------------------------------------------------------------------------- it comes and goes with the module
def test_without_document_control_a_file_is_a_box_to_download_and_no_address_of_the_editors_answers(monkeypatch, mock_cool):
    """An organization with no module that shows or edits office files, on a server that has Collabora: its record's page
    offers the file to download, says nothing of an editor, and none of the editor's addresses is there."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setattr(packmod, "MODULES_DIR", HERE / "packs" / "edit-modules")
    pack = overlay_on(str(HERE / "packs" / "edit-root"))
    h = Hub(None, pack=pack)
    h.install(pack)
    h.pack.editing.clear()                                         # the desk of tests/test_module_editing.py, put away
    app, lee = App(h, dev=True), M(h, "lee")
    att = h.add_file(lee, "Sheet", cool.blank_document("docx"), "Rota.docx", cool.mime_of("docx"))
    ref = f"Sheet/{h.create_record(lee, 'Sheet', {'name': 'Rota', 'status': 'open', 'file': att})['id']}"
    code, _, body = _page(app, f"/records/{ref}", "lee")
    page = body.decode()
    assert code == 200 and h.editor is None
    line = page.split('<p class="rec-file-head">', 1)[1].split("</p>", 1)[0]
    assert "<b>Rota.docx</b>" in line and "1 KB" in line and re.findall(r'href="([^"]*)"', line) == [f"/records/{ref}/files/{att['blob']}"]   # Download, and no other way in
    assert "Collabora" not in page and "Edit together" not in page and "/office/" not in page and "<iframe" not in page
    for path in ("/wopi/files/x?access_token=y", "/cool/browser/x/cool.html", SCRIPT, "/static/office.js",
                 f"/records/{ref}/office/file/{att['blob']}"):
        assert _page(app, path, "lee")[0] == 404, path


def test_the_editor_goes_with_the_module_and_a_move_no_longer_asks_it(hub, mock_cool, monkeypatch):
    """Nothing of the module is left holding the organization once it is taken out: no host, no address, no step before a move."""
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    dms_org(hub)
    app = App(hub, dev=True)
    assert type(hub.editor) is of(hub).wopi.Wopi and len(hooks.commits(hub.pack)) == 1
    asked = []
    monkeypatch.setattr(of(hub).wopi.Wopi, "commit_pending", lambda self, member, ref: asked.append(ref))
    ref = "Document/rota"
    [commit] = hooks.commits(hub.pack)
    commit(hub, M(hub, "rana"), ref)
    assert asked == [ref]
    remove_module(hub, M(hub, "rana"), "collabora")
    assert hub.editor is None and not hooks.commits(hub.pack) and not hooks.editing(hub.pack) and len(asked) == 1
    assert app.handle("GET", "/wopi/files/x?access_token=y", {}, b"")[0] == 404
    commit(hub, M(hub, "rana"), ref)                               # one asked for while it was going: there is nothing to ask
    assert len(asked) == 1


def test_a_file_open_in_the_editor_goes_on_when_the_module_is_loaded_anew(docs, mock_cool, monkeypatch):
    """The module's code is loaded again while Nova runs (another process upgraded it, say): another host is built in the
    place of the one there was, and whoever has a file open goes on with the same address and token, their saved words kept."""
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://hub.test")
    app = App(hub, dev=True)
    was, code = hub.editor, of(hub)
    fid, token = _open(was, hub, ref, blob, "rana")
    assert _save(was, hub, ref, blob, "typed before", exit_save=False)[0] == 200    # kept, and not a version yet
    new = packmod.forked(hub.pack)
    packmod.remove_module(new, next(m for m in new.modules if m.id == "collabora"))
    packmod.add_module(new, packmod.load_module(str(connectors.SHIPPED_DIR / "collabora")))
    hub.pack = new
    hub._defs_reset()
    assert of(hub) is not code and hub.editor is not was and type(hub.editor) is of(hub).wopi.Wopi
    code, _, body = app.handle("GET", f"/wopi/files/{fid}?access_token={token}", {}, b"")
    assert code == 200 and json.loads(body)["UserCanWrite"] is True
    code, _, body = app.handle("GET", f"/wopi/files/{fid}/contents?access_token={token}", {}, b"")
    assert code == 200 and b"typed before" in _words(hub, hub.editor.db.get(fid)["working"])
    n = len(_versions(hub, ref))
    hub.editor.commit_pending(M(hub, "rana"), ref)                 # a move asks it: the words become a version
    assert len(_versions(hub, ref)) == n + 1
    assert b"typed before" in _words(hub, hub.read_record(M(hub, "rana"), ref)["file"]["blob"])


def test_between_novas_update_and_the_review_of_the_connector_nothing_is_edited_and_after_it_the_same_file_goes_on(
        tmp_path, monkeypatch, mock_cool):
    """The version in force took the editor from the core (as dms 90 does), and Nova was updated to one that has none: the copy
    that is kept no longer loads, so the module does not run until a policy owner has reviewed the new version and it is
    upgraded. Until then a file is a box to download, an edit is refused in words, and a move goes on without the editor; after
    it, a file that was open before is saved from where it was."""
    from builders import dms as dms_data
    shipped, d = connectors.SHIPPED_DIR / "collabora", tmp_path / "connectors" / "collabora"
    shutil.copytree(shipped, d, ignore=shutil.ignore_patterns("__pycache__"))
    defs.edit(d / "connector", lambda m: m["connector"].update(version="0"))
    (d / "pack.py").write_text((d / "pack.py").read_text() + "\nfrom nova import not_there_yet  # noqa: E402, F401\n")
    monkeypatch.setattr(nova, "not_there_yet", ModuleType("nova.not_there_yet"), raising=False)   # what the core had then
    monkeypatch.setattr(connectors, "SHIPPED_DIR", d.parent)
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://hub.test")
    hub = Hub(tmp_path / "before", pack=workshop_overlay())
    hub.install(workshop_overlay())
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve_module_code(amara, "dms")
    hub.install_module(rana, "dms")
    hub.approve_module_code(amara, "collabora")
    hub.install_module(rana, "collabora")
    hooks.open_editor(hub)
    dms_data.build(hub)
    app = App(hub, dev=True)
    file = hub.add_file(rana, "Document", cool.blank_document("odt"), "Visitors.odt", cool.mime_of("odt"))
    ref = f"Document/{make_doc(hub, rana, {'title': 'Visitors', 'status': 'draft', 'file': file})['id']}"
    fid, token = _open(hub.editor, hub, ref, file["blob"], "rana")
    assert _save(hub.editor, hub, ref, file["blob"], "typed before", exit_save=False)[0] == 200

    shutil.rmtree(d)                                               # Nova is updated: the newer files are on disk, and it starts
    shutil.copytree(shipped, d, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.delattr(nova, "not_there_yet")
    h = Hub(tmp_path / "after")
    hooks.open_editor(h)
    app = App(h, dev=True)
    assert "kept in the database does not load (cannot import name 'not_there_yet' from 'nova'" in h.module_problems["collabora"]
    assert h.editor is None and h.module_other_version("collabora")["waits"]
    page = _page(app, f"/records/{ref}")[2].decode()
    assert "<b>Visitors.odt</b>" in page and "download>Download</a>" in page
    assert "/office/file/" not in page and "<iframe" not in page
    assert app.handle("GET", f"/wopi/files/{fid}?access_token={token}", {}, b"")[0] == 404
    assert _page(app, "/modules/collabora")[0] == 200
    with pytest.raises(Invalid, match="nothing here makes blank files"):
        h.set_organization(M(h, "rana"), {"blank_kinds": ["docx"]})
    assert mentions_of(h).edit_refusal(M(h, "rana"), {}) == "documents are not edited here"    # what an agent asked to edit is told

    h.approve_module_code(M(h, "amara"), "collabora")
    h.upgrade_module(M(h, "rana"), "collabora")
    assert not h.module_problems and type(h.editor) is of(h).wopi.Wopi
    assert f'href="/records/{ref}/office/file/{file["blob"]}">Edit document</a>' in _page(app, f"/records/{ref}")[2].decode()
    code, _, body = app.handle("GET", f"/wopi/files/{fid}?access_token={token}", {}, b"")
    assert code == 200 and json.loads(body)["UserCanWrite"] is True
    h.editor.commit_pending(M(h, "rana"), ref)
    v = h.read_record(M(h, "rana"), ref)
    assert b"typed before" in _words(h, v["file"]["blob"])
