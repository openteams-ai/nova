"""The word "practice" became "organization" everywhere in Nova. What an older Nova (or a client's own files) left
behind keeps working: an overlay's ``[practice]`` table, the authorization object ``practice:main``, the track's
``practice.*`` event kinds, the settings stored under the old name, the old address of the settings page and the
organization's own MCP server (the last two in test_web.py and test_mcp.py), and a skill's ``practice_rules`` key. Each is read as the new name; the track is
never rewritten."""

import json
from pathlib import Path

import pytest

import defs
from nova import pack as packmod
from nova.authz import AUTHZ_MODEL_DSL, model_json
from nova.hub import Hub
from nova.track import Track, with_older
from test_base_org import MODS, _overlay



@pytest.fixture
def modules_on_offer(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", MODS)


def _older(d: Path) -> None:
    """The overlay as a client wrote it before the word changed: ``[practice]``, and a table under it."""
    def rename(data):
        return {("practice" if k == "organization" else k): ({**v, "extra": {"services": ["x"]}} if k == "organization" else v)
                for k, v in data.items()}
    defs.edit(d / "pack", rename)


# ---------------------------------------------------------------------------------------------------- 1: the TOML table
def test_an_overlay_that_says_practice_is_read_as_organization(modules_on_offer, tmp_path):
    new = _overlay(tmp_path / "new")
    old = _overlay(tmp_path / "old")
    _older(old)
    a, b = packmod.load(str(new), run_code=False), packmod.load(str(old), run_code=False)
    assert b.organization["name"] == "Shopfront" == a.organization["name"]
    assert b.organization["timezone"] == "America/Halifax" and b.organization["extra"] == {"services": ["x"]}
    assert not hasattr(b, "practice_table") and b.practice == b.organization  # the older name of the attribute too


def test_an_overlay_with_both_tables_is_refused_and_says_so(modules_on_offer, tmp_path):
    d = _overlay(tmp_path)
    defs.edit(d / "pack", lambda data: data.update(practice={"name": "Other"}))
    with pytest.raises(ValueError, match=r"has both \[practice\] and \[organization\]"):
        packmod.load(str(d), run_code=False)


def test_an_older_overlay_installs_and_opens_again(modules_on_offer, tmp_path):
    d = _overlay(tmp_path)
    _older(d)
    state = tmp_path / "state"
    hub = Hub(state, pack=str(d))
    hub.install(str(d))
    assert hub.organization["name"] == "Shopfront" and hub.db.get_setting("organization")["name"] == "Shopfront"
    again = Hub(state)
    assert again.pack_problem is None and again.organization["name"] == "Shopfront"


# ------------------------------------------------------------------- 2, 3, 4: what an older hub stored and signed
_REAL_APPEND = Track.append


def _older_nova_writes(monkeypatch):
    """Events as an older Nova wrote them: the same call, under the ``practice.`` kind and ``practice:`` subject."""
    def append(self, actor, action, subject="", **kw):
        if action.startswith("organization."):
            action = "practice." + action[len("organization."):]
        if subject.startswith("organization:"):
            subject = "practice:" + subject[len("organization:"):]
        return _REAL_APPEND(self, actor, action, subject, **kw)

    monkeypatch.setattr(Track, "append", append)


def _stored_as_before(hub) -> None:
    """The database as an older Nova left it: the settings and the authorization tuples under the old word."""
    db = hub.db
    for old, new in (("practice", "organization"), ("practice_local", "organization_local")):
        value = db.get_setting(new)
        if value is not None:
            db.set_setting(old, value)
            db.del_setting(new)
    cfg = db.get_setting("pack_config")
    cfg["practice"] = cfg.pop("organization")
    db.set_setting("pack_config", cfg)
    db.set_setting("mcp_access", {"practice": {"roles": ["gadget-keeper"], "members": [], "clients": [], "reason": "x"}})
    db.set_setting("mcp_request:practice", {"by": "ola"})
    for obj, rel, sub in hub.authz.read(obj="organization:main"):
        hub.authz.delete([(obj, rel, sub)])
        hub.authz.write([("practice:" + obj.split(":", 1)[1], rel, sub)])
    assert not hub.authz.read(obj="organization:main") and hub.authz.read(obj="practice:main")


def test_a_database_an_older_nova_left_is_moved_to_the_new_names_when_the_hub_opens(modules_on_offer, tmp_path, monkeypatch):
    d = _overlay(tmp_path)
    state = tmp_path / "state"
    _older_nova_writes(monkeypatch)
    hub = Hub(state, pack=str(d))
    hub.install(str(d))
    monkeypatch.setattr(Track, "append", _REAL_APPEND)
    assert hub.db.events.exists({"action": "practice.installed"}) and not hub.db.events.exists({"action": "organization.installed"})
    _stored_as_before(hub)
    assert not hub.is_policy_owner(hub.member("ola"))  # nothing under the new object yet

    again = Hub(state)  # opening it is the upgrade
    db = again.db
    assert db.get_setting("practice") is None and db.get_setting("practice_local") is None
    assert db.get_setting("organization")["name"] == "Shopfront"
    assert "practice" not in db.get_setting("pack_config") and db.get_setting("pack_config")["organization"]["name"] == "Shopfront"
    assert list(db.get_setting("mcp_access")) == ["organization"] and db.get_setting("mcp_request:organization") == {"by": "ola"}
    assert db.get_setting("mcp_request:practice") is None
    assert again.authz.read(obj="practice:main") == [] and again.authz.read(obj="organization:main")
    assert again.is_policy_owner(again.member("ola")) and again.can(again.member("ola"), "member_admin", "organization:main")
    assert again.organization["name"] == "Shopfront"
    assert Hub(state).organization["name"] == "Shopfront"  # and once more: nothing left to move


def test_an_older_track_is_in_force_verifies_and_is_read_by_its_old_kinds(modules_on_offer, tmp_path, monkeypatch):
    d = _overlay(tmp_path)
    state = tmp_path / "state"
    _older_nova_writes(monkeypatch)
    Hub(state, pack=str(d)).install(str(d))
    monkeypatch.setattr(Track, "append", _REAL_APPEND)

    hub = Hub(state)
    assert hub.pack_problem is None and hub._pack_in_force() is not None  # read from practice.installed
    assert hub.pack.organization["name"] == "Shopfront" and not hub.module_problems
    assert hub.track.verify()["ok"]
    # what the hub writes from now on is under the new kind, after the old ones, and the chain still holds
    owner = hub.member("ola")
    hub.set_organization(owner, {"phone": "902-555-0100"})
    assert hub.db.events.exists({"action": "organization.changed"}) and hub.db.events.exists({"action": "practice.installed"})
    assert hub.track.verify()["ok"]
    assert hub._pack_in_force() is not None


def test_a_reader_of_past_events_by_kind_takes_both_names():
    assert with_older("organization.installed", "organization.upgraded") == [
        "organization.installed", "practice.installed", "organization.upgraded", "practice.upgraded"]
    assert with_older("module.installed") == ["module.installed"]


def test_the_authorization_model_names_the_organization_object_and_no_other_one():
    dsl = AUTHZ_MODEL_DSL
    assert "type organization\n" in dsl and "type practice" not in dsl
    assert "organization" in json.dumps(model_json()) and "practice" not in json.dumps(model_json())


# ---------------------------------------------------------------------------------------------- 5, 6: addresses and keys
def test_a_skill_kept_with_the_older_key_still_says_its_work_is_outside_the_organizations_rules():
    src = 'id = "s"\ntitle = "S"\ninstructions = "do it"\npractice_rules = false\n'
    assert packmod.parse_skill(src).organization_rules is False
    assert packmod.parse_skill(src.replace("practice_rules", "organization_rules")).organization_rules is False
    assert packmod.parse_skill(src.replace("practice_rules = false\n", "")).organization_rules is True
    from nova import models
    ctx = {"step": {"title": "t", "kind": "task", "risk": "low", "role": "r"}, "run": {"title": "w"}, "fields": [],
           "skill": {"instructions": "x"}}
    rule = "RULE-X: the organization's own rule for its agents"
    said = models.build_prompt({"name": "A"}, ctx, "Northwind", [rule])[0]
    assert rule in said  # a skill that says nothing is told the rule
    for key in ("practice_rules", "organization_rules"):  # a run's record of the skill, kept under either key
        kept = models.build_prompt({"name": "A"}, {**ctx, "skill": {"instructions": "x", key: False}}, "Northwind", [rule])[0]
        assert rule not in kept, key
