"""A seed as one HDF5 file (``nova/seed_h5.py``): the same contents and digest as a directory seed, loaded into a new,
empty database, and refused where the file was changed."""

import hashlib
import json
import os
import secrets
import shutil
import struct
import subprocess
import sys
import zlib
from datetime import datetime
from pathlib import Path

import bson
import pytest
from bson import Binary, Decimal128, Int64, ObjectId

from conftest import TEST_URI, M, copy_of_database, put_database, workshop_overlay
from nova import cli, pack as packmod
from nova.hub import Hub
from nova.store import client_for
from oldhub import pinned

h5py = pytest.importorskip("h5py")

pytestmark = pytest.mark.own_shapes  # a collection of this file's own, to carry every kind of BSON value

SECRET_ONE, SECRET_TWO = "seed-h5-secret-one", "seed-h5-secret-two"
FILE = b"a stored file that travels with the seed"
FILE_ID = hashlib.sha256(FILE).hexdigest()
UNSAFE_ID = "logo/organization"  # no file name: a directory seed calls it file-<number>
BIG = {"filename": "big.txt", "records": [f"Customer/{i:060d}" for i in range(2000)]}  # over HDF5's 64 KiB
EXOTIC = {"_id": ObjectId("0123456789abcdef01234567"), "money": Decimal128("1234.5000"),
          "when": datetime(2026, 3, 4, 5, 6, 7, 89000), "small": 7, "large": Int64(7), "real": 7.0,
          "bytes": Binary(b"\x00\xff"), "words": "Hélène \u0000 \n end", "none": None}
ROWS = 2300  # more than one batch of rows


def _run(*argv):
    cli.main(list(argv))


