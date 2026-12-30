"""A module added to a running Nova as a signed file (#526, ``Hub.add_module_package``): it is kept and waits, nothing of it runs
until one policy owner reviewed it and another put it in force, and only the signed track says that it waits. The organization
is tests/test_module_kept.py's: kit, which its overlay requires, and pump. The keys and the packages are made here."""

import io
import json
import shutil
import threading
import zipfile

import pytest

import test_hand_over as handing
from conftest import M, remove_module
from nova import cli, contract, module_store
from nova import module_package as mp
from nova import pack as packmod
from nova import seed as seedmod
from nova.hub import SCHEME_RELATIONS, Denied, Hub, Invalid
from nova.store import Store
from oldhub import lose_copies
from test_module_kept import _copies, _digest, _events, _loaded, _organization, _overlay, _pump, _put_in, _says, _seed, _stopped, mods  # noqa: F401
from test_module_package import Key, listing, package, rsa

NAMES = {"acme": "Acme Software", "maple": "Maple Tools"}


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    d = tmp_path_factory.mktemp("keys")
    return {who: Key(d, who, *rsa(3072)) for who in (*NAMES, "stranger")}


def trusting(keys, tmp_path, monkeypatch) -> None:
    """This Nova also takes the modules of Acme Software and Maple Tools."""
    said = [listing(keys[who], pid=who, name=name)["publishers"][0] for who, name in NAMES.items()]
    (tmp_path / "publishers.json").write_text(json.dumps({"publishers": said}))
    monkeypatch.setenv("NOVA_MODULE_PUBLISHERS", str(tmp_path / "publishers.json"))


@pytest.fixture(autouse=True)
def trust(keys, tmp_path, monkeypatch):
    trusting(keys, tmp_path, monkeypatch)


@pytest.fixture
def made(tmp_path, keys):
    """``made("2")``: the pump module at version 2 as the bytes of a package, by Acme Software unless ``by`` says who."""
    def make(version="1", mid="pump", by="acme", key=None, **unit) -> bytes:
        d = _pump(tmp_path / "made", version, mid, label=mid.title(), **unit)
        data = mp.build(d, key=keys[key or by].file, publisher=by)[1]
        shutil.rmtree(d)
        return data
    return make


def _package(data) -> mp.Package:
    return mp.look(data)


def _add(hub, data, who="lee"):
    return hub.add_module_package(M(hub, who), data)


def _state(hub):
    """Everything adding a package could change: the copies kept, and what the track says of modules."""
    return (sorted(d["_id"] for d in hub.db[module_store.COLLECTION].find({})),
            [(e["seq"], e["action"]) for e in hub.db.events.find({"action": {"$regex": "^module"}}, sort=[("seq", 1)])])


def _words(hub, mid="pump") -> str:
    return hub.module_other_version(mid)["words"]


# ------------------------------------------------------------------------------------------- added, reviewed, put in force
def test_a_module_that_is_not_here_is_added_waits_and_runs_once_two_policy_owners_put_it_in(tmp_path, mods, made, keys):
    state, served = _organization(tmp_path, mods)
    hub, data = Hub(state), made("5", "siren")
    held = _package(data)
    out = _add(hub, data)
    [event] = _events(hub, "module.added", "siren")
    said = {"module": "siren", "version": "5", "files": held.digest, "package": held.sha256,
            "publisher": {"id": "acme", "name": "Acme Software", "key": keys["acme"].id}}
    assert event["actor"] == "lee" and event["data"] == said and out == {**said, "restored": False}
    for h in (hub, served):   # one that was open all along sees it too, and neither runs any of it
        assert h.waiting_package("siren") == {**said, "seq": event["seq"], "by": "lee", "at": event["at"]}
        offered = h.offered_module("siren")
        assert (offered.version, offered.origin) == ("5", "package") and "siren" in h.modules_here()
        assert h.module_status("siren")["state"] == "available" and _says(h, "siren") is None
        assert "siren" not in h.installed_modules() and h.module_read("siren").version == "5"
        assert _words(h, "siren") == "version 5, added by Lee Fraser, signed by Acme Software, waits for review"
        assert h.modules_waiting() == {"siren": _words(h, "siren")}
    with pytest.raises(Denied, match="has not been reviewed"):
        hub.install_module(M(hub, "kai"), "siren")
    hub.approve_module_code(M(hub, "lee"), "siren")
    assert _words(hub, "siren").endswith("waits to be put in force")
    with pytest.raises(Denied, match="another policy owner|second policy owner"):
        hub.install_module(M(hub, "lee"), "siren")   # who reviewed it does not install it too
    hub.install_module(M(hub, "kai"), "siren")
    assert _says(hub, "siren") == _says(Hub(state), "siren") == "version 5"
    assert served.sync_modules() and _says(served, "siren") == "version 5"
    [event] = _events(hub, "module.installed", "siren")
    assert {k: event["data"][k] for k in ("files", "publisher", "package")} == {k: said[k] for k in ("files", "publisher", "package")}
    assert hub.waiting_package("siren") is None and hub.offered_module("siren") is None
    assert not hub.module_other_version("siren")["waits"] and hub.modules_waiting() == {}
    assert _copies(hub, "siren") == {held.digest}
    assert hub.track.verify()["ok"]


