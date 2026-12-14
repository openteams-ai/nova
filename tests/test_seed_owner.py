"""The people of a seed on a new host (``nova seed load --owner``, ``nova/seed.py`` ``link_owner``): a load keeps every
Tapas name; with an owner named, the owner's Tapas name is linked to that member and every other name is cleared."""

import os
import secrets
from pathlib import Path

import pytest

from conftest import TEST_URI, workshop_overlay
from nova import pack as packmod
from nova import seed as seedmod
from nova.hub import Hub
from nova.store import client_for
from nova.web.server import App
from test_seed import SECRET_ONE, _load_into, _run
from test_tapas_auth import ALICE, BOB, Viewer, tapas_env, tapas_id  # noqa: F401

NEW = tapas_id("new-owner", "sub-new-owner")
SAMS_HASH, JOS_HASH = "a" * 64, "b" * 64


@pytest.fixture
def people(monkeypatch, tmp_path):
    """A demo workshop whose Jo and Sam are Tapas people (ALICE, BOB), with a kept hash each, one person switched off,
    and two of the same name, saved as a seed."""
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.delenv("NOVA_TAPAS_OWNER", raising=False)
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [Path(workshop_overlay()).parent])  # where its overlay is found by name
    monkeypatch.setenv("NOVA_SECRET", SECRET_ONE)
    state, seed = tmp_path / "state-one", tmp_path / "seed"
    _run("--state", str(state), "init", "--overlay", workshop_overlay(), "--demo")
    hub = Hub(state)
    hub.db.members.set("jo", {"external_id": ALICE, "tapas_hash": JOS_HASH})
    hub.db.members.set("sam", {"external_id": BOB, "tapas_hash": SAMS_HASH})
    others = [m["id"] for m in hub.members("person") if m["id"] not in ("jo", "sam")]
    off, twin_a, twin_b = others[:3]
    hub.db.members.set(off, {"status": "disabled"})
    for mid in (twin_a, twin_b):
        hub.db.members.set(mid, {"name": "Pat Doe"})
    _run("--state", str(state), "seed", "save", str(seed))
    targets = []

    def target() -> str:
        targets.append(f"nova_test_seed_{secrets.token_hex(4)}")
        return targets[-1]
    yield {"seed": seed, "target": target, "off": off, "twins": (twin_a, twin_b),
           "people": [m["id"] for m in hub.members("person")],
           "agent": hub.members("agent")[0]["id"]}
    for name in targets:
        client_for(TEST_URI).drop_database(name)


def _names(hub) -> dict:
    return {r["id"]: (r.get("external_id"), r.get("tapas_hash"))
            for r in hub.db.members.find(fields=["id", "external_id", "tapas_hash"])
            if r.get("external_id") or r.get("tapas_hash")}


def test_without_an_owner_every_name_stays_as_it_was(people, monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)   # set for a fresh install: it alone changes nothing in a seed
    name = people["target"]()
    hub = Hub(_load_into(people, monkeypatch, tmp_path, name))
    assert _names(hub) == {"jo": (ALICE, JOS_HASH), "sam": (BOB, SAMS_HASH)}
    assert not hub.db.events.exists({"action": "member.linked_at_seed"})


def test_the_named_owner_signs_in_as_that_member_and_the_old_names_sign_no_one_in(
        people, monkeypatch, tmp_path, tapas_env, capsys):  # noqa: F811
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)
    name = people["target"]()
    state = _load_into(people, monkeypatch, tmp_path, name, extra=("--owner", "sam"))
    said = capsys.readouterr().out
    assert f"linked the Tapas name {NEW} to Sam Comeau (member sam)" in said and "1 other member(s)" in said, said
    hub = Hub(state)
    assert _names(hub) == {"sam": (NEW, None)}
    (ev,) = list(hub.db.events.find({"action": "member.linked_at_seed"}))
    assert ev["subject"] == "member:sam" and ev["data"] == {
        "tapas_id": NEW, "was": BOB, "cleared": [{"member": "jo", "tapas_id": ALICE}]}
    assert hub.verify()["ok"]
    app = App(hub)
    code, me, _ = Viewer(app, who=NEW).get("/api/me")
    assert code == 200 and '"sam"' in me, me
    for old in (ALICE, BOB):
        assert Viewer(app, who=old).get("/api/me")[0] != 200
        assert hub.member_by_tapas(old) is None


