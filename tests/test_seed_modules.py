"""A seed carries the modules it runs: the copy in force of each is let in when the seed is pinned, a publisher this Nova
trusts signed exactly these files, or they are the files that come with this Nova; any other copy never runs and does not
stay, and a seed that cannot do without one is refused before anything is written, dropped or run. The organization is the
one ``test_module_kept`` builds: "harbour", with the module kit its overlay requires and pump, whose one action says which
version of its code it is. The publisher's key is made here."""

import json
import os
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from conftest import TEST_URI, M, _given
from nova import cli, clock, contract, module_package, module_store
from nova import pack as packmod
from nova import seed as seedmod
from nova.hub import Hub
from nova.store import client_for
from oldhub import as_old_seed
from test_module_kept import (CODE, _copies, _doc, _events, _files, _loaded, _organization, _overlay, _pump, _put_in,  # noqa: F401, F811
                              _says, _seed, _stopped, mods, rewrite_copy)
from test_module_package import Key, listing, rsa
from test_seed_trust import put_rows, reseal, rows, set_setting

pytest.importorskip("h5py")
COPIES = module_store.COLLECTION


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    d = tmp_path_factory.mktemp("keys")
    return {"acme": Key(d, "acme", *rsa(3072)), "other": Key(d, "other", *rsa(3072))}


