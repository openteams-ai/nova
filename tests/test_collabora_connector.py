"""Collabora is a connector (``connectors/collabora``, #771): what is here while it is installed and what is not while it
isn't, two parts that edit the same files, a file on a record of another module's type, and the upgrade that brings it to an
organization that edited before. What the editor does is in tests/test_office*.py and tests/test_coedit*.py. Collabora's
discovery is a stand-in: nothing here needs a Collabora."""

import json
import shutil
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import defs
from chrome_helper import chrome_tab
from conftest import M, make_doc, workshop_overlay
from dmslib import collabora as cool, of
from notes import everyone_writes
from nova import connectors, hooks
from nova import pack as packmod
from nova.hub import Denied, Hub, Invalid
from nova.web.server import App, make_handler
from test_office import _open, _page, _words, mock_cool  # noqa: F401 - mock_cool is a fixture

SHIPPED = packmod.MODULES_DIR
ADDRESSES = [("GET", "/wopi/files/x"), ("POST", "/wopi/files/x/contents"), ("GET", "/cool/browser/x/cool.html"),
             ("GET", "/dms/office.js"), ("POST", "/dms/open")]


@pytest.fixture
def server(mock_cool, monkeypatch):
    """This server's environment names a Collabora."""
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://hub.test")
    return mock_cool


def _install(hub, name):
    hub.approve_module_code(M(hub, "amara"), name)
    hub.install_module(M(hub, "rana"), name)
    if name == "dms":
        everyone_writes(hub)


def _remove(hub, name):
    hub.uninstall_module(M(hub, "rana"), name, "done with it")
    hub.approve_module_removal(M(hub, "amara"), name)


def _typed(hub) -> str:
    """Bytes kept beside the records, as a save in the editor keeps them: the digest that names them."""
    return hub.add_file(M(hub, "rana"), "Document", _words_file("typed before"), "Typed.odt",
                        "application/vnd.oasis.opendocument.text")["blob"]


def _document(hub, title="Visitors"):
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", cool.blank_document("odt"), f"{title}.odt", cool.mime_of("odt"))
    rec = make_doc(hub, rana, {"title": title, "status": "draft", "file": att})
    return f"Document/{rec['id']}", att["blob"]


def _text(app, path) -> str:
    return _page(app, path)[2].decode()


def _served(app, method, path) -> int:
    return app.handle(method, path, {}, b"")[0]


# ------------------------------------------------------------------------------------------ installed, and not
def test_without_it_a_file_is_a_name_and_a_download_and_no_address_of_the_editors_answers(hub, server):
    _install(hub, "dms")
    hub.approve_module_code(M(hub, "amara"), "collabora")   # reviewed is not installed
    hooks.open_editor(hub)
    ref, blob = _document(hub)
    app = App(hub, dev=True)

    def closed():
        page = _text(app, f"/records/{ref}")
        assert "<b>Visitors.odt</b>" in page and "download>Download</a>" in page and "<iframe" not in page
        assert f"/records/{ref}/office/" not in page
        assert [(p, _served(app, m, p)) for m, p in ADDRESSES] == [(p, 404) for _, p in ADDRESSES]
        assert _served(app, "GET", f"/records/{ref}/office/file/{blob}") == 404

    closed()
    hub.install_module(M(hub, "rana"), "collabora")
    assert f'href="/records/{ref}/office/file/{blob}">Edit document</a>' in _text(app, f"/records/{ref}")
    assert _served(app, "GET", "/dms/office.js") == 200 and _served(app, "GET", "/wopi/files/x") == 401
    _remove(hub, "collabora")
    closed()


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [1440, 390])
def test_without_it_the_page_of_a_document_shows_the_file_and_its_download_in_a_browser(hub, server, width):
    _install(hub, "dms")
    hooks.open_editor(hub)
    ref, _ = _document(hub)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/records/{ref}", cookie=("nova_as", "rana"), window=(width, 900)) as (_, _, run):
            assert run("""(() => { const a = [...document.querySelectorAll('a[download]')].find((x) => x.textContent.trim() === 'Download');
              return [!!a && a.offsetParent !== null, document.querySelectorAll('iframe').length,
                      document.body.innerText.includes('Visitors.odt'), document.documentElement.scrollWidth <= innerWidth]; })()""") == [
                True, 0, True, True]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_what_a_module_written_for_an_earlier_document_control_asks_it_for_is_still_there(hub, server):
    """Document control 119 may be in force before the next version of a module that builds on it: what is typed is saved, and
    comments are read, as the one before asks for it."""
    _install(hub, "dms")
    _install(hub, "collabora")
    hooks.open_editor(hub)
    ref, blob = _document(hub)
    fid, _ = _open(hub.editor, hub, ref, blob, "rana")
    typed = _typed(hub)
    hub.db[of(hub).wopi.DRAFTS].update({"_id": fid}, {"$set": {"working": typed, "editors": [M(hub, "rana")["id"]]}})
    old = next(m.module for m in hub.pack.modules if m.id == "dms").lib

    for sess in list(hub.db[old.wopi.DRAFTS].find({"ref": ref, "working": {"$ne": None}})):
        old.wopi.Wopi(hub, None).commit(M(hub, "rana"), sess, reason="before the workflow's write")
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == typed
    assert old.filecomments.threads(old.filecomments.comments_in(_words_file("nobody said a thing"), "odt")) == []


