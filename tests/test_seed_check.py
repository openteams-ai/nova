"""``nova seed check`` and ``nova seed convert``: a seed shown to be whole, and turned from one form into the other,
with no database."""

import json
import shutil

import pytest

from nova import cli, seed_h5
from nova import seed as seedmod

h5py = pytest.importorskip("h5py")

from test_seed_h5 import FILE_ID, ROWS, _run, built, seeded  # noqa: E402, F401  (``seeded`` needs ``built``)

pytestmark = pytest.mark.own_shapes


@pytest.fixture
def no_database(monkeypatch):
    """A function after which nothing may open a database."""
    def arm():
        def opened(*a, **k):
            raise AssertionError("a database was opened")
        monkeypatch.setattr(cli, "database", opened)
        monkeypatch.setenv("NOVA_DATABASE", "mongodb://127.0.0.1:9/?serverSelectionTimeoutMS=100")
    return arm


def _copy(env, tmp_path, form):
    if form == "dir":
        path = tmp_path / "broken"
        shutil.copytree(env["dir"], path)
    else:
        path = tmp_path / "broken.h5"
        shutil.copyfile(env["seed"], path)
    return path


def _checked(path, capsys) -> str:
    """What ``seed check`` says is wrong with ``path`` (it must say something and fail)."""
    capsys.readouterr()
    with pytest.raises(SystemExit) as why:
        _run("seed", "check", str(path))
    assert why.value.code not in (0, None)
    return capsys.readouterr().err + str(why.value.code)


@pytest.mark.parametrize("form", ["dir", "seed"])
def test_check_passes_a_good_seed_without_a_database(seeded, no_database, capsys, form):
    events = json.loads((seeded["dir"] / "manifest.json").read_text())["head"]["seq"]
    no_database()
    capsys.readouterr()
    _run("seed", "check", str(seeded[form]))
    out = capsys.readouterr().out
    assert "is sound" in out and f"a track of {events} events" in out and "3 file(s)" in out


def _lines(path, name, change):
    lines = (path / f"{name}.jsonl").read_text().splitlines()
    (path / f"{name}.jsonl").write_text("".join(line + "\n" for line in change(lines)))


def _rows(path, name, change):
    with h5py.File(path, "r+") as f:
        ds = f["collections"][name]
        rows = change(list(ds.asstr()[:]))
        ds.resize((len(rows),))
        ds[:] = rows
        ds.attrs["count"] = len(rows)


def _edit(path, form, name, change):
    """``change(rows)`` made to a collection, in either form."""
    (_lines if form == "dir" else _rows)(path, name, change)


def _event(rows, at, **sets):
    doc = json.loads(rows[at])
    doc.update(sets)
    return [*rows[:at], json.dumps(doc), *rows[at + 1:]]


def _said_otherwise(rows, was, now):
    """The one record that says ``was`` says ``now``: whichever row it is, beside the records Nova keeps itself."""
    (at,) = (i for i, row in enumerate(rows) if was in row)
    return [*rows[:at], rows[at].replace(was, now), *rows[at + 1:]]


BOTH = {
    "a row lost": ("exotics", lambda r: r[:-1], f"exotics collection has {ROWS} documents, the manifest says {ROWS + 1}"),
    "an event changed": ("events", lambda r: _event(r, 2, action="x"), "event 3 was changed after it was recorded"),
    "an event lost": ("events", lambda r: r[:2] + r[3:], "event 4 does not follow"),
    "the last event lost": ("events", lambda r: r[:-1], "the track ends at event"),
    "a signature on nothing": ("events", lambda r: _event(r, 1, signature="hmac-sha256:00"),
                               "event 2 has a signature and nothing it signed"),
    "a row unreadable": ("exotics", lambda r: ["{", *r[1:]], "exotics collection does not read"),
    "a record changed": ("records", lambda r: _said_otherwise(r, "Lane", "Lana"), "digest"),
}


@pytest.mark.parametrize("form", ["dir", "seed"])
@pytest.mark.parametrize("what", list(BOTH))
def test_check_names_the_bad_collection(seeded, tmp_path, capsys, form, what):
    name, change, words = BOTH[what]
    path = _copy(seeded, tmp_path, form)
    _edit(path, form, name, change)
    assert words in _checked(path, capsys)


def _file_of(f, fid):
    return next(f["files"][n] for n in f["files"] if f["files"][n].attrs["id"].decode() == fid)


@pytest.mark.parametrize("form", ["dir", "seed"])
def test_check_names_a_changed_file_and_a_wrong_size(seeded, tmp_path, capsys, form):
    path = _copy(seeded, tmp_path, form)
    if form == "dir":
        data = (path / "files" / FILE_ID).read_bytes()
        (path / "files" / FILE_ID).write_bytes(b"X" + data[1:] + b"!")
    else:
        with h5py.File(path, "r+") as f:
            _file_of(f, FILE_ID)[0] ^= 1
    said = _checked(path, capsys)
    if form == "dir":  # read no further than it is listed, and the rest of the seed is still checked
        assert f"file {FILE_ID} is longer than the {len(data)} bytes it is listed with" in said
        assert "the contents do not match the manifest's digest" in said
    else:
        assert f"file {FILE_ID} does not match its checksum" in said