def test_the_owner_is_linked_while_the_database_is_marked_as_loading(people, monkeypatch, tmp_path):
    """So that a load stopped between the two leaves a database nothing serves."""
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)
    real, marks = seedmod.link_owner, []

    def look(hub, *args):
        marks.append(hub.db.load_mark())
        return real(hub, *args)
    monkeypatch.setattr(seedmod, "link_owner", look)
    name = people["target"]()
    _load_into(people, monkeypatch, tmp_path, name, extra=("--owner", "sam"))
    assert len(marks) == 1 and marks[0] and not client_for(TEST_URI)[name]["locks"].find_one({"_id": "seed-load"})


def test_the_picker_lists_the_seeded_people_whose_names_were_cleared(people, monkeypatch, tmp_path, tapas_env):  # noqa: F811
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)
    monkeypatch.setenv("NOVA_DEMO_PICKER", "1")
    hub = Hub(_load_into(people, monkeypatch, tmp_path, people["target"](), extra=("--owner", "sam")))
    listed = {m["id"] for m in hub.demo_people()}
    assert listed == set(people["people"]) - {"sam", people["off"]} and "jo" in listed
    code, page, _ = Viewer(App(hub), who=ALICE).get("/pick")
    assert code == 200 and "Jo Tremblay" in page and "Sam Comeau" not in page, page


def test_the_owner_may_be_named_by_name_and_a_tapas_name_by_option(people, monkeypatch, tmp_path, capsys):
    name = people["target"]()
    hub = Hub(_load_into(people, monkeypatch, tmp_path, name, extra=("--owner", "jo tremblay", "--tapas-name", NEW)))
    assert "to Jo Tremblay (member jo)" in capsys.readouterr().out
    assert _names(hub) == {"jo": (NEW, None)}


def test_a_request_and_a_pick_under_the_owners_name_do_not_stand_in_the_way(people, monkeypatch, tmp_path):
    source = client_for(TEST_URI)[os.environ["NOVA_DATABASE_NAME"]]
    source["access_requests"].insert_one({"_id": NEW, "id": NEW, "at": "2026-01-01T00:00:00Z"})
    source["demo_picks"].insert_one({"_id": NEW, "id": NEW, "member": "jo", "at": "2026-01-01T00:00:00Z"})
    seed = tmp_path / "seed-two"
    _run("--state", str(tmp_path / "state-one"), "seed", "save", str(seed))
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)
    hub = Hub(_load_into(people, monkeypatch, tmp_path, people["target"](), seed=seed, extra=("--owner", "sam")))
    assert hub.db.access_requests.get(NEW) is None and hub.db.demo_picks.get(NEW) is None


@pytest.mark.parametrize("who,words", [("nobody-here", "has no member 'nobody-here'"),
                                       ("{agent}", "is not a person"),
                                       ("{off}", "is switched off"),
                                       ("Pat Doe", "more than one member of the seed is named 'Pat Doe'")])
def test_an_owner_that_cannot_be_linked_refuses_the_load_and_leaves_the_database_empty(
        people, monkeypatch, tmp_path, who, words):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)
    name = people["target"]()
    who = who.format(**people)
    with pytest.raises(SystemExit) as why:
        _load_into(people, monkeypatch, tmp_path, name, extra=("--owner", who))
    assert words in str(why.value), why.value
    db = client_for(TEST_URI)[name]  # but ``locks``, the writer's lease, with no mark of a load left on it
    assert set(db.list_collection_names()) <= {"locks"} and not db["locks"].find_one({"_id": "seed-load"})


@pytest.mark.parametrize("owner_name,extra,words", [
    ("", ("--owner", "sam"), "set NOVA_TAPAS_OWNER"),
    ("Not A Name", ("--owner", "sam"), "is not a Tapas name"),
    ("", ("--tapas-name", NEW), "--tapas-name is for --owner")])
def test_an_owner_without_a_usable_tapas_name_is_refused_before_anything_is_written(
        people, monkeypatch, tmp_path, owner_name, extra, words):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", owner_name)
    name = people["target"]()
    with pytest.raises(SystemExit) as why:
        _load_into(people, monkeypatch, tmp_path, name, extra=extra)
    assert words in str(why.value), why.value
    assert name not in client_for(TEST_URI).list_database_names()