def test_a_package_comes_before_what_came_with_nova_until_it_is_dropped(tmp_path, mods, made):
    state, hub = _organization(tmp_path, mods)
    first = _digest(mods)
    _pump(mods, "4")
    _add(hub, made("3"))
    assert (hub.offered_module("pump").version, hub.offered_module("pump").origin) == ("3", "package")
    assert _words(hub) == ("version 3, added by Lee Fraser, signed by Acme Software, waits for review; version 1, in force, goes "
                           "on running until then; this Nova came with version 4, offered once this one is dropped or in force")
    hub.drop_module_package(M(hub, "kai"), "pump")   # any policy owner, not only who added it
    [event] = _events(hub, "module.dropped")
    assert event["actor"] == "kai" and event["data"]["version"] == "3" and event["data"]["files"] == _package(made("3")).digest
    assert hub.waiting_package("pump") is None and _copies(hub) == {first}
    assert (hub.offered_module("pump").version, hub.offered_module("pump").origin) == ("4", "nova")
    with pytest.raises(Invalid, match="no package of the module pump waits"):
        hub.drop_module_package(M(hub, "kai"), "pump")
    _add(hub, made("3"))   # dropped is not refused for ever
    _put_in(hub, "pump")
    assert _says(hub) == "version 3" == _says(Hub(state)) and hub.offered_module("pump").version == "4"
    assert _copies(hub) == {first, _package(made("3")).digest}   # the one in force and the one before
    [event] = _events(hub, "module.upgraded")
    assert event["data"]["publisher"]["id"] == "acme" and event["data"]["package"] == _package(made("3")).sha256


