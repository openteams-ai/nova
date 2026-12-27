"""The people of a seed on a new host (``nova seed load --owner``, ``nova/seed.py`` ``link_owner``): a load keeps every
Tapas name; with an owner named, the owner's Tapas name is linked to that member, every other name is cleared and every
credential the seed carried is ended."""

import json
import os
import secrets
from pathlib import Path

import pytest

from conftest import TEST_URI, M, workshop_overlay
from nova import pack as packmod
from nova import seed as seedmod
from nova.hub import Denied, Hub
from nova.store import client_for
from nova.web.server import App
from test_seed import SECRET_ONE, _load_into, _run
from test_tapas_auth import ALICE, BOB, Viewer, tapas_env, tapas_id  # noqa: F401

NEW = tapas_id("new-owner", "sub-new-owner")
CAROL = tapas_id("carol", "sub-carol")
SAMS_HASH, JOS_HASH = "a" * 64, "b" * 64
PHRASE = "maple kettle harbour violet"


@pytest.fixture
def people(monkeypatch, tmp_path):
    """A workshop whose Jo and Sam are Tapas people (ALICE, BOB), with a kept hash each, one person switched off,
    and two of the same name, saved as a seed."""
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.delenv("NOVA_TAPAS_OWNER", raising=False)
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [Path(workshop_overlay()).parent])  # where its overlay is found by name
    monkeypatch.setenv("NOVA_SECRET", SECRET_ONE)
    state, seed = tmp_path / "state-one", tmp_path / "seed"
    _run("--state", str(state), "init", "--overlay", workshop_overlay())
    hub = Hub(state)
    hub.db.members.set("jo", {"external_id": ALICE, "tapas_hash": JOS_HASH})
    hub.db.members.set("sam", {"external_id": BOB, "tapas_hash": SAMS_HASH})
    # the seed's owner is Liam, who is switched off on the old host: the load must give the relation to whoever is linked
    hub.authz.delete([("organization:main", "owner", "member:rana")])
    hub.authz.write([("organization:main", "owner", "member:liam")])
    agent = hub.members("agent")[0]
    # one of every credential: tokens (the owner's, another person's, an agent's, an MCP one), a session, a setup code,
    # a passphrase, the portal's, and a request under names that are nobody's on the new host
    tokens = {"rana": hub.issue_token(M(hub, "rana"), "rana", "cli"), "jo": hub.issue_token(M(hub, "jo"), "jo", "cli"),
              "agent": hub.issue_token(M(hub, agent["sponsor"]), agent["id"], "remote"),
              "mcp": hub.issue_token(M(hub, "sam"), "sam", "mcp", scope="mcp", servers=[], client={"name": "a client"})}
    session = hub.start_session(M(hub, "jo"))
    code = hub.issue_setup_code({"id": "cli", "kind": "installer"}, "jo")["code"]  # `nova member passphrase-link`
    hub.db.passphrases.replace({"_id": "sam", "member": "sam", "hash": "scrypt$x", "set_at": "2026-01-01T00:00:00Z"})
    hub.db.portal_sessions.insert({"_id": "s", "record": "Customer/x", "created_at": "2026-01-01T00:00:00Z",
                                   "expires_at": "2099-01-01T00:00:00Z", "revoked": 0})
    hub.db.portal_codes.insert({"_id": "c", "record": "Customer/x", "code_hash": "h",
                                "created_at": "2026-01-01T00:00:00Z", "expires_at": "2099-01-01T00:00:00Z"})
    hub.db.access_requests.insert({"_id": CAROL, "id": CAROL, "at": "2026-01-01T00:00:00Z"})
    off, twin_a, twin_b = "liam", "noor", "amara"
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
           "agent": agent["id"], "tokens": tokens, "session": session, "code": code}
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
    assert {t[2] for t in hub.authz.read(obj="organization:main", relation="owner")} == {"member:liam"}   # as carried
    # the state is restored as it was: what signed in still does
    assert hub.authenticate(people["tokens"]["jo"])["id"] == "jo" and hub.session_member(people["session"])
    assert hub.has_passphrase("sam") and hub.db.access_requests.get(CAROL)


def test_nothing_the_seed_carried_signs_anyone_in_once_an_owner_is_named(
        people, monkeypatch, tmp_path, tapas_env, capsys):  # noqa: F811
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)
    hub = Hub(_load_into(people, monkeypatch, tmp_path, people["target"](), extra=("--owner", "rana")))
    said = capsys.readouterr().out
    assert "4 tokens, 1 sessions, 1 setup codes, 1 passphrases" in said, said
    for who, token in people["tokens"].items():
        assert hub.credential(token) is None, who
    nobody = Viewer(App(hub), who=None)
    for who in ("rana", "jo", "agent"):   # a Bearer token is looked at before Tapas's headers
        code, out, _ = nobody.get("/api/me", headers={"authorization": f"Bearer {people['tokens'][who]}"})
        assert code == 401, (who, out)
    code, out, _ = nobody.post("/mcp/organization", headers={"authorization": f"Bearer {people['tokens']['mcp']}"})
    assert code == 401, out
    assert hub.session_member(people["session"]) is None
    with pytest.raises(Denied):
        hub.redeem_setup_code("jo", people["code"], PHRASE)
    for collection in ("sessions", "setup_codes", "passphrases", "portal_sessions", "portal_codes",
                       "access_requests"):
        assert hub.db[collection].count() == 0, collection
    (ev,) = list(hub.db.events.find({"action": "member.linked_at_seed"}))
    assert ev["data"]["ended"] == {"tokens": 4, "sessions": 1, "setup_codes": 1, "passphrases": 1,
                                   "portal_sessions": 1, "portal_codes": 1, "access_requests": 1}
    assert hub.verify()["ok"]