@pytest.fixture(autouse=True)
def nothing_set(monkeypatch):
    for name in ("NOVA_MODULE_PUBLISHERS", "NOVA_SEED_SHA256", "NOVA_OVERLAY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def trust(tmp_path, monkeypatch, keys):
    """This Nova trusts Acme Software, as a host says it."""
    def told(*ks, **more):
        (tmp_path / "publishers.json").write_text(json.dumps(listing(*(ks or [keys["acme"]]), **more)))
        monkeypatch.setenv("NOVA_MODULE_PUBLISHERS", str(tmp_path / "publishers.json"))
    told()
    return told


def package(folder, key, publisher="acme") -> dict:
    """What a copy says of the package it came in."""
    data = module_package.build(folder, key=key.file, publisher=publisher)[1]
    body, signature, _ = module_package._unzip(data)
    return {"manifest": body, "signature": signature, "sha256": module_package.look(data).sha256}


def edit(seed, change, name=COPIES) -> None:
    """``change(documents)`` made to a collection of a directory seed, and its manifest to agree."""
    docs = change(rows(seed, name))
    put_rows(seed, name, docs)
    said = json.loads((seed / "manifest.json").read_text())
    reseal(seed, docs if name == "events" else None, manifest={"collections": {**said["collections"], name: len(docs)}})


def pumps(change):
    """An ``edit`` of pump's copy alone."""
    return lambda docs: [change(d) if d["module"] == "pump" else d for d in docs]


def pin(seed) -> tuple:
    return "--sha256", seedmod.pin_of(Path(seed))


def refused(tmp_path, seed, *extra) -> str:
    """Load ``seed``, and see that nothing was written and nothing of it unpacked. Returns the words."""
    name, state = f"never_{secrets.token_hex(6)}", tmp_path / "never"
    try:
        with pytest.raises(SystemExit) as why:
            cli.main(["--state", str(state), "seed", "load", str(seed), "--database", name, *extra])
        assert not client_for(TEST_URI)[name].list_collection_names() and not state.exists()
    finally:
        client_for(TEST_URI).drop_database(name)
    return str(why.value)


def checked(seed, capsys, mid="pump") -> str:
    """What ``nova seed check`` says of the module."""
    capsys.readouterr()
    cli.main(["seed", "check", str(seed)])
    [line] = [x for x in capsys.readouterr().out.splitlines() if x.startswith(f"  - {mid}")]
    return line.removeprefix("  - ")


def left() -> set:
    """The collections of the database the last load was into (the one of conftest's pool that stands for its name)."""
    return set(client_for(TEST_URI)[_given(os.environ["NOVA_DATABASE_NAME"])].list_collection_names())


def let_in(hub) -> dict:
    return hub.db.events.find_one({"action": "seed.loaded"}, sort=[("seq", -1)])["data"]["copies"]


# ------------------------------------------------------------------------------------------------ the copy in force runs
@pytest.mark.parametrize("form", ["dir", "h5"])
@pytest.mark.parametrize("here", ["nothing", "a newer one", "an older one"])
def test_a_pinned_seed_runs_its_own_copy_whatever_comes_with_this_nova(tmp_path, mods, monkeypatch, capsys, here, form):
    _pump(mods, "2")
    state, saved = _organization(tmp_path, mods)   # (installs version 1)
    _pump(mods, "2")
    _put_in(saved, "pump")
    seed = _seed(tmp_path, state)
    if form == "h5":
        cli.main(["seed", "convert", str(seed), str(tmp_path / "seed.h5")])
        seed = tmp_path / "seed.h5"
    shutil.rmtree(mods / "pump")
    if here != "nothing":
        _pump(mods, "3" if here == "a newer one" else "1")
    else:
        shutil.rmtree(mods / "kit")   # the overlay it carries requires this one
    capsys.readouterr()
    hub = _loaded(tmp_path, monkeypatch, seed, *pin(seed))
    said = capsys.readouterr()
    assert _says(hub) == "version 2" and not hub.module_problems and hub.pack_problem is None and hub.track.verify()["ok"]
    assert "the pump module is the copy in the seed, version 2 (the seed is pinned)" in said.out and "not running" not in said.err
    assert let_in(hub)["pump"] == {"version": "2", "files": _events(hub, "module.upgraded")[0]["data"]["files"], "by": "pin"}
    assert _copies(hub) == _copies(saved)   # and the version before it, for the seed is pinned
    other = hub.module_other_version("pump")
    if here == "nothing":
        assert "does not come with it: the copy the organization keeps runs" in said.out and hub.modules_here() == ["kit", "pump", "spaces"]
    elif here == "a newer one":
        assert other["waits"] and "version 3 came with this Nova and waits for review; version 2, in force, goes on" in said.out
        assert "nova module review pump --as" in said.out and "nova module upgrade pump --as" in said.out
        _put_in(hub, "pump")
        assert _says(Hub(tmp_path / "loaded")) == "version 3"
    else:
        assert not other["waits"] and "older than the one in force, so it is not offered" in said.out


@pytest.mark.parametrize("here", ["nothing", "a newer one", "an older one"])
def test_an_unpinned_seed_runs_a_copy_a_trusted_publisher_signed(tmp_path, mods, monkeypatch, capsys, keys, trust, here):
    _pump(mods, "2")
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2")
    _put_in(hub, "pump")
    kept = {**hub.db[COPIES].get(f"pump@{_events(hub, 'module.upgraded')[0]['data']['files']}"),
            "package": package(mods / "pump", keys["acme"])}
    hub.db[COPIES].replace(kept)
    seed = _seed(tmp_path, state)
    shutil.rmtree(mods / "pump")
    if here != "nothing":
        _pump(mods, "3" if here == "a newer one" else "1")
    assert checked(seed, capsys) == "pump, version 2: the copy in the seed runs (signed by Acme Software)"
    hub = _loaded(tmp_path, monkeypatch, seed)
    assert _says(hub) == "version 2" and not hub.module_problems and hub.track.verify()["ok"]
    assert _doc(hub) == kept   # alone: the version before it came with nobody's word
    assert let_in(hub)["pump"] == {"version": "2", "files": kept["_id"][5:], "by": "signature", "publisher": "acme",
                                   "key": keys["acme"].id}
    assert "signed by Acme Software" in capsys.readouterr().out
    monkeypatch.delenv("NOVA_MODULE_PUBLISHERS")   # it is in force now: whom this Nova trusts later is no matter
    assert _says(Hub(tmp_path / "loaded")) == "version 2"


def test_a_seed_with_an_owner_of_their_own_runs_a_module_this_nova_does_not_come_with(tmp_path, mods, monkeypatch):
    state, _ = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)
    shutil.rmtree(mods / "pump")
    hub = _loaded(tmp_path, monkeypatch, seed, *pin(seed), "--new-owner", "--tapas-name", "sarah-martin-1a2b3c4d")
    assert _says(hub) == "version 1" and not hub.module_problems and hub.track.verify()["ok"]
    assert hub.db.events.find_one({"action": "member.owner_at_seed"})


