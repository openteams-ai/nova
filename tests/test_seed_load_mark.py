"""A load marks the database before it looks whether it is empty, and takes the mark off when it has finished: one that
was stopped half way shows, is never served, and a failed load drops nothing once the mark is not its own."""


import pytest

from conftest import TEST_URI, workshop_overlay
from nova import cli, seed as seedmod
from nova.hub import Hub
from nova.store import client_for
from test_seed import SECRET_TWO, seeded  # noqa: F401
from oldhub import pinned


@pytest.fixture
def new(seeded, monkeypatch, tmp_path):  # noqa: F811  (the seed is made first, on the test database)
    """An empty database to load into, with Nova pointed at it: ``(database, state folder, load())``."""
    name = seeded["target"]()
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    monkeypatch.setenv("NOVA_SECRET", SECRET_TWO)
    state = tmp_path / "state-new"

    def load():
        cli.main(["--state", str(state), "seed", "load", str(seeded["seed"]), *pinned(seeded["seed"])])
    return client_for(TEST_URI)[name], state, load


def mark(db) -> dict | None:
    return db["locks"].find_one({"_id": "seed-load"})


def test_the_mark_is_there_before_the_database_is_looked_at_and_gone_when_the_load_is_done(new, monkeypatch):
    db, state, load = new
    seen, real = [], cli._is_empty
    monkeypatch.setattr(cli, "_is_empty", lambda store: seen.append(mark(db)) or real(store))
    load()
    assert seen and seen[0]["token"] and mark(db) is None
    assert Hub(state).verify()["ok"]


def test_a_load_into_a_database_that_is_not_empty_leaves_no_mark(new):
    db, _, load = new
    db["records"].insert_one({"_id": "theirs"})
    with pytest.raises(SystemExit, match="is not empty"):
        load()
    assert mark(db) is None and db["records"].count_documents({}) == 1


def killed(monkeypatch, load) -> None:
    """A load stopped after it wrote the records, as a kill stops it: nothing cleans up."""
    def stop(*a, **k):
        raise KeyboardInterrupt
    with monkeypatch.context() as broken:
        broken.setattr(seedmod, "resign", stop)
        broken.setattr(seedmod, "_empty_again", lambda *a: None)
        with pytest.raises(KeyboardInterrupt):
            load()


@pytest.mark.parametrize("start", [["serve", "--dev"], ["verify"], ["init", "--overlay", "OVERLAY"],
                                   ["init", "--overlay", "OVERLAY", "--if-new"]])
def test_nothing_starts_on_what_a_stopped_load_left(new, monkeypatch, start):
    db, state, load = new
    killed(monkeypatch, load)
    assert mark(db) and db["records"].count_documents({})
    start = [workshop_overlay() if a == "OVERLAY" else a for a in start]
    with pytest.raises(SystemExit) as why:
        cli.main(["--state", str(state), *start])
    assert "did not finish" in str(why.value) and "drop its collections" in str(why.value)


def test_no_load_or_restore_goes_over_what_a_stopped_load_left(new, monkeypatch, tmp_path):
    db, state, load = new
    killed(monkeypatch, load)
    before = db["records"].count_documents({})
    with pytest.raises(SystemExit, match="did not finish"):
        load()
    backup = tmp_path / "backup"
    backup.mkdir()
    (backup / "backup.json").write_text('{"format": "nova-mongodb/1"}')
    with pytest.raises(SystemExit, match="did not finish"):
        cli.main(["--state", str(state), "restore", str(backup)])
    assert db["records"].count_documents({}) == before


@pytest.mark.parametrize("save", [["seed", "save"], ["seed", "save", "--hdf5"], ["backup"]])
def test_what_a_stopped_load_left_is_not_saved_as_whole(new, monkeypatch, tmp_path, save):
    db, state, load = new
    if "--hdf5" in save:
        pytest.importorskip("h5py")
    killed(monkeypatch, load)
    out = tmp_path / "saved"
    with pytest.raises(SystemExit) as why:
        cli.main(["--state", str(state), *save, str(out)])
    assert "did not finish" in str(why.value) and "Nothing is saved" in str(why.value) and not out.exists()


def test_a_restore_over_a_stopped_load_keeps_it_but_not_as_a_backup(new, monkeypatch, tmp_path, capsys):
    db, state, load = new
    load()
    backup = tmp_path / "backup"
    cli.main(["--state", str(state), "backup", str(backup)])
    db["locks"].insert_one({"_id": "seed-load", "token": "stopped"})
    capsys.readouterr()
    cli.main(["--state", str(state), "restore", str(backup), "--force"])
    (kept,) = state.glob("before-restore-*")
    assert (kept / "half-a-load.json").exists() and not (kept / "backup.json").exists()
    assert "it is not a backup to restore" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="there is no backup"):
        cli.main(["--state", str(state), "restore", str(kept), "--force"])
    assert mark(db) is None


def test_the_mark_alone_stops_a_load_into_an_empty_database(new):
    db, _, load = new
    db["locks"].insert_one({"_id": "seed-load", "token": "another"})
    with pytest.raises(SystemExit, match="did not finish"):
        load()
    assert mark(db)["token"] == "another" and db["records"].count_documents({}) == 0


def test_a_load_that_fails_drops_nothing_once_the_mark_is_another_s(new, monkeypatch, capsys):
    db, _, load = new

    def taken_over(*a, **k):
        db["locks"].replace_one({"_id": "seed-load"}, {"_id": "seed-load", "token": "another"})
        db["records"].insert_one({"_id": "theirs"})
        raise RuntimeError("this load fails")
    monkeypatch.setattr(seedmod, "resign", taken_over)
    with pytest.raises(RuntimeError):
        load()
    assert db["records"].find_one({"_id": "theirs"}) and mark(db)["token"] == "another"
    assert "is left as it is" in capsys.readouterr().err


def test_a_failed_load_leaves_locks_alone(new, monkeypatch):
    db, _, load = new

    def fails(*a, **k):
        db["locks"].insert_one({"_id": "someone-else", "owner": "other"})
        raise RuntimeError("this load fails")
    monkeypatch.setattr(seedmod, "resign", fails)
    with pytest.raises(RuntimeError):
        load()
    assert db["locks"].find_one({"_id": "someone-else"}) and mark(db) is None
    assert db.list_collection_names() == ["locks"]


def test_a_seed_may_not_bring_locks_of_its_own(new, seeded, tmp_path):  # noqa: F811
    import json
    import shutil
    db, state, _ = new
    seed = tmp_path / "with-locks"
    shutil.copytree(seeded["seed"], seed)
    (seed / "locks.jsonl").write_text('{"_id": "writer", "owner": null}\n')
    said = json.loads((seed / "manifest.json").read_text())
    said["collections"]["locks"] = 1
    said["digest"] = seedmod.contents_digest(seed)
    (seed / "manifest.json").write_text(json.dumps(said))
    with pytest.raises(SystemExit, match="it names a collection 'locks'"):
        cli.main(["--state", str(state), "seed", "load", str(seed), *pinned(seed)])
    assert db.list_collection_names() == []