def test_linking_an_owner_moves_the_owner_relation_to_them_and_records_who_held_it(
        people, monkeypatch, tmp_path, tapas_env):  # noqa: F811
    held = lambda h: {t[2] for t in h.authz.read(obj="organization:main", relation="owner")}  # noqa: E731
    name = people["target"]()
    hub = Hub(_load_into(people, monkeypatch, tmp_path, name, extra=("--owner", "rana", "--tapas-name", NEW)))
    assert held(hub) == {"member:rana"} and hub.is_organization_owner(hub.member("rana"))
    assert not hub.is_organization_owner(hub.member("liam"))
    (ev,) = list(hub.db.events.find({"action": "member.linked_at_seed"}))
    assert ev["data"]["owner_from"] == ["liam"] and hub.verify()["ok"]


def test_the_named_owner_signs_in_as_that_member_and_the_old_names_sign_no_one_in(
        people, monkeypatch, tmp_path, tapas_env, capsys):  # noqa: F811
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)
    name = people["target"]()
    state = _load_into(people, monkeypatch, tmp_path, name, extra=("--owner", "rana"))
    said = capsys.readouterr().out
    assert f"linked the Tapas name {NEW} to Rana Haddad (member rana)" in said and "2 other member(s)" in said, said
    hub = Hub(state)
    assert _names(hub) == {"rana": (NEW, None)}
    (ev,) = list(hub.db.events.find({"action": "member.linked_at_seed"}))
    assert ev["subject"] == "member:rana" and {k: v for k, v in ev["data"].items() if k != "ended"} == {
        "tapas_id": NEW, "was": None,
        "cleared": [{"member": "jo", "tapas_id": ALICE}, {"member": "sam", "tapas_id": BOB}], "owner_from": ["liam"]}
    assert hub.verify()["ok"]
    app = App(hub)
    code, me, _ = Viewer(app, who=NEW).get("/api/me")
    assert code == 200 and '"rana"' in me, me
    for old in (ALICE, BOB):
        assert hub.member_by_tapas(old) is None
        code, me, _ = Viewer(app, who=old).get("/api/me")   # a member of their own, like anyone new
        assert code == 200 and json.loads(me)["id"] not in ("jo", "sam", "rana") and json.loads(me)["roles"] == []


def test_the_owner_is_linked_while_the_database_is_marked_as_loading(people, monkeypatch, tmp_path):
    """So that a load stopped between the two leaves a database nothing serves."""
    monkeypatch.setenv("NOVA_TAPAS_OWNER", NEW)
    real, marks = seedmod.link_owner, []

    def look(hub, *args):
        marks.append(hub.db.load_mark())
        return real(hub, *args)
    monkeypatch.setattr(seedmod, "link_owner", look)
    name = people["target"]()
    _load_into(people, monkeypatch, tmp_path, name, extra=("--owner", "rana"))
    assert len(marks) == 1 and marks[0] and not client_for(TEST_URI)[name]["locks"].find_one({"_id": "seed-load"})


def test_the_owner_may_be_named_by_name_and_loses_their_old_name_and_hash(people, monkeypatch, tmp_path, capsys):
    source = client_for(TEST_URI)[os.environ["NOVA_DATABASE_NAME"]]
    source["members"].update_one({"_id": "rana"}, {"$set": {"external_id": CAROL, "tapas_hash": "c" * 64}})
    seed = tmp_path / "seed-two"
    _run("--state", str(tmp_path / "state-one"), "seed", "save", str(seed))
    hub = Hub(_load_into(people, monkeypatch, tmp_path, people["target"](), seed=seed,
                         extra=("--owner", "rana haddad", "--tapas-name", NEW)))
    assert "to Rana Haddad (member rana)" in capsys.readouterr().out
    assert _names(hub) == {"rana": (NEW, None)}
    assert hub.db.events.find_one({"action": "member.linked_at_seed"})["data"]["was"] == CAROL


@pytest.mark.parametrize("who,words", [("nobody-here", "has no member 'nobody-here'"),
                                       ("{agent}", "is not a person"),
                                       ("{off}", "is switched off"),
                                       ("Pat Doe", "more than one member of the seed is named 'Pat Doe'"),
                                       ("jo", "is not a policy owner or a member admin, so cannot be the owner"),
                                       ("amara", "is not a member admin, so cannot be the owner: the owner is both. "
                                                 "In this seed: rana.")])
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
    ("", ("--owner", "rana"), "set NOVA_TAPAS_OWNER"),
    ("Not A Name", ("--owner", "rana"), "is not a Tapas name"),
    ("", ("--tapas-name", NEW), "--tapas-name is for --owner")])
def test_an_owner_without_a_usable_tapas_name_is_refused_before_anything_is_written(
        people, monkeypatch, tmp_path, owner_name, extra, words):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", owner_name)
    name = people["target"]()
    with pytest.raises(SystemExit) as why:
        _load_into(people, monkeypatch, tmp_path, name, extra=extra)
    assert words in str(why.value), why.value
    assert name not in client_for(TEST_URI).list_database_names()