def test_a_review_counts_for_the_files_that_were_reviewed_and_no_others(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    first = _digest(mods)
    _add(hub, made("2"))
    hub.approve_module_code(M(hub, "lee"), "pump")
    other = made("2", says="something else")   # two files of one version may wait one after the other
    _add(hub, other)
    assert hub.waiting_package("pump")["files"] == _package(other).digest
    assert _copies(hub) == {first, _package(other).digest}   # what was replaced leaves nothing behind
    with pytest.raises(Denied, match="has not been reviewed"):
        hub.upgrade_module(M(hub, "kai"), "pump")
    assert _says(hub) == "version 1" and _words(hub).startswith("version 2, added by Lee Fraser") and "waits for review" in _words(hub)
    _put_in(hub, "pump")
    assert _says(hub) == "something else"


def test_what_a_page_showed_is_what_is_signed_for(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("2"))
    seen = hub.module_looked_at("pump").digest
    _add(hub, made("3"))
    with pytest.raises(Invalid, match="changed since you opened the page: it is version 3 now"):
        hub.approve_module_code(M(hub, "lee"), "pump", seen)
    assert not [e for e in _events(hub, "module.code_approved") if e["data"]["version"] != "1"]
    now = hub.module_looked_at("pump").digest
    hub.approve_module_code(M(hub, "lee"), "pump", now)
    with pytest.raises(Invalid, match="changed since you opened the page"):
        hub.upgrade_module(M(hub, "kai"), "pump", seen=seen)
    hub.upgrade_module(M(hub, "kai"), "pump", seen=now)
    assert _says(hub) == "version 3"
    _add(hub, made("1", "siren"))
    with pytest.raises(Invalid, match="changed since you opened the page"):
        hub.install_module(M(hub, "kai"), "siren", seen=now)


def test_an_older_version_may_be_added_and_is_said_to_be_older(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    _pump(mods, "7")
    _put_in(hub, "pump")
    _add(hub, made("6"))
    assert _words(hub) == ("version 6, added by Lee Fraser, signed by Acme Software, is older than the one in force and waits for "
                           "review; version 7, in force, goes on running until then")
    assert hub.module_other_version("pump")["older"]
    _put_in(hub, "pump")
    assert _says(hub) == "version 6" and hub.module_version("pump") == "6"
    _add(hub, made("8"))
    assert not hub.module_other_version("pump")["older"] and "older" not in _words(hub)


# ------------------------------------------------------------------------------------------- what is not taken
def test_what_there_is_nothing_to_do_with_is_refused_in_words(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    data = made("2")
    _add(hub, data)
    before = _state(hub)
    with pytest.raises(Invalid, match="waits here already, added by Lee Fraser"):
        _add(hub, data, "kai")
    _put_in(hub, "pump")
    now = _state(hub)
    with pytest.raises(Invalid, match="version 2 of the pump module is in force already, with these very files"):
        _add(hub, data)
    with pytest.raises(Invalid, match="version 2 of the pump module is in force already, and the package holds other files"):
        _add(hub, made("2", says="something else"))
    assert _state(hub) == now != before and hub.waiting_package("pump") is None


def _damaged(data):
    return data[:len(data) // 2]


def _another_file_in(data):
    """A file of the package changed after it was signed."""
    body, signature, files = mp._unzip(data)
    return mp._zip(body, signature, [(p, d + b"\n# more\n" if p == "pack.py" else d) for p, d in files])


def _signed(keys, files: dict, **more) -> bytes:
    """A package of pump written past the checks of ``build``, signed by Acme Software."""
    doc = json.loads(files["module.json"])
    doc["module"].update(more)
    files = {**files, "module.json": json.dumps(doc).encode()}
    return package(keys["acme"], sorted(files.items()), **{k: doc["module"].get(k, []) for k in (
        "name", "version", "requires_core", "requires", "libraries")}, module="pump")


@pytest.mark.parametrize("wrong, words", [
    (lambda made, keys: mp._zip(*(lambda b, s, f: (b, None, f))(*mp._unzip(made("2")))), "not signed"),
    (lambda made, keys: _damaged(made("2")), "damaged|not a module"),
    (lambda made, keys: _another_file_in(made("2")), "not the ones|changed|digest"),
    (lambda made, keys: made("2", key="stranger"), "key"),
    (lambda made, keys: b"P" * (mp.MAX_PACKAGE + 1), "MB|large"),
    (lambda made, keys: b"", "."),
    (lambda made, keys: _signed(keys, dict(_package(made("2")).files), requires_core="99.0"), "99.0"),
    (lambda made, keys: made("2", libraries=["no_such_library_here"]), "no_such_library_here"),
], ids=["unsigned", "damaged", "changed after it was signed", "a stranger's key", "too large", "empty", "for a newer Nova",
        "a library is missing"])
def test_a_file_this_nova_does_not_take_changes_nothing(tmp_path, mods, made, keys, wrong, words):
    _, hub = _organization(tmp_path, mods)
    before, data = _state(hub), wrong(made, keys)
    with pytest.raises(Invalid, match=words):
        _add(hub, data)
    assert _state(hub) == before and hub.waiting_package("pump") is None and hub.offered_module("pump") is None


def test_a_signed_module_whose_definitions_do_not_read_is_not_taken(tmp_path, mods, made, keys):
    _, hub = _organization(tmp_path, mods)
    data = _signed(keys, {**dict(_package(made("2")).files), "types/Pump.json": b"{"})
    assert mp.read(data).folder == "pump"   # it is what Acme Software signed all the same
    before = _state(hub)
    with pytest.raises(Invalid, match="the pump module in the package does not read, so it is not taken"):
        _add(hub, data)
    assert _state(hub) == before


def test_only_a_person_who_is_a_policy_owner_adds_or_drops(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    data, lee = made("2"), M(hub, "lee")
    hub.add_member(lee, {"id": "helper", "kind": "agent", "name": "Helper", "sponsor": "kai", "groups": ["kit-lead"]})
    before = _state(hub)
    refused = {"wren": "may not", "dale": "may not", "helper": "by a person, never an agent", "kit-portal": "by a person, never an agent"}
    for who, words in refused.items():
        with pytest.raises(Denied, match=words):
            _add(hub, data, who)
        with pytest.raises(Denied, match=words):
            _add(hub, b"not a module", who)   # nor are they told what is wrong with a file
    assert _state(hub) == before
    _add(hub, data)
    for who, words in refused.items():
        with pytest.raises(Denied, match=words):
            hub.drop_module_package(M(hub, who), "pump")
    assert hub.waiting_package("pump")


def test_a_module_does_not_take_the_id_of_a_connector_or_of_the_overlay(tmp_path, mods, made, monkeypatch):
    state, hub = _organization(tmp_path, mods)
    before = _state(hub)
    for mid in ("harbour", "marina"):   # the overlay's folder and the organization's id
        with pytest.raises(Invalid, match=f"{mid} is the id of the organization's own overlay"):
            _add(hub, made("1", mid))
    hub.db.set_setting("connectors", ["beacon"])
    with pytest.raises(Invalid, match="beacon is the id of a connector here"):
        _add(hub, made("1", "beacon"))
    assert _state(hub) == before
    hub.db.set_setting("connectors", [])
    _add(hub, made("1", "beacon"))
    hub.approve_module_code(M(hub, "lee"), "beacon")
    hub.connector_problems["beacon"] = "attached since, and not running"
    with pytest.raises(Invalid, match="beacon is the id of a connector here"):
        hub.install_module(M(hub, "kai"), "beacon")
    assert "beacon" not in hub.installed_modules()


# ------------------------------------------------------------------------------------------- only the track says that one waits
def test_a_copy_or_a_setting_without_a_sealed_event_makes_nothing_wait(tmp_path, mods, made):
    state, hub = _organization(tmp_path, mods)
    held = _package(made("9"))
    module_store.keep(hub.db, "pump", held.files, "9", "lee",
                      {"manifest": held.manifest_bytes, "signature": held.signature_bytes, "sha256": held.sha256})
    hub.db.set_setting("module_added:pump", {"files": held.digest, "version": "9"})
    _add(hub, made("2"))
    [event] = _events(hub, "module.added")
    hub.drop_module_package(M(hub, "lee"), "pump")
    hub.db.events.insert({**event, "_id": event["seq"] + 1000, "seq": event["seq"] + 1000, "hash": "forged",
                          "data": {**event["data"], "files": held.digest, "version": "9"}})   # its seal is another's
    for h in (hub, Hub(state)):
        assert h.waiting_package("pump") is None and h.offered_module("pump") is None and h.module_other_version("pump") is None
        assert h.packages_waiting() == [] and _says(h) == "version 1"


@pytest.mark.parametrize("wrong", [{"version": None}, {"files": {"$gt": ""}}, {"package": 5}, {"publisher": "acme"},
                                   {"publisher": {"id": "acme", "name": "Acme Software"}}])
def test_an_event_that_does_not_say_all_of_a_package_makes_nothing_wait(tmp_path, mods, made, wrong):
    """As a seed's track may: whoever made the seed wrote it."""
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("2"))
    said = {**_events(hub, "module.added")[0]["data"]}
    hub.track.append(M(hub, "lee"), "module.added", "module:pump", data={**said, **wrong})
    assert hub.waiting_package("pump") is None and hub.packages_waiting() == [] and hub.modules_waiting() == {}
    assert hub.offered_module("pump") is None and hub.module_other_version("pump") is None


def test_an_event_whose_files_are_gone_or_damaged_offers_nothing_and_says_so(tmp_path, mods, made):
    state, hub = _organization(tmp_path, mods)
    data = made("3")
    _add(hub, data)
    _add(hub, made("5", "siren"))
    [doc] = hub.db[module_store.COLLECTION].find({"_id": f"pump@{_package(data).digest}"})
    bad = {**doc, "files": [{**f, "data": f["data"] + b" "} for f in doc["files"]]}
    hub.db[module_store.COLLECTION].replace(bad)
    hub.db[module_store.COLLECTION].delete({"module": "siren"})
    hub = Hub(state)
    for mid in ("pump", "siren"):
        assert hub.offered_module(mid) is None and hub.waiting_package(mid)
        other = hub.module_other_version(mid)
        assert not other["waits"] and "is not offered, for" in other["words"] and "drop it, or add the package again" in other["words"]
    assert hub.modules_waiting() == {} and _says(hub) == "version 1"
    with pytest.raises(Invalid):
        hub.approve_module_code(M(hub, "lee"), "siren")
    _pump(mods, "4")   # what came with Nova is offered meanwhile, never the damaged files
    assert (hub.offered_module("pump").version, hub.offered_module("pump").origin) == ("4", "nova")
    assert "version 4 came with this Nova and waits for review" in _words(hub)
    _add(hub, data)    # the same package again puts it right
    assert hub.offered_module("pump").version == "3" and hub.module_other_version("pump")["waits"]
    hub.drop_module_package(M(hub, "lee"), "siren")
    assert hub.modules_here() == ["kit", "pump", "spaces"]


def test_a_package_that_an_updated_nova_does_not_take_any_more_is_said_and_not_offered(tmp_path, mods, made, monkeypatch):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "1", requires_core="1.9")   # (the same version; the one in force says 1.1)
    _add(hub, made("2", requires_core="1.8"))
    assert hub.module_other_version("pump")["waits"]
    monkeypatch.setattr(contract, "OLDEST_MODULE", "1.9")
    hub = Hub(state)
    assert hub.offered_module("pump").origin == "nova"
    assert "version 2, added by Lee Fraser, signed by Acme Software, is not offered, for the module pump" in _words(hub)
    hub.drop_module_package(M(hub, "lee"), "pump")


def test_a_package_whose_key_is_not_trusted_any_more_is_not_offered(tmp_path, mods, made, monkeypatch, keys):
    state, hub = _organization(tmp_path, mods)
    data = made("2")
    _add(hub, data)
    hub.approve_module_code(M(hub, "lee"), "pump")
    seen = packmod.load_module(str(hub.offered_module("pump").folder), run_code=False).digest
    here = tmp_path / "publishers.json"
    trusted = here.read_text()
    here.write_text(json.dumps(listing(keys["maple"], pid="maple", name="Maple Tools")))   # acme's key is taken off the list
    assert hub.offered_module("pump") is None and not hub.modules_waiting()
    assert ("version 2, added by Lee Fraser, signed by Acme Software, is not offered, for the package is signed with a key this "
            "Nova does not trust") in _words(hub)
    with pytest.raises(Invalid, match="changed since you opened the page"):
        hub.upgrade_module(M(hub, "kai"), "pump", seen=seen)
    assert _says(Hub(state)) == "version 1"
    here.write_text(trusted)
    hub.upgrade_module(M(hub, "kai"), "pump")
    here.write_text(json.dumps(listing(keys["maple"], pid="maple", name="Maple Tools")))
    assert _says(Hub(state)) == "version 2"   # what two people put in force goes on running


def test_a_package_that_waits_goes_on_waiting_in_a_pinned_seed_and_is_said_to_be_gone_in_another(
        tmp_path, mods, made, monkeypatch, capsys):
    pytest.importorskip("h5py")
    state, hub = _organization(tmp_path, mods)
    data = made("2")
    _add(hub, data)
    seed = _seed(tmp_path, state)
    loaded = _loaded(tmp_path, monkeypatch, seed, "--sha256", seedmod.pin_of(seed))
    assert loaded.offered_module("pump").origin == "package" and "version 2, added by Lee Fraser" in capsys.readouterr().out
    loaded.approve_module_code(M(loaded, "lee"), "pump")
    loaded.upgrade_module(M(loaded, "kai"), "pump")
    assert _says(loaded) == "version 2"
    shutil.rmtree(tmp_path / "loaded")
    loaded = _loaded(tmp_path, monkeypatch, seed)   # not pinned: only the copies in force that were let in stay
    assert _copies(loaded) == {_digest(mods)} and _says(loaded) == "version 1"
    assert loaded.offered_module("pump") is None and "is not offered, for" in _words(loaded)
    assert "drop it, or add the package again" in capsys.readouterr().out
    _add(loaded, data)
    assert loaded.offered_module("pump").version == "2"
    loaded.drop_module_package(M(loaded, "lee"), "pump")
    assert loaded.waiting_package("pump") is None and loaded.track.verify()["ok"]


def test_a_seed_runs_a_module_that_was_added_as_a_package_by_its_signature(tmp_path, mods, made, monkeypatch):
    pytest.importorskip("h5py")
    state, hub = _organization(tmp_path, mods)
    _add(hub, made("7", "siren"))   # one that comes with no Nova
    hub.approve_module_code(M(hub, "lee"), "siren")
    hub.install_module(M(hub, "kai"), "siren")
    seed = _seed(tmp_path, state)
    loaded = _loaded(tmp_path, monkeypatch, seed)   # not pinned
    assert _says(loaded, "siren") == "version 7" and not loaded.module_problems
    said = loaded.db.events.find_one({"action": "seed.loaded"}, sort=[("seq", -1)])["data"]["copies"]["siren"]
    assert said["by"] == "signature" and said["publisher"] == "acme"


def test_a_shipped_module_that_does_not_read_stops_no_page_from_saying_so(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    (mods / "pump" / "module.json").write_text("{")
    assert hub.module_other_publisher("pump") is None and "is not offered" in _words(hub)
    _add(hub, made("2"))   # and what is added comes before it all the same
    assert hub.module_other_version("pump")["waits"] and "Nova's own" in hub.module_other_publisher("pump")


def test_the_files_in_force_put_a_lost_copy_back(tmp_path, mods, made):
    """What is in force was reviewed: added again while its copy is lost, it runs again, and nothing waits."""
    state, hub = _organization(tmp_path, mods)
    data = made("2")
    _add(hub, data)
    _put_in(hub, "pump")
    shutil.rmtree(mods / "pump")
    lose_copies(hub, "pump")
    hub, served = Hub(state), Hub(state)
    for h in (hub, served):
        _stopped(h)
    assert "add its package again on the Modules page" in hub.module_status("pump")["next"]
    out = _add(hub, data)
    assert out["restored"] and hub.waiting_package("pump") is None and not _events(hub, "module.added")[1:]
    assert _says(hub) == _says(Hub(state)) == "version 2" and hub.module_status("pump")["state"] == "running"
    assert served.sync_modules() and _says(served) == "version 2"   # another process, open all along, tries again


# ------------------------------------------------------------------------------------------- two at once
@pytest.mark.parametrize("same", [True, False], ids=["the same file", "two files"])
def test_two_people_add_at_once(tmp_path, mods, made, same):
    state, hub = _organization(tmp_path, mods)
    first = _digest(mods)
    datas = {"lee": made("2"), "kai": made("2") if same else made("3")}
    hubs = {who: Hub(state) for who in datas}
    start, got = threading.Barrier(2), {}

    def add(who):
        start.wait(60)
        try:
            got[who] = _add(hubs[who], datas[who], who)["files"]
        except Invalid as exc:
            got[who] = str(exc)
    threads = [threading.Thread(target=add, args=(who,)) for who in datas]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert set(got) == {"lee", "kai"}
    events = _events(hub, "module.added")
    last = max(events, key=lambda e: e["seq"])["data"]["files"]
    if same:
        assert len(events) == 1 and sorted(w.startswith("this package") for w in got.values()) == [False, True]
    else:
        assert len(events) == 2 and got == {who: _package(d).digest for who, d in datas.items()}
    assert _copies(hub) == {first, last} and hub.waiting_package("pump")["files"] == last
    assert hub.offered_module("pump") and hub.track.verify()["ok"]


@pytest.mark.parametrize("meanwhile", ["dropped", "replaced"])
def test_a_package_is_not_dropped_or_replaced_while_it_is_put_in_force(tmp_path, mods, made, monkeypatch, meanwhile):
    """An upgrade is one change from the reading of the package to its end (#639): whoever drops it or adds another meanwhile waits
    until it is made, and is then answered by what is in force. Undo: ``one_step`` calls the change itself."""
    state, hub = _organization(tmp_path, mods)
    _add(hub, made("2"))
    hub.approve_module_code(M(hub, "lee"), "pump")
    other, third, read, lease = Hub(state), made("3"), Hub._module_target, Store._take_lease
    asks, said = threading.Event(), []

    def change():
        try:
            other.drop_module_package(M(other, "lee"), "pump") if meanwhile == "dropped" else _add(other, third)
            said.append("done")
        except Invalid as exc:
            said.append(str(exc))
    thread = threading.Thread(target=change)

    def leased(self):
        if self is other.db:
            asks.set()
        return lease(self)

    def target(self, mid):
        out = read(self, mid)
        if self is hub and thread.ident is None:
            thread.start()
            assert asks.wait(60)
        return out
    monkeypatch.setattr(Store, "_take_lease", leased)
    monkeypatch.setattr(Hub, "_module_target", target)
    hub.upgrade_module(M(hub, "kai"), "pump")
    thread.join(60)
    assert said == ["no package of the module pump waits here" if meanwhile == "dropped" else "done"]
    acts = {"action": {"$in": ["module.added", "module.upgraded", "module.dropped"]}}
    assert [e["action"] for e in hub.db.events.find(acts, sort=[("seq", 1)])] == [
        "module.added", "module.upgraded", *(["module.added"] if meanwhile == "replaced" else [])]
    assert _says(hub) == _says(Hub(state)) == "version 2" and hub.module_version("pump") == "2"
    assert (hub.waiting_package("pump") or {}).get("version") == (None if meanwhile == "dropped" else "3") and hub.track.verify()["ok"]


# ------------------------------------------------------------------------------------------- what is kept
def test_the_signature_is_kept_beside_the_files(tmp_path, mods, made, keys):
    _, hub = _organization(tmp_path, mods)
    data = made("2")
    _add(hub, data)
    held = _package(data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = {"manifest": z.read("manifest.json"), "signature": z.read("signature.json"), "sha256": held.sha256}

    def kept(digest):
        [doc] = hub.db[module_store.COLLECTION].find({"_id": f"pump@{digest}"})
        got = doc.get("package")
        return got and {k: v if isinstance(v, str) else bytes(v) for k, v in got.items()}
    assert kept(held.digest) == parts
    assert mp.read_kept(kept(held.digest), held.files).publisher.id == "acme"   # and can be checked again
    _put_in(hub, "pump")
    assert kept(held.digest) == parts   # put in force, it stays
    hub.upgrade_module(M(hub, "kai"), "pump")   # and put in again it is still a package's
    assert _events(hub, "module.upgraded")[-1]["data"]["publisher"]["id"] == "acme" and kept(held.digest) == parts


def test_files_kept_already_without_their_signature_are_written_again_with_it(tmp_path, mods, keys):
    _, hub = _organization(tmp_path, mods)
    first, data = _digest(mods), mp.build(mods / "pump", key=keys["acme"].file, publisher="acme")[1]   # what came with Nova, as a file
    _pump(mods, "2")
    _put_in(hub, "pump")
    find = lambda: hub.db[module_store.COLLECTION].find_one({"_id": f"pump@{first}"})
    assert "package" not in find()   # the version before the one in force
    _add(hub, data)
    assert find()["package"]["sha256"] == _package(data).sha256
    hub.drop_module_package(M(hub, "lee"), "pump")
    assert find()   # it is still the one before: dropping the package does not take it


def test_a_removal_keeps_the_package_that_waits_and_nothing_else(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("2"))
    _put_in(hub, "pump")
    _add(hub, made("3"))
    assert len(_copies(hub)) == 3
    remove_module(hub, M(hub, "lee"), "pump")
    assert _copies(hub) == {_package(made("3")).digest} and hub.offered_module("pump").version == "3"
    assert _words(hub).startswith("version 3, added by") and "in force" not in _words(hub)
    hub.drop_module_package(M(hub, "lee"), "pump")
    assert _copies(hub) == set() and hub.offered_module("pump").origin == "nova"


# ------------------------------------------------------------------------------------------- who made it
def test_another_publisher_than_the_one_in_force_is_said(tmp_path, mods, made, monkeypatch):
    _, hub = _organization(tmp_path, mods)
    assert hub.module_other_publisher("pump") is None
    _pump(mods, "2")
    assert hub.module_other_publisher("pump") is None   # Nova's own, over Nova's own
    _add(hub, made("3"))
    assert hub.module_other_publisher("pump") == ("another publisher made this version: it is signed by Acme Software (acme), and "
                                                  "version 1, in force, is Nova's own (nova)")
    _put_in(hub, "pump")
    _add(hub, made("4"))
    assert hub.module_other_publisher("pump") is None
    _add(hub, made("4", by="maple", says="something else"))
    assert hub.module_other_publisher("pump") == ("another publisher made this version: it is signed by Maple Tools (maple), and "
                                                  "version 3, in force, is signed by Acme Software (acme)")
    hub.drop_module_package(M(hub, "lee"), "pump")
    _pump(mods, "5")
    assert hub.module_other_publisher("pump") == ("another publisher made this version: it is Nova's own (nova), and version 3, in "
                                                  "force, is signed by Acme Software (acme)")
    _add(hub, made("1", "siren"))
    assert hub.module_other_publisher("siren") is None   # nothing to compare it with
    _pump(mods, "1", "siren")
    assert "the one that came with this Nova is Nova's own (nova)" in hub.module_other_publisher("siren")


def test_a_package_of_the_nova_project_is_novas_own(tmp_path, mods, made, keys, monkeypatch):
    _, hub = _organization(tmp_path, mods)
    monkeypatch.setattr(mp, "publishers", lambda: mp.trusted(listing(keys["acme"], pid="nova", name="The Nova project"), "a list"))
    _add(hub, made("2", by="nova", key="acme"))
    assert hub.module_other_publisher("pump") is None and "signed by The Nova project" in _words(hub)


# ------------------------------------------------------------------------------------------- what it needs
def test_a_module_whose_library_is_not_here_is_not_put_in_and_does_not_run(tmp_path, mods, made, monkeypatch):
    state, hub = _organization(tmp_path, mods)
    _pump(mods, "2", libraries=["no_such_library_here", "json"])
    hub.approve_module_code(M(hub, "lee"), "pump")
    words = "the module pump needs no_such_library_here, which this Nova does not have: ask whoever runs Nova for an image with it"
    with pytest.raises(Invalid, match=words):
        hub.upgrade_module(M(hub, "kai"), "pump")
    _pump(mods, "1", "siren", libraries=["no_such_library_here"])
    hub.approve_module_code(M(hub, "lee"), "siren")
    with pytest.raises(Invalid, match="the module siren needs no_such_library_here"):
        hub.install_module(M(hub, "kai"), "siren")
    assert _says(hub) == "version 1" and hub.installed_modules() == ["spaces", "kit", "pump"]
    have = mp.missing_libraries
    monkeypatch.setattr(mp, "missing_libraries", lambda names: [n for n in have(names) if n != "no_such_library_here"])
    hub.upgrade_module(M(hub, "kai"), "pump")   # on an image that has it
    assert _says(hub) == "version 2"
    monkeypatch.setattr(mp, "missing_libraries", have)   # and then on one without
    stopped = Hub(state)
    assert _stopped(stopped) == words and stopped.module_status("pump")["next"] == "it runs again by itself on that image"
    monkeypatch.setattr(mp, "missing_libraries", lambda names: [])
    assert _says(Hub(state)) == "version 2"


def test_an_overlay_that_names_a_module_that_waits_says_to_install_it_first(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("5", "siren"))
    d = _overlay(tmp_path)
    doc = json.loads((d / "pack.json").read_text())
    doc["organization"].update(requires=["kit", "siren"], version="2")
    (d / "pack.json").write_text(json.dumps(doc))
    words = "siren, which is not installed here, and a package of it waits: review and install it first, then the overlay"
    with pytest.raises(Invalid, match=words):
        hub.overlay_for_review(str(d))
    _put_in(hub, "siren")
    assert hub.overlay_for_review(str(d)).pack.organization["requires"] == ["kit", "siren"]


def _listing(tmp_path, version, **organization) -> str:
    """The overlay at ``version``, whose access lists say who may do what with siren's records."""
    d = _overlay(tmp_path)
    doc = json.loads((d / "pack.json").read_text())
    doc["version"] = version
    doc["organization"].update(organization)
    doc["access"]["schemes"]["siren-data"] = {a: ["kit-lead"] for a in ("view", "create", "edit", "delete", "move")}
    (d / "pack.json").write_text(json.dumps(doc))
    return str(d)


def _put_overlay_in(hub, d):
    hub.review_pack(M(hub, "lee"), d)
    hub.upgrade_pack(M(hub, "kai"))


def test_an_overlay_lists_the_groups_of_a_module_that_waits_and_names_it_once_it_is_installed(tmp_path, mods, made, monkeypatch):
    """What a module's workflows need of the organization is in force before it is installed: its groups' lists."""
    state, hub = _organization(tmp_path, mods)
    d = _listing(tmp_path, "2")
    with pytest.raises(ValueError, match="there is no scheme 'siren-data'"):
        hub.review_pack(M(hub, "lee"), d)
    _add(hub, made("5", "siren"))
    _put_overlay_in(hub, d)
    warned = "The access lists name the scheme siren-data, which no module installed here has."
    hub.drop_module_package(M(hub, "lee"), "siren")   # what is in force opens and runs all the same
    hub = Hub(state)
    assert hub.pack_problem is None and hub.pack.version == "2" and warned in hub.access_warnings()
    pytest.importorskip("h5py")
    loaded = _loaded(tmp_path, monkeypatch, _seed(tmp_path, state))   # and so it does from a seed
    assert loaded.pack_problem is None and loaded.pack.version == "2"
    monkeypatch.setenv("NOVA_DATABASE_NAME", hub.db.name)
    _add(hub, made("5", "siren"))
    _put_in(hub, "siren")
    assert warned not in hub.access_warnings() and _says(hub, "siren") == "version 5"
    creates = SCHEME_RELATIONS["create"]   # the lists that came first hold
    assert hub.can(M(hub, "lee"), creates, "scheme:siren-data") and not hub.can(M(hub, "dale"), creates, "scheme:siren-data")
    _put_overlay_in(hub, _listing(tmp_path, "3", requires=["kit", "siren"]))
    assert Hub(state).pack.version == "3"


def test_an_overlay_that_names_a_module_nobody_has_says_to_add_its_file(tmp_path, mods):
    _, hub = _organization(tmp_path, mods)
    with pytest.raises(Invalid, match="builds on siren, which is not installed here and did not come with this Nova: add its module file"):
        hub.review_pack(M(hub, "lee"), _listing(tmp_path, "2", requires=["kit", "siren"]))


# ------------------------------------------------------------------------------------------- what waits for a second person
def test_who_was_told_of_a_review_is_not_asked_for_a_package_that_was_replaced(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    asked = lambda: [w for w in hub.waiting_approvals(M(hub, "kai")) if "pump" in json.dumps(w, default=str)]
    _add(hub, made("2"))
    assert not asked()
    hub.approve_module_code(M(hub, "lee"), "pump")
    assert len(asked()) == 1
    _add(hub, made("3"))
    assert not asked()   # what was reviewed is not what waits
    hub.approve_module_code(M(hub, "lee"), "pump")
    assert len(asked()) == 1
    hub.drop_module_package(M(hub, "lee"), "pump")
    assert not asked()


def test_an_overlay_that_hands_over_to_a_module_asks_for_its_package_to_be_settled_first(tmp_path, monkeypatch, keys, trust):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    root = tmp_path / "desks"
    root.mkdir()
    monkeypatch.setattr(packmod, "MODULES_DIR", root)
    handing.module(root, "rooms", {"schemes": [{"id": "rooms", "name": "Rooms", "record_types": ["Room"]}]}, types=[handing.ROOM])
    d = handing.overlay(tmp_path, 1, handing.OLD, ["rooms"])
    hub = Hub(tmp_path / "north", pack=str(d))
    hub.install(str(d))
    handing.the_desk(root)
    doc = json.loads((root / "desk" / "module.json").read_text())
    newer = tmp_path / "newer" / "desk"
    shutil.copytree(root / "desk", newer)
    (newer / "module.json").write_text(json.dumps({**doc, "module": {**doc["module"], "version": "2"}}))
    _add(hub, mp.build(newer, key=keys["acme"].file, publisher="acme")[1])
    hub.approve_module_code(M(hub, "kai"), "desk")
    d = handing.overlay(tmp_path, 2, handing.NEW, ["rooms", "desk"], hand_over=handing.HAND_OVER)
    hub.review_pack(M(hub, "kai"), str(d))
    with pytest.raises(Invalid, match="hands definitions to the desk module, and a package of it waits here: install the package"):
        hub.upgrade_pack(M(hub, "lee"))
    hub.drop_module_package(M(hub, "lee"), "desk")
    hub.approve_module_code(M(hub, "kai"), "desk")
    hub.upgrade_pack(M(hub, "lee"))
    assert "desk" in hub.installed_modules() and hub.module_version("desk") == "1"


# ------------------------------------------------------------------------------------------- the command line
def _run(state, capsys, *command) -> str:
    cli.main(["--state", str(state), *command])
    return capsys.readouterr().out


def test_the_command_line_adds_a_module_says_what_is_next_and_drops_it(tmp_path, mods, made, capsys, monkeypatch, keys):
    state, hub = _organization(tmp_path, mods)
    hub.db.set_setting("overlay", str(_overlay(tmp_path)))   # as `nova init` sets it
    data, file = made("5", "siren"), tmp_path / "siren-5.nova-module"
    file.write_bytes(data)
    said = _run(state, capsys, "module", "add", str(file), "--as", "lee")
    words = "version 5, added by Lee Fraser, signed by Acme Software, waits for review"
    for line in ("module     Siren (siren)", "version    5", f"sha256     {_package(data).sha256}",
                 f"signed by  Acme Software (acme), key {keys['acme'].id}", "nothing of it runs yet", words,
                 "nova module review siren --as <them>", "nova module install siren --as <them>", "nova module drop siren --as"):
        assert line in said, line
    monkeypatch.setattr("nova.web.server.serve", lambda hub, *a, **k: None)
    for loop in ("start_clock", "start_job_loop"):
        monkeypatch.setattr(cli, loop, lambda *a, **k: None)
    for command, line in ((["module", "list"], "available  Siren 5: Pumps."), (["overlay", "status"], "module siren: not installed"),
                          (["module", "plan", "siren"], "needs a review by a policy owner"),
                          (["serve", "--dev"], f"the siren module: {words}")):
        said = _run(state, capsys, *command)
        assert words in said and line in said, command
    assert "dropped version 5 of siren" in _run(state, capsys, "module", "drop", "siren", "--as", "kai")
    assert "siren" not in _run(state, capsys, "module", "list")
    for path, says in ((file, None), (tmp_path / "nothing", "cannot be read")):
        with pytest.raises(SystemExit) as got:
            cli.main(["--state", str(state), "module", "add", str(path), "--as", "wren"])   # no policy owner
        assert got.value.code and (says is None or says in str(got.value.code))
    file.write_bytes(b"not a module")
    with pytest.raises(SystemExit, match="This Nova does not take it: the file is not a module package"):
        cli.main(["--state", str(state), "module", "add", str(file), "--as", "lee"])
    assert Hub(state).waiting_package("siren") is None and len(_events(hub, "module.added", "siren")) == 1


def test_the_command_line_says_another_publisher_made_it_before_the_review_is_signed(tmp_path, mods, made, capsys):
    state, _ = _organization(tmp_path, mods)
    file = tmp_path / "pump-2.nova-module"
    file.write_bytes(made("2"))
    words = "check who made it: another publisher made this version: it is signed by Acme Software (acme)"
    said = _run(state, capsys, "module", "add", str(file), "--as", "lee")
    assert words in said and "nova module upgrade pump --as <them>" in said
    assert words in _run(state, capsys, "module", "plan", "pump")
    said = _run(state, capsys, "module", "review", "pump", "--as", "lee")
    assert 0 <= said.index(words) < said.index("reviewed pump 2")
    assert "upgraded pump to 2" in _run(state, capsys, "module", "upgrade", "pump", "--as", "kai")
    assert _says(Hub(state)) == "version 2"