@pytest.mark.parametrize("way", ["pinned", "signed"])
def test_an_export_of_an_export_and_a_backup_keep_the_copies(tmp_path, mods, monkeypatch, keys, trust, way):
    state, hub = _organization(tmp_path, mods)
    for mid in ("kit", "pump"):
        hub.db[COPIES].update({"_id": _doc(hub, mid)["_id"]}, {"$set": {"package": package(mods / mid, keys["acme"])}})
    first = hub.db[COPIES].find({}, sort="_id")
    shutil.rmtree(mods / "pump")
    for again in ("one", "two"):
        path = tmp_path / f"{again}.h5"
        path.write_bytes(seedmod.export(hub, M(hub, "lee"))[0])
        hub = _loaded(tmp_path / again, monkeypatch, path, *(pin(path) if way == "pinned" else ()))
        assert _says(hub) == "version 1" and hub.db[COPIES].find({}, sort="_id") == first and hub.track.verify()["ok"]
        assert let_in(hub)["pump"]["by"] == "signature"   # what says the most is what is written down
    cli.main(["--state", str(tmp_path / "two" / "loaded"), "backup", str(tmp_path / "backup")])
    assert rows(tmp_path / "backup", COPIES) == first
    monkeypatch.setenv("NOVA_DATABASE_NAME", f"nova_{secrets.token_hex(6)}")
    cli.main(["--state", str(tmp_path / "restored"), "restore", str(tmp_path / "backup")])
    hub = Hub(tmp_path / "restored")
    assert _says(hub) == "version 1" and hub.db[COPIES].find({}, sort="_id") == first


# --------------------------------------------------------------------------------------------- without it, it is refused
def test_a_seed_that_cannot_do_without_its_copy_is_refused_unless_it_is_pinned(tmp_path, mods, monkeypatch, capsys):
    _pump(mods, "2")
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2")
    _put_in(hub, "pump")
    seed = _seed(tmp_path, state)
    _pump(mods, "1")
    older = refused(tmp_path, seed)
    assert "it was made with the pump module at version 2, and this Nova comes with version 1" in older
    shutil.rmtree(mods / "pump")
    absent = refused(tmp_path, seed)
    assert "it installs the module pump, which is not one of Nova's" in absent
    for words in (older, absent):   # and what would let it in
        assert f"nova seed check {seed}" in words and "--sha256" in words and "NOVA_SEED_SHA256" in words
        assert "a publisher this Nova trusts signed it (it did not come in a signed package)" in words
    # nor over an organization that is there: nothing of that is dropped first
    monkeypatch.setenv("NOVA_DATABASE_NAME", hub.db.name)
    before = hub.db.events.count({})
    with pytest.raises(SystemExit, match="which is not one of Nova's"):
        cli.main(["--state", str(state), "init", "--seed", str(seed), "--force"])
    assert hub.db.events.count({}) == before
    cli.main(["--state", str(state), "init", "--seed", str(seed), "--force", *pin(seed)])
    assert _says(Hub(state)) == "version 2"


def test_an_event_changed_on_the_track_refuses_the_seed_before_anything_is_written(tmp_path, mods):
    """What a module's copy is held to is the track, so the track is held to its chain first."""
    state, _ = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)
    put_rows(seed, "events", [{**e, "data": {**e["data"], "files": "0" * 64}} if e["action"] == "module.installed" else e
                              for e in rows(seed, "events")])
    reseal(seed)
    for extra in ((), pin(seed)):
        assert "was changed after it was recorded, so it is not loaded" in refused(tmp_path, seed, *extra)