def _build(state: Path, seed_dir: Path, seed: Path) -> str:
    """The organization the tests save from, made in the test's database: a record, stored files, a signed event and a
    collection of every kind of value, saved as a directory seed and as an HDF5 one. Returns the record's reference."""
    _run("--state", str(state), "init", "--overlay", workshop_overlay())
    hub = Hub(state)
    jo = M(hub, "jo")
    rec = hub.create_record(jo, "Customer", {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1990-02-03"})
    hub.db.put_file(FILE_ID, FILE, {"filename": "a.txt"})
    hub.db.put_file(UNSAFE_ID, b"", {"filename": "empty"})
    hub.db.put_file("zz-big", b"big", BIG)
    raw = client_for(TEST_URI)[hub.db.name]
    raw["exotics"].insert_one(dict(EXOTIC))
    raw["exotics"].insert_many([{"_id": i, "n": i} for i in range(ROWS)])
    hub.track.append(jo, "test.signed", "test", signed={"meaning": "I agree"})
    hub.track.anchor()
    assert hub.verify()["ok"]
    _run("--state", str(state), "seed", "save", str(seed_dir))
    _run("--state", str(state), "seed", "save", "--hdf5", str(seed))
    return f"Customer/{rec['id']}"


@pytest.fixture(scope="module")
def built():
    """What the first test here made (``seeded``), for the others: the folder of its files, what its database held and the
    record's reference."""
    return {}


@pytest.fixture
def seeded(monkeypatch, tmp_path, tmp_path_factory, built):
    """A hub with a record, stored files, a signed event and a collection of every kind of value, saved as a directory
    seed and as an HDF5 one under SECRET_ONE. Made once, and each test is given a copy of its own of the files and of the
    database. Databases made by ``target()`` are dropped afterwards."""
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [Path(workshop_overlay()).parent])  # where its overlay is found by name
    monkeypatch.setenv("NOVA_SECRET", SECRET_ONE)
    src_db = os.environ["NOVA_DATABASE_NAME"]
    state = tmp_path / "state-one"
    seed_dir, seed = tmp_path / "seed", tmp_path / "out" / "seed.h5"
    if not built:
        ref = _build(state, seed_dir, seed)
        folder = tmp_path_factory.mktemp("seed-h5")
        shutil.copytree(tmp_path, folder, dirs_exist_ok=True)
        built.update(folder=folder, ref=ref, database=copy_of_database(Hub(state)))
    else:
        shutil.copytree(built["folder"], tmp_path, dirs_exist_ok=True)
        put_database(src_db, built["database"])
    targets = []

    def target() -> str:
        name = f"nova_test_seedh5_{secrets.token_hex(4)}"
        targets.append(name)
        return name
    yield {"state": state, "dir": seed_dir, "seed": seed, "src_db": src_db, "ref": built["ref"], "target": target}
    for name in targets:
        client_for(TEST_URI).drop_database(name)


def _load_into(env, monkeypatch, tmp_path, name, seed=None, extra=()):
    monkeypatch.setenv("NOVA_SECRET", SECRET_TWO)
    state = tmp_path / f"state-{name}"
    if not {"--sha256", "--overlay"} & set(extra):  # its own overlay holds code, so it is loaded pinned
        extra = (*extra, *pinned(seed or env["seed"]))
    _run("--state", str(state), "seed", "load", str(seed or env["seed"]), "--database", name, *extra)
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    return state


def _changed(env, tmp_path, change) -> Path:
    """A copy of the HDF5 seed with ``change(file)`` made to it."""
    path = tmp_path / f"changed-{secrets.token_hex(4)}.h5"
    shutil.copyfile(env["seed"], path)
    with h5py.File(path, "r+") as f:
        change(f)
    return path


def _refused(env, monkeypatch, tmp_path, seed) -> str:
    """Load ``seed`` and see it refused before anything is made: no state folder, no database. Returns the words."""
    name = env["target"]()
    with pytest.raises(SystemExit) as why:
        _load_into(env, monkeypatch, tmp_path, name, seed=seed, extra=("--overlay", workshop_overlay()))
    assert not (tmp_path / f"state-{name}").exists()
    assert not client_for(TEST_URI)[name].list_collection_names()
    return str(why.value)


def _files(db) -> dict:
    return {d["_id"]: (d.get("metadata"), d["length"]) for d in db["files.files"].find()}


def test_an_hdf5_seed_loads_into_an_empty_database_with_the_same_collections_files_and_a_track_that_verifies(
        seeded, monkeypatch, tmp_path, capsys):
    raw = client_for(TEST_URI)
    source = raw[seeded["src_db"]]
    name = seeded["target"]()
    state = _load_into(seeded, monkeypatch, tmp_path, name)
    out = capsys.readouterr().out
    assert "track verifies" in out and f"from {seeded['seed']} (seed" in out
    target = raw[name]
    exotic = target["exotics"].find_one({"_id": EXOTIC["_id"]})
    assert bson.encode(exotic) == bson.encode(source["exotics"].find_one({"_id": EXOTIC["_id"]}))
    assert isinstance(exotic["money"], Decimal128) and isinstance(exotic["large"], Int64)
    assert target["exotics"].count_documents({}) == ROWS + 1

    def docs(db, coll):
        return [bson.encode(d) for d in db[coll].find().sort("_id", 1)]
    # the load itself writes to these two: the events are sealed again and one is added; where the overlay is
    for coll in Hub(state).db.collections():
        if coll not in ("events", "settings", "counters"):
            assert docs(target, coll) == docs(source, coll), coll
    old = list(source["events"].find().sort("_id", 1))
    new = list(target["events"].find().sort("_id", 1))
    assert [(e["hash"], e["data"]) for e in new[:len(old)]] == [(e["hash"], e["data"]) for e in old]
    assert _files(target) == _files(source)
    hub = Hub(state)
    for fid, data in ((FILE_ID, FILE), (UNSAFE_ID, b""), ("zz-big", b"big")):
        assert hub.db.get_file(fid)[0] == data
    v = hub.verify()
    assert v["ok"], v["problems"]


def test_a_directory_and_an_hdf5_save_carry_the_same_digest_and_manifest(seeded):
    from nova import seed as seedmod
    of_dir = json.loads((seeded["dir"] / "manifest.json").read_text())
    with h5py.File(seeded["seed"]) as f:
        assert f.attrs["format"] == b"nova-seed-h5/1"
        of_file = json.loads(f["manifest"].asstr()[()])
        assert f.attrs["digest"].decode() == of_file["digest"]
    assert of_file["digest"] == of_dir["digest"] == seedmod.contents_digest(seeded["dir"])
    assert {k: v for k, v in of_file.items() if k != "saved_at"} == {k: v for k, v in of_dir.items() if k != "saved_at"}
    with seedmod.source(seeded["seed"]) as seed:
        assert seed.digest() == of_dir["digest"]  # read back from the file, not taken from what it says


def test_the_file_is_laid_out_as_documented(seeded):
    with h5py.File(seeded["seed"]) as f:
        assert sorted(f) == ["collections", "files", "manifest"]
        exotics = f["collections/exotics"]
        assert exotics.attrs["count"] == len(exotics) == ROWS + 1
        assert (exotics.compression, exotics.compression_opts) == ("gzip", 4) and exotics.chunks
        assert json.loads(exotics.asstr()[0]) == {"_id": {"$numberInt": "0"}, "n": {"$numberInt": "0"}}
        ids = [f["files"][n].attrs["id"].decode() for n in sorted(f["files"])]
        assert ids == sorted([FILE_ID, UNSAFE_ID, "zz-big"])
        stored = f["files"][sorted(f["files"])[ids.index(FILE_ID)]]
        assert stored.dtype == "uint8" and stored.compression is None and stored[()].tobytes() == FILE
        assert stored.attrs["sha256"].decode() == FILE_ID and stored.attrs["size"] == len(FILE)
        assert json.loads(stored.attrs["metadata"]) == {"filename": "a.txt"}


def test_a_seed_file_holds_no_secret(seeded):
    assert SECRET_ONE.encode() not in seeded["seed"].read_bytes()


def test_two_saves_of_one_database_are_the_same_bytes_and_record_no_times(seeded, tmp_path, frozen_clock):
    one, two = tmp_path / "one.h5", tmp_path / "two.h5"
    _run("--state", str(seeded["state"]), "seed", "save", "--hdf5", str(one))
    _run("--state", str(seeded["state"]), "seed", "save", "--hdf5", str(two))
    assert one.read_bytes() == two.read_bytes()
    with h5py.File(one) as f:
        objects = ["/"]
        f.visit(objects.append)
        for name in objects:  # a time of writing would differ between two saves a second apart
            info = h5py.h5o.get_info(f[name].id)
            assert (info.atime, info.mtime, info.ctime, info.btime) == (0, 0, 0, 0), name


def test_one_byte_changed_in_a_file_is_refused_before_anything_is_written(seeded, monkeypatch, tmp_path):
    def change(f):
        for name in f["files"]:
            if f["files"][name].attrs["id"] == FILE_ID.encode():
                f["files"][name][0] ^= 1
    assert "digest" in _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, change))


