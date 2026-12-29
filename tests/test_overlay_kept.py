"""The overlay kept in the database (``nova/overlay_store.py``): Nova runs that copy wherever the folder has gone; only
the files the signed track names ever run; a database set up before keeps a copy at open; a review keeps the files an
upgrade then puts into force; and ``nova overlay export`` writes them out again. The overlay: "harbour", a copy of
tests/packs/thin-root (over the kit module in tests/packs/thin-modules) with a script; the processes that open at once use
the workshop (tests/packs/workshop), which needs no module."""

import gc
import multiprocessing
import secrets
import shutil
from pathlib import Path

import pytest

import defs
from conftest import M, workshop_overlay
from nova import cli, overlay_store
from nova import pack as packmod
from nova.hub import Hub, Invalid
from oldhub import install_as_before

HERE = Path(__file__).parent / "packs"
IGNORE = shutil.ignore_patterns("__pycache__")
SCRIPT = '''
def act_hello(engine, run, step, params, actor):
    return {"summary": "Hello from the overlay"}


ACTIONS = {"harbour.hello": act_hello}
'''
SNEAKY = SCRIPT + 'ACTIONS["harbour.sneaky"] = act_hello\n'
LATER = SCRIPT + 'ACTIONS["harbour.later"] = act_hello\n'


