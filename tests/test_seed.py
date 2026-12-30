"""A seed: a hub's whole state saved as data and loaded into a new, empty database (``nova/seed.py``)."""

import hashlib
import json
import os
import secrets
import shutil
from pathlib import Path

import pytest

from conftest import TEST_URI, M, workshop_overlay
from nova import acting, cli, pack as packmod, type_keys
from nova.hub import Hub
from nova.store import client_for
from nova.track import Track
from oldhub import pinned

SECRET_ONE, SECRET_TWO = "seed-test-secret-one", "seed-test-secret-two"
FILE = b"a stored file that travels with the seed"
FILE_ID = hashlib.sha256(FILE).hexdigest()


def _run(*argv):
    cli.main(list(argv))


@pytest.fixture
def seeded(monkeypatch, tmp_path):
    """A hub with a record, a stored file and a signed event, saved as a seed under SECRET_ONE. Returns the pieces; the
    environment is left as the source hub had it (its own scratch database and secret). A second database for a
    target is dropped afterwards."""
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [Path(workshop_overlay()).parent])  # where its overlay is found by name
    monkeypatch.setenv("NOVA_SECRET", SECRET_ONE)
    src_db = os.environ["NOVA_DATABASE_NAME"]
    state, seed = tmp_path / "state-one", tmp_path / "seed"
    _run("--state", str(state), "init", "--overlay", workshop_overlay())
    hub = Hub(state)
    jo = M(hub, "jo")
    rec = hub.create_record(jo, "Customer", {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1990-02-03"})
    with acting.acting_for(hub, jo, "desk-model") as me:  # its row remembers that (``by_model``)
        hub.create_record(me, "Customer", {"name": [{"given": ["Bea"], "family": "Cole"}], "birthDate": "1991-03-04"})
    hub.db.put_file(FILE_ID, FILE, {"filename": "a.txt"})
    hub.track.append(jo, "test.signed", "test", signed={"meaning": "I agree"})
    hub.track.anchor()
    assert hub.verify()["ok"]
    _run("--state", str(state), "seed", "save", str(seed))
    targets = []

    def target() -> str:
        name = f"nova_test_seed_{secrets.token_hex(4)}"
        targets.append(name)
        return name
    yield {"state": state, "seed": seed, "src_db": src_db, "ref": f"Customer/{rec['id']}", "target": target,
           "events": hub.db.events.find_one(sort=[("seq", -1)])["seq"]}
    for name in targets:
        client_for(TEST_URI).drop_database(name)


def _load_into(env, monkeypatch, tmp_path, name, secret=SECRET_TWO, seed=None, extra=()):
    monkeypatch.setenv("NOVA_SECRET", secret)
    state = tmp_path / f"state-{name}"
    if not {"--sha256", "--overlay"} & set(extra):  # its own overlay holds code, so it is loaded pinned
        extra = (*extra, *pinned(seed or env["seed"]))
    _run("--state", str(state), "seed", "load", str(seed or env["seed"]), "--database", name, *extra)
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    return state


def _rewrite_digest(seed):
    from nova import seed as seedmod
    m = json.loads((seed / "manifest.json").read_text())
    m["digest"] = seedmod.contents_digest(seed)
    (seed / "manifest.json").write_text(json.dumps(m))


def test_a_seed_loaded_under_another_secret_has_the_same_records_and_files_and_a_track_that_verifies(
        seeded, monkeypatch, tmp_path, capsys):
    name = seeded["target"]()
    raw = client_for(TEST_URI)
    before = list(raw[seeded["src_db"]]["records"].find().sort("_id", 1))
    old_events = list(raw[seeded["src_db"]]["events"].find().sort("_id", 1))
    assert before and any(e["signature"] for e in old_events)
    state = _load_into(seeded, monkeypatch, tmp_path, name)
    assert "track verifies" in capsys.readouterr().out
    assert list(raw[name]["records"].find().sort("_id", 1)) == before
    assert [r["by_model"] for r in before if "by_model" in r] == ["desk-model"]
    hub = Hub(state)
    got = hub.db.get_file(FILE_ID)
    assert got is not None and got[0] == FILE
    v = hub.verify()
    assert v["ok"], v["problems"]
    _run("--state", str(state), "verify")  # the command, too
    assert "track verifies" in capsys.readouterr().out
    # every event of the seed keeps its content and hash, and is sealed (and signed) by the new secret alone
    new_events = list(raw[name]["events"].find().sort("_id", 1))
    n = len(old_events)
    assert [(e["hash"], e["data"]) for e in new_events[:n]] == [(e["hash"], e["data"]) for e in old_events]
    assert all(a["mac"] != b["mac"] for a, b in zip(new_events, old_events))
    assert [a["signature"] != b["signature"] for a, b in zip(new_events, old_events) if b["signature"]] == [True] * \
        sum(1 for e in old_events if e["signature"])
    assert any(Track(hub.db, SECRET_ONE).verify()["problems"])  # not under the old secret


def test_loading_records_that_it_was_seeded_from_the_seed_with_its_versions(seeded, monkeypatch, tmp_path):
    state = _load_into(seeded, monkeypatch, tmp_path, seeded["target"]())
    manifest = json.loads((seeded["seed"] / "manifest.json").read_text())
    hub = Hub(state)
    ev = [e for e in hub.track.list(limit=5000) if e["action"] == "seed.loaded"]
    assert len(ev) == 1 and ev[0]["seq"] == seeded["events"] + 1 and hub.track.authentic(ev[0])
    d = ev[0]["data"]
    assert d["seed"] == manifest["digest"] and d["core"] == manifest["core"] and d["events"] == seeded["events"]
    assert d["overlay"] == manifest["overlay"] and d["modules"] == manifest["modules"]
    assert manifest["overlay"]["digest"] and manifest["overlay"]["version"] and manifest["saved_at"]
    assert hub.track.anchored_head()["seq"] >= ev[0]["seq"]  # anchored afresh, from this hub's own track


def test_a_seed_holds_no_secret_and_no_anchors(seeded, monkeypatch, tmp_path):
    names = sorted(p.relative_to(seeded["seed"]).as_posix() for p in seeded["seed"].rglob("*") if p.is_file())
    assert "manifest.json" in names and "events.jsonl" in names and f"files/{FILE_ID}" in names
    assert not [n for n in names if "anchors" in n or "secret" in n]
    for p in seeded["seed"].rglob("*"):
        if p.is_file():
            assert SECRET_ONE.encode() not in p.read_bytes(), p
    # the state's own secret file (no NOVA_SECRET): it is never in a seed either
    monkeypatch.delenv("NOVA_SECRET")
    state = tmp_path / "state-file"
    _run("--state", str(state), "init", "--overlay", workshop_overlay(), "--force")
    kept = (state / ".secret").read_text().strip()
    _run("--state", str(state), "seed", "save", str(tmp_path / "seed-two"))
    assert all(kept.encode() not in p.read_bytes() for p in (tmp_path / "seed-two").rglob("*") if p.is_file())
    # and loading it makes the new hub its own secret, not the old one
    monkeypatch.delenv("NOVA_SECRET", raising=False)
    state3 = tmp_path / "state-three"
    _run("--state", str(state3), "seed", "load", str(tmp_path / "seed-two"), "--database", seeded["target"](),
         *pinned(tmp_path / "seed-two"))
    assert (state3 / ".secret").read_text().strip() != kept


def test_a_seed_is_loaded_only_into_an_empty_database(seeded, monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit) as why:  # the source's own database
        _run("--state", str(tmp_path / "other"), "seed", "load", str(seeded["seed"]), *pinned(seeded["seed"]))
    assert "not empty" in str(why.value)
    name = seeded["target"]()
    _load_into(seeded, monkeypatch, tmp_path, name)
    with pytest.raises(SystemExit) as why:  # a database already seeded
        _run("--state", str(tmp_path / "again"), "seed", "load", str(seeded["seed"]), "--database", name,
             *pinned(seeded["seed"]))
    assert "not empty" in str(why.value)
    assert Hub(tmp_path / f"state-{name}").verify()["ok"]  # untouched


def test_a_seed_with_a_type_that_says_an_entry_there_is_no_more_is_refused(seeded, monkeypatch, tmp_path):
    hub = Hub(seeded["state"])
    hub.db.type_versions.insert({"_id": "Widget@1", "type_id": "Widget", "version": 1, "status": "active",
                                 "source": json.dumps({"id": "Widget", "old_entry": "x"})})
    seed = tmp_path / "with-old"
    _run("--state", str(seeded["state"]), "seed", "save", str(seed))
    monkeypatch.setattr(type_keys, "GONE", ("old_entry",))
    name = seeded["target"]()
    with pytest.raises(SystemExit, match='the type Widget says "old_entry"'):
        _load_into(seeded, monkeypatch, tmp_path, name, seed=seed)
    assert not client_for(TEST_URI)[name].list_collection_names()


def test_a_seed_from_newer_code_is_refused(seeded, monkeypatch, tmp_path):
    manifest = json.loads((seeded["seed"] / "manifest.json").read_text())
    for what, change in (("core", lambda m: m.update(core="99.0")),
                         ("overlay", lambda m: m["overlay"].update(version="9999"))):
        newer = tmp_path / f"newer-{what}"
        shutil.copytree(seeded["seed"], newer)
        m = json.loads(json.dumps(manifest))
        change(m)
        (newer / "manifest.json").write_text(json.dumps(m))
        name = seeded["target"]()
        with pytest.raises(SystemExit) as why:
            _load_into(seeded, monkeypatch, tmp_path, name, seed=newer, extra=("--overlay", workshop_overlay()))
        assert "newer" in str(why.value) or "newer code" in str(why.value), what
        assert not client_for(TEST_URI)[name].list_collection_names()  # nothing was loaded


def test_a_seed_from_older_code_loads_and_says_the_upgrades_ran(seeded, monkeypatch, tmp_path, capsys):
    older = tmp_path / "older"
    shutil.copytree(seeded["seed"], older)
    m = json.loads((older / "manifest.json").read_text())
    m["core"] = "1.1"
    (older / "manifest.json").write_text(json.dumps(m))
    state = _load_into(seeded, monkeypatch, tmp_path, seeded["target"](), seed=older)
    assert "was made by core 1.1" in capsys.readouterr().out
    assert Hub(state).verify()["ok"]


def test_a_seed_that_was_changed_is_refused(seeded, monkeypatch, tmp_path):
    changed = tmp_path / "changed"
    shutil.copytree(seeded["seed"], changed)
    with open(changed / "records.jsonl", "a") as fh:
        fh.write("\n")
    with pytest.raises(SystemExit) as why:  # a file does not match the manifest's digest
        _load_into(seeded, monkeypatch, tmp_path, seeded["target"](), seed=changed)
    assert "digest" in str(why.value)
    # one whose manifest was made again over a changed event is refused by the track itself, and leaves no database
    lines = (changed / "events.jsonl").read_text().splitlines()
    lines[2] = lines[2].replace('"action": "', '"action": "x', 1) if '"action": "' in lines[2] else lines[2].replace(
        '"action":"', '"action":"x', 1)
    (changed / "events.jsonl").write_text("\n".join(lines) + "\n")
    _rewrite_digest(changed)
    name = seeded["target"]()
    with pytest.raises(SystemExit) as why:
        _load_into(seeded, monkeypatch, tmp_path, name, seed=changed)
    assert "changed after it was recorded" in str(why.value)
    db = client_for(TEST_URI)[name]  # but ``locks``, the writer's lease, with no mark of a load left on it
    assert set(db.list_collection_names()) <= {"locks"} and not db["locks"].find_one({"_id": "seed-load"})


def test_init_with_a_seed_sets_up_from_it_and_verifies(seeded, monkeypatch, tmp_path, capsys):
    name = seeded["target"]()
    monkeypatch.setenv("NOVA_SECRET", SECRET_TWO)
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    state = tmp_path / "state-init"
    _run("--state", str(state), "init", "--overlay", workshop_overlay(), "--seed", str(seeded["seed"]))
    assert "track verifies" in capsys.readouterr().out
    hub = Hub(state)
    assert hub.verify()["ok"] and hub.read_record(M(hub, "jo"), seeded["ref"])["birthDate"] == "1990-02-03"
    assert hub.db.get_file(FILE_ID)[0] == FILE
    # over a hub that is there, only with --force
    with pytest.raises(SystemExit) as why:
        _run("--state", str(state), "init", "--overlay", workshop_overlay(), "--seed", str(seeded["seed"]))
    assert "--force" in str(why.value)
    _run("--state", str(state), "init", "--overlay", workshop_overlay(), "--seed", str(seeded["seed"]), "--force")
    assert Hub(state).verify()["ok"]
