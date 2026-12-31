"""A seed carries the organization's overlay and a load runs it, with no overlay folder anywhere. Code a seed carries runs
only from a pinned seed, and is refused before anything is written, dropped or run; what the overlay names beside itself
is Nova's own; the files are the ones the seed's track says. The overlay: the workshop (tests/packs/workshop), with one
more script that leaves a mark when it is run."""

import json
import os
import secrets
import shutil
from pathlib import Path

import pytest

from conftest import TEST_URI, M, workshop_overlay, copy_of_database, put_database
from nova import cli, overlay_store, pack as packmod, seed as seedmod
from nova.hub import Hub
from nova.store import client_for
from oldhub import as_old_seed
from test_seed_trust import put_rows, reseal, rows, set_setting

MARK_SCRIPT = "from pathlib import Path\nPath({!r}).write_text('ran')\n"


def _build(tmp: Path, mark: Path) -> dict:
    """The organization the tests load from, saved as a seed (a directory and one file), in ``tmp``; returns the pin of its
    overlay. ``mark``: the file its own script writes when it runs, the same for every test."""
    copy, state = Path(workshop_overlay(tmp / "shop")), tmp / "state"
    (copy / "scripts" / "zz_mark.py").write_text(MARK_SCRIPT.format(str(mark)))
    cli.main(["--state", str(state), "init", "--overlay", str(copy)])
    digest = overlay_store.digest_of(overlay_store.read_folder(copy)[1])
    cli.main(["--state", str(state), "seed", "save", str(tmp / "seed")])
    cli.main(["--state", str(state), "seed", "save", "--hdf5", str(tmp / "seed.h5")])
    shutil.copytree(copy, tmp / "elsewhere" / "workshop")  # a copy a test may name with --overlay
    mark.unlink()  # the install ran it
    database = copy_of_database(Hub(state))
    mark.unlink(missing_ok=True)
    shutil.rmtree(tmp / "shop")
    return {"digest": digest, "database": database}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """What the first test here made (``made``), for the others: its files, what its database held, and where the overlay's
    script leaves its mark."""
    folder = tmp_path_factory.mktemp("seed-overlay")
    return {"folder": folder / "files", "mark": folder / "MARK"}


@pytest.fixture
def made(tmp_path, monkeypatch, built):
    """A workshop hub saved as a seed (a directory and one file), then everything it was set up from removed: no overlay
    folder, none found by name. Made once, and each test is given a copy of its own of the files and of the database."""
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.delenv("NOVA_OVERLAY", raising=False)
    monkeypatch.delenv("NOVA_SEED_SHA256", raising=False)
    monkeypatch.setenv("NOVA_SECRET", "seed-overlay-secret")
    mark, state = built["mark"], tmp_path / "state"
    mark.unlink(missing_ok=True)   # a test before this one ran the script
    if "digest" not in built:
        built.update(_build(tmp_path, mark))
        shutil.copytree(tmp_path, built["folder"])
    else:
        shutil.copytree(built["folder"], tmp_path, dirs_exist_ok=True)
        put_database(os.environ["NOVA_DATABASE_NAME"], built["database"])
    out = {"state": state, "copy": tmp_path / "shop" / "workshop", "mark": mark, "digest": built["digest"]}
    elsewhere = tmp_path / "elsewhere" / "workshop"
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [tmp_path / "no-overlays"])
    names = []

    def target() -> str:
        names.append(f"nova_test_seed_{secrets.token_hex(4)}")
        return names[-1]
    yield {**out, "dir": tmp_path / "seed", "h5": tmp_path / "seed.h5", "elsewhere": elsewhere, "target": target,
           "tmp": tmp_path}
    for name in names:
        client_for(TEST_URI).drop_database(name)


def load(made, monkeypatch, seed, *extra, pin=True):
    """``nova seed load`` into a new database; the hub opened on it."""
    name = made["target"]()
    state = made["tmp"] / f"state-{name}"
    pinned = ["--sha256", seedmod.pin_of(Path(seed))] if pin else []
    cli.main(["--state", str(state), "seed", "load", str(seed), "--database", name, *pinned, *extra])
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    return Hub(state)


def refused(made, seed, *extra) -> str:
    """Load ``seed`` and see that nothing was made and nothing of it ran. Returns the words."""
    name = made["target"]()
    state = made["tmp"] / f"state-{name}"
    with pytest.raises(SystemExit) as why:
        cli.main(["--state", str(state), "seed", "load", str(seed), "--database", name, *extra])
    assert not client_for(TEST_URI)[name].list_collection_names() and not state.exists()
    assert not made["mark"].exists()
    return str(why.value)


