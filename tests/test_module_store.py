"""``nova/module_store.py``: the modules' files as the database keeps them. No organization: a copy reads only as the module
and the bytes its digest names, no copy is mistaken for another's, and what is refused says whose files it is about. The
checks on names, links and size are the overlay's own (tests/test_overlay_store.py)."""

import pytest

from nova import module_store, overlay_store
from nova.module_store import Refused
from nova.store import scratch_store

FILES = [("module.json", b"{}"), ("pack.py", b"X = 1\n"), ("types/Pump.json", b"{}")]
OTHER = [("module.json", b"{}"), ("pack.py", b"X = 2\n")]


@pytest.fixture
def db():
    return scratch_store()


def test_a_copy_kept_reads_back_and_is_kept_once(db):
    digest = module_store.keep(db, "pump", FILES, "1", "lee")
    assert digest == overlay_store.digest_of(FILES) and module_store.contents(db, "pump", digest) == FILES
    [doc] = db[module_store.COLLECTION].find({})
    assert (doc["_id"], doc["module"], doc["version"], doc["kept_by"]) == (f"pump@{digest}", "pump", "1", "lee")
    module_store.keep(db, "pump", FILES, "1", "kai")   # the same again: it stays as it was kept
    assert db[module_store.COLLECTION].find({}) == [doc]
    db[module_store.COLLECTION].replace({**doc, "files": doc["files"][:-1]})
    module_store.keep(db, "pump", FILES, "1", "kai")   # damaged: written again
    assert module_store.contents(db, "pump", digest) == FILES


@pytest.mark.parametrize("harm", ["a file changed", "a file added", "a file gone", "another module's", "no such copy", "no files",
                                  "another copy under its id"])
def test_a_copy_that_is_not_what_its_digest_names_is_refused(db, harm):
    digest = module_store.keep(db, "pump", FILES, "1", "lee")
    [doc] = db[module_store.COLLECTION].find({})
    change = {"a file changed": {"files": [*doc["files"][:-1], {"path": "types/Pump.json", "data": b"[]"}]},
              "a file added": {"files": [*doc["files"], {"path": "lib/more.py", "data": b"x = 1\n"}]},
              "a file gone": {"files": doc["files"][:-1]}, "another module's": {"module": "valve"}, "no files": {"files": []},
              "another copy under its id": {"files": [{"path": p, "data": d} for p, d in OTHER]}}
    if harm == "no such copy":
        digest = overlay_store.digest_of(OTHER)
    else:
        db[module_store.COLLECTION].replace({**doc, **change[harm]})
    with pytest.raises(Refused):
        module_store.contents(db, "pump", digest)


def test_two_modules_never_share_or_drop_each_others_copies(db):
    """One module's id may begin another's, and hold what a pattern reads as its own."""
    mine = module_store.keep(db, "pump", FILES, "1", "lee")
    theirs = module_store.keep(db, "pump-two", FILES, "1", "lee")
    assert mine == theirs and db[module_store.COLLECTION].count({}) == 2
    later = module_store.keep(db, "pump", OTHER, "2", "lee")
    module_store.prune(db, "pump", {later, None})
    assert module_store.contents(db, "pump-two", theirs) == FILES and module_store.contents(db, "pump", later) == OTHER
    with pytest.raises(Refused):
        module_store.contents(db, "pump", mine)
    module_store.prune(db, "pump", set())
    assert [d["module"] for d in db[module_store.COLLECTION].find({})] == ["pump-two"]


@pytest.mark.parametrize("path", ["../x", "/etc/x", ".env", "types/../../x"])
def test_what_is_refused_names_the_module_and_writes_nothing(db, tmp_path, path):
    with pytest.raises(Refused, match="the pump module"):
        module_store.unpack(tmp_path / "root", "pump", [(path, b"x")])
    module_store.keep(db, "pump", FILES, "1", "lee")
    [doc] = db[module_store.COLLECTION].find({})
    db[module_store.COLLECTION].replace({**doc, "files": [{"path": path, "data": b"x"}]})
    with pytest.raises(Refused, match="the pump module"):
        module_store.contents(db, "pump", overlay_store.digest_of([(path, b"x")]))  # (its own digest: the path is what is wrong)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


@pytest.mark.parametrize("mid", ["", "..", "a/b", "/pump"])
def test_a_module_id_that_is_a_path_is_refused(db, tmp_path, mid):
    with pytest.raises(Refused):
        module_store.unpack(tmp_path / "root", mid, FILES)
    with pytest.raises(Refused):
        module_store.keep(db, mid, FILES, "1", "lee")
    assert not db[module_store.COLLECTION].count({})


def test_a_folder_with_a_hidden_file_or_a_link_is_not_read(tmp_path):
    d = tmp_path / "pump"
    d.mkdir()
    (d / "module.json").write_text("{}")
    assert module_store.read_folder(d, "pump") == [("module.json", b"{}")]
    (d / ".env").write_text("x")
    with pytest.raises(Refused, match="the pump module"):
        module_store.read_folder(d, "pump")
    (d / ".env").unlink()
    (d / "notes").symlink_to(tmp_path)
    with pytest.raises(Refused, match="a link"):
        module_store.read_folder(d, "pump")