def test_a_row_deleted_from_a_collection_is_refused(seeded, monkeypatch, tmp_path):
    def shorten(f):
        f["collections/exotics"].resize((ROWS,))
    words = _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, shorten))
    assert f"has {ROWS} rows and says {ROWS + 1}" in words

    def shorten_and_recount(f):
        shorten(f)
        f["collections/exotics"].attrs["count"] = ROWS
    words = _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, shorten_and_recount))
    assert "digest" in words


def test_a_digest_attribute_that_is_not_the_manifest_s_is_refused(seeded, monkeypatch, tmp_path):
    def change(f):
        f.attrs.modify("digest", b"0" * 64)
    assert "digest" in _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, change))


def test_a_wrong_format_is_refused(seeded, monkeypatch, tmp_path):
    def change(f):
        f.attrs.modify("format", b"nova-seed-h5/9")
    words = _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, change))
    assert "format 'nova-seed-h5/9'" in words


def test_a_seed_file_from_newer_code_is_refused(seeded, monkeypatch, tmp_path):
    def change(f):
        manifest = json.loads(f["manifest"].asstr()[()])
        f["manifest"][()] = json.dumps({**manifest, "core": "99.0"})
    assert "newer Nova" in _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, change))


@pytest.mark.parametrize("how", ["external link", "soft link", "external storage", "virtual"])
def test_a_file_that_points_outside_itself_is_refused(seeded, monkeypatch, tmp_path, how):
    other = tmp_path / "other.bin"
    other.write_bytes(FILE)

    def change(f):
        name = sorted(f["files"])[0]
        attrs = dict(f["files"][name].attrs)
        del f["files"][name]
        if how == "external link":
            f["files"][name] = h5py.ExternalLink(str(seeded["seed"]), "/files/000000")
            return
        if how == "soft link":
            f["files"][name] = h5py.SoftLink("/manifest")
            return
        if how == "external storage":
            ds = f["files"].create_dataset(name, (len(FILE),), "u1", external=[(str(other), 0, len(FILE))])
        else:
            layout = h5py.VirtualLayout((len(FILE),), "u1")
            layout[:] = h5py.VirtualSource(str(seeded["seed"]), "/files/000000", (len(FILE),))
            ds = f["files"].create_virtual_dataset(name, layout)
        ds.attrs.update(attrs)
    words = _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, change))
    assert ("has a link" if "link" in how else "not laid out as a seed") in words