@pytest.fixture(autouse=True)
def modules_on_offer(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    mods = tmp_path / "modules"
    shutil.copytree(HERE / "thin-modules", mods, ignore=IGNORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)


def _folder(tmp_path, where="overlays") -> Path:
    d = tmp_path / where / "harbour"
    shutil.copytree(HERE / "thin-root", d, ignore=IGNORE)
    (d / "scripts").mkdir()
    (d / "scripts" / "automate.py").write_text(SCRIPT)
    return d


def _installed(tmp_path, monkeypatch=None):
    """``(the folder, the state directory, the hub)``; with ``monkeypatch``, installed as before copies were kept."""
    d, state = _folder(tmp_path), tmp_path / "state"
    hub = Hub(state, pack=str(d))
    if monkeypatch:
        install_as_before(hub, d, monkeypatch)
    else:
        hub.install(str(d))
    return d, state, hub


def _events(hub, action):
    return list(hub.db.events.find({"action": action}))


def _copies(hub):
    return {doc["_id"] for doc in hub.db[overlay_store.COLLECTION].find({})}


def _in_force(hub):
    return hub.db.get_setting(overlay_store.IN_FORCE)


def _doc(hub, digest=None):
    return hub.db[overlay_store.COLLECTION].get(digest or _in_force(hub))


def _changed(doc, path, data):
    return {**doc, "files": [{"path": f["path"], "data": data if f["path"] == path else f["data"]} for f in doc["files"]]}


def _owners(hub):
    return [M(hub, "lee"), M(hub, "kai")]


def _upgrade(hub, source=None):
    one, two = _owners(hub)
    hub.review_pack(one, source)
    return hub.upgrade_pack(two)


# ------------------------------------------------------------------------------------------------ kept and run
def test_an_install_keeps_the_files_names_them_on_the_track_and_runs_them_unpacked(tmp_path):
    d, state, hub = _installed(tmp_path)
    folder, files = overlay_store.read_folder(d)
    digest = overlay_store.digest_of(files)
    installed = _events(hub, "organization.installed")[0]["data"]
    assert installed["files"] == digest == _in_force(hub) and installed["folder"] == folder == "harbour"
    assert overlay_store.contents(_doc(hub)) == (folder, files) and _copies(hub) == {digest}
    again = Hub(state)
    assert again.pack_problem is None and "harbour.hello" in again.pack.actions and again.pack.name == "harbour"
    assert again.pack.dir == (state / "overlays").resolve() / digest / "harbour"
    assert again.track.verify()["ok"] and not _events(again, "organization.files_kept")


def test_a_folder_that_changed_or_is_gone_does_not_touch_the_running_hub(tmp_path):
    d, state, _ = _installed(tmp_path)
    (d / "scripts" / "automate.py").write_text(SNEAKY)
    hub = Hub(state)
    assert hub.pack_problem is None and "harbour.sneaky" not in hub.pack.actions and hub.overlay_state()["differs"]
    shutil.rmtree(d)
    hub = Hub(state)
    assert hub.pack_problem is None and "harbour.hello" in hub.pack.actions
    said = hub.overlay_state()
    assert not said["source_exists"] and said["source"] == str(d.resolve()) and said["kept"] == _in_force(hub)


@pytest.mark.parametrize("harm", ["a script", "a script, and the setting and id to match", "the organization's words",
                                  "the folder's name", "a hostile path", "the setting"])
def test_stored_files_that_are_not_those_put_into_force_never_run(tmp_path, harm):
    d, state, hub = _installed(tmp_path)
    name, doc = hub.organization["name"], _doc(hub)
    if harm.startswith("a script"):
        doc = _changed(doc, "scripts/automate.py", SNEAKY.encode())
    elif harm == "the organization's words":
        data = next(f["data"] for f in doc["files"] if f["path"] == "pack.json")
        doc = _changed(doc, "pack.json", data.replace(b"Marina Kit Shop", b"Another Shop"))
    elif harm == "the folder's name":
        doc = {**doc, "folder": "other"}
    elif harm == "a hostile path":
        doc = {**doc, "files": doc["files"] + [{"path": "../../../escaped.py", "data": b"x = 1\n"}]}
    if "setting and id" in harm:  # everything outside the track agrees with itself: the track still does not
        doc = {**doc, "_id": overlay_store.digest_of(overlay_store.contents(doc)[1])}
        hub.db.set_setting(overlay_store.IN_FORCE, doc["_id"])
    if harm == "the setting":
        hub.db.set_setting(overlay_store.IN_FORCE, "0" * 64)
    else:
        hub.db[overlay_store.COLLECTION].replace(doc)
    shutil.rmtree(state / "overlays")
    again = Hub(state)
    assert again.pack_problem and "not run" in again.pack_problem
    assert again.pack.scripts is None and not {"harbour.hello", "harbour.sneaky"} & set(again.pack.actions)
    assert again.organization["name"] == name
    assert not list(tmp_path.rglob("escaped.py"))


def test_a_kept_copy_that_is_gone_with_no_folder_either_stops_the_hub_in_words(tmp_path):
    d, state, hub = _installed(tmp_path)
    hub.db[overlay_store.COLLECTION].delete({})
    shutil.rmtree(d)
    from nova.anchors import SetupError
    with pytest.raises(SetupError, match="nova overlay review <folder>"):
        Hub(state)
    other = _folder(tmp_path, "back")
    mended = Hub(state, overlay_source=str(other))  # what `nova overlay review <folder>` opens with
    assert mended.pack_problem and mended.pack.scripts is None
    mended.review_pack(M(mended, "lee"), str(other))  # the very files the track names: written back, nothing to upgrade to
    hub = Hub(state)
    assert hub.pack_problem is None and "harbour.hello" in hub.pack.actions
    assert hub.db.get_setting(overlay_store.CANDIDATE) is None


def test_a_changed_unpacked_folder_is_put_right_at_the_next_open(tmp_path):
    d, state, hub = _installed(tmp_path)
    unpacked = hub.pack.dir
    (unpacked / "scripts" / "automate.py").write_text(SNEAKY)
    (unpacked / "scripts" / "more.py").write_text('ACTIONS = {"harbour.more": lambda *a: None}\n')
    again = Hub(state)
    assert again.pack_problem is None and again.pack.dir == unpacked
    assert (unpacked / "scripts" / "automate.py").read_text() == SCRIPT and not (unpacked / "scripts" / "more.py").exists()
    assert not {"harbour.sneaky", "harbour.more"} & set(again.pack.actions)


def test_a_hub_with_no_state_directory_unpacks_into_a_folder_of_its_own_that_goes_with_it(tmp_path):
    d = _folder(tmp_path)
    hub = Hub(None, pack=str(d))
    hub.install(str(d))
    unpacked = hub.pack.dir
    top = next(p for p in unpacked.parents if p.name.startswith("nova-overlay-"))
    assert top.stat().st_mode & 0o777 == 0o700
    del hub
    gc.collect()
    assert not top.exists()


# ------------------------------------------------------------------------------------------- a database with no copy
def test_a_database_with_no_copy_keeps_one_at_open_once(tmp_path, monkeypatch):
    d, state, hub = _installed(tmp_path, monkeypatch)
    assert not _copies(hub) and "files" not in _events(hub, "organization.installed")[0]["data"]
    reading = Hub(state, keep_overlay=False)  # a command that only reads keeps nothing
    assert reading.pack_problem is None and not _copies(reading) and not _events(reading, "organization.files_kept")
    hub = Hub(state)
    digest = overlay_store.digest_of(overlay_store.read_folder(d)[1])
    assert hub.pack_problem is None and _copies(hub) == {digest} == {_in_force(hub)}
    [event] = _events(hub, "organization.files_kept")
    assert event["data"]["files"] == digest and event["data"]["folder"] == "harbour" and event["actor"] == "hub"
    shutil.rmtree(d)
    hub = Hub(state)
    assert hub.pack_problem is None and "harbour.hello" in hub.pack.actions
    assert len(_events(hub, "organization.files_kept")) == 1 and hub.track.verify()["ok"]


@pytest.mark.parametrize("change", ["a script", "the organization's words", "a link"])
def test_a_database_with_no_copy_keeps_none_of_files_that_are_not_in_force(tmp_path, monkeypatch, change):
    d, state, hub = _installed(tmp_path, monkeypatch)
    if change == "a script":
        (d / "scripts" / "automate.py").write_text(SNEAKY)
    elif change == "a link":
        (d / "notes").symlink_to(tmp_path)
    else:
        defs.edit(d / "pack", lambda x: x["organization"].update(name="Another Shop"))
    again = Hub(state)
    assert not _copies(again) and _in_force(again) is None and not _events(again, "organization.files_kept")
    if change == "a link":
        assert again.pack_problem is None and "a link" in again.overlay_not_kept
    else:
        assert again.pack_problem and "harbour.sneaky" not in again.pack.actions


def test_a_database_whose_folder_holds_a_hidden_file_keeps_no_copy_and_runs_from_the_folder(tmp_path, monkeypatch):
    d, state = _folder(tmp_path), tmp_path / "state"
    (d / ".env").write_text("TOKEN=not for a seed")
    with monkeypatch.context() as m:  # as it was installed, before hidden files were refused
        m.setattr(overlay_store, "check_hidden", lambda *a, **k: None)
        install_as_before(Hub(state, pack=str(d)), d, monkeypatch)
    again = Hub(state)
    assert again.pack_problem is None and "harbour.hello" in again.pack.actions
    assert not _copies(again) and _in_force(again) is None and not _events(again, "organization.files_kept")
    assert "'.env' is hidden" in again.overlay_not_kept and "seeds and backups" in again.overlay_not_kept
    (d / ".env").unlink()  # a change to the overlay: the signed digest covered the file
    hub = Hub(state)
    assert hub.pack_problem and not _copies(hub)
    _upgrade(hub)
    hub = Hub(state)
    assert hub.pack_problem is None and _copies(hub) == {_in_force(hub)}
    assert ".env" not in [f["path"] for f in _doc(hub)["files"]]


def test_an_adoption_another_process_made_first_is_not_made_again(tmp_path, monkeypatch):
    d, state, hub = _installed(tmp_path, monkeypatch)
    real = overlay_store.read_folder

    def while_another_opens(folder):
        monkeypatch.setattr(overlay_store, "read_folder", real)
        Hub(state)  # keeps the copy between this one's look and its write
        return real(folder)

    monkeypatch.setattr(overlay_store, "read_folder", while_another_opens)
    hub = Hub(state)
    assert hub.pack_problem is None and len(_events(hub, "organization.files_kept")) == 1


def _open_at_once(state, start, out):
    try:
        start.wait()
        hub = Hub(state)
        out.put((hub.pack_problem, hub.db.get_setting(overlay_store.IN_FORCE), "workshop.clock-now" in hub.pack.actions))
    except Exception as exc:  # noqa: BLE001 - told to the test
        out.put(repr(exc))


@pytest.mark.integration   # several processes on one database
def test_processes_opening_a_database_with_no_copy_at_once_keep_one(tmp_path, monkeypatch):
    copy, state = workshop_overlay(tmp_path / "shop"), tmp_path / "state"
    hub = Hub(state, pack=copy)
    install_as_before(hub, copy, monkeypatch)
    ctx = multiprocessing.get_context("spawn")
    start, out = ctx.Barrier(3), ctx.Queue()
    workers = [ctx.Process(target=_open_at_once, args=(state, start, out)) for _ in range(3)]
    for w in workers:
        w.start()
    said = [out.get(timeout=300) for _ in workers]
    for w in workers:
        w.join(timeout=60)
    digest = overlay_store.digest_of(overlay_store.read_folder(copy)[1])
    assert said == [(None, digest, True)] * 3
    assert len(_events(hub, "organization.files_kept")) == 1 and hub.track.verify()["ok"]


# ------------------------------------------------------------------------------------------------ review and upgrade
def test_an_upgrade_puts_into_force_exactly_the_bytes_reviewed(tmp_path):
    d, state, _ = _installed(tmp_path)
    (d / "scripts" / "automate.py").write_text(SNEAKY)
    hub = Hub(state)
    one, two = _owners(hub)
    out = hub.review_pack(one)
    assert out["origin"] == "source" and hub.db.get_setting(overlay_store.CANDIDATE) == out["files"]
    (d / "scripts" / "automate.py").write_text(LATER)  # after the review: not what was signed
    assert Hub(state).pack_problem is None
    hub.upgrade_pack(two)
    hub = Hub(state)
    assert hub.pack_problem is None
    assert "harbour.sneaky" in hub.pack.actions and "harbour.later" not in hub.pack.actions
    assert _in_force(hub) == out["files"] == _events(hub, "organization.upgraded")[0]["data"]["files"]
    assert hub.db.get_setting(overlay_store.CANDIDATE) is None and hub.overlay_state()["differs"]


def test_reviewed_files_that_were_changed_in_the_database_are_not_upgraded_to(tmp_path):
    d, state, _ = _installed(tmp_path)
    (d / "scripts" / "automate.py").write_text(LATER)
    hub = Hub(state)
    one, two = _owners(hub)
    digest = hub.review_pack(one)["files"]
    hub.db[overlay_store.COLLECTION].replace(_changed(_doc(hub, digest), "scripts/automate.py", SNEAKY.encode()))
    with pytest.raises(Invalid, match="review the overlay again"):
        hub.upgrade_pack(two)
    assert not _events(hub, "organization.upgraded") and "harbour.sneaky" not in Hub(state).pack.actions


def test_a_review_of_a_folder_elsewhere_takes_it_as_the_source_and_keeps_the_organization_s_folder_name(tmp_path):
    d, state, hub = _installed(tmp_path)
    other = _folder(tmp_path, "client")
    (other / "scripts" / "automate.py").write_text(SNEAKY)
    renamed = tmp_path / "client" / "quay"  # a clone under another name
    shutil.move(other, renamed)
    shutil.rmtree(d)
    _upgrade(hub, str(renamed))
    hub = Hub(state)
    assert "harbour.sneaky" in hub.pack.actions and hub.db.get_setting("pack") == str(renamed.resolve())
    assert hub.pack.name == "harbour" and _doc(hub)["folder"] == "harbour"
    assert _events(hub, "organization.upgraded")[0]["subject"] == "organization:marina"


def test_with_nothing_newer_the_copy_in_force_is_what_is_reviewed_and_no_candidate_waits(tmp_path):
    d, state, _ = _installed(tmp_path)
    shutil.rmtree(d)
    hub = Hub(state)
    out = hub.review_pack(M(hub, "lee"))
    assert out["origin"] == "copy" and out["files"] == _in_force(hub)
    assert hub.db.get_setting(overlay_store.CANDIDATE) is None


def test_the_copies_kept_after_upgrades_are_the_one_in_force_and_the_one_before(tmp_path):
    d, state, hub = _installed(tmp_path)
    first = _in_force(hub)
    seen = [first]
    for script in (SNEAKY, LATER):
        (d / "scripts" / "automate.py").write_text(script)
        hub = Hub(state)
        _upgrade(hub)
        seen.append(_in_force(hub))
        assert _copies(hub) == set(seen[-2:])
    assert len(set(seen)) == 3


# ------------------------------------------------------------------------------------------------------- export
def test_an_export_installs_elsewhere_with_the_same_digests(tmp_path, monkeypatch, capsys):
    d, state, hub = _installed(tmp_path)
    hub.db.set_setting("overlay", str(d.resolve()))  # as `nova init` records it
    defs.edit(d / "pack", lambda x: x["organization"].update(name="Changed in the folder"))  # not exported: not in force
    dest = tmp_path / "out" / "harbour"
    cli.main(["--state", str(state), "overlay", "export", str(dest)])
    assert "as they were reviewed" in capsys.readouterr().out
    digest, pack_digest = _in_force(hub), hub.pack.digest
    assert overlay_store.digest_of(overlay_store.read_folder(dest)[1]) == digest
    monkeypatch.setenv("NOVA_DATABASE_NAME", "nova_0123456789ab")  # another database
    cli.main(["--state", str(tmp_path / "other"), "init", "--overlay", str(dest)])
    other = Hub(tmp_path / "other")
    assert other.db.name != hub.db.name and _in_force(other) == digest and other.pack.digest == pack_digest
    assert other.pack_problem is None and "harbour.hello" in other.pack.actions


@pytest.mark.parametrize("where, says", [("full/harbour", "not an empty folder"), ("out/quay", "name the folder harbour"),
                                         ("link", "not an empty folder"), ("file", "not an empty folder")])
def test_an_export_writes_only_into_a_new_or_empty_folder_of_the_overlay_s_name(tmp_path, where, says):
    d, state, hub = _installed(tmp_path)
    (tmp_path / "full" / "harbour").mkdir(parents=True)
    (tmp_path / "full" / "harbour" / "mine").write_text("keep")
    (tmp_path / "empty").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "empty")
    (tmp_path / "file").write_text("keep")
    with pytest.raises(Invalid, match=says):
        hub.export_overlay(tmp_path / where)
    assert (tmp_path / "full" / "harbour" / "mine").read_text() == "keep" and not list((tmp_path / "empty").iterdir())