def test_removing_it_with_a_file_open_saves_what_was_typed_and_ends_the_session(hub, server):
    _install(hub, "dms")
    _install(hub, "collabora")
    hooks.open_editor(hub)
    ref, blob = _document(hub)
    fid, _ = _open(hub.editor, hub, ref, blob, "rana")
    typed = _typed(hub)
    hub.db[of(hub).wopi.DRAFTS].update({"_id": fid}, {"$set": {"working": typed, "editors": [M(hub, "rana")["id"]]}})
    drafts = hub.db[of(hub).wopi.DRAFTS]

    _remove(hub, "collabora")
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == typed
    assert not drafts.get(fid).get("lock") and not drafts.get(fid).get("joined")
    assert hub.editor is None


def _words_file(words: str) -> bytes:
    from test_office import _odt
    return _odt(words)


def test_a_pass_for_one_record_opens_no_other_also_after_the_record_changed(hub, server):
    _install(hub, "dms")
    _install(hub, "collabora")
    hooks.open_editor(hub)
    (one, first), (two, second) = _document(hub, "Visitors"), _document(hub, "Keys")
    fid, token = _open(hub.editor, hub, one, first, "rana")
    other, _ = _open(hub.editor, hub, two, second, "rana")
    app = App(hub, dev=True)

    def check():
        assert _served(app, "GET", f"/wopi/files/{fid}?access_token={token}") == 200
        assert _served(app, "GET", f"/wopi/files/{other}?access_token={token}") == 401
        assert _served(app, "GET", f"/wopi/files/{other}/contents?access_token={token}") == 401

    check()
    hub.update_record(M(hub, "rana"), one, {"title": "Visitors and guests"})
    check()


# ------------------------------------------------------------------------------------------ on any type
def _binder(mods: Path) -> None:
    """A module of its own with one type that holds a file, in a field edited in the office editor."""
    d = mods / "binder"
    (d / "types").mkdir(parents=True)
    (d / "module.json").write_text(json.dumps({
        "module": {"requires_core": "1.288", "id": "binder", "name": "Binder", "version": "1", "summary": "Binders.",
                   "starts_with": {"schemes": {"binder-data": {a: ["everyone"] for a in ("view", "create", "edit")}}}},
        "schemes": [{"id": "binder-data", "name": "Binder records", "record_types": ["Binder"]}]}))
    (d / "types" / "Binder.json").write_text(json.dumps({
        "id": "Binder", "key": "BND", "label": "Binder", "plural": "Binders", "scheme": "binder-data", "title": "{name}",
        "field": [{"name": "name", "required": True}, {"name": "scan", "label": "Scan", "type": "attachment", "office": True}]}))


