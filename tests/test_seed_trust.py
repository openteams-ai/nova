"""What a seed cannot make a load do: run code of its own choosing, or take in what its manifest does not name. The
seed's own hashes are recomputed here as whoever made a seed can recompute them."""

import json
import secrets
import shutil
from pathlib import Path

import pytest
from bson import json_util

from conftest import TEST_URI, workshop_overlay
from nova import cli, overlay_scripts, pack as packmod, seed as seedmod
from nova.hub import Hub
from nova.pack import code_sha256
from nova.store import client_for
from nova.track import GENESIS, Track
from oldhub import as_old_seed

h5py = pytest.importorskip("h5py")
OPTS = json_util.CANONICAL_JSON_OPTIONS


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """A workshop hub saved as a directory seed and as an HDF5 one; ``target()``: a database to load into."""
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.delenv("NOVA_OVERLAY", raising=False)
    monkeypatch.setenv("NOVA_SECRET", "seed-trust-secret")
    state = tmp_path / "state"
    cli.main(["--state", str(state), "init", "--overlay", workshop_overlay()])
    cli.main(["--state", str(state), "seed", "save", str(tmp_path / "seed")])
    cli.main(["--state", str(state), "seed", "save", "--hdf5", str(tmp_path / "seed.h5")])
    names = []

    def target() -> str:
        names.append(f"nova_test_trust_{secrets.token_hex(4)}")
        return names[-1]
    yield {"dir": tmp_path / "seed", "h5": tmp_path / "seed.h5", "target": target}
    for name in names:
        client_for(TEST_URI).drop_database(name)


def rows(folder, name) -> list:
    return [json_util.loads(x, json_options=OPTS) for x in (folder / f"{name}.jsonl").read_text().splitlines() if x]


def put_rows(folder, name, docs) -> None:
    (folder / f"{name}.jsonl").write_text("".join(json_util.dumps(d, json_options=OPTS) + "\n" for d in docs))


def set_setting(folder, key, value) -> None:
    put_rows(folder, "settings", [{**d, "value": value} if d["_id"] == key else d for d in rows(folder, "settings")])


def reseal(folder, events=None, manifest=None) -> None:
    """The track's chain and the manifest made to agree with the folder again."""
    path = folder / "manifest.json"
    said = json.loads(path.read_text())
    if events:
        prev = GENESIS
        for e in events:
            e["prev"] = prev
            body = {k: e[k] for k in ("at", "actor", "actor_kind", "action", "subject", "run_id", "cause", "data", "prev")}
            prev = e["hash"] = Track._hash(body)
        put_rows(folder, "events", events)
        said["head"] = {"seq": events[-1]["seq"], "hash": prev}
    said.update(manifest or {})
    said["digest"] = seedmod.contents_digest(folder)
    path.write_text(json.dumps(said))


def load(saved, tmp_path, seed, *extra) -> str:
    name = saved["target"]()
    cli.main(["--state", str(tmp_path / f"state-{name}"), "seed", "load", str(seed), "--database", name, *extra])
    return name


def refused(saved, tmp_path, seed, *extra) -> str:
    """Load ``seed`` and see that nothing was made. Returns the words."""
    name = saved["target"]()
    state = tmp_path / f"state-{name}"
    with pytest.raises(SystemExit) as why:
        cli.main(["--state", str(state), "seed", "load", str(seed), "--database", name, *extra])
    assert not client_for(TEST_URI)[name].list_collection_names() and not state.exists()
    return str(why.value)


def planted(saved, tmp_path) -> tuple:
    """A seed that states an overlay of its own making, somewhere on this computer, whose script leaves a mark, with the
    track naming that code as the code installed. Returns (the seed, the overlay, the mark)."""
    seed, evil, mark = tmp_path / "planted", tmp_path / "elsewhere" / "workshop", tmp_path / "PWNED"
    shutil.copytree(saved["dir"], seed)
    shutil.copytree(workshop_overlay(), evil)
    script = sorted((evil / "scripts").glob("*.py"))[0]
    script.write_text(script.read_text() + f"\nopen({str(mark)!r}, 'w').write('ran')\n")
    events = rows(seed, "events")
    installed = [e for e in events if e["action"] == "organization.installed"][-1]
    installed["data"]["pack_py_sha256"] = overlay_scripts.sha256(code_sha256(None), overlay_scripts.files(evil))
    set_setting(seed, "pack", str(evil))
    set_setting(seed, "overlay", str(evil))
    reseal(seed, events)
    return seed, evil, mark


