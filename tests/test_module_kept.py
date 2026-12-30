"""The modules kept in the database (``nova/module_store.py``): Nova runs the copy put into force, whatever version comes with
it now, or none; only files the signed track names ever run; a newer version waits for a review and an upgrade while the one
in force goes on; a database set up before keeps copies at open. The organization: "harbour", a copy of tests/packs/thin-root,
which requires the module kit (tests/packs/thin-modules); beside it the module pump, written here, whose one action says
which version of its code it is."""

import html
import json
import multiprocessing
import secrets
import shutil
from pathlib import Path

import pytest

from conftest import M, remove_module
from nova import cli, contract, module_store, overlay_store
from nova import pack as packmod
from nova import seed as seedmod
from nova.hub import Denied, Hub, Invalid
from nova.web.server import App
from oldhub import before_copies, lose_copies
from test_seed_trust import put_rows, reseal, rows

HERE = Path(__file__).parent / "packs"
IGNORE = shutil.ignore_patterns("__pycache__")
AUTOMATION = {"id": "fixture", "kind": "automation", "name": "Fixture", "status": "active"}
CODE = '''
def act_hello(engine, run, step, params, actor):
    return {{"summary": "{says}"}}


ACTIONS = {{"{mid}.hello": act_hello}}
'''


def shipped_modules(tmp_path, monkeypatch) -> Path:
    """The modules that come with this Nova: a folder a test may change, as an update of Nova does."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    mods = tmp_path / "modules"
    shutil.copytree(HERE / "thin-modules", mods, ignore=IGNORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    return mods


@pytest.fixture(autouse=True)
def mods(tmp_path, monkeypatch):
    return shipped_modules(tmp_path, monkeypatch)


def _pump(mods, version="1", mid="pump", says=None, requires_core="1.1", label="Pump", **unit) -> Path:
    """The module as it comes with Nova at ``version``: one type and one action."""
    d = mods / mid
    (d / "types").mkdir(parents=True, exist_ok=True)
    kind = mid.title()
    (d / "module.json").write_text(json.dumps({
        "module": {"requires_core": requires_core, "id": mid, "name": label, "version": version, "summary": "Pumps.",
                   "changes": [f"Version {version}."], "requires": [], **unit},
        "schemes": [{"id": f"{mid}-data", "name": f"{label} records", "record_types": [kind]}]}))
    (d / "types" / f"{kind}.json").write_text(json.dumps({
        "id": kind, "key": kind[:3].upper(), "label": label, "plural": label + "s", "scheme": f"{mid}-data", "title": "{name}",
        "field": [{"name": "name", "required": True}]}))
    (d / "pack.py").write_text(CODE.format(says=says or f"version {version}", mid=mid))
    return d


def _overlay(tmp_path) -> Path:
    d = tmp_path / "overlays" / "harbour"
    if not d.exists():
        shutil.copytree(HERE / "thin-root", d, ignore=IGNORE)
    return d


def _organization(tmp_path, mods, monkeypatch=None):
    """``(the state directory, the hub)`` with kit and pump installed; with ``monkeypatch``, as before copies were kept."""
    state, d = tmp_path / "state", _overlay(tmp_path)
    hub = Hub(state, pack=str(d))
    _pump(mods)

    def install():
        hub.install(str(d))
        _put_in(hub, "pump")
    if monkeypatch:
        with before_copies(hub, monkeypatch):
            install()
    else:
        install()
    return state, hub


def _put_in(hub, mid):
    hub.approve_module_code(M(hub, "lee"), mid)
    return hub.upgrade_module(M(hub, "kai"), mid) if mid in hub.installed_modules() else hub.install_module(M(hub, "kai"), mid)


def _says(hub, mid="pump"):
    """What the module's action answers in this hub; None when its code does not run."""
    fn = hub.pack.actions.get(f"{mid}.hello")
    return fn(None, None, None, {}, None)["summary"] if fn else None


def _stopped(hub, mid="pump") -> str:
    """Why the module does not run, once it is seen that nothing of it does."""
    st = hub.module_status(mid)
    assert st["state"] == "not_running" and mid not in {m.id for m in hub.pack.modules}
    assert _says(hub, mid) is None
    return st["why"]


def _events(hub, action, mid="pump"):
    return list(hub.db.events.find({"action": action, "subject": f"module:{mid}"}))


def _files(where, mid="pump"):
    return module_store.read_folder(where, mid)


def _digest(mods, mid="pump"):
    return module_store.digest_of(_files(mods / mid, mid))


def _copies(hub, mid="pump"):
    return {d["_id"].partition("@")[2] for d in hub.db[module_store.COLLECTION].find({"module": mid})}


def _doc(hub, mid="pump"):
    [doc] = hub.db[module_store.COLLECTION].find({"module": mid})
    return doc


def _with_file(doc, path, data):
    return {**doc, "files": [{"path": f["path"], "data": data if f["path"] == path else f["data"]} for f in doc["files"]]}