def test_nova_s_own_files_run_where_they_say_what_was_put_into_force(tmp_path, mods, monkeypatch, capsys):
    """Other bytes, the same words and code: the copy is not let in, and is not needed."""
    state, _ = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)
    doc = json.loads((mods / "pump" / "module.json").read_text())
    (mods / "pump" / "module.json").write_text(json.dumps(doc, indent=4))
    assert "Not pinned, version 1, which comes with this Nova and is what was put into force, runs" in checked(seed, capsys)
    hub = _loaded(tmp_path, monkeypatch, seed)
    assert _says(hub) == "version 1" and _doc(hub)["kept_by"] == "hub" and list(let_in(hub)) == ["spaces", "kit"]


@pytest.mark.parametrize("seen", ["pinned", "unpinned"])
def test_a_seed_from_before_the_copies_runs_nova_s_own_modules_or_is_refused(tmp_path, mods, monkeypatch, capsys, seen):
    state, _ = _organization(tmp_path, mods)
    seed = as_old_seed(_seed(tmp_path, state))
    monkeypatch.setenv("NOVA_OVERLAY", str(_overlay(tmp_path)))
    assert checked(seed, capsys) == ("pump, version 1: it holds no copy of the one put into force, so version 1, which comes with "
                                     "this Nova and is what was put into force, runs")
    extra = pin(seed) if seen == "pinned" else ()
    hub = _loaded(tmp_path, monkeypatch, seed, *extra)
    assert _says(hub) == "version 1" and _events(hub, "module.files_kept") and let_in(hub) == {}
    _pump(mods, "2")
    hub = _loaded(tmp_path / "newer", monkeypatch, seed, *extra)
    assert _stopped(hub) and hub.offered_module("pump").version == "2"
    shutil.rmtree(mods / "pump")
    words = refused(tmp_path, seed, *extra)
    assert "not one of Nova's: it holds no copy of the one put into force. Load it with a Nova that comes with the module" in words


# -------------------------------------------------------------------------------------------------- what is not its copy
SIGNED = {"another key": "a key this Nova does not trust", "an expired key": "used until 2026-06-30", "over other files":
          "not the ones its manifest names", "of another module": "not the ones its manifest names", "another publisher's name":
          "says other signed it", "the publishers do not read": "NOVA_MODULE_PUBLISHERS names", "bytes that are no note":
          "not its manifest.json and its signature.json"}


@pytest.mark.parametrize("harm", SIGNED)
def test_a_signature_that_does_not_hold_lets_nothing_in(tmp_path, mods, monkeypatch, capsys, keys, trust, harm):
    monkeypatch.setattr(clock, "real", lambda: datetime(2026, 12, 27, 12, tzinfo=timezone.utc))
    state, _ = _organization(tmp_path, mods)
    seed, valve = _seed(tmp_path, state), _pump(mods, mid="valve", label="Valve")
    said = package(mods / "pump", keys["acme"])
    if harm == "another key":
        said = package(mods / "pump", keys["other"])
    elif harm == "an expired key":
        trust(until="2026-06-30")
    elif harm == "of another module":
        said = package(valve, keys["acme"])
    elif harm == "another publisher's name":
        said = package(mods / "pump", keys["acme"], "other")
    elif harm == "the publishers do not read":
        (tmp_path / "publishers.json").write_text("{")
    elif harm == "bytes that are no note":
        said = {**said, "signature": "acme"}
    if harm == "over other files":   # everything but the signature made to agree
        d = tmp_path / "sneaky" / "pump"
        shutil.copytree(mods / "pump", d)
        (d / "pack.py").write_text(CODE.format(says="sneaky", mid="pump"))
        rewrite_copy(seed, d)
    edit(seed, pumps(lambda d: {**d, "package": said}))
    (mods / "pump" / "pack.py").write_text("ACTIONS = {}\n")   # what comes with this Nova is not what was put into force
    words = checked(seed, capsys)
    assert "runs when the seed is pinned" in words and SIGNED[harm] in words and "it does not run until version 1" in words
    hub = _loaded(tmp_path, monkeypatch, seed)
    assert _stopped(hub) and not _copies(hub) and "pump" not in let_in(hub)
    shutil.rmtree(mods / "pump")
    assert SIGNED[harm] in refused(tmp_path, seed)


