"""A seed's checks show it agrees with itself; its sha256, given to the load, shows it is the one that was saved. The
load is on the track as ``seed.loaded``."""

import json
import re
import shutil

import pytest

from conftest import TEST_URI, workshop_overlay
from nova import cli, seed as seedmod
from nova.hub import Hub
from nova.store import client_for
from test_seed import SECRET_TWO, _rewrite_digest, seeded  # noqa: F401

h5py = pytest.importorskip("h5py")


def forms(env, tmp_path, capsys) -> dict:
    """The seed as a directory and as one file, each with the sha256 ``seed save`` printed for it."""
    out = {}
    for form, dest, flags in (("dir", tmp_path / "pinned", []), ("h5", tmp_path / "pinned.h5", ["--hdf5"])):
        capsys.readouterr()
        with pytest.MonkeyPatch.context() as m:
            m.setenv("NOVA_DATABASE_NAME", env["src_db"])
            cli.main(["--state", str(env["state"]), "seed", "save", *flags, str(dest)])
        out[form] = (dest, re.search(r"--sha256 ([0-9a-f]{64})", capsys.readouterr().out)[1])
    return out


def load(env, monkeypatch, tmp_path, seed, *extra) -> tuple:
    monkeypatch.setenv("NOVA_SECRET", SECRET_TWO)
    name = env["target"]()
    state = tmp_path / f"state-{name}"
    cli.main(["--state", str(state), "seed", "load", str(seed), "--database", name, *extra])
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    return Hub(state), name


def rewritten(seed, tmp_path) -> "Path":
    """The directory seed with its manifest changed and still agreeing with itself."""
    other = tmp_path / "rewritten"
    shutil.copytree(seed, other)
    said = json.loads((other / "manifest.json").read_text())
    said["saved_at"] = "2001-01-01T00:00:00+00:00"
    (other / "manifest.json").write_text(json.dumps(said))
    return other


@pytest.mark.parametrize("form", ["dir", "h5"])
def test_the_pinned_seed_loads_and_the_track_says_so(seeded, tmp_path, monkeypatch, capsys, form):  # noqa: F811
    path, pin = forms(seeded, tmp_path, capsys)[form]
    cli.main(["seed", "check", str(path)])
    assert pin in capsys.readouterr().out
    hub, _ = load(seeded, monkeypatch, tmp_path, path, "--sha256", pin.upper())
    (ev,) = [e for e in hub.track.list(limit=5000) if e["action"] == "seed.loaded"]
    signed = sum(1 for e in client_for(TEST_URI)[seeded["src_db"]]["events"].find() if e["signature"])
    assert signed and ev["data"]["signatures_carried_and_rekeyed"] == signed
    assert ev["data"]["sha256"] == pin and ev["data"]["pinned"] is True and ev["data"]["seed"]
    assert hub.verify()["ok"]


def test_without_a_pin_the_track_says_it_was_not_pinned(seeded, tmp_path, monkeypatch, capsys):  # noqa: F811
    # an overlay named: a seed that runs its own code is loaded only pinned
    hub, _ = load(seeded, monkeypatch, tmp_path, rewritten(forms(seeded, tmp_path, capsys)["dir"][0], tmp_path),
                  "--overlay", workshop_overlay())
    (ev,) = [e for e in hub.track.list(limit=5000) if e["action"] == "seed.loaded"]
    assert ev["data"]["pinned"] is False


@pytest.mark.parametrize("form", ["dir", "h5"])
def test_any_other_seed_is_refused_before_it_is_read(seeded, tmp_path, monkeypatch, capsys, form):  # noqa: F811
    path, pin = forms(seeded, tmp_path, capsys)[form]
    if form == "dir":
        path = rewritten(path, tmp_path)  # agrees with itself; only the pin tells
    else:
        path.write_bytes(path.read_bytes()[:-100] + b"not a seed any more")

    def read(*a, **k):
        raise AssertionError("the seed was read")
    monkeypatch.setattr(seedmod, "read", read)
    name = seeded["target"]()
    with pytest.raises(SystemExit, match="is not the seed that was pinned"):
        cli.main(["--state", str(tmp_path / "st"), "seed", "load", str(path), "--database", name, "--sha256", pin])
    assert not client_for(TEST_URI)[name].list_collection_names() and not (tmp_path / "st").exists()
    with pytest.raises(SystemExit, match="is not the seed that was pinned"):  # an empty pin is no pin to pass
        cli.main(["--state", str(tmp_path / "st"), "seed", "load", str(path), "--database", name, "--sha256", ""])