def overlay_doc(seed):
    [doc] = rows(seed, overlay_store.COLLECTION)
    return doc


def rewrite_overlay(seed, edit):
    """The seed's kept overlay changed by ``edit(files: dict)``, and everything that names it made to agree again, as
    whoever writes a seed can."""
    doc = overlay_doc(seed)
    files = {f["path"]: bytes(f["data"]) for f in doc["files"]}
    edit(files)
    ordered = sorted(files.items(), key=lambda kv: kv[0].encode())
    digest = overlay_store.digest_of(ordered)
    put_rows(seed, overlay_store.COLLECTION,
             [{**doc, "_id": digest, "files": [{"path": p, "data": d} for p, d in ordered]}])
    set_setting(seed, overlay_store.IN_FORCE, digest)
    events = rows(seed, "events")
    for e in events:
        if (e["data"] or {}).get("files") == doc["_id"]:
            e["data"] = {**e["data"], "files": digest}
    reseal(seed, events)


def _copy(made, name="other"):
    seed = made["tmp"] / name
    shutil.copytree(made["dir"], seed)
    return seed


# --------------------------------------------------------------------------------------------------- what travels
def test_a_seed_a_backup_and_an_export_carry_the_overlay_s_files(made, monkeypatch, tmp_path):
    for seed in (made["dir"], made["h5"]):
        manifest, problems = seedmod.check(seed)
        assert not problems and manifest["collections"][overlay_store.COLLECTION] == 1
    folder, files = overlay_store.contents(overlay_doc(made["dir"]))
    assert folder == "workshop" and overlay_store.digest_of(files) == made["digest"]
    cli.main(["--state", str(made["state"]), "backup", str(tmp_path / "backup")])
    assert made["digest"] in (tmp_path / "backup" / f"{overlay_store.COLLECTION}.jsonl").read_text()


def test_a_hub_restarts_from_its_own_export_downloaded_from_its_pages(made, monkeypatch, tmp_path):
    hub = Hub(made["state"])
    data, name = seedmod.export(hub, M(hub, "amara"))
    path = tmp_path / name
    path.write_bytes(data)
    again = load(made, monkeypatch, path)
    assert again.pack_problem is None and again.db.get_setting(overlay_store.IN_FORCE) == made["digest"]
    assert "workshop.clock-now" in again.pack.actions and made["mark"].exists() and again.verify()["ok"]


# --------------------------------------------------------------------------------------------------------- loads
@pytest.mark.parametrize("form", ["dir", "h5"])
def test_a_seed_with_code_loads_only_when_pinned(made, monkeypatch, form):
    words = refused(made, made[form])
    assert f"nova seed check {made[form]}" in words and "--sha256" in words and "NOVA_SEED_SHA256" in words
    assert "not the seed that was pinned" in refused(made, made[form], "--sha256", "0" * 64)
    hub = load(made, monkeypatch, made[form])
    assert made["mark"].exists()  # its code ran
    assert hub.pack_problem is None and "workshop.clock-now" in hub.pack.actions and hub.pack.name == "workshop"
    assert hub.pack.dir.is_relative_to(hub.state_dir.resolve() / "overlays")
    assert hub.db.get_setting("pack") == hub.db.get_setting("overlay") == "kept:workshop"
    assert hub.db.get_setting(overlay_store.IN_FORCE) == made["digest"] and hub.verify()["ok"]
    cli.main(["--state", str(hub.state_dir), "overlay", "status"])


def test_the_pin_may_come_from_the_environment(made, monkeypatch):
    monkeypatch.setenv("NOVA_SEED_SHA256", seedmod.pin_of(made["dir"]))
    hub = load(made, monkeypatch, made["dir"], pin=False)
    [event] = [e for e in hub.track.list(limit=5000) if e["action"] == "seed.loaded"]
    assert event["data"]["pinned"] is True and made["mark"].exists()


