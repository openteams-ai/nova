"""A role no definition offers any more (its module was removed, or the organization stopped defining it) is not shown on
the people who held it and gives nothing new. An organization that stopped defining it has the assignments taken away on the
track, with the reason; a removed module's role stays with the people who held it, and installing the module again shows it."""
import json

import pytest

from conftest import M, remove_module
from nova.hub import Hub, Invalid
from oldhub import lose_copies
from test_load_order import make_module, make_root, modules_dir  # noqa: F401  (fixture)
from test_pack_fixes import _firm_with, _tiny

ROLE = "tiny-a-checker"


def _with_a_role(mods, name="tiny-a"):
    """The tiny module ``name`` as it ships a role of its own."""
    path = mods / name / "module.json"
    doc = json.loads(path.read_text())
    doc["groups"] = [{"id": ROLE, "name": "Tiny checker", "description": "Checks the tiny things."}]
    path.write_text(json.dumps(doc))


def _firm_with_the_role(tmp_path, monkeypatch):
    """The firm with the module tiny-a installed, with the role, held by one person (and not by the actor)."""
    from nova import pack as packmod
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    hub, mods = _firm_with(tmp_path, monkeypatch)
    _tiny(mods, "tiny-a")
    _with_a_role(mods)
    hub.approve_module_code(M(hub, "amara"), "tiny-a")
    hub.install_module(M(hub, "rana"), "tiny-a")
    keeper = next(m["id"] for m in hub.members("person") if m["id"] not in ("rana", "amara"))
    hub.set_roles(M(hub, "rana"), keeper, [*hub.member(keeper)["roles"], ROLE])
    assert ROLE in hub.member(keeper)["roles"]
    return hub, mods, keeper


def _taken_away(hub, mid):
    return [e for e in hub.track.list(limit=200) if e["action"] == "member.roles_changed"
            and e["subject"] == f"member:{mid}" and ROLE in (e["data"].get("removed") or [])]


def test_removing_the_module_leaves_its_role_with_the_people_who_hold_it_and_installing_it_again_shows_it(tmp_path, monkeypatch):
    """Owner decision D4 (2026-12-10): people keep their roles. The role is hidden and gives nothing while no module offers it."""
    hub, mods, keeper = _firm_with_the_role(tmp_path, monkeypatch)
    others = [r for r in hub.member(keeper)["roles"] if r != ROLE]
    remove_module(hub, M(hub, "rana"), "tiny-a", "not used")
    assert hub.member(keeper)["roles"] == others and ROLE not in {r["id"] for r in hub.roles()}   # not shown, not offered
    assert hub.authz.read(obj=f"group:{ROLE}", relation="member")   # but still theirs
    assert not _taken_away(hub, keeper)
    with pytest.raises(Invalid):  # nobody is given it while nothing offers it
        hub.set_roles(M(hub, "rana"), keeper, [*others, ROLE])
    assert not _taken_away(Hub(tmp_path / "state"), keeper)   # and the next start does not take it
    hub.approve_module_code(M(hub, "amara"), "tiny-a")
    hub.install_module(M(hub, "rana"), "tiny-a")
    assert ROLE in hub.member(keeper)["roles"]


def test_installing_a_module_again_gives_back_a_role_an_earlier_nova_took_away(tmp_path, monkeypatch):
    """What was taken on a removal before it was decided people keep their roles (``no longer defined`` on the track) comes back."""
    hub, mods, keeper = _firm_with_the_role(tmp_path, monkeypatch)
    remove_module(hub, M(hub, "rana"), "tiny-a", "not used")
    hub.authz.delete([(f"group:{ROLE}", "member", f"member:{keeper}")])   # what the older Nova did
    hub.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "member.roles_changed", f"member:{keeper}",
                     data={"added": [], "removed": [ROLE], "why": "the role is no longer defined (the tiny-a module was removed)"})
    hub.approve_module_code(M(hub, "amara"), "tiny-a")
    hub.install_module(M(hub, "rana"), "tiny-a")
    assert ROLE in hub.member(keeper)["roles"]
    assert hub.member(keeper)["roles"].count(ROLE) == 1


def test_a_role_nothing_offers_is_hidden_and_a_removed_modules_role_is_not_taken_when_the_hub_opens(tmp_path, monkeypatch):
    """An organization whose module went away without the clean-up: shown without the role at once, and the assignment stays."""
    hub, mods, keeper = _firm_with_the_role(tmp_path, monkeypatch)
    hub.db.set_setting("modules", [])  # the module is gone from the organization, nothing else was done
    again = Hub(tmp_path / "state")
    assert ROLE not in again.member(keeper)["roles"] and ROLE not in {r["id"] for r in again.roles()}
    assert again.authz.read(obj=f"group:{ROLE}", relation="member") and not _taken_away(again, keeper)


def test_a_module_installed_but_not_running_keeps_its_roles_on_people(tmp_path, monkeypatch):
    """Its code did not load (its folder and the copy of it gone): the module is still installed, so its role is not called
    undefined."""
    import shutil
    hub, mods, keeper = _firm_with_the_role(tmp_path, monkeypatch)
    shutil.rmtree(mods / "tiny-a")
    lose_copies(hub, "tiny-a")
    again = Hub(tmp_path / "state")
    assert "tiny-a" in again.module_problems
    assert ROLE in again.member(keeper)["roles"] and not _taken_away(again, keeper)


def test_an_overlay_upgrade_that_stops_defining_a_role_takes_it_off_people(tmp_path, modules_dir):  # noqa: F811
    make_module(modules_dir, "alpha")
    own = '\n[[groups]]\nid = "own"\nname = "Own"\ndescription = "x"\n'
    root = make_root(tmp_path, ["alpha"], requires=["alpha"], extra=own)
    h = Hub(None, pack=str(root))
    h.install(str(root))
    h.set_roles(M(h, "lee"), "kai", ["alpha-lead", "own"])
    assert h.member("kai")["roles"] == ["alpha-lead", "own"]
    (root / "pack.toml").write_text((root / "pack.toml").read_text().replace(own, "\n"))
    h.review_pack(M(h, "kai"))
    h.upgrade_pack(M(h, "lee"))
    assert h.member("kai")["roles"] == ["alpha-lead"] and "own" not in {r["id"] for r in h.roles()}
    assert h.member("lee")["roles"] == ["agent-sponsor", "alpha-lead"]  # what the organization still defines stays, and what Nova does
    ev = [e for e in h.track.list(limit=100) if e["action"] == "member.roles_changed" and e["data"].get("removed") == ["own"]]
    assert [e["subject"] for e in ev] == ["member:kai"] and "no longer defined" in ev[0]["data"]["why"]