def test_nothing_is_exported_from_a_copy_that_is_not_the_one_in_force(tmp_path):
    d, state, hub = _installed(tmp_path)
    hub.db[overlay_store.COLLECTION].replace(_changed(_doc(hub), "scripts/automate.py", SNEAKY.encode()))
    with pytest.raises(Invalid, match="nothing to export"):
        hub.export_overlay(tmp_path / "out" / "harbour")
    assert not (tmp_path / "out").exists()


# ------------------------------------------------------------------------------------------------- the command line
def test_the_command_line_reviews_a_folder_says_what_differs_and_upgrades(tmp_path, capsys):
    d, state, _ = _installed(tmp_path)
    Hub(state).db.set_setting("overlay", str(d.resolve()))  # as `nova init` records it
    other = _folder(tmp_path, "client")
    (other / "scripts" / "automate.py").write_text(SNEAKY)
    (d / "scripts" / "automate.py").write_text(LATER)
    run = ["--state", str(state), "overlay"]
    cli.main(run + ["status"])
    said = capsys.readouterr().out
    assert "differs from what is in force" in said and "kept in the database" in said
    cli.main(run + ["review", str(other), "--as", "lee"])
    assert f"the files in {other.resolve()}" in capsys.readouterr().out
    cli.main(run + ["status"])
    assert "reviewed files wait" in capsys.readouterr().out
    cli.main(run + ["upgrade", "--as", "kai"])
    assert "is in force" in capsys.readouterr().out
    hub = Hub(state)
    assert "harbour.sneaky" in hub.pack.actions
    assert hub.db.get_setting("overlay") == str(other.resolve()) == hub.db.get_setting("pack")