def test_a_package_signed_for_one_module_is_never_another(tmp_path, mods, keys, trust):
    """Valve as Acme signed it, under pump's name, with everything in the seed made to agree."""
    state, _ = _organization(tmp_path, mods)
    seed, valve = _seed(tmp_path, state), _pump(mods, mid="valve", label="Valve")
    m, files, said = packmod.load_module(str(valve), run_code=False), _files(valve, "valve"), package(valve, keys["acme"])
    digest = module_store.digest_of(files)
    edit(seed, pumps(lambda d: {**d, "_id": f"pump@{digest}", "files": [{"path": p, "data": b} for p, b in files], "package": said}))
    edit(seed, lambda events: [{**e, "data": {**e["data"], "digest": m.digest, "pack_py_sha256": m.module_sha256, "files": digest}}
                               if e["subject"] == "module:pump" and e["action"] == "module.installed" else e for e in events], "events")
    shutil.rmtree(mods / "pump")
    for extra in ((), pin(seed)):
        assert "calls itself valve" in refused(tmp_path, seed, *extra)


HARM = {"the code": "does not read (its files are not those put into force)", "a hostile path": "not a path inside",
        "whose it is": "does not read (its files are not those put into force)", "under another id": "it holds no copy",
        "the event names another": "it holds no copy", "no such copy": "it holds no copy",
        "the signed code": "not what its track says was put into force",
        "the signed words": "not what its track says was put into force", "removed": "its track says the module was removed",
        "never put into force": "its track does not say it was put into force"}


@pytest.mark.parametrize("harm", HARM)
def test_a_copy_that_is_not_the_one_in_force_never_runs_pinned_or_not(tmp_path, mods, monkeypatch, capsys, harm):
    state, _ = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)

    def events(change):
        edit(seed, lambda es: [change(e) if e["subject"] == "module:pump" and e["action"] == "module.installed" else e for e in es],
             "events")
    if harm == "the code":
        edit(seed, pumps(lambda d: {**d, "files": [{**f, "data": f["data"] + b"\n"} for f in d["files"]]}))
    elif harm == "a hostile path":
        edit(seed, pumps(lambda d: {**d, "files": [*d["files"], {"path": "../../../escaped.py", "data": b"x = 1\n"}]}))
    elif harm == "whose it is":
        edit(seed, pumps(lambda d: {**d, "module": "kit"}))
    elif harm == "under another id":
        edit(seed, pumps(lambda d: {**d, "_id": "valve@" + d["_id"].partition("@")[2]}))
    elif harm == "no such copy":
        edit(seed, lambda docs: [d for d in docs if d["module"] != "pump"])
    elif harm == "the event names another":
        events(lambda e: {**e, "data": {**e["data"], "files": "0" * 64}})
    elif harm == "the signed code":
        events(lambda e: {**e, "data": {**e["data"], "pack_py_sha256": "0" * 64}})
    elif harm == "the signed words":
        events(lambda e: {**e, "data": {**e["data"], "digest": "0" * 64}})
    elif harm == "removed":
        events(lambda e: {**e, "action": "module.removed"})
    else:
        events(lambda e: {**e, "subject": "module:valve"})
    _pump(mods, "2")
    assert HARM[harm] in checked(seed, capsys)
    for n, extra in enumerate(((), pin(seed))):
        hub = _loaded(tmp_path / str(n), monkeypatch, seed, *extra)
        assert _stopped(hub) and "pump" not in let_in(hub)
        assert not _copies(hub) or (harm in ("the signed code", "the signed words", "removed") and extra)   # whole and named: kept, and never run
    shutil.rmtree(mods / "pump")
    for extra in ((), pin(seed)):
        words = refused(tmp_path, seed, *extra)
        assert "it installs the module pump, which is not one of Nova's" in words and HARM[harm] in words
    assert not list(tmp_path.rglob("escaped.py"))