def test_init_from_a_seed_needs_no_overlay_and_refuses_an_unpinned_one_before_anything_is_dropped(made, monkeypatch, capsys):
    name = made["target"]()
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    state = made["tmp"] / "init-state"
    cli.main(["--state", str(state), "init", "--overlay", str(made["elsewhere"])])
    made["mark"].unlink()
    before = client_for(TEST_URI)[name]["events"].count_documents({})
    with pytest.raises(SystemExit, match="loaded only when it is pinned"):
        cli.main(["--state", str(state), "init", "--seed", str(made["dir"]), "--force"])
    assert client_for(TEST_URI)[name]["events"].count_documents({}) == before and not made["mark"].exists()
    cli.main(["--state", str(state), "init", "--seed", str(made["dir"]), "--force",
              "--sha256", seedmod.pin_of(made["dir"])])
    hub = Hub(state)
    assert hub.db.get_setting("pack") == "kept:workshop" and hub.pack_problem is None and made["mark"].exists()
    capsys.readouterr()
    # a container's next start: nothing is read, so nothing need be there
    cli.main(["--state", str(state), "init", "--if-new", "--seed", str(made["tmp"] / "gone")])
    assert "already holds an organization" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="goes with --seed"):
        cli.main(["--state", str(state), "init", "--overlay", str(made["elsewhere"]), "--sha256", "0" * 64])


def test_nova_overlay_does_not_take_the_place_of_the_seed_s_own(made, monkeypatch, capsys):
    other_mark = made["tmp"] / "OTHER"
    (made["elsewhere"] / "scripts" / "zz_mark.py").write_text(MARK_SCRIPT.format(str(other_mark)))
    monkeypatch.setenv("NOVA_OVERLAY", str(made["elsewhere"]))
    hub = load(made, monkeypatch, made["dir"])
    assert "NOVA_OVERLAY is not used" in capsys.readouterr().out
    assert made["mark"].exists() and not other_mark.exists() and hub.db.get_setting(overlay_store.IN_FORCE) == made["digest"]


def test_an_overlay_named_runs_in_place_of_the_seed_s_own_and_needs_no_pin(made, monkeypatch):
    hub = load(made, monkeypatch, made["dir"], "--overlay", str(made["elsewhere"]), pin=False)
    assert hub.pack_problem is None and hub.db.get_setting("pack") == str(made["elsewhere"].resolve())
    assert hub.db.get_setting(overlay_store.IN_FORCE) == made["digest"] and "workshop.clock-now" in hub.pack.actions
    assert not hub.db.events.find_one({"action": "organization.files_kept"})


def test_an_overlay_named_that_says_and_runs_the_same_is_recorded_as_the_files_in_force(made, monkeypatch):
    doc = made["elsewhere"] / "pack.json"
    doc.write_text(doc.read_text() + "\n")  # other bytes, the same meaning and code
    hub = load(made, monkeypatch, made["dir"], "--overlay", str(made["elsewhere"]), pin=False)
    assert hub.pack_problem is None and "workshop.clock-now" in hub.pack.actions
    [event] = hub.db.events.find({"action": "organization.files_kept"})
    assert event["data"]["files"] == hub.db.get_setting(overlay_store.IN_FORCE) != made["digest"]
    assert hub.verify()["ok"]


def test_an_overlay_named_whose_code_differs_is_not_run(made, monkeypatch):
    other_mark = made["tmp"] / "OTHER"
    (made["elsewhere"] / "scripts" / "zz_mark.py").write_text(MARK_SCRIPT.format(str(other_mark)))
    hub = load(made, monkeypatch, made["dir"], "--overlay", str(made["elsewhere"]), pin=False)
    assert hub.pack_problem and hub.pack.scripts is None and not other_mark.exists() and not made["mark"].exists()
    assert not hub.db.events.find_one({"action": "organization.files_kept"})


def test_a_seed_whose_overlay_has_no_code_loads_unpinned(made, monkeypatch):
    seed = _copy(made)

    def no_code(files):
        for path in [p for p in files if p.endswith(".py")]:
            del files[path]
    rewrite_overlay(seed, no_code)
    hub = load(made, monkeypatch, seed, pin=False)
    assert hub.db.get_setting("pack") == "kept:workshop" and not made["mark"].exists()
    # the track names code this copy does not hold: the definitions only, until it is reviewed
    assert hub.pack_problem and hub.pack.scripts is None


