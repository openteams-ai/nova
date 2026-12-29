"""Where the track's anchors are kept: a file, or a MongoDB database of their own (``nova/anchors.py``)."""

import json
import secrets
import threading

import pytest

from conftest import TEST_URI, workshop_overlay
from nova import anchors as anchorsmod
from nova import cli
from nova.anchors import FileAnchors, MongoAnchors, SetupError
from nova.hub import Hub
from nova.store import client_for
from nova.track import hub_secret


@pytest.fixture
def anchors_url(monkeypatch):
    """The address of an anchors database of this test's own, on the test MongoDB (no replica set needed), set as
    NOVA_ANCHORS, and dropped afterwards."""
    name = f"nova_anchors_t{secrets.token_hex(4)}"
    host = TEST_URI.split("://", 1)[1].split("/", 1)[0]
    url = f"mongodb://{host}/{name}?directConnection=true"
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_ANCHORS", url)
    yield url
    client_for(TEST_URI).drop_database(name)


def _raw(url: str) -> list[dict]:
    """What the anchors collection holds, read round the store."""
    coll = anchorsmod._client(url).get_database(MongoAnchors(url).database)[anchorsmod.COLLECTION]
    return list(coll.find({}, sort=[("_id", 1)]))


# ------------------------------------------------------------------------------------------------ the store
def test_a_mongo_store_appends_in_order_and_reads_back(anchors_url):
    a = MongoAnchors(anchors_url)
    assert not a.exists() and a.lines() == []
    a.append({"seq": 3, "hash": "aa"})
    a.append({"seq": 9, "hash": "bb"})
    assert a.exists() and a.lines() == [{"seq": 3, "hash": "aa"}, {"seq": 9, "hash": "bb"}]
    assert [d["_id"] for d in _raw(anchors_url)] == [1, 2]  # the place is the _id: no other index is needed
    assert "secret" not in a.describe() and a.database in a.describe()


