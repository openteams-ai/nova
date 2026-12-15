"""An HDF5 seed stores each file as it is, whole, once: anything else (a filter or chunks that could expand without
end, bytes never written, two datasets for one file) is refused when the seed is opened, before anything is read."""

import itertools
import shutil

import pytest

from nova import cli, seed_h5

h5py = pytest.importorskip("h5py")
np = pytest.importorskip("numpy")

FILE = b"stored as it is"


@pytest.fixture
def made(tmp_path):
    """A small seed file written by Nova's own sink, and ``change(f)`` applied to a copy of it."""
    path = tmp_path / "seed.h5"
    sink = seed_h5.Sink(path)
    sink.collection("settings", ['{"_id": "a"}', '{"_id": "b"}'])
    sink.file(0, {"id": "one", "file": "one", "size": len(FILE), "sha256": "0" * 64, "metadata": {}}, FILE)
    sink.index([])
    sink.finish("{}", "0")

    def changed(change):
        copy = tmp_path / "changed.h5"
        shutil.copyfile(path, copy)
        with h5py.File(copy, "r+") as f:
            change(f)
        return copy
    return path, changed


def opened(path) -> str:
    with pytest.raises(SystemExit) as why:
        with seed_h5.Source(path) as source:
            list(itertools.islice(source.lines("settings"), 100))
    return str(why.value)


def add(f, name="000001", fid="two", size=len(FILE), data=FILE, **kw):
    if data is not None:
        kw["data"] = np.frombuffer(data, dtype="u1")
    ds = f["files"].create_dataset(name, **kw)
    ds.attrs["size"] = size
    for attr, text in (("id", fid), ("sha256", "0" * 64), ("metadata", "{}")):  # held in place, as the sink holds them
        ds.attrs.create(attr, text.encode(), dtype=h5py.string_dtype(length=len(text)))


def test_what_the_sink_writes_opens(made):
    path, changed = made
    with seed_h5.Source(changed(lambda f: add(f))) as source:
        assert source.file_bytes({"id": "one"}) == FILE and source.file_bytes({"id": "two"}) == FILE


@pytest.mark.parametrize("how,words", [
    (dict(chunks=(len(FILE),)), "is not stored as a seed stores a file"),
    (dict(chunks=(4,), compression="gzip"), "is not stored as a seed stores a file"),
    # a huge one said to be empty: it takes no room in the file either
    (dict(data=None, shape=(10 ** 9,), dtype="u1", size=0), "is not stored as a seed stores a file"),
    # declared and never written: it takes no room in the file and would read as that many zeros
    (dict(data=None, shape=(10 ** 9,), dtype="u1", size=10 ** 9), "is not stored as a seed stores a file"),
    (dict(fid="one"), "holds the file one twice"),
    (dict(name="0000000"), "is not laid out as a seed (at /files/0000000)")],
    ids=["chunked", "filtered", "size", "unwritten", "twice", "number"])
def test_a_file_stored_any_other_way_is_refused(made, how, words):
    _, changed = made
    assert words in opened(changed(lambda f: add(f, **how)))


def test_a_file_beyond_the_cap_is_refused(made, monkeypatch):
    path, _ = made
    monkeypatch.setattr(cli, "MAX_STORED", len(FILE) - 1)
    assert "is not stored as a seed stores a file" in opened(path)


def test_a_collection_with_another_filter_is_refused(made):
    _, changed = made

    def refiltered(f):
        del f["collections"]["settings"]
        ds = f["collections"].create_dataset("settings", data=['{"_id": "a"}'], dtype=h5py.string_dtype(),
                                             chunks=(1,), shuffle=True)
        ds.attrs["count"] = 1
    assert "has a filter a seed does not use" in opened(changed(refiltered))


def test_rows_that_were_never_written_are_refused_at_the_first(made):
    _, changed = made

    def unwritten(f):
        del f["collections"]["settings"]
        ds = f["collections"].create_dataset("settings", shape=(10 ** 12,), dtype=h5py.string_dtype(), chunks=(256,),
                                             compression="gzip")
        ds.attrs["count"] = 10 ** 12
    assert "has a row that holds nothing" in opened(changed(unwritten))