def _rows_of_their_own(f, rows, **kw):
    del f["collections/exotics"]
    ds = f["collections"].create_dataset("exotics", **{"dtype": h5py.string_dtype(), "compression": "gzip",
                                                      "chunks": (256,), **kw}, shape=(rows,))
    ds.attrs["count"] = rows
    return ds


def _fixed_rows(f):
    _rows_of_their_own(f, 4, dtype="S1048576", chunks=(1,))


def _fixed_manifest(f):
    del f["manifest"]
    f.create_dataset("manifest", shape=(), dtype="S1500000000")  # never written: a few bytes of file, 1.5 GB to read


def _unwritten_manifest(f):
    del f["manifest"]
    f.create_dataset("manifest", shape=(), dtype=h5py.string_dtype())


def _filled_rows(f):
    _rows_of_their_own(f, 10**9, fillvalue=b"x" * 1000)


def _other_chunks(f):
    _rows_of_their_own(f, 4, chunks=(4096,), maxshape=(None,))


def _filtered_twice(f):
    del f["collections/exotics"]
    made = h5py.h5p.create(h5py.h5p.DATASET_CREATE)
    made.set_chunk((256,))
    made.set_deflate(4)
    made.set_filter(h5py.h5z.FILTER_SHUFFLE, h5py.h5z.FLAG_OPTIONAL, ())
    h5py.h5d.create(f["collections"].id, b"exotics", h5py.h5t.py_create(h5py.string_dtype(), logical=True),
                    h5py.h5s.create_simple((4,), (h5py.h5s.UNLIMITED,)), made)
    f["collections/exotics"].attrs["count"] = 4


def _chunk(change):
    """A change to the first chunk of a collection, as it is inflated (16 bytes a row: its length, then its place)."""
    def made(f):
        ds = f["collections/exotics"]
        offset = ds.id.get_chunk_info(0).chunk_offset
        stored = bytearray(zlib.decompress(ds.id.read_direct_chunk(offset)[1]))
        ds.id.write_direct_chunk(offset, zlib.compress(bytes(change(stored)), 9))
    return made


def _says(length):
    def change(stored):
        struct.pack_into("<I", stored, 0, length)
        return stored
    return change


@pytest.mark.parametrize("change,words", [
    (_fixed_rows, "not laid out as a seed (at /collections/exotics)"),
    (_fixed_manifest, "not laid out as a seed (at /manifest)"),
    (_unwritten_manifest, "not laid out as a seed (at /manifest)"),
    (_filled_rows, "not laid out as a seed (at /collections/exotics)"),
    (_other_chunks, "not laid out as a seed (at /collections/exotics)"),
    (_filtered_twice, "/collections/exotics has a filter a seed does not use"),
    (_chunk(lambda stored: stored + bytes(1 << 24)), "has a chunk that is not a chunk's size"),
    (_chunk(_says(4_000_000_000)), "a row that says it is 4000000000 bytes"),
    (_chunk(_says(100_000_000)), "rows come to more than the file's"),
], ids=["fixed rows", "fixed manifest", "unwritten manifest", "rows from a fill value", "other chunks",
        "another filter", "a chunk that inflates", "a row too long", "a row longer than the file"])
def test_a_small_file_that_would_take_much_memory_to_read_is_refused(seeded, monkeypatch, tmp_path, change, words):
    assert words in _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, change))


def test_rows_that_are_all_one_long_string_are_refused(seeded, monkeypatch, tmp_path):
    """The text is in the file once and every row points at it: read a thousand at a time, it is taken a thousand
    times."""
    def change(f):
        _rows_of_their_own(f, 256)[0] = "x" * 100_000
        _chunk(lambda stored: stored[:16] * 256)(f)
    words = _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, change))
    assert "rows come to more than the file's" in words