def test_two_writers_never_take_the_same_place(anchors_url):
    """The server and a command beside it: a place another took is refused by the _id, and the next is tried."""
    writers = [MongoAnchors(anchors_url), MongoAnchors(anchors_url)]

    def write(a, who):
        for i in range(25):
            a.append({"who": who, "i": i})
    threads = [threading.Thread(target=write, args=(a, n)) for n, a in enumerate(writers)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert [d["_id"] for d in _raw(anchors_url)] == list(range(1, 51))
    got = writers[0].lines()
    for who in (0, 1):
        assert [x["i"] for x in got if x["who"] == who] == list(range(25))  # each writer's own lines stay in order


def test_an_id_that_is_not_a_place_cannot_stop_an_append(anchors_url):
    """A text, a fractional, a negative or an enormous _id is not one of ours: the newest place is the largest ordinary one."""
    a = MongoAnchors(anchors_url)
    a.append({"seq": 1})
    coll = anchorsmod._client(anchors_url).get_database(a.database)[anchorsmod.COLLECTION]
    coll.insert_many([{"_id": "zzz", "line": {}}, {"_id": 2.5, "line": {}}, {"_id": -4, "line": {}},
                      {"_id": 2 ** 62, "line": {}}, {"_id": 10 ** 18 * 9, "line": {}}])
    a.append({"seq": 2})
    a.set_aside(lambda place: {"aside": "now", "mac": "m"})
    ours = [d["_id"] for d in _raw(anchors_url) if isinstance(d["_id"], int) and 0 < d["_id"] < 100]
    assert ours == [1, 2, 3]
    assert a.exists() and a.lines()  # reading goes on too


def test_a_mongo_store_makes_no_index_and_uses_no_update_or_delete(anchors_url, monkeypatch):
    """What the insert-and-find-only user can do is all this uses: no index, update, delete or drop."""
    from conftest import collection_class
    for name in ("create_index", "create_indexes", "update_one", "update_many", "replace_one", "delete_one",
                 "delete_many", "drop", "aggregate", "count_documents", "find_one_and_update", "bulk_write"):
        monkeypatch.setattr(collection_class(), name, lambda *a, **k: pytest.fail("used a privilege the user lacks"))
    a = MongoAnchors(anchors_url)
    a.append({"seq": 1, "hash": "x"})
    assert a.exists() and a.lines()
    a.set_aside(lambda place: {"aside": "now", "mac": "m"})


def test_a_file_store_is_as_it_was(tmp_path):
    a = FileAnchors(tmp_path / "sub" / "track.anchors")
    assert not a.exists() and a.lines() == []
    a.append({"seq": 1, "hash": "x"})
    (tmp_path / "sub" / "track.anchors").open("a").write("not json\n")
    assert a.lines() == [{"seq": 1, "hash": "x"}, {"bad": "not json"}]
    kept = a.set_aside()
    assert not a.exists() and kept.read_text().startswith('{"hash"') and ".replaced-" in kept.name


# --------------------------------------------------------------------------------------------- the choice
def test_the_setting_chooses_the_store(tmp_path, anchors_url, monkeypatch):
    assert isinstance(anchorsmod.choose(tmp_path), MongoAnchors)
    assert anchorsmod.is_mongo_url("mongodb+srv://u:p@cluster.example.net/nova_anchors")  # (looked up when used)
    assert not anchorsmod.is_mongo_url("/mnt/anchors/track.anchors") and not anchorsmod.is_mongo_url("")
    monkeypatch.setenv("NOVA_ANCHORS", str(tmp_path / "mine"))
    assert anchorsmod.choose(tmp_path).path == tmp_path / "mine"
    monkeypatch.delenv("NOVA_ANCHORS")
    assert anchorsmod.choose(tmp_path).path == tmp_path / "track.anchors"
    assert anchorsmod.choose(None) is None
    assert MongoAnchors("mongodb://127.0.0.1:1/?directConnection=true").database == "nova_anchors"


def test_anchors_in_the_hubs_own_database_are_refused(tmp_path):
    hub = {"NOVA_DATABASE": "mongodb://nova:pw@db1:27017,db2:27017/nova?replicaSet=rs0&authSource=admin"}
    for url in ("mongodb://anchors:other@db2:27017/nova",  # another user, another host of the same set
                "mongodb://anchors:x@DB1/nova?retryWrites=true"):  # the default port, a host in other case
        env = {**hub, "NOVA_ANCHORS": url}
        with pytest.raises(SetupError, match="hub's own database") as err:
            anchorsmod.choose(tmp_path, env)
        assert "pw" not in str(err.value) and "other" not in str(err.value)
    srv = {"NOVA_DATABASE": "mongodb+srv://u:p@cluster0.example.net/nova"}  # (not looked up)
    with pytest.raises(SetupError, match="hub's own database"):
        anchorsmod.choose(tmp_path, {**srv, "NOVA_ANCHORS": "mongodb+srv://a:b@Cluster0.example.net/nova?x=1"})
    # the name comes from NOVA_DATABASE_NAME when it is set, and from the default when the address names none
    with pytest.raises(SetupError, match="hub's own database"):
        anchorsmod.choose(tmp_path, {"NOVA_DATABASE": "mongodb://db1/x", "NOVA_DATABASE_NAME": "prod",
                                     "NOVA_ANCHORS": "mongodb://db1/prod"})
    with pytest.raises(SetupError, match="hub's own database"):
        anchorsmod.choose(tmp_path, {"NOVA_DATABASE": "mongodb://127.0.0.1:27017/?replicaSet=rs0", "NOVA_ANCHORS": "mongodb://localhost/nova"})
    with pytest.raises(SetupError, match="hub's own database"):  # the default hub database is nova, on the default server
        anchorsmod.choose(tmp_path, {"NOVA_ANCHORS": "mongodb://127.0.0.1:27017/nova"})
    # a database of its own, a name on another server, and the default name are all fine
    for url in ("mongodb://a:b@db1:27017/nova_anchors", "mongodb://a:b@elsewhere:27017/nova", "mongodb://a:b@db1:27018/nova",
                "mongodb://a:b@db1:27017"):
        assert isinstance(anchorsmod.choose(tmp_path, {**hub, "NOVA_ANCHORS": url}), MongoAnchors), url


def test_as_a_tapas_app_only_a_mongo_address_will_do(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_SECRET", "from-tapas")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    with pytest.raises(SetupError, match="mongodb://"):
        anchorsmod.choose(tmp_path)
    monkeypatch.setenv("NOVA_ANCHORS", str(tmp_path / "track.anchors"))
    with pytest.raises(SetupError, match="emptied at every stop"):
        anchorsmod.choose(tmp_path)
    assert isinstance(anchorsmod.choose(tmp_path, {"NOVA_AUTH": "tapas",
                                                   "NOVA_ANCHORS": "mongodb://127.0.0.1:1/x"}), MongoAnchors)
    with pytest.raises(SystemExit, match="NOVA_ANCHORS"):  # the command line says so, and stops
        cli.main(["--state", str(tmp_path), "init", "--overlay", workshop_overlay()])


def test_as_a_tapas_app_the_secret_comes_from_the_environment_and_no_file_is_written(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.delenv("NOVA_SECRET", raising=False)
    with pytest.raises(SetupError, match="NOVA_SECRET"):
        hub_secret(tmp_path)
    assert not (tmp_path / ".secret").exists()
    monkeypatch.setenv("NOVA_SECRET", "from-tapas")
    assert hub_secret(tmp_path) == "from-tapas" and not (tmp_path / ".secret").exists()
    monkeypatch.delenv("NOVA_AUTH")
    monkeypatch.delenv("NOVA_SECRET")
    assert not (tmp_path / ".secret").exists() and hub_secret(tmp_path) and (tmp_path / ".secret").exists()
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_ANCHORS", "mongodb://127.0.0.1:1/x")
    with pytest.raises(SystemExit, match="NOVA_SECRET"):  # the command line says so, and stops
        cli.main(["--state", str(tmp_path / "s"), "verify"])


# -------------------------------------------------------------------------------------------- the track
def test_a_cut_track_is_detected_with_anchors_in_mongo(tmp_path, anchors_url):
    state = tmp_path / "state"
    hub = Hub(state, pack=workshop_overlay())
    hub.install(workshop_overlay())
    assert isinstance(hub.track.anchors, MongoAnchors) and not (state / "track.anchors").exists()
    hub.track.anchor()
    head = hub.track.verify()["head"]["seq"]
    assert hub.track.verify()["ok"] and hub.track.anchored_head()["seq"] == head
    hub.db.events.delete({"seq": {"$gt": head - 3}})
    v = hub.track.verify()
    assert not v["ok"] and any("anchored" in p for p in v["problems"])
    assert not (state / "track.anchors").exists()


def test_set_aside_in_mongo_keeps_every_line_and_starts_the_new_ones_afresh(tmp_path, anchors_url):
    hub = Hub(tmp_path / "state", pack=workshop_overlay())
    hub.install(workshop_overlay())
    hub.track.anchor()
    before = _raw(anchors_url)
    kept = hub.track.set_aside()
    assert "nova_anchors_t" in kept and not hub.track.has_anchors() and hub.track.anchored_head() is None
    after = _raw(anchors_url)
    assert after[:len(before)] == before and len(after) == len(before) + 1  # nothing was changed or removed
    assert hub.track.set_aside() is None  # nothing is in force
    hub.track.append({"id": "x", "kind": "person"}, "test.event", "x")
    hub.track.anchor()
    assert hub.verify()["ok"] and len(hub.track._anchors()) == 1


def test_a_marker_not_sealed_for_its_place_ends_nothing(tmp_path, anchors_url):
    hub = Hub(tmp_path / "state", pack=workshop_overlay())
    hub.install(workshop_overlay())
    hub.track.anchor()
    hub.track.anchors.append({"aside": "2026-01-01T00:00:00Z", "mac": "forged"})  # someone with the insert right
    assert hub.track.has_anchors()
    v = hub.track.verify()
    assert not v["ok"] and any("damaged" in p for p in v["problems"])
    hub.track.anchors.set_aside(lambda place: {"aside": "t", "mac": hub.track.seal(f"aside:{place}:t")})  # a real one
    assert not hub.track.has_anchors()
    hub.track.anchors.append({k: v for k, v in hub.track.anchors.lines()[-1].items() if k != "n"})  # copied later
    assert [a for a in hub.track._anchors() if "bad" in a] and hub.track.has_anchors()


# -------------------------------------------------------------------------------------------------- the CLI
def test_the_command_line_goes_through_the_store(tmp_path, anchors_url, capsys):
    state, dest = tmp_path / "state", tmp_path / "backup"
    cli.main(["--state", str(state), "init", "--overlay", workshop_overlay()])
    Hub(state).track.anchor()
    cli.main(["--state", str(state), "verify"])
    assert "track verifies" in capsys.readouterr().out and not (state / "track.anchors").exists()
    n = len(_raw(anchors_url))
    assert n >= 1

    cli.main(["--state", str(state), "backup", dest.as_posix()])
    saved = [json.loads(x) for x in (dest / "track.anchors").read_text().splitlines()]
    assert len(saved) == n and json.loads((dest / "backup.json").read_text())["anchors"] is True
    capsys.readouterr()

    # init --force drops the database and never the anchors: the old lines stay, a marker ends them
    cli.main(["--state", str(state), "init", "--overlay", workshop_overlay(), "--force"])
    out = capsys.readouterr().out
    assert "The anchors of the track it replaced are kept in the anchors database" in out
    raw = _raw(anchors_url)
    assert len(raw) == n + 1 and "aside" in raw[-1]["line"]
    assert Hub(state).verify()["ok"]  # the new track's anchors start afresh

    # a restore puts the backup's anchors back only where there are none: here there are, so they stay
    cli.main(["--state", str(state), "restore", dest.as_posix(), "--force"])
    assert len(_raw(anchors_url)) == n + 1
    assert "put back" not in capsys.readouterr().out


def test_a_restore_puts_the_backups_anchors_back_into_an_empty_store(tmp_path, anchors_url, monkeypatch, capsys):
    state, dest = tmp_path / "state", tmp_path / "backup"
    cli.main(["--state", str(state), "init", "--overlay", workshop_overlay()])
    Hub(state).track.anchor()
    n = len(_raw(anchors_url))
    cli.main(["--state", str(state), "backup", dest.as_posix()])
    fresh = anchors_url.replace("nova_anchors_t", "nova_anchors_u")  # a new, empty anchors database
    monkeypatch.setenv("NOVA_ANCHORS", fresh)
    try:
        cli.main(["--state", str(state), "restore", dest.as_posix(), "--force"])
        assert "anchors are put back" in capsys.readouterr().out
        assert len(_raw(fresh)) == n
        assert Hub(state).verify()["ok"]
    finally:
        client_for(TEST_URI).drop_database(MongoAnchors(fresh).database)


def test_files_stay_files_through_backup_and_restore(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    state, dest = tmp_path / "state", tmp_path / "backup"
    cli.main(["--state", str(state), "init", "--overlay", workshop_overlay()])
    Hub(state).track.anchor()
    cli.main(["--state", str(state), "backup", dest.as_posix()])
    assert (dest / "track.anchors").read_text() == (state / "track.anchors").read_text()
    (state / "track.anchors").unlink()
    cli.main(["--state", str(state), "restore", dest.as_posix(), "--force"])
    assert (state / "track.anchors").read_text() == (dest / "track.anchors").read_text()
    assert Hub(state).verify()["ok"]