def _quill(mods: Path) -> None:
    """Another part that edits text documents."""
    d = mods / "quill"
    d.mkdir(parents=True)
    (d / "module.json").write_text(json.dumps({
        "module": {"requires_core": "1.288", "id": "quill", "name": "Quill", "version": "1", "summary": "Writes."}}))
    (d / "pack.py").write_text('''
def _nothing(*args):
    return None


VIEWERS = {"quill.office": {"extensions": ["odt"], "embed": lambda app, rec, a: "/quill/" + a["blob"]}}
EDITING = {"quill.office": {**{n: _nothing for n in ("host", "refusal", "check_plan", "edit", "file_of", "threads", "reply",
                                                    "offered", "make_blank", "page", "new_html")}, "blanks": {}}}
''')


@pytest.fixture
def own_modules(tmp_path, monkeypatch):
    mods = tmp_path / "modules"
    shutil.copytree(SHIPPED, mods, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    return mods


def test_a_file_on_a_record_of_another_modules_type_is_opened_by_its_field(hub, server, own_modules):
    _binder(own_modules)
    _install(hub, "binder")
    _install(hub, "collabora")   # with no document control here
    hooks.open_editor(hub)
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Binder", cool.blank_document("odt"), "Scan.odt", cool.mime_of("odt"))
    rec = hub.create_record(rana, "Binder", {"name": "A", "scan": att})
    ref = f"Binder/{rec['id']}"
    app = App(hub, dev=True)
    assert f'href="/records/{ref}/office/scan/{att["blob"]}">Edit document</a>' in _text(app, f"/records/{ref}")
    assert f'src="/records/{ref}/office/scan/{att["blob"]}?embed=1' in _text(app, f"/records/{ref}")
    pages = app
    pages._request_member = rana
    piece = pages.file_piece(hub.read_record(rana, ref), "scan")
    assert "<b>Scan.odt</b>" in piece and f"/records/{ref}/office/scan/{att['blob']}" in piece
    assert pages.file_piece(hub.read_record(rana, ref), "name") == ""


def test_of_two_that_edit_an_ending_the_first_installed_does_until_the_setting_says_otherwise(hub, server, own_modules):
    _quill(own_modules)
    _install(hub, "dms")
    _install(hub, "collabora")
    _install(hub, "quill")
    hooks.open_editor(hub)
    ref, blob = _document(hub)
    app = App(hub, dev=True)
    assert f"/records/{ref}/office/file/{blob}" in _text(app, f"/records/{ref}")
    assert f"/quill/{blob}" not in _text(app, f"/records/{ref}")
    with pytest.raises(Invalid, match="edits office files"):
        hub.set_organization(M(hub, "rana"), {"file_editor": "spaces"})
    hub.set_organization(M(hub, "rana"), {"file_editor": "quill"})
    assert f"/quill/{blob}" in _text(app, f"/records/{ref}") and hub.editor is None
    hub.set_organization(M(hub, "rana"), {"file_editor": ""})
    assert f"/records/{ref}/office/file/{blob}" in _text(app, f"/records/{ref}") and hub.editor is not None
    assert 'name="file_editor"' in _text(app, "/settings/organization")


# ------------------------------------------------------------------------------------------ an organization from before
def _document_control_before(d: Path) -> None:
    """Document control as it was when the editor was its own: today's files with the editor's beside them, registered under
    its ids, and no ``editor_for``."""
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(SHIPPED / "dms", d, ignore=shutil.ignore_patterns("__pycache__"))
    for f in (connectors.SHIPPED_DIR / "collabora" / "lib").glob("*.py"):
        shutil.copy(f, d / "lib" / f.name)
    editor = d / "lib" / "editor.py"
    text = editor.read_text()
    for part in ("wopi", "cool", "script", "office"):
        text = text.replace(f'"collabora.{part}"', f'"dms.{part}"')
    editor.write_text(text.replace('SELFCHECKS = {"collabora"', 'SELFCHECKS = {"collabora-before"'))
    with (d / "pack.py").open("a") as out:
        out.write("\nROUTES, VIEWERS, EDITING = lib.editor.ROUTES, lib.editor.VIEWERS, lib.editor.EDITING\n")
    def older(m):
        m["module"].update(version="118")
        del m["module"]["editor_for"]
    defs.edit(d / "module", older)


@pytest.fixture
def before(tmp_path, monkeypatch, own_modules):
    """An organization on the older document control, then Nova updated under it: the newer files are on disk and it starts.
    Returns a function that opens it, with a draft somebody has typed in and not made a version of."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://hub.test")

    def make(url: str | None):
        _document_control_before(own_modules / "dms")
        if url:
            monkeypatch.setenv("NOVA_COLLABORA_URL", url)
        hub = Hub(tmp_path / "org", pack=workshop_overlay())
        hub.install(workshop_overlay())
        _install(hub, "dms")
        hooks.open_editor(hub)
        ref, blob = _document(hub)
        fid = typed = None
        if url:
            fid, _ = _open(hub.editor, hub, ref, blob, "rana")
            typed = _typed(hub)
            hub.db["office_drafts"].update({"_id": fid}, {"$set": {"working": typed, "editors": [M(hub, "rana")["id"]]}})
        shutil.rmtree(own_modules / "dms")
        shutil.copytree(SHIPPED / "dms", own_modules / "dms", ignore=shutil.ignore_patterns("__pycache__"))
        h = Hub(tmp_path / "org")
        hooks.open_editor(h)
        return h, ref, blob, fid, typed
    return make


def _stands(h):
    return h.installed_modules(), h.module_version("dms"), sorted({k.partition(".")[0] for k, _ in hooks.editors(h.pack)})


def test_the_upgrade_installs_the_connector_with_one_approval_and_saves_what_was_open(before, server):
    h, ref, blob, fid, typed = before(server)
    assert _stands(h)[1:] == ("118", ["dms"])
    h.approve_module_code(M(h, "amara"), "dms")
    page = _text(App(h, dev=True), "/modules/dms")
    assert "The Collabora connector is installed with it" in page and server in page
    h.upgrade_module(M(h, "rana"), "dms")
    assert not h.module_problems and _stands(h)[1:] == ("119", ["collabora"]) and "collabora" in h.installed_modules()
    assert h.read_record(M(h, "rana"), ref)["file"]["blob"] == typed
    assert b"typed before" in _words(h, typed)
    app = App(h, dev=True)
    assert f'href="/records/{ref}/office/file/{typed}">Edit document</a>' in _text(app, f"/records/{ref}")
    assert type(h.editor) is of(h).wopi.Wopi

    installed = h.installed_modules()
    with pytest.raises((Invalid, Denied)):   # nothing of it is left to put into force
        h.approve_module_code(M(h, "amara"), "dms") and None or h.install_module(M(h, "rana"), "collabora")
    assert h.installed_modules() == installed
    assert [e["action"] for e in h.track.list(subject="module:collabora")].count("module.installed") == 1


def test_an_organization_with_no_collabora_set_gets_no_connector_and_is_not_told_of_one(before):
    h, ref, *_ = before(None)
    h.approve_module_code(M(h, "amara"), "dms")
    assert "connector is installed with it" not in _text(App(h, dev=True), "/modules/dms")
    h.upgrade_module(M(h, "rana"), "dms")
    assert "collabora" not in h.installed_modules() and h.module_version("dms") == "119"


def test_an_approval_that_is_refused_changes_nothing(before, server):
    h, ref, blob, fid, typed = before(server)
    h.approve_module_code(M(h, "amara"), "dms")
    was = _stands(h)
    with pytest.raises(Denied):
        h.upgrade_module(M(h, "amara"), "dms")   # who reviewed it, with no reason
    assert _stands(h) == was and h.read_record(M(h, "rana"), ref)["file"]["blob"] == blob


def test_where_the_connector_cannot_go_in_the_module_does_not_either(before, server, monkeypatch):
    h, ref, blob, fid, typed = before(server)
    h.approve_module_code(M(h, "amara"), "dms")
    was = _stands(h)
    put = Hub._put_module_in

    def refused(self, actor, m, *args):
        if m.id == "collabora":
            raise Invalid("it does not fit")
        return put(self, actor, m, *args)
    monkeypatch.setattr(Hub, "_put_module_in", refused)
    with pytest.raises(Invalid, match="does not fit"):
        h.upgrade_module(M(h, "rana"), "dms")
    assert _stands(h) == was and h.read_record(M(h, "rana"), ref)["file"]["blob"] == blob