def test_a_manifest_that_says_it_is_longer_than_a_manifest_is_refused(seeded, monkeypatch, tmp_path):
    path = _changed(seeded, tmp_path, lambda f: None)
    with h5py.File(path) as f:
        at = f["manifest"].id.get_offset()
    with open(path, "r+b") as fh:
        fh.seek(at)
        fh.write(struct.pack("<I", 4_000_000_000))
    words = _refused(seeded, monkeypatch, tmp_path, path)
    assert "/manifest says it is 4000000000 bytes" in words


@pytest.mark.parametrize("where,name", [("/", "format"), ("/", "digest"), ("/files/000000", "id"),
                                        ("/files/000000", "metadata"), ("/collections/exotics", "count")])
def test_an_attribute_held_as_a_reference_is_refused_unread(seeded, monkeypatch, tmp_path, where, name):
    """A string of variable length says for itself how long it is, and HDF5 takes that much to read it."""
    def change(f):
        del f[where].attrs[name]
        f[where].attrs[name] = "words"
    words = _refused(seeded, monkeypatch, tmp_path, _changed(seeded, tmp_path, change))
    assert f"the {name} attribute of {where}" in words


def test_a_cut_off_file_and_a_file_that_is_no_seed_are_said_to_be_so(seeded, monkeypatch, tmp_path):
    cut = tmp_path / "cut.h5"
    cut.write_bytes(seeded["seed"].read_bytes()[:4000])
    assert "damaged" in _refused(seeded, monkeypatch, tmp_path, cut)
    words = tmp_path / "words.h5"
    words.write_text("not a seed")
    assert "is not a seed" in _refused(seeded, monkeypatch, tmp_path, words)


def test_a_save_writes_a_new_file_and_leaves_nothing_when_it_fails(seeded, monkeypatch, tmp_path):
    before = seeded["seed"].read_bytes()
    with pytest.raises(SystemExit) as why:
        _run("--state", str(seeded["state"]), "seed", "save", "--hdf5", str(seeded["seed"]))
    assert "there already" in str(why.value) and seeded["seed"].read_bytes() == before

    from nova import seed as seedmod

    def fails(store):
        raise RuntimeError("stopped half way")
    monkeypatch.setattr(seedmod, "_put_in_force", fails)
    out = tmp_path / "half"
    with pytest.raises(RuntimeError):
        _run("--state", str(seeded["state"]), "seed", "save", "--hdf5", str(out / "seed.h5"))
    assert list(out.iterdir()) == []


def test_init_takes_an_hdf5_seed(seeded, monkeypatch, tmp_path, capsys):
    name = seeded["target"]()
    monkeypatch.setenv("NOVA_SECRET", SECRET_TWO)
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    state = tmp_path / "state-init"
    _run("--state", str(state), "init", "--overlay", workshop_overlay(), "--seed", str(seeded["seed"]))
    assert "track verifies" in capsys.readouterr().out
    hub = Hub(state)
    assert hub.read_record(M(hub, "jo"), seeded["ref"])["birthDate"] == "1990-02-03"


def test_an_hdf5_seed_runs_the_overlay_it_carries(seeded, monkeypatch, tmp_path):
    """No ``--overlay``: the seed's own."""
    state = _load_into(seeded, monkeypatch, tmp_path, seeded["target"]())
    hub = Hub(state)
    assert hub.db.get_setting("overlay") == "kept:workshop" and hub.pack_problem is None and hub.pack.scripts is not None
    assert state in hub.pack.dir.parents  # unpacked here from the seed, not read from Nova's own folder


def test_without_h5py_the_commands_say_how_to_get_it(seeded, monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "h5py", None)  # importing it now fails
    with pytest.raises(SystemExit) as why:
        _run("--state", str(seeded["state"]), "seed", "save", "--hdf5", str(tmp_path / "x.h5"))
    assert "nova[hdf5]" in str(why.value) and not (tmp_path / "x.h5").exists()


def test_nova_loads_without_importing_h5py():
    code = "import sys, nova.cli, nova.seed, nova.seed_h5; sys.exit('h5py' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parent.parent).returncode == 0