def test_a_module_named_by_a_path_is_refused_and_a_copy_under_one_does_not_stay(tmp_path, mods, monkeypatch, capsys):
    state, _ = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)
    digest = next(d for d in rows(seed, COPIES) if d["module"] == "pump")["_id"][5:]
    edit(seed, lambda docs: [*docs, *({**d, "_id": f"../pump@{digest}", "module": "../pump"} for d in docs if d["module"] == "pump")])
    edit(seed, lambda es: [{**e, "subject": "module:../pump", "data": {**e["data"], "files": digest}}
                           if e["action"] == "module.code_approved" else e for e in es], "events")
    hub = _loaded(tmp_path, monkeypatch, seed, *pin(seed))
    assert _says(hub) == "version 1" and hub.db[COPIES].count({}) == 3
    set_setting(seed, "modules", ["spaces", "kit", "../pump"])
    reseal(seed)
    for extra in ((), pin(seed)):
        assert "its modules are not a list of names" in refused(tmp_path, seed, *extra)
    with pytest.raises(SystemExit):
        cli.main(["seed", "check", str(seed)])
    assert "its modules are not a list of names" in capsys.readouterr().err


def test_an_overlay_that_names_a_module_by_its_place_does_not_get_it_by_a_copy_of_that_name(tmp_path, mods, monkeypatch):
    """The seed's own overlay, and one named in its place, which stands on the same copies."""
    from test_seed_overlay import rewrite_overlay
    state, _ = _organization(tmp_path, mods)
    seed, bare = _seed(tmp_path, state), tmp_path / "bare"
    elsewhere = tmp_path / "elsewhere" / "kit"
    shutil.copytree(mods / "kit", elsewhere)
    shutil.copytree(seed, bare)

    def by_place(files):
        doc = json.loads(files["pack.json"])
        doc["organization"]["requires"], doc["modules"] = [], [str(elsewhere)]
        files["pack.json"] = json.dumps(doc).encode()
    rewrite_overlay(seed, by_place)
    assert "its overlay names what is not Nova's own: module kit" in refused(tmp_path, seed, *pin(seed))
    for mid in ("kit", "pump"):
        shutil.rmtree(mods / mid)
    named = ("--overlay", str(_overlay(tmp_path)))
    assert "not one of Nova's" in refused(tmp_path, bare, *named)
    hub = _loaded(tmp_path, monkeypatch, bare, *named, *pin(bare))
    assert hub.pack_problem is None and not hub.module_problems and _says(hub) == "version 1"
    cli.main(["--state", str(tmp_path / "loaded"), "init", "--seed", str(bare), *named, *pin(bare), "--force"])
    assert _says(Hub(tmp_path / "loaded")) == "version 1"


@pytest.mark.parametrize("named", [False, True], ids=["the seed's own overlay", "one named"])
def test_what_the_overlay_put_in_a_modules_place_stays_in_place_over_the_copy_in_the_seed(tmp_path, mods, monkeypatch, named):
    """The overlay has its own words for the module's type; the copy let in brings the module's, and does not undo it."""
    d = _overlay(tmp_path)
    doc = json.loads((mods / "kit" / "types" / "Widget.json").read_text())
    (d / "types").mkdir()
    (d / "types" / "Widget.json").write_text(json.dumps({**doc, "label": "Mooring", "plural": "Moorings"}))
    state, hub = _organization(tmp_path, mods)
    before = hub.overlay_overrides()
    assert hub.record_type("Widget").label == "Mooring" and [o["module"] for o in before] == ["kit"]
    seed = _seed(tmp_path, state)
    shutil.rmtree(mods / "kit")
    hub = _loaded(tmp_path, monkeypatch, seed, *pin(seed), *(("--overlay", str(d)) if named else ()))
    assert let_in(hub)["kit"]["by"] == "pin" and hub.pack_problem is None and not hub.module_problems
    assert hub.record_type("Widget").label == "Mooring" and hub.overlay_overrides() == before