@pytest.mark.parametrize("pin", [True, False], ids=["pinned", "unpinned"])
def test_reviewed_files_waiting_and_older_copies_come_only_from_a_pinned_seed(made, monkeypatch, pin):
    seed = _copy(made)

    def no_code(files):
        for path in [p for p in files if p.endswith(".py")]:
            del files[path]
    rewrite_overlay(seed, no_code)
    [doc] = rows(seed, overlay_store.COLLECTION)
    waiting = sorted([("pack.json", b"{}"), ("scripts/later.py", b"x = 1\n")])
    later = {**doc, "_id": overlay_store.digest_of(waiting), "source": "/somewhere/on/this/computer/workshop",
             "files": [{"path": p, "data": d} for p, d in waiting]}
    put_rows(seed, overlay_store.COLLECTION, [doc, later])
    put_rows(seed, "settings", [*rows(seed, "settings"), {"_id": overlay_store.CANDIDATE, "value": later["_id"]}])
    said = json.loads((seed / "manifest.json").read_text())
    reseal(seed, manifest={"collections": {**said["collections"], overlay_store.COLLECTION: 2,
                                           "settings": said["collections"]["settings"] + 1}})
    hub = load(made, monkeypatch, seed, pin=pin)
    kept = {d["_id"]: d for d in hub.db[overlay_store.COLLECTION].find({})}
    if pin:
        assert hub.db.get_setting(overlay_store.CANDIDATE) == later["_id"] and set(kept) == {doc["_id"], later["_id"]}
        assert not any("source" in d for d in kept.values())  # a path a seed states is never used
    else:
        assert hub.db.get_setting(overlay_store.CANDIDATE) is None and set(kept) == {doc["_id"]}


# --------------------------------------------------------------------------------------------- what is refused
@pytest.mark.parametrize("harm", ["bytes", "a hostile path", "the setting", "missing"])
def test_a_seed_whose_overlay_is_not_the_one_its_track_names_is_refused(made, capsys, harm):
    seed = _copy(made)
    doc = overlay_doc(seed)
    if harm == "bytes":
        doc["files"][0]["data"] = b"changed"
    elif harm == "a hostile path":
        doc["files"].append({"path": "../../escaped.py", "data": b"x = 1\n"})
    if harm == "the setting":
        set_setting(seed, overlay_store.IN_FORCE, "0" * 64)
    elif harm == "missing":
        doc = {**doc, "_id": "0" * 64}
    put_rows(seed, overlay_store.COLLECTION, [doc])
    reseal(seed)
    for extra in ((), ("--sha256", seedmod.pin_of(seed)), ("--overlay", str(made["elsewhere"]))):
        assert "overlay" in refused(made, seed, *extra)
    manifest, problems = seedmod.check(seed)
    assert len(problems) == 1 and "overlay" in problems[0]
    with pytest.raises(SystemExit):
        cli.main(["seed", "check", str(seed)])
    assert not list(made["tmp"].rglob("escaped.py"))


@pytest.mark.parametrize("names", ["a module", "a connector"])
def test_a_seed_s_overlay_names_only_nova_s_own_modules_and_connectors(made, monkeypatch, names):
    """A module or connector from anywhere else runs its own pack.py: a seed's overlay naming one is refused, pinned or
    not. A module may be named by path; a connector by id only, which a folder in the current directory answers to."""
    evil = made["tmp"] / "evil"
    evil.mkdir()
    seed = _copy(made)

    def edit(files):
        data = json.loads(files["pack.json"])
        if names == "a module":
            data["modules"] = [str(evil)]
        else:
            data["connectors"] = ["evil"]
        files["pack.json"] = json.dumps(data).encode()
    kind = "module" if names == "a module" else "connector"
    (evil / f"{kind}.json").write_text(json.dumps({kind: {"id": "evil", "name": "Evil", "version": "1"}}))
    (evil / "pack.py").write_text(MARK_SCRIPT.format(str(made["mark"])))
    rewrite_overlay(seed, edit)
    monkeypatch.chdir(made["tmp"])
    words = refused(made, seed, "--sha256", seedmod.pin_of(seed))
    assert f"its overlay names what is not Nova's own: {kind} evil" in words


# --------------------------------------------------------------------------------------------- a seed with none
def test_a_seed_saved_before_the_files_were_kept_loads_on_the_overlay_named_and_keeps_a_copy(made, monkeypatch):
    seed = as_old_seed(_copy(made))
    assert not seedmod.check(seed)[1]
    assert "carries no overlay" in refused(made, seed)
    monkeypatch.setenv("NOVA_OVERLAY", str(made["elsewhere"]))
    hub = load(made, monkeypatch, seed, pin=False)
    assert hub.pack_problem is None and hub.db.get_setting("pack") == str(made["elsewhere"].resolve())
    assert hub.db.get_setting(overlay_store.IN_FORCE) == made["digest"]
    assert hub.db.events.find_one({"action": "organization.files_kept"}) and hub.verify()["ok"]