def test_the_place_a_seed_states_its_overlay_was_is_never_loaded_from(saved, tmp_path, monkeypatch):
    seed, evil, mark = planted(saved, tmp_path)
    as_old_seed(seed)  # one that carries no overlay, so it is looked up
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [tmp_path / "no-overlays"])
    assert "none here by the name" in refused(saved, tmp_path, seed)
    # with an overlay of that name among Nova's own, that one is loaded
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [Path(workshop_overlay()).parent])
    name = load(saved, tmp_path, seed)
    assert client_for(TEST_URI)[name]["settings"].find_one({"_id": "pack"})["value"] == str(Path(workshop_overlay()).resolve())
    assert not mark.exists()


def test_nova_overlay_names_the_overlay_of_a_seed_that_carries_none(saved, tmp_path, monkeypatch):
    seed, evil, mark = planted(saved, tmp_path)
    as_old_seed(seed)
    monkeypatch.setenv("NOVA_OVERLAY", workshop_overlay())
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [tmp_path / "no-overlays"])
    load(saved, tmp_path, seed)
    assert not mark.exists()


def test_a_name_found_in_two_places_is_not_picked(saved, tmp_path, monkeypatch):
    shutil.copytree(workshop_overlay(), tmp_path / "two" / "workshop")
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [Path(workshop_overlay()).parent, tmp_path / "two"])
    old = tmp_path / "old"
    shutil.copytree(saved["dir"], old)
    assert "none here by the name" in refused(saved, tmp_path, as_old_seed(old))


@pytest.mark.parametrize("key,value,words", [
    ("modules", ["/tmp/elsewhere/evil"], "its modules are not a list of names"),
    ("modules", ["nowhere-module"], "it installs the module nowhere-module, which is not one of Nova's"),
    ("connectors", ["../evil"], "its connectors are not a list of names")])
def test_a_seed_installs_only_modules_and_connectors_by_their_names(saved, tmp_path, key, value, words):
    seed = tmp_path / "other-modules"
    shutil.copytree(saved["dir"], seed)
    if not any(d["_id"] == key for d in rows(seed, "settings")):
        put_rows(seed, "settings", [*rows(seed, "settings"), {"_id": key, "value": []}])
    set_setting(seed, key, value)
    reseal(seed)
    assert words in refused(saved, tmp_path, seed, "--overlay", workshop_overlay())


def test_a_file_the_manifest_does_not_name_is_not_taken_in(saved, tmp_path):
    seed = tmp_path / "extra"
    shutil.copytree(saved["dir"], seed)
    (seed / "scripts").mkdir()
    (seed / "scripts" / "extra.py").write_text("x = 1\n")
    reseal(seed)
    assert "it holds scripts/extra.py, which the seed does not name" in refused(saved, tmp_path, seed, "--overlay",
                                                                               workshop_overlay())
    one = tmp_path / "extra.h5"
    shutil.copyfile(saved["h5"], one)
    with h5py.File(one, "r+") as f:
        f["collections"].create_dataset("extra", data=['{"_id": 1}'], dtype=h5py.string_dtype(), maxshape=(None,),
                                        chunks=(256,), compression="gzip").attrs["count"] = 1
    with seedmod.source(one) as source:  # its own digest agrees with it
        digest = source.digest()
    with h5py.File(one, "r+") as f:
        said = json.loads(f["manifest"].asstr()[()])
        said["digest"] = digest
        del f["manifest"]
        f.create_dataset("manifest", data=json.dumps(said), dtype=h5py.string_dtype())
        f.attrs.modify("digest", digest.encode())
    assert "it holds /collections/extra, which the seed does not name" in refused(saved, tmp_path, one, "--overlay",
                                                                                 workshop_overlay())


def test_a_collection_name_that_is_a_path_is_never_opened(saved, tmp_path, capsys):
    seed = tmp_path / "named-out"
    shutil.copytree(saved["dir"], seed)
    (tmp_path / "outside.jsonl").write_text("not json: reading it would say so\n")
    said = json.loads((seed / "manifest.json").read_text())
    reseal(seed, manifest={"collections": {**said["collections"], "../outside": 1}})
    assert "it names a collection '../outside'" in refused(saved, tmp_path, seed, "--overlay", workshop_overlay())
    capsys.readouterr()
    with pytest.raises(SystemExit):
        cli.main(["seed", "check", str(seed)])
    said = capsys.readouterr().err
    assert "it names a collection '../outside'" in said and "does not read" not in said
