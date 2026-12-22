"""``nova/overlay_store.py``: the overlay's files as the database keeps them and as they are unpacked. No database and no
organization: names that would leave the folder, links, too much, a digest that cannot be confused, and an unpacked copy
that is put right and safe when several processes make it at once."""

import multiprocessing
import os
import stat

import pytest

from nova import definitions, overlay_store
from nova.overlay_store import Refused

FILES = [("pack.json", b"{}"), ("scripts/one.py", b"x = 1\n"), ("types/Job.json", b"{}")]


def _folder(tmp_path, name="harbour"):
    d = tmp_path / name
    for path, data in FILES:
        (d / path).parent.mkdir(parents=True, exist_ok=True)
        (d / path).write_bytes(data)
    return d


def test_a_folder_reads_as_the_files_its_digest_covers_and_the_sidecar(tmp_path):
    d = _folder(tmp_path)
    (d / "scripts" / "__pycache__").mkdir()
    (d / "scripts" / "__pycache__" / "one.cpython.pyc").write_bytes(b"compiled")
    (d / "stray.pyc").write_bytes(b"compiled")
    assert overlay_store.read_folder(d) == ("harbour", FILES)
    (d / definitions.SIDECAR).write_bytes(b"[]")
    assert overlay_store.read_folder(d)[1] == overlay_store.check_files([*FILES, (definitions.SIDECAR, b"[]")])


def test_the_digest_cannot_be_confused_by_where_a_name_ends():
    assert overlay_store.digest_of([("ab", b"c")]) != overlay_store.digest_of([("a", b"bc")])
    assert overlay_store.digest_of(FILES) == overlay_store.digest_of(list(reversed(FILES)))
    assert overlay_store.digest_of(FILES) != overlay_store.digest_of(FILES[:-1])


HOSTILE = ["/etc/passwd", "../x", "a/../../x", "a/./b", "a//b", "a/", "", ".", "..", "a\\b", "a\0b", "__pycache__/x.py",
           "x.pyc", f"types/{definitions.SIDECAR}", "\udcff", "n" * 500]


@pytest.mark.parametrize("path", HOSTILE)
def test_a_name_that_is_no_place_inside_the_overlay_is_refused_and_nothing_is_written(tmp_path, path):
    with pytest.raises(Refused):
        overlay_store.contents({"folder": "harbour", "files": [{"path": path, "data": b"x"}]})
    with pytest.raises(Refused):
        overlay_store.unpack(tmp_path / "root", "harbour", [(path, b"x")])
    with pytest.raises(Refused):
        overlay_store.write(tmp_path / "out", [(path, b"x")])
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and p.read_bytes() == b"x"]


@pytest.mark.parametrize("folder", ["", ".", "..", "a/b", "/a", "a\\b", None, 3, "n" * 200])
def test_a_folder_name_that_is_a_path_is_refused(tmp_path, folder):
    with pytest.raises(Refused):
        overlay_store.unpack(tmp_path / "root", folder, FILES)