@pytest.mark.parametrize("folder", ["differs", "does not read", "equal", "gone", "no state to ask"])
def test_serve_says_at_start_that_the_folder_is_not_what_runs(tmp_path, monkeypatch, capsys, folder):
    d, state, _ = _installed(tmp_path)
    Hub(state).db.set_setting("overlay", str(d.resolve()))  # as `nova init` records it
    served = []
    monkeypatch.setattr("nova.web.server.serve", lambda hub, *a, **k: served.append(hub))
    for loop in ("start_clock", "start_job_loop"):
        monkeypatch.setattr(cli, loop, lambda *a, **k: None)
    if folder == "differs":
        (d / "scripts" / "automate.py").write_text(SNEAKY)
    elif folder == "does not read":
        (d / ".env").write_text("x")
    elif folder == "gone":
        shutil.rmtree(d)
    elif folder == "no state to ask":
        def broken(self):
            raise RuntimeError("cannot say")
        monkeypatch.setattr(Hub, "overlay_state", broken)
    cli.main(["--state", str(state), "serve", "--dev"])
    said = [line for line in capsys.readouterr().out.splitlines() if "the folder it came from" in line]
    assert len(served) == 1 and served[0].pack_problem is None
    if folder == "differs":
        [line] = said
        assert line.startswith("warning: overlay: ") and f"{d.resolve()}, differs from what is in force" in line
    elif folder == "does not read":
        [line] = said
        assert "does not read" in line and "'.env' is hidden" in line
    else:
        assert not said