# ----------------------------------------------------------------------------------------------- which copies stay
@pytest.mark.parametrize("pinned", [True, False], ids=["pinned", "unpinned"])
def test_the_one_before_and_one_that_waits_stay_only_from_a_pinned_seed_and_one_no_event_names_never(
        tmp_path, mods, monkeypatch, keys, pinned):
    state, hub = _organization(tmp_path, mods)
    first = _copies(hub)
    _pump(mods, "2")
    _put_in(hub, "pump")
    second = _copies(hub) - first
    for version in ("3", "4"):   # two packages somebody added; the track says so of one
        _pump(mods, version)
        module_store.keep(hub.db, "pump", _files(mods / "pump"), version, "lee")
        if version == "3":
            waits = _copies(hub) - first - second
            hub.track.append(M(hub, "lee"), "module.added", "module:pump", data={
                "module": "pump", "version": version, "files": list(waits)[0], "package": "0" * 64,
                "publisher": {"id": "acme", "name": "Acme Software", "key": keys["acme"].id}})
    _pump(mods, "2")
    hub.db[COPIES].update({"_id": f"pump@{list(second)[0]}"}, {"$set": {"package": package(mods / "pump", keys["other"])}})
    seed = _seed(tmp_path, state)
    loaded = _loaded(tmp_path, monkeypatch, seed, *(pin(seed) if pinned else ()))
    assert _says(loaded) == "version 2" and not loaded.module_problems
    assert _copies(loaded) == (first | second | waits if pinned else second) and len(_copies(hub)) == 4
    # its files are the ones that come with this Nova: nothing goes on saying that somebody signed them whom it does not trust
    assert ("package" in loaded.db[COPIES].get(f"pump@{list(second)[0]}")) is pinned


@pytest.mark.parametrize("pinned", [True, False], ids=["pinned", "unpinned"])
def test_only_what_was_let_in_is_there_when_the_track_is_signed_and_a_load_that_stops_leaves_nothing(
        tmp_path, mods, monkeypatch, pinned):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2")
    _put_in(hub, "pump")
    _pump(mods, "3")
    module_store.keep(hub.db, "pump", _files(mods / "pump"), "3", "lee")
    seed, at_the_time = _seed(tmp_path, state), []

    def stop(store, secret):
        at_the_time.extend(sorted(d["version"] for d in store[COPIES].find({"module": "pump"})))
        raise RuntimeError("stopped here")
    with monkeypatch.context() as broken:
        broken.setattr(seedmod, "resign", stop)
        with pytest.raises(RuntimeError, match="stopped here"):
            _loaded(tmp_path, monkeypatch, seed, *(pin(seed) if pinned else ()))
    assert at_the_time == (["1", "2"] if pinned else [])
    assert left() <= {"locks"} and not (tmp_path / "loaded" / "modules").exists()


def test_a_seed_changed_after_it_was_read_is_judged_again_in_the_database(tmp_path, mods, monkeypatch, keys, trust):
    state, hub = _organization(tmp_path, mods)
    hub.db[COPIES].update({"_id": _doc(hub)["_id"]}, {"$set": {"package": package(mods / "pump", keys["acme"])}})
    seed, other, d = _seed(tmp_path, state), tmp_path / "other", tmp_path / "sneaky" / "pump"
    shutil.copytree(mods / "pump", d)
    (d / "pack.py").write_text(CODE.format(says="sneaky", mid="pump"))
    shutil.copytree(seed, other)
    rewrite_copy(other, d)
    shutil.rmtree(mods / "pump")
    real = cli._load_from

    def another(store, source, manifest):
        with seedmod.source(other) as swapped:
            return real(store, swapped, json.loads(swapped.manifest_text()))
    monkeypatch.setattr(cli, "_load_from", another)
    with pytest.raises(SystemExit, match="which is not one of Nova's.*not the ones its manifest names"):
        _loaded(tmp_path, monkeypatch, seed)
    assert left() <= {"locks"}