@pytest.mark.parametrize("files, says", [
    ([], "no files"), ("pack.json", "no files"), ([("a", "text")], "no bytes"), ([("a", b""), ("a", b"")], "twice"),
    ([("a", b""), ("a/b", b"")], "inside another file"),
    ([("a", b"x" * (overlay_store.MAX_BYTES // 2)), ("b", b"x" * (overlay_store.MAX_BYTES // 2))], "too big"),
    ([(str(i), b"") for i in range(overlay_store.MAX_FILES + 1)], "at most"),
])
def test_files_that_cannot_be_kept_are_refused_in_words(files, says):
    with pytest.raises(Refused, match=says):
        overlay_store.check_files(files)


@pytest.mark.parametrize("hidden", [".env", ".git/config", "types/.secret", "scripts/.keys/token.txt",
                                    f"types/{definitions.SIDECAR}", ".gitkeep/more", ".gitignore.bak"])
def test_a_folder_holding_a_hidden_file_is_refused_from_names_alone(tmp_path, monkeypatch, hidden):
    d = _folder(tmp_path)
    (d / hidden).parent.mkdir(parents=True, exist_ok=True)
    (d / hidden).write_text("not for a seed")

    def opened(*a, **k):
        raise AssertionError("a file was opened")
    looked, real = [], os.scandir
    monkeypatch.setattr(overlay_store.os, "open", opened)
    monkeypatch.setattr(os, "scandir", lambda p=".": (looked.append(os.fspath(p)), real(p))[1])
    with pytest.raises(Refused) as why:
        overlay_store.read_folder(d)
    monkeypatch.undo()
    named = hidden.split("/")
    named = "/".join(named[:next(i for i, p in enumerate(named) if p.startswith(".")) + 1])
    assert f"{named!r} is hidden" in str(why.value) and "travel in seeds and backups" in str(why.value)
    assert not [p for p in looked if any(part.startswith(".") for part in os.path.relpath(p, d).split(os.sep)
                                         if part != ".")], "a hidden folder is not gone into"


@pytest.mark.parametrize("kept", [".gitignore", ".gitattributes", "types/.gitkeep", "scripts/.gitignore",
                                  definitions.SIDECAR])
def test_git_s_own_files_and_the_sidecar_at_the_top_are_allowed(tmp_path, kept):
    d = _folder(tmp_path)
    (d / kept).write_bytes(b"[]")
    files = overlay_store.read_folder(d)[1]
    assert dict(files)[kept] == b"[]"
    assert overlay_store.contents({"folder": "harbour", "files": [{"path": p, "data": b} for p, b in files]})[1] == files


@pytest.mark.parametrize("path", [".env", ".git/config", "types/.secret", "a/.b/c", ".gitkeep/x"])
def test_a_kept_copy_with_a_hidden_path_does_not_read(tmp_path, path):
    doc = {"folder": "harbour", "files": [{"path": "pack.json", "data": b"{}"}, {"path": path, "data": b"secret"}]}
    with pytest.raises(Refused, match="is hidden"):
        overlay_store.contents(doc)
    with pytest.raises(Refused, match="is hidden"):
        overlay_store.unpack(tmp_path / "root", "harbour", [(path, b"secret")])
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and p.read_bytes() == b"secret"]


@pytest.mark.parametrize("what", ["a link to a file", "a link to a folder", "a pipe", "too big"])
def test_a_folder_holding_what_is_not_kept_is_refused(tmp_path, what):
    d = _folder(tmp_path)
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret").write_text("not the overlay's")
    if what == "a link to a file":
        (d / "types" / "Other.json").symlink_to(tmp_path / "outside" / "secret")
    elif what == "a link to a folder":
        (d / "more").symlink_to(tmp_path / "outside")
    elif what == "a pipe":
        os.mkfifo(d / "types" / "pipe")
    else:
        with open(d / "large.bin", "wb") as fh:
            fh.truncate(overlay_store.MAX_BYTES)
    with pytest.raises(Refused, match="too big" if what == "too big" else "a link|not a regular file"):
        overlay_store.read_folder(d)


def _tree(d):
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in d.rglob("*") if p.is_file()}


def test_an_unpacked_copy_is_private_and_is_put_right_when_it_differs(tmp_path):
    root = tmp_path / "root"
    target = overlay_store.unpack(root, "harbour", FILES)
    assert target == root.resolve() / overlay_store.digest_of(FILES) / "harbour" and _tree(target) == dict(FILES)
    assert all(stat.S_IMODE(os.lstat(p).st_mode) == (0o700 if p.is_dir() else 0o600)
               for p in [target, *target.rglob("*")])
    outside = tmp_path / "outside"
    outside.write_bytes(b"x = 1\n")

    def link():
        (target / "scripts" / "one.py").unlink()
        (target / "scripts" / "one.py").symlink_to(outside)

    for harm in (lambda: (target / "scripts" / "one.py").write_bytes(b"x = 2\n"),      # the same length
                 lambda: (target / "scripts" / "two.py").write_bytes(b"import os\n"),  # one more
                 lambda: (target / "types" / "Job.json").unlink(),
                 lambda: (target / "more").mkdir(),
                 link):
        harm()
        assert overlay_store.unpack(root, "harbour", FILES) == target
        assert _tree(target) == dict(FILES) and not any(p.is_symlink() for p in target.rglob("*"))
        assert outside.read_bytes() == b"x = 1\n"
    assert not list(root.glob(".new-*")) and not list(root.glob(".old-*"))


def test_an_unpacked_copy_whose_place_is_taken_by_a_link_is_made_anew(tmp_path):
    root, elsewhere = tmp_path / "root", tmp_path / "elsewhere"
    elsewhere.mkdir()
    base = root / overlay_store.digest_of(FILES)
    root.mkdir()
    base.symlink_to(elsewhere)
    target = overlay_store.unpack(root, "harbour", FILES)
    assert not base.is_symlink() and _tree(target) == dict(FILES) and not list(elsewhere.iterdir())


def _race(root, start, out):
    start.wait()
    try:
        for _ in range(20):
            target = overlay_store.unpack(root, "harbour", FILES)
            assert _tree(target) == dict(FILES)
        out.put("")
    except Exception as exc:  # noqa: BLE001 - told to the test
        out.put(repr(exc))


def test_processes_unpacking_at_once_each_find_the_whole_copy(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    start, out = ctx.Barrier(4), ctx.Queue()
    workers = [ctx.Process(target=_race, args=(tmp_path / "root", start, out)) for _ in range(4)]
    for w in workers:
        w.start()
    said = [out.get(timeout=120) for _ in workers]
    for w in workers:
        w.join(timeout=60)
    assert said == ["", "", "", ""]