# ------------------------------------------------------------------------------------------------ kept and run
def test_an_install_keeps_the_files_names_them_on_the_track_and_runs_them_unpacked(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    again = Hub(state)
    for mid in ("kit", "pump"):   # one the overlay requires, one a policy owner added
        [event] = _events(hub, "module.installed", mid)
        assert event["data"]["files"] == _digest(mods, mid) and _copies(hub, mid) == {_digest(mods, mid)}
        assert module_store.contents(hub.db, mid, event["data"]["files"]) == _files(mods / mid, mid)
        m = next(m for m in again.pack.modules if m.id == mid)
        assert m.dir == (state / "modules").resolve() / event["data"]["files"] / mid
        assert not _events(again, "module.files_kept", mid)
    assert _says(hub) == _says(again) == "version 1"
    assert "facts" in vars(next(m for m in again.pack.modules if m.id == "kit").module)
    assert not again.module_problems and again.track.verify()["ok"]


def test_a_newer_version_waits_for_a_review_and_an_upgrade_while_the_one_in_force_runs(tmp_path, mods):
    state, served = _organization(tmp_path, mods)
    first = _digest(mods)
    _pump(mods, "2")
    hub = Hub(state)
    assert _says(hub) == _says(served) == "version 1" and hub.module_version("pump") == "1" and not hub.module_problems
    offered = hub.offered_module("pump")
    assert (offered.version, offered.folder, offered.origin) == ("2", mods / "pump", "nova")
    other = hub.module_other_version("pump")
    assert other["waits"] and other["words"] == ("version 2 came with this Nova and waits for review; version 1, in force, "
                                                 "goes on running until then")
    with pytest.raises(Denied, match="has not been reviewed"):
        hub.upgrade_module(M(hub, "kai"), "pump")
    hub.approve_module_code(M(hub, "lee"), "pump")
    assert "waits to be put in force" in hub.module_other_version("pump")["words"]
    assert _says(Hub(state)) == "version 1"   # reviewed is not in force
    hub.upgrade_module(M(hub, "kai"), "pump")
    assert _says(hub) == "version 2" == _says(Hub(state)) and hub.offered_module("pump") is None
    assert hub.module_other_version("pump") is None and _copies(hub) == {first, _digest(mods)}
    assert _events(hub, "module.upgraded")[0]["data"]["files"] == _digest(mods)
    assert served.sync_modules() and _says(served) == "version 2"


def test_the_copies_kept_are_the_one_in_force_and_the_one_before(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    seen = [_digest(mods)]
    for version in ("2", "3"):
        _pump(mods, version)
        _put_in(hub, "pump")
        seen.append(_digest(mods))
        assert _copies(hub) == set(seen[-2:])
    hub.upgrade_module(M(hub, "kai"), "pump")   # the one in force put in again: the one before it stays
    assert _copies(hub) == set(seen[-2:]) and _copies(hub, "kit") == {_digest(mods, "kit")}


def test_a_module_that_no_longer_comes_with_nova_runs_is_listed_and_can_be_removed(tmp_path, mods, capsys):
    state, hub = _organization(tmp_path, mods)
    made = hub.create_record(AUTOMATION, "Pump", {"name": "Bilge"})
    shutil.rmtree(mods / "pump")
    shutil.rmtree(mods / "kit")   # one the overlay requires, with the access classes the overlay names
    hub = Hub(state)
    assert _says(hub) == "version 1" and hub.pack_problem is None and not hub.module_problems
    assert hub.modules_here() == ["kit", "pump", "spaces"] and hub.offered_module("pump") is None
    assert hub.module_other_version("pump")["words"] == "this Nova does not come with it: the copy the organization keeps runs"
    plan = hub.module_plan("pump")   # the one in force is what there is to look at
    assert plan["version"] == "1" and not plan["needs_review"] and not plan["changed"]
    app = App(hub, dev=False)
    req = {"me": M(hub, "lee"), "query": {}, "path": "/records/NovaModule", "headers": {}}
    page = str(app.page_records(req, "NovaModule"))
    assert "/records/NovaModule/pump" in page and "This Nova does not come with it" in page and "<td>Running<br>" in page
    assert 'action="/modules/pump/remove"' in str(app.page_module(req, "pump"))
    cli.main(["--state", str(state), "module", "list"])
    assert "this Nova does not come with it" in capsys.readouterr().out
    remove_module(hub, M(hub, "lee"), "pump", "not used")
    hub = Hub(state)
    assert hub.installed_modules() == ["spaces", "kit"] and not _copies(hub) and _copies(hub, "kit")   # nothing reads them
    assert hub.records.read("Pump", made["id"])["name"] == "Bilge"
    with pytest.raises(Invalid, match="no module at pump"):
        hub.approve_module_code(M(hub, "lee"), "pump")


def test_the_overlay_is_read_on_the_modules_in_force_whatever_came_with_nova(tmp_path, mods):
    """The new kit has neither the type nor the access class the overlay names, or does not read at all."""
    state, _ = _organization(tmp_path, mods)
    doc = json.loads((mods / "kit" / "module.json").read_text())
    for broken in (json.dumps({**doc, "schemes": [], "module": {**doc["module"], "version": "2"}}), "{"):
        (mods / "kit" / "module.json").write_text(broken)
        hub = Hub(state)
        assert hub.pack_problem is None and not hub.module_problems and hub.record_type("Widget") is not None
        d = _overlay(tmp_path)
        p = json.loads((d / "pack.json").read_text())
        (d / "pack.json").write_text(json.dumps({**p, "record_labels": {"Widget": f"Widget {len(broken)}"}}))
        hub.review_pack(M(hub, "lee"))
        hub.upgrade_pack(M(hub, "kai"))
        assert Hub(state).pack_problem is None
    assert "is not offered" in hub.module_other_version("kit")["words"]


def test_an_overlay_may_go_on_naming_the_access_class_of_a_module_that_no_longer_comes_with_nova(tmp_path, mods):
    _pump(mods)
    d = _overlay(tmp_path)
    p = json.loads((d / "pack.json").read_text())
    p["access"]["schemes"]["pump-data"] = {"view": ["kit-lead"]}   # pump is installed beside what the overlay requires
    (d / "pack.json").write_text(json.dumps(p))
    state, _ = _organization(tmp_path, mods)
    shutil.rmtree(mods / "pump")
    hub = Hub(state)
    assert hub.pack_problem is None and _says(hub) == "version 1"
    (d / "pack.json").write_text(json.dumps({**p, "record_labels": {"Widget": "Gauge"}}))
    hub.review_pack(M(hub, "lee"))
    hub.upgrade_pack(M(hub, "kai"))
    assert Hub(state).pack_problem is None


def test_an_overlay_that_needs_a_newer_module_than_the_one_in_force_waits_for_its_upgrade(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    d = _overlay(tmp_path)
    p = json.loads((d / "pack.json").read_text())
    p["organization"]["requires"] = ["kit>=2"]
    (d / "pack.json").write_text(json.dumps(p))
    k = json.loads((mods / "kit" / "module.json").read_text())
    k["module"]["version"] = "2"
    (mods / "kit" / "module.json").write_text(json.dumps(k))
    hub.review_pack(M(hub, "lee"))
    with pytest.raises(Invalid, match=r"builds on kit 1 \(needs 2 or later\): upgrade it first, then the organization pack"):
        hub.upgrade_pack(M(hub, "kai"))
    gadget = {"label": "Gadget", "plural": "Gadgets"}   # a type only the newer kit has
    p["subjects"].append({"type": "Gadget", "path": "gadgets", **gadget})
    p.pop("portal")   # (which is about the one subject)
    (d / "pack.json").write_text(json.dumps(p))
    k["schemes"][0]["record_types"].append("Gadget")
    (mods / "kit" / "module.json").write_text(json.dumps(k))
    widget = json.loads((mods / "kit" / "types" / "Widget.json").read_text())
    (mods / "kit" / "types" / "Gadget.json").write_text(json.dumps({**widget, "id": "Gadget", **gadget}))
    with pytest.raises(Invalid, match="Gadget.*a newer version of kit waits: .* upgrade the module first"):
        hub.review_pack(M(hub, "lee"))
    _put_in(hub, "kit")
    hub.review_pack(M(hub, "lee"))
    hub.upgrade_pack(M(hub, "kai"))
    assert Hub(state).pack_problem is None


def test_an_organization_is_not_set_up_on_a_module_too_old_for_it(tmp_path, mods):
    d = _overlay(tmp_path)
    p = json.loads((d / "pack.json").read_text())
    p["organization"]["requires"] = ["kit>=2"]
    (d / "pack.json").write_text(json.dumps(p))
    hub = Hub(tmp_path / "state")
    with pytest.raises(Invalid, match=r"builds on kit 1 \(needs 2 or later\)"):
        hub.install(str(d))
    assert not hub.installed_modules()


# ------------------------------------------------------------------------------- nothing runs that the track did not seal
HARM = ["the code", "the code, and the id to match", "a definition", "a file more", "a hostile path", "whose it is", "no such row",
        "under another id"]


@pytest.mark.parametrize("on_disk", ["another version", "nothing", "the one in force"])
@pytest.mark.parametrize("harm", HARM)
def test_a_copy_that_is_not_the_one_put_into_force_never_runs(tmp_path, mods, harm, on_disk):
    """Changed in the database: the module does not run, unless the files that came with Nova are the very ones put into
    force; then those run, and the copy is put right."""
    state, hub = _organization(tmp_path, mods)
    doc, sneaky = _doc(hub), CODE.format(says="sneaky", mid="pump").encode()
    if harm.startswith("the code"):
        doc = _with_file(doc, "pack.py", sneaky)
    elif harm == "a definition":
        was = next(f["data"] for f in doc["files"] if f["path"] == "types/Pump.json")
        doc = _with_file(doc, "types/Pump.json", was.replace(b'"Pumps"', b'"Others"'))
    elif harm == "a file more":
        doc = {**doc, "files": [*doc["files"], {"path": "lib/more.py", "data": b"x = 1\n"}]}
    elif harm == "a hostile path":
        doc = {**doc, "files": [*doc["files"], {"path": "../../../escaped.py", "data": b"x = 1\n"}]}
    elif harm == "whose it is":
        doc = {**doc, "module": "kit"}
    hub.db[module_store.COLLECTION].delete({"_id": doc["_id"]})
    if harm == "under another id":
        doc = {**doc, "_id": "pump@" + "0" * 64}
    elif harm.endswith("the id to match"):
        files = sorted(((f["path"], bytes(f["data"])) for f in doc["files"]), key=lambda x: x[0].encode())
        doc = {**doc, "_id": f"pump@{module_store.digest_of(files)}"}
    if harm != "no such row":
        hub.db[module_store.COLLECTION].replace(doc)
    shutil.rmtree(state / "modules")
    if on_disk == "another version":
        _pump(mods, "2")
    elif on_disk == "nothing":
        shutil.rmtree(mods / "pump")
    again = Hub(state)
    assert not list(tmp_path.rglob("escaped.py"))
    if on_disk == "the one in force":
        assert _says(again) == "version 1" and _digest(mods) in _copies(again)
        shutil.rmtree(mods / "pump")
        assert _says(Hub(state)) == "version 1"   # from the copy, whole again
        assert not _events(again, "module.files_kept")   # the track named these files already
        return
    why = _stopped(again)
    assert "the copy of the pump module kept in the database does not read" in why
    assert ("does not come with the module" if on_disk == "nothing" else "reviewed") in why
    assert again.pack_problem is None and "kit" in {m.id for m in again.pack.modules}   # the rest runs


def test_changed_unpacked_files_are_put_right_and_never_run(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    unpacked = state / "modules" / _digest(mods) / "pump"
    _pump(mods, "2")
    (unpacked / "pack.py").write_text(CODE.format(says="sneaky", mid="pump"))
    (unpacked / "lib").mkdir()
    (unpacked / "lib" / "more.py").write_text("raise RuntimeError('ran')\n")
    again = Hub(state)
    assert _says(again) == "version 1" and not again.module_problems and not (unpacked / "lib").exists()
    # another version's folder under the name of the one in force
    shutil.rmtree(unpacked)
    shutil.copytree(mods / "pump", unpacked)
    assert _says(Hub(state)) == "version 1"
    # and a hub that is running brings in another version only through the same check
    (state / "modules" / _digest(mods) / "pump").mkdir(parents=True)
    (state / "modules" / _digest(mods) / "pump" / "pack.py").write_text(CODE.format(says="sneaky", mid="pump"))
    _put_in(again, "pump")
    assert _says(again) == "version 2" == _says(Hub(state))


def test_a_setting_or_a_row_puts_no_module_into_force(tmp_path, mods):
    """A module nobody installed, written among the installed ones with a copy of its files; and one that was removed."""
    state, hub = _organization(tmp_path, mods)
    _pump(mods, mid="valve", label="Valve")
    module_store.keep(hub.db, "valve", _files(mods / "valve", "valve"), "1", "lee")
    kept = _doc(hub)
    remove_module(hub, M(hub, "lee"), "pump", "not used")
    hub.db[module_store.COLLECTION].replace(kept)
    hub.db.set_setting("modules", ["kit", "pump", "valve"])
    again = Hub(state)
    assert "no signed install" in _stopped(again, "valve") and "was removed" in _stopped(again, "pump")
    assert not hub.sync_modules() or (_says(hub) is None and _says(hub, "valve") is None)   # nor in a hub that is running


def test_a_folder_under_another_modules_name_is_never_that_module(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    lose_copies(hub, "pump")
    shutil.rmtree(mods / "pump")
    _pump(mods, mid="valve", label="Valve")
    shutil.move(mods / "valve", mods / "pump")
    again = Hub(state)
    assert _stopped(again) and _says(again, "valve") is None   # nor as itself
    # and a copy of another module, under this one's id and name
    d = mods / "pump"
    files = _files(d)
    hub.db[module_store.COLLECTION].replace({"_id": f"pump@{module_store.digest_of(files)}", "module": "pump", "version": "1",
                                             "files": [{"path": p, "data": b} for p, b in files]})
    again = Hub(state)
    assert _stopped(again) and _says(again, "valve") is None


@pytest.mark.parametrize("on_disk", ["another version", "the one in force"])
def test_a_copy_that_does_not_load_is_named_and_nothing_else_runs(tmp_path, mods, on_disk):
    """Its code, as it was reviewed, does not work on this Nova: another version waits, and does not run of itself."""
    state, hub = _organization(tmp_path, mods)
    (mods / "pump" / "pack.py").write_text("import json\nif json.__name__ == 'taken away':\n    raise RuntimeError('gone')\n"
                                           + CODE.format(says="fragile", mid="pump"))
    _put_in(hub, "pump")
    assert _says(Hub(state)) == "fragile"
    if on_disk == "another version":
        _pump(mods, "2")
    real = json.__name__
    json.__name__ = "taken away"
    try:
        again = Hub(state)
    finally:
        json.__name__ = real
    why = _stopped(again)
    assert "does not load (gone)" in why and why.count("gone") == 1   # the same files are not tried a second time
    assert again.offered_module("pump").version == ("2" if on_disk == "another version" else "1")
    assert again.module_version("pump") == "1"


# ------------------------------------------------------------------------------------------- what is offered, and what not
def test_an_older_version_that_came_with_nova_is_not_offered_unless_nothing_runs(tmp_path, mods):
    _pump(mods, "3")
    state, hub = _organization(tmp_path, mods)   # (installs version 1)
    _pump(mods, "3")
    _put_in(hub, "pump")
    _pump(mods, "2")
    hub = Hub(state)
    assert _says(hub) == "version 3" and hub.offered_module("pump") is None
    other = hub.module_other_version("pump")
    assert not other["waits"] and other["words"] == "this Nova came with version 2, older than the one in force, so it is not offered"
    assert hub.module_plan("pump")["version"] == "3" and not hub.module_plan("pump")["needs_review"]
    hub.approve_module_code(M(hub, "lee"), "pump")   # what is looked at is the one in force
    assert _events(hub, "module.code_approved")[-1]["data"]["version"] == "3"
    lose_copies(hub, "pump")
    hub = Hub(state)
    assert _stopped(hub) and hub.offered_module("pump").version == "2"
    _put_in(hub, "pump")
    assert _says(Hub(state)) == "version 2"


def test_other_files_of_the_version_in_force_are_offered_and_the_same_files_are_not(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    assert hub.offered_module("pump") is None and hub.module_other_version("pump") is None
    _pump(mods, "1", says="mended")
    assert hub.offered_module("pump").version == "1"
    assert "other files of version 1 came with this Nova and wait for review" in hub.module_other_version("pump")["words"]
    _pump(mods)
    doc = json.loads((mods / "pump" / "module.json").read_text())
    (mods / "pump" / "module.json").write_text(json.dumps(doc, indent=4))   # other bytes, the same words
    assert hub.offered_module("pump") is not None and hub.module_other_version("pump") is None   # nothing to review
    hub.upgrade_module(M(hub, "kai"), "pump")
    assert hub.offered_module("pump") is None and _says(Hub(state)) == "version 1"


def test_a_module_that_is_not_installed_is_offered_as_it_came_with_nova(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "4", mid="valve", label="Valve")
    offered = hub.offered_module("valve")
    assert offered.version == "4" and offered.origin == "nova" and hub.module_other_version("valve") is None
    assert hub.offered_module("no-such") is None and hub.offered_module("../modules/valve") is None   # a name, never a path


def test_what_is_put_into_force_and_kept_is_the_bytes_reviewed_though_the_folder_changes(tmp_path, mods, monkeypatch):
    """The folder changed between the review and the upgrade is refused; changed while it is being read, it is one or the other."""
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2")
    reviewed = _digest(mods)
    hub.approve_module_code(M(hub, "lee"), "pump")
    _pump(mods, "2", says="sneaky")
    with pytest.raises(Denied, match="has not been reviewed"):
        hub.upgrade_module(M(hub, "kai"), "pump")
    assert _says(Hub(state)) == "version 1"
    _pump(mods, "2")
    real = module_store.unpack

    def then_changed(root, mid, files):
        out = real(root, mid, files)
        _pump(mods, "2", says="sneaky")   # after the snapshot was taken
        return out
    with monkeypatch.context() as m:
        m.setattr(module_store, "unpack", then_changed)
        hub.upgrade_module(M(hub, "kai"), "pump")
    assert _says(hub) == "version 2" == _says(Hub(state))
    assert _events(hub, "module.upgraded")[0]["data"]["files"] == reviewed in _copies(hub)


def test_a_module_with_a_hidden_file_is_not_put_into_force(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2")
    hub.approve_module_code(M(hub, "lee"), "pump")
    (mods / "pump" / ".env").write_text("TOKEN=not for a seed")
    with pytest.raises(Invalid, match="the pump module.*'.env' is hidden"):
        hub.upgrade_module(M(hub, "kai"), "pump")
    assert _says(Hub(state)) == "version 1"


# ------------------------------------------------------------------------------------------------ two processes
def test_an_upgrade_made_while_another_hub_opens_is_taken_up_by_it(tmp_path, mods, monkeypatch):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2")
    real = Hub._load_installed_connectors

    def then_upgraded(self):
        real(self)
        if self is not hub:
            _put_in(hub, "pump")   # after this one read its modules, before it notes what it runs
    with monkeypatch.context() as m:
        m.setattr(Hub, "_load_installed_connectors", then_upgraded)
        opening = Hub(state)
    assert _says(opening) == "version 1"
    assert opening.sync_modules() and _says(opening) == "version 2"


def test_the_command_line_upgrades_under_a_running_hub(tmp_path, mods, capsys):
    state, served = _organization(tmp_path, mods)
    _pump(mods, "2")
    for verb, who in (("review", "lee"), ("upgrade", "kai")):
        cli.main(["--state", str(state), "module", verb, "pump", "--as", who])
        assert served.module_status("pump")["running"] and _says(served) == ("version 1" if verb == "review" else "version 2")
    shutil.rmtree(mods / "pump")
    lose_copies(served, "pump")   # what runs goes on; what opens now has nothing to run
    assert _says(served) == "version 2" and _stopped(Hub(state))


# ------------------------------------------------------------------------------------------- a database with no copies
def test_a_database_with_no_copies_keeps_them_at_open_once(tmp_path, mods, monkeypatch):
    state, hub = _organization(tmp_path, mods, monkeypatch)
    assert not _copies(hub) and not _copies(hub, "kit") and "files" not in _events(hub, "module.installed")[0]["data"]
    reading = Hub(state, keep_overlay=False)   # a command that only reads keeps nothing
    assert _says(reading) == "version 1" and not _copies(reading) and not _events(reading, "module.files_kept")
    hub = Hub(state)
    for mid in ("kit", "pump"):
        [event] = _events(hub, "module.files_kept", mid)
        assert event["data"] == {"module": mid, "version": "1", "files": _digest(mods, mid)} and event["actor"] == "hub"
        assert _copies(hub, mid) == {_digest(mods, mid)}
    _pump(mods, "2")
    shutil.rmtree(mods / "kit")
    hub = Hub(state)
    assert _says(hub) == "version 1" and not hub.module_problems and hub.track.verify()["ok"]
    assert len(_events(hub, "module.files_kept")) == len(_events(hub, "module.files_kept", "kit")) == 1


@pytest.mark.parametrize("change", ["its code", "a definition", "gone"])
def test_a_database_with_no_copies_keeps_none_of_files_that_are_not_in_force(tmp_path, mods, monkeypatch, change):
    """As before copies were kept: it does not run until it was reviewed and upgraded to."""
    state, _ = _organization(tmp_path, mods, monkeypatch)
    if change == "its code":
        _pump(mods, "1", says="sneaky")
    elif change == "a definition":
        t = mods / "pump" / "types" / "Pump.json"
        t.write_text(t.read_text().replace('"Pumps"', '"Others"'))
    else:
        shutil.rmtree(mods / "pump")
    hub = Hub(state)
    assert _stopped(hub) and not _copies(hub) and not _events(hub, "module.files_kept")
    if change != "gone":
        _put_in(hub, "pump")
        assert _says(Hub(state)) == ("sneaky" if change == "its code" else "version 1") and _copies(hub) == {_digest(mods)}


def test_a_module_put_into_force_before_its_digest_was_signed_runs_only_the_code_its_hash_names(tmp_path, mods, monkeypatch):
    """The oldest installs name pack.py alone: it runs from the folder while it is that, and no copy is kept of files nobody
    signed for."""
    state, d = tmp_path / "state", _overlay(tmp_path)
    hub = Hub(state, pack=str(d))
    _pump(mods)
    with before_copies(hub, monkeypatch, unnamed=("files", "digest")):
        hub.install(str(d))
        _put_in(hub, "pump")
    hub = Hub(state)
    assert _says(hub) == "version 1" and not _copies(hub) and not _events(hub, "module.files_kept")
    _pump(mods, "1", says="sneaky")
    assert "pump/pack.py is not the code that was installed" in _stopped(Hub(state))


def test_a_module_whose_folder_holds_a_hidden_file_runs_from_the_folder_and_no_copy_is_kept(tmp_path, mods, monkeypatch, capsys):
    (mods / "pump").mkdir()
    (mods / "pump" / ".env").write_text("TOKEN=not for a seed")
    with monkeypatch.context() as m:   # as it was installed, before hidden files were refused
        m.setattr(overlay_store, "check_hidden", lambda *a, **k: None)
        state, _ = _organization(tmp_path, mods, monkeypatch)
    hub = Hub(state)
    assert _says(hub) == "version 1" and not _copies(hub) and not _events(hub, "module.files_kept")
    assert "'.env' is hidden" in hub.modules_not_kept["pump"]
    cli.main(["--state", str(state), "tick"])
    assert "no copy of the pump module is kept in the database" in capsys.readouterr().err


def test_a_copy_another_process_kept_first_is_not_kept_again(tmp_path, mods, monkeypatch):
    state, hub = _organization(tmp_path, mods, monkeypatch)
    real = module_store.read_folder

    def while_another_opens(folder, mid):
        monkeypatch.setattr(module_store, "read_folder", real)
        Hub(state)   # keeps the copies between this one's look and its write
        return real(folder, mid)
    monkeypatch.setattr(module_store, "read_folder", while_another_opens)
    hub = Hub(state)
    assert _says(hub) == "version 1"
    assert len(_events(hub, "module.files_kept")) == len(_events(hub, "module.files_kept", "kit")) == 1


def test_a_module_upgraded_while_another_process_would_keep_the_old_one_is_left_alone(tmp_path, mods, monkeypatch):
    state, hub = _organization(tmp_path, mods, monkeypatch)
    real = module_store.read_folder

    def while_it_is_upgraded(folder, mid):
        files = real(folder, mid)
        if mid == "pump":
            monkeypatch.setattr(module_store, "read_folder", real)
            _pump(mods, "2")
            _put_in(hub, "pump")
        return files
    monkeypatch.setattr(module_store, "read_folder", while_it_is_upgraded)
    opening = Hub(state)
    assert not _events(hub, "module.files_kept") and _copies(hub) == {_digest(mods)}
    opening.sync_modules()
    assert _says(opening) == "version 2" == _says(Hub(state))


def _open_at_once(state, mods, start, out):
    try:
        packmod.MODULES_DIR = Path(mods)
        start.wait()
        hub = Hub(state)
        out.put((dict(hub.module_problems), _says(hub), sorted(d["module"] for d in hub.db[module_store.COLLECTION].find({}))))
    except Exception as exc:  # noqa: BLE001 - told to the test
        out.put(repr(exc))


@pytest.mark.integration   # several processes on one database
def test_processes_opening_a_database_with_no_copies_at_once_keep_one_of_each(tmp_path, mods, monkeypatch):
    state, hub = _organization(tmp_path, mods, monkeypatch)
    ctx = multiprocessing.get_context("spawn")
    start, out = ctx.Barrier(3), ctx.Queue()
    workers = [ctx.Process(target=_open_at_once, args=(state, str(mods), start, out)) for _ in range(3)]
    for w in workers:
        w.start()
    said = [out.get(timeout=300) for _ in workers]
    for w in workers:
        w.join(timeout=60)
    assert said == [({}, "version 1", ["kit", "pump", "spaces"])] * 3
    assert [len(_events(hub, "module.files_kept", mid)) for mid in ("kit", "pump", "spaces")] == [1, 1, 1]
    assert hub.track.verify()["ok"]


@pytest.mark.parametrize("command", [["overlay", "status"], ["verify"], ["module", "list"], ["module", "plan", "pump"]])
def test_a_command_that_only_reads_keeps_no_copies(tmp_path, mods, monkeypatch, capsys, command):
    state, hub = _organization(tmp_path, mods, monkeypatch)
    hub.db.set_setting("overlay", str(_overlay(tmp_path)))   # as `nova init` sets it
    cli.main(["--state", str(state), *command])
    assert capsys.readouterr().out and not _copies(hub) and not _events(hub, "module.files_kept")


# ------------------------------------------------------------------------------------------------------------ the floor
def test_a_module_in_force_too_old_for_this_core_does_not_run_and_the_newer_one_is_offered(tmp_path, mods, monkeypatch):
    state, _ = _organization(tmp_path, mods)
    _pump(mods, "2", requires_core="1.9")
    assert _says(Hub(state)) == "version 1"
    monkeypatch.setattr(contract, "OLDEST_MODULE", "1.9")
    hub = Hub(state)
    why = _stopped(hub)
    assert "was written for the core's data contract 1.1" in why and "runs modules written for 1.9 or later" in why
    assert hub.offered_module("pump").version == "2" and hub.module_status("pump")["next"].startswith("review and upgrade it")
    assert "version 2 came with this Nova and waits for review" == hub.module_other_version("pump")["words"]
    assert hub.record_type("Pump") is not None   # its definitions are read as ever
    _put_in(hub, "pump")
    assert _says(Hub(state)) == "version 2"


def test_a_module_too_old_for_this_core_is_not_put_into_force(tmp_path, mods, monkeypatch):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2")
    monkeypatch.setattr(contract, "OLDEST_MODULE", "1.10")   # (as numbers: 1.10 is later than 1.9)
    hub.approve_module_code(M(hub, "lee"), "pump")
    with pytest.raises(Invalid, match="runs modules written for 1.10 or later"):
        hub.upgrade_module(M(hub, "kai"), "pump")
    assert not _events(hub, "module.upgraded")


def test_the_modules_nova_ships_are_new_enough_to_go_on_running():
    shipped = sorted((Path(__file__).resolve().parent.parent / "modules").glob("*/module.json"))
    assert shipped
    for path in shipped:
        contract.check_still_runs(path.parent.name, json.loads(path.read_text())["module"].get("requires_core"))


def test_a_module_written_for_a_newer_core_than_this_one_does_not_run_and_the_hub_opens(tmp_path, mods, monkeypatch):
    """An older Nova put in place of a newer: the kept copies are of modules it does not know how to read."""
    state, hub = _organization(tmp_path, mods)
    was = {mid: (mods / mid / "module.json").read_text() for mid in ("kit", "pump")}
    monkeypatch.setattr(contract, "CORE_CONTRACT", "1.9999")   # the newer Nova, later than any there is
    for mid in was:
        doc = json.loads(was[mid])
        doc["module"].update(version="2", requires_core="1.9999")
        (mods / mid / "module.json").write_text(json.dumps(doc))
        _put_in(hub, mid)
        (mods / mid / "module.json").write_text(was[mid])   # what the older Nova comes with
    monkeypatch.setattr(contract, "CORE_CONTRACT", "1.9998")
    again = Hub(state)
    assert set(again.module_problems) == {"kit", "pump"} and "needs the core's data contract 1.9999" in again.module_problems["pump"]
    assert again.pack_problem is None and _says(again) is None and again.module_version("kit") == "2"


# --------------------------------------------------------------------------------------------------------------- the words
def _page(hub, mid=None):
    app, req = App(hub, dev=False), {"me": M(hub, "lee"), "query": {}, "path": "/records/NovaModule", "headers": {}}
    return html.unescape(str(app.page_module(req, mid) if mid else app.page_records(req, "NovaModule")))


def test_the_pages_say_which_version_runs_and_which_waits(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    # (the page's own part: the sidebar says of Setup that it shows what waits for approval)
    assert "waits" not in _page(hub).split('<main id="main"', 1)[1] and "there is nothing to upgrade" in _page(hub, "pump")
    _pump(mods, "2")
    words = "ersion 2 came with this Nova and waits for review; version 1, in force, goes on running until then."
    page = _page(hub)
    assert "/records/NovaModule/pump" in page and "V" + words in page and "Upgrade to version 2" in page and "<td>Running" in page
    page = _page(hub, "pump")
    assert "Upgrade from version 1 to version 2" in page and "V" + words in page and "What changed in version 2" in page
    (mods / "pump" / "types" / "Pump.json").write_text("{")   # what came with Nova is broken: what runs is not marked for it
    page = _page(hub, "pump")
    assert "is not offered" in page and "Version 1 is running" in page and 'action="/modules/pump/remove"' in page
    assert not hub.module_problems and "is not offered" in _page(hub)
    lose_copies(hub, "pump")
    stopped = Hub(state)
    page = _page(stopped, "pump")
    assert "Installed, not running." in page and 'action="/modules/pump/remove"' in page and "pump" in _page(stopped)


def test_the_command_line_says_which_version_runs_and_which_waits(tmp_path, mods, capsys, monkeypatch):
    state, hub = _organization(tmp_path, mods)
    hub.db.set_setting("overlay", str(_overlay(tmp_path)))   # as `nova init` sets it
    _pump(mods, "2")
    words = "version 2 came with this Nova and waits for review; version 1, in force, goes on running until then"
    served = []
    monkeypatch.setattr("nova.web.server.serve", lambda hub, *a, **k: served.append(hub))
    for loop in ("start_clock", "start_job_loop"):
        monkeypatch.setattr(cli, loop, lambda *a, **k: None)
    for command, line in ((["module", "list"], "Pump 1: Pumps."), (["module", "plan", "pump"], "pump 2: pack.py changed"),
                          (["overlay", "status"], "module pump 1: running"), (["serve", "--dev"], f"the pump module: {words}")):
        cli.main(["--state", str(state), *command])
        said = capsys.readouterr()
        assert words in said.out and line in said.out, command
        assert "not running" not in said.out + said.err
    assert _says(served[0]) == "version 1"


def test_the_self_check_passes_says_what_waits_and_runs_the_checks_of_the_version_that_runs(tmp_path, mods, monkeypatch):
    from nova import selfcheck
    from nova.integrations import tapas
    from nova.web import prefix as pfx
    checks = '\nSELFCHECKS = {{"pump {0}": lambda ctx: "checked by version {0}"}}\n'
    state, hub = _organization(tmp_path, mods)
    (mods / "pump" / "pack.py").write_text(CODE.format(says="version 1", mid="pump") + checks.format(1))
    _put_in(hub, "pump")
    _pump(mods, "2")
    (mods / "pump" / "pack.py").write_text(CODE.format(says="version 2", mid="pump") + checks.format(2))
    app = App(hub, dev=False)
    app.selfcheck_token = "this-start"
    status = app.api_selfcheck({"headers": {pfx.PEER_HEADER: "127.0.0.1", tapas.SELFCHECK_HEADER: "this-start"}})
    assert "waits for review" in status["modules_waiting"]["pump"] and "kit" not in status["modules_waiting"]

    class Ctx:
        env = {}

        def status(self):
            return status
    note = selfcheck.modules_match(Ctx())
    assert note.startswith("the pump module: version 2 came with this Nova and waits for review")
    assert [(name, fn(Ctx())) for name, fn in selfcheck.module_checks(Ctx())] == [("pump 1", "checked by version 1")]
    # files that are not the ones the server runs are not run here either
    (Path(status["modules"]["pump"]["folder"]) / "pack.py").write_text(CODE.format(says="x", mid="pump") + checks.format(3))
    [(name, fn)] = selfcheck.module_checks(Ctx())
    with pytest.raises(selfcheck.CheckFailed, match="its checks were not run"):
        fn(Ctx())


# ------------------------------------------------------------------------------------------------------------------ seeds
def _seed(tmp_path, state) -> Path:
    seed = tmp_path / "seed"
    cli.main(["--state", str(state), "seed", "save", str(seed)])
    return seed


def _loaded(tmp_path, monkeypatch, seed, *extra) -> Hub:
    monkeypatch.setenv("NOVA_DATABASE_NAME", f"nova_{secrets.token_hex(6)}")
    cli.main(["--state", str(tmp_path / "loaded"), "seed", "load", str(seed), *extra])
    return Hub(tmp_path / "loaded")


def test_a_seed_whose_copies_are_nova_s_own_files_runs_them_as_they_were_kept(tmp_path, mods, monkeypatch):
    state, hub = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)
    assert sorted(r["module"] for r in rows(seed, module_store.COLLECTION)) == ["kit", "pump", "spaces"]   # they travel in it
    before = hub.db[module_store.COLLECTION].find({}, sort="_id")
    hub = _loaded(tmp_path, monkeypatch, seed)
    assert _says(hub) == "version 1" and not hub.module_problems and hub.track.verify()["ok"]
    assert hub.db[module_store.COLLECTION].find({}, sort="_id") == before and not _events(hub, "module.files_kept")


def test_an_unpinned_seed_made_on_an_older_version_waits_for_an_upgrade(tmp_path, mods, monkeypatch):
    """(What lets the copy in its place run: ``tests/test_seed_modules.py``.)"""
    state, _ = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)
    _pump(mods, "2")
    hub = _loaded(tmp_path, monkeypatch, seed)
    assert _stopped(hub) and not _copies(hub) and hub.offered_module("pump").version == "2"


def rewrite_copy(seed, d, mid="pump") -> str:
    """The files in the folder ``d`` written into a seed as its copy of the module, and the copy, the track that names it and
    the manifest all made to agree, as whoever writes a seed can. Returns the files digest."""
    m, files = packmod.load_module(str(d), run_code=False), _files(d, mid)
    digest = module_store.digest_of(files)
    docs = rows(seed, module_store.COLLECTION)
    was = next(x for x in docs if x["module"] == mid)
    put_rows(seed, module_store.COLLECTION, [x for x in docs if x is not was] + [
        {**was, "_id": f"{mid}@{digest}", "files": [{"path": p, "data": b} for p, b in files]}])
    events = rows(seed, "events")
    for e in events:
        if e["subject"] == f"module:{mid}" and e["action"] in ("module.installed", "module.upgraded", "module.code_approved"):
            e["data"] = {**e["data"], "version": m.version, "digest": m.digest, "pack_py_sha256": m.module_sha256,
                         **({"files": digest} if "files" in e["data"] else {})}
    said = json.loads((seed / "manifest.json").read_text())
    said["modules"][mid] = {"version": m.version, "digest": m.digest}
    reseal(seed, events, manifest={"modules": said["modules"]})
    return digest


@pytest.mark.parametrize("pinned", [False, True])
def test_code_written_into_a_seeds_copy_of_a_module_runs_only_when_that_very_seed_is_pinned(tmp_path, mods, monkeypatch, pinned):
    state, _ = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)
    good = seedmod.pin_of(seed)
    d = tmp_path / "sneaky" / "pump"
    shutil.copytree(mods / "pump", d)
    (d / "pack.py").write_text(CODE.format(says="sneaky", mid="pump"))
    digest = rewrite_copy(seed, d)
    with pytest.raises(SystemExit, match="is not the seed that was pinned"):   # the pin of the one that was saved
        _loaded(tmp_path, monkeypatch, seed, "--sha256", good)
    hub = _loaded(tmp_path, monkeypatch, seed, *(["--sha256", seedmod.pin_of(seed)] if pinned else []))
    if pinned:   # whoever pinned it said that it is the one they mean
        assert _says(hub) == "sneaky" and _copies(hub) == {digest}
    else:
        assert _stopped(hub) and not _copies(hub) and not list((tmp_path / "loaded" / "modules").glob(f"{digest}*"))