def test_check_names_a_lost_file_an_extra_one_and_a_name_that_leads_outside(seeded, tmp_path, capsys):
    path = _copy(seeded, tmp_path, "dir")
    (path / "files" / FILE_ID).unlink()
    (path / "files" / "stray").write_bytes(b"x")
    index = json.loads((path / "files" / "index.json").read_text())
    next(e for e in index if e["id"] == "zz-big")["file"] = "../manifest.json"
    (path / "files" / "index.json").write_text(json.dumps(index))
    said = _checked(path, capsys)
    assert f"file {FILE_ID} is missing" in said
    assert "it holds files/stray, which the seed does not name" in said
    assert "file zz-big is listed under the name '../manifest.json'" in said
    assert "does not match its checksum" not in said  # the outside name was never opened


def test_check_names_a_lost_an_extra_and_a_misstated_part_of_a_file(seeded, tmp_path, capsys):
    path = _copy(seeded, tmp_path, "seed")
    with h5py.File(path, "r+") as f:
        del f["files"][_file_of(f, "zz-big").name.rsplit("/", 1)[1]]
        extra = f["collections"].create_dataset("extra", shape=(0,), maxshape=(None,), chunks=(256,),
                                                dtype=h5py.string_dtype(), compression="gzip")
        extra.attrs["count"] = 0
    said = _checked(path, capsys)
    assert "the seed lists 2 file(s), the manifest says 3" in said
    assert "it holds /collections/extra, which the seed does not name" in said



def test_check_compares_the_digest_the_file_states(seeded, tmp_path, capsys):
    path = _copy(seeded, tmp_path, "seed")
    with h5py.File(path, "r+") as f:
        f.attrs.modify("digest", b"0" * 64)
    assert "do not match the manifest's digest" in _checked(path, capsys)


def _tree(path) -> dict:
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_convert_goes_from_a_directory_to_a_file_and_back_with_nothing_changed(seeded, tmp_path, no_database, capsys):
    digest = json.loads((seeded["dir"] / "manifest.json").read_text())["digest"]
    no_database()
    made, back, again = tmp_path / "made.h5", tmp_path / "back", tmp_path / "again.h5"
    _run("seed", "convert", str(seeded["dir"]), str(made))
    assert digest[:12] in capsys.readouterr().out
    with h5py.File(made) as f:
        assert f.attrs["digest"].decode() == digest
    _run("seed", "convert", str(made), str(back))
    assert _tree(back) == _tree(seeded["dir"])
    # and a saved file, through a directory, is the same file again
    _run("seed", "convert", str(seeded["seed"]), str(tmp_path / "of-file"))
    _run("seed", "convert", str(tmp_path / "of-file"), str(again))
    assert again.read_bytes() == seeded["seed"].read_bytes()


def test_convert_takes_only_a_sound_seed_and_writes_over_nothing(seeded, tmp_path):
    broken = _copy(seeded, tmp_path, "dir")
    _lines(broken, "events", lambda r: r[:-1])
    out = tmp_path / "out.h5"
    with pytest.raises(SystemExit) as why:
        _run("seed", "convert", str(broken), str(out))
    assert "not converted" in str(why.value) and "the track ends" in str(why.value)
    assert not out.exists() and not out.with_name("out.h5.part").exists()

    before = seeded["seed"].read_bytes()
    for src, dest in ((seeded["dir"], seeded["seed"]), (seeded["seed"], seeded["dir"])):
        with pytest.raises(SystemExit) as why:
            _run("seed", "convert", str(src), str(dest))
        assert "there already" in str(why.value)
    assert seeded["seed"].read_bytes() == before


def test_convert_keeps_the_number_of_a_file_that_has_no_name_of_its_own(seeded, tmp_path):
    """A file is skipped between two saves' ids when its bytes are gone, so the number is not always the position."""
    src = _copy(seeded, tmp_path, "dir")
    index = json.loads((src / "files" / "index.json").read_text())
    entry = next(e for e in index if e["file"].startswith("file-"))
    (src / "files" / entry["file"]).rename(src / "files" / "file-000007")
    text = (src / "files" / "index.json").read_text()
    (src / "files" / "index.json").write_text(text.replace(f'"{entry["file"]}"', '"file-000007"'))
    manifest = json.loads((src / "manifest.json").read_text())
    manifest["digest"] = seedmod.contents_digest(src)
    (src / "manifest.json").write_text(json.dumps(manifest, indent=2))
    _run("seed", "convert", str(src), str(tmp_path / "seven.h5"))
    _run("seed", "convert", str(tmp_path / "seven.h5"), str(tmp_path / "seven"))
    assert _tree(tmp_path / "seven") == _tree(src)


def test_a_conversion_that_fails_leaves_no_file(seeded, tmp_path, monkeypatch):
    def fails(*a):
        raise RuntimeError("the disk is full")
    monkeypatch.setattr(seed_h5.Sink, "finish", fails)
    with pytest.raises(RuntimeError):
        _run("seed", "convert", str(seeded["dir"]), str(tmp_path / "made" / "seed.h5"))
    assert list((tmp_path / "made").iterdir()) == []


def test_the_secret_is_not_needed_to_check(seeded, monkeypatch, capsys):
    monkeypatch.delenv("NOVA_SECRET")
    capsys.readouterr()
    _run("seed", "check", str(seeded["seed"]))
    assert "is sound" in capsys.readouterr().out