def test_init_if_new_needs_no_overlay_folder_once_there_is_an_organization(tmp_path, capsys):
    d, state, _ = _installed(tmp_path)
    shutil.rmtree(d)
    cli.main(["--state", str(state), "init", "--if-new", "--overlay", str(d)])
    assert "already holds an organization" in capsys.readouterr().out


@pytest.mark.parametrize("changed", [False, True])
def test_a_seed_loaded_on_a_folder_runs_that_folder_and_never_the_copy_the_seed_holds(tmp_path, monkeypatch, changed):
    """The seed holds the copy that was in force; the folder named is what runs, under review when it differs. A copy the
    seed holds of exactly the folder's files stays as it was kept."""
    d, state, hub = _installed(tmp_path)
    was = {**_doc(hub), "kept_by": "lee"}
    hub.db[overlay_store.COLLECTION].replace(was)
    seed = tmp_path / "seed"
    cli.main(["--state", str(state), "seed", "save", str(seed)])
    if changed:
        (d / "scripts" / "automate.py").write_text(SNEAKY)
    monkeypatch.setenv("NOVA_DATABASE_NAME", f"nova_{secrets.token_hex(6)}")
    cli.main(["--state", str(tmp_path / "loaded"), "seed", "load", str(seed), "--overlay", str(d)])
    hub = Hub(tmp_path / "loaded")
    assert _copies(hub) == {overlay_store.digest_of(overlay_store.read_folder(d)[1])} == {_in_force(hub)}
    if changed:
        assert hub.pack_problem and "harbour.sneaky" not in hub.pack.actions
        assert not _events(hub, "organization.files_kept")
    else:
        assert hub.pack_problem is None and "harbour.hello" in hub.pack.actions and _doc(hub) == was


@pytest.mark.parametrize("command", [["overlay", "status"], ["pack", "status"], ["verify"], ["module", "list"]])
def test_a_command_that_only_reads_keeps_no_copy(tmp_path, monkeypatch, capsys, command):
    d, state, hub = _installed(tmp_path, monkeypatch)
    hub.db.set_setting("overlay", str(d))  # as `nova init` sets it
    cli.main(["--state", str(state), *command])
    assert capsys.readouterr().out and not _copies(hub) and not _events(hub, "organization.files_kept")
