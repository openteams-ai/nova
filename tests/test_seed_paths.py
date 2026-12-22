"""A directory seed or a backup has Nova read its own regular files and nothing else: a file name that is not the
file's own (a path out of the folder, an absolute one), a link and a pipe are refused, in words, before anything is
written, and a file is read no further than the size it is listed with."""

import json
import os
import secrets
import shutil
from pathlib import Path

import pytest

from conftest import TEST_URI, workshop_overlay
from nova import cli, pack as packmod, seed as seedmod
from nova.hub import Hub
from nova.store import client_for
from oldhub import pinned

FILE_ID = "zz-held"
DATA = b"held by the hub"


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """A hub with one stored file, saved as a directory seed and backed up; ``target()``: a database to load into."""
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [Path(workshop_overlay()).parent])  # where its overlay is found by name
    monkeypatch.setenv("NOVA_SECRET", "seed-paths-secret")
    state = tmp_path / "state"
    cli.main(["--state", str(state), "init", "--overlay", workshop_overlay()])
    Hub(state).db.put_file(FILE_ID, DATA, {"filename": "held.txt"})
    cli.main(["--state", str(state), "seed", "save", str(tmp_path / "seed")])
    cli.main(["--state", str(state), "backup", str(tmp_path / "backup")])
    names = []

    def target() -> str:
        names.append(f"nova_test_paths_{secrets.token_hex(4)}")
        return names[-1]
    yield {"seed": tmp_path / "seed", "backup": tmp_path / "backup", "target": target}
    for name in names:
        client_for(TEST_URI).drop_database(name)


def redigest(folder) -> None:
    """The manifest's digest made to agree with the folder, as whoever made the folder can."""
    path = folder / "manifest.json"
    if path.exists() and not any(p.is_fifo() for p in folder.rglob("*")):
        manifest = json.loads(path.read_text())
        manifest["digest"] = seedmod.contents_digest(folder)
        path.write_text(json.dumps(manifest))


def rename(folder, name: str) -> None:
    index = folder / "files" / "index.json"
    rows = json.loads(index.read_text())
    next(e for e in rows if e["id"] == FILE_ID)["file"] = name
    index.write_text(json.dumps(rows))


def relative_path(folder, tmp_path):
    """The file is taken out of the folder and named from there, so that a load that followed the name would work."""
    shutil.move(folder / "files" / FILE_ID, tmp_path / "outside")
    rename(folder, "../../outside")
    return "is listed under the name '../../outside', which is not its own"


def absolute_path(folder, tmp_path):
    shutil.move(folder / "files" / FILE_ID, tmp_path / "outside")
    rename(folder, str(tmp_path / "outside"))
    return f"is listed under the name '{tmp_path / 'outside'}', which is not its own"


def linked_file(folder, tmp_path):
    shutil.move(folder / "files" / FILE_ID, tmp_path / "outside")
    os.symlink(tmp_path / "outside", folder / "files" / FILE_ID)
    return f"files/{FILE_ID} is a link"


def linked_folder(folder, tmp_path):
    shutil.move(folder / "files", tmp_path / "outside-files")
    os.symlink(tmp_path / "outside-files", folder / "files")
    return "files is a link"


def linked_collection(folder, tmp_path):
    shutil.move(folder / "members.jsonl", tmp_path / "outside")
    os.symlink("../outside", folder / "members.jsonl")
    return "members.jsonl is a link"


def linked_inside(folder, tmp_path):
    (folder / "files" / FILE_ID).rename(folder / "files" / "moved")
    os.symlink("moved", folder / "files" / FILE_ID)
    return f"files/{FILE_ID} is a link"


def a_pipe(folder, tmp_path):
    """A pipe where a collection should be: opening it would wait for ever."""
    (folder / "members.jsonl").unlink()
    os.mkfifo(folder / "members.jsonl")
    return "members.jsonl is not a regular file"