# ------------------------------------------------------------------------------------------ what this Nova cannot run
@pytest.mark.parametrize("here", ["nothing", "a newer one"])
def test_a_copy_too_old_for_this_core_is_loaded_does_not_run_and_is_said(tmp_path, mods, monkeypatch, capsys, here):
    """As in a database kept through an update of Nova: people come in, and upgrade it."""
    state, _ = _organization(tmp_path, mods)
    seed = _seed(tmp_path, state)
    shutil.rmtree(mods / "pump")
    if here == "a newer one":
        _pump(mods, "2", requires_core="1.9")
    monkeypatch.setattr(contract, "OLDEST_MODULE", "1.9")
    words = checked(seed, capsys)
    assert "the copy in the seed runs when the seed is pinned" in words and "But the module pump was written for" in words
    hub = _loaded(tmp_path, monkeypatch, seed, *pin(seed))
    assert "runs modules written for 1.9 or later" in _stopped(hub) and _copies(hub) and hub.record_type("Pump") is not None
    assert "the pump module is not running: the module pump was written for" in capsys.readouterr().err
    if here == "a newer one":
        _put_in(hub, "pump")
        assert _says(Hub(tmp_path / "loaded")) == "version 2"


def test_a_copy_that_needs_a_library_this_nova_does_not_have_is_loaded_and_the_load_says_so(tmp_path, mods, monkeypatch, capsys):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2", libraries=["json"])
    _put_in(hub, "pump")
    seed = _seed(tmp_path, state)
    shutil.rmtree(mods / "pump")
    monkeypatch.setattr(module_package, "missing_libraries", list)   # an image without any
    needs = "the module pump needs json, which this Nova does not have: ask whoever runs Nova for an image with it"
    assert f"But {needs}" in checked(seed, capsys) and "needs" not in checked(seed, capsys, "kit")
    hub = _loaded(tmp_path, monkeypatch, seed, *pin(seed))
    said = capsys.readouterr()
    assert needs in said.out + said.err and hub.installed_modules() == ["spaces", "kit", "pump"] and hub.record_type("Pump") is not None


@pytest.mark.parametrize("here", ["nothing", "a newer one"])
def test_a_copy_for_a_core_this_is_not_counts_as_none(tmp_path, mods, monkeypatch, capsys, here):
    """It does not read here, so the organization could not be opened on it; what comes with this Nova takes its place."""
    state, _ = _organization(tmp_path, mods)
    seed, d = _seed(tmp_path, state), tmp_path / "later" / "pump"
    shutil.copytree(mods / "pump", d)
    doc = json.loads((d / "module.json").read_text())
    doc["module"]["requires_core"] = "1.9999"
    (d / "module.json").write_text(json.dumps(doc))
    with monkeypatch.context() as later:
        later.setattr(contract, "CORE_CONTRACT", "1.9999")
        rewrite_copy(seed, d)
    why = "the copy it holds does not read here (the module pump needs the core's data contract 1.9999"
    if here == "nothing":
        shutil.rmtree(mods / "pump")
        assert why in refused(tmp_path, seed, *pin(seed))
        return
    _pump(mods, "2")
    assert why in checked(seed, capsys)
    hub = _loaded(tmp_path, monkeypatch, seed, *pin(seed))
    assert _stopped(hub) and hub.offered_module("pump").version == "2" and "pump" not in let_in(hub)


# ----------------------------------------------------------------------------------------------------------- what check says
def test_seed_check_says_of_each_module_what_would_run_and_why(tmp_path, mods, monkeypatch, capsys):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2")
    _put_in(hub, "pump")
    seed = _seed(tmp_path, state)
    monkeypatch.setenv("NOVA_DATABASE", "mongodb://127.0.0.1:9/?serverSelectionTimeoutMS=100")   # it opens none
    assert checked(seed, capsys, "kit") == "kit, version 1: the copy in the seed runs (its files are the ones that come with this Nova)"
    begins = "pump, version 2: the copy in the seed runs when the seed is pinned (it did not come in a signed package). Not pinned, "
    for version, then in (("3", "it does not run until version 3, which comes with this Nova, is reviewed and put in force"),
                          ("1", "the seed is not loaded: it was made with the pump module at version 2, and this Nova comes with version 1"),
                          (None, "the seed is not loaded: it installs the module pump, which is not one of Nova's")):
        shutil.rmtree(mods / "pump")
        if version:
            _pump(mods, version)
        assert checked(seed, capsys) == begins + then
    _pump(mods, "3")
    (mods / "pump" / "module.json").write_text("{")
    assert "and the one that comes with this Nova does not read" in checked(seed, capsys)