def a_negative_size(folder, tmp_path):
    index = folder / "files" / "index.json"
    rows = json.loads(index.read_text())
    next(e for e in rows if e["id"] == FILE_ID)["size"] = -2  # read(-1) would read all of it
    index.write_text(json.dumps(rows))
    return "which no stored file has"


CASES = [relative_path, absolute_path, linked_file, linked_folder, linked_collection, linked_inside, a_pipe,
         a_negative_size]


def spoiled(saved, tmp_path, what: str, change):
    folder = tmp_path / "spoiled"
    shutil.copytree(saved[what], folder)
    words = change(folder, tmp_path)
    redigest(folder)
    return folder, words


def untouched(name: str) -> bool:
    return not client_for(TEST_URI)[name].list_collection_names()


@pytest.mark.parametrize("change", CASES)
def test_seed_load_refuses_before_anything_is_written(saved, tmp_path, change):
    folder, words = spoiled(saved, tmp_path, "seed", change)
    name, state = saved["target"](), tmp_path / "state-new"
    with pytest.raises(SystemExit) as why:
        cli.main(["--state", str(state), "seed", "load", str(folder), "--database", name])
    assert "is not loaded" in str(why.value) and words in str(why.value)
    assert untouched(name) and not state.exists()


@pytest.mark.parametrize("change", CASES)
def test_restore_refuses_before_anything_is_written(saved, tmp_path, monkeypatch, change):
    folder, words = spoiled(saved, tmp_path, "backup", change)
    name, state = saved["target"](), tmp_path / "state-new"
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    with pytest.raises(SystemExit) as why:
        cli.main(["--state", str(state), "restore", str(folder)])
    assert "is not loaded" in str(why.value) and words in str(why.value)
    assert untouched(name) and not state.exists()


def test_a_forced_restore_keeps_the_database_it_would_have_replaced(saved, tmp_path, monkeypatch):
    folder, words = spoiled(saved, tmp_path, "backup", relative_path)
    name = saved["target"]()
    client_for(TEST_URI)[name]["kept"].insert_one({"_id": 1})
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    state = tmp_path / "state-new"
    with pytest.raises(SystemExit, match="is not loaded"):
        cli.main(["--state", str(state), "restore", str(folder), "--force"])
    assert client_for(TEST_URI)[name]["kept"].count_documents({}) == 1 and not state.exists()


@pytest.mark.parametrize("what", ["seed", "backup"])
def test_the_folder_itself_may_be_named_through_a_link(saved, tmp_path, monkeypatch, what):
    alias = tmp_path / "alias"
    os.symlink(saved[what], alias)
    name = saved["target"]()
    if what == "seed":
        cli.main(["--state", str(tmp_path / "state-new"), "seed", "load", str(alias), "--database", name,
                  *pinned(alias)])
    else:
        monkeypatch.setenv("NOVA_DATABASE_NAME", name)
        cli.main(["--state", str(tmp_path / "state-new"), "restore", str(alias)])
    assert client_for(TEST_URI)[name]["files.files"].find_one({"_id": FILE_ID})


def test_a_file_is_read_no_further_than_the_size_it_is_listed_with(saved, tmp_path):
    folder = tmp_path / "longer"
    shutil.copytree(saved["seed"], folder)
    (folder / "files" / FILE_ID).write_bytes(DATA + b"and more")
    entry = next(e for e in cli._DirSource(folder).index() if e["id"] == FILE_ID)
    with pytest.raises(SystemExit, match=f"longer than the {len(DATA)} bytes"):
        cli._DirSource(folder).file_bytes(entry)


@pytest.mark.parametrize("change", [linked_file, linked_collection, a_pipe])
def test_check_names_what_it_does_not_open(saved, tmp_path, capsys, change):
    folder, words = spoiled(saved, tmp_path, "seed", change)
    capsys.readouterr()
    with pytest.raises(SystemExit):
        cli.main(["seed", "check", str(folder)])
    assert words in capsys.readouterr().err
