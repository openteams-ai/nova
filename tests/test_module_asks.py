"""Who installs, upgrades and removes a module, and approves its code, comes from the Modules and connectors workflow in Setup (#772):
with what Nova comes with, the same people; an organization takes a gate off; what waits keeps its rule."""
import json
import shutil

import pytest

from conftest import M, notices_told
from nova import approval_rules, remarks, setup_flow
from nova import module_package as mp
from nova import pack as packmod
from nova.hub import Denied, Hub, member_ref
from nova.setup_flow import KIND, MODULES
from test_connector_install import _files, _installed  # an invented connector, installed
from test_load_order import make_module, modules_dir  # noqa: F401 - modules_dir is a fixture
from test_module_added import keys, trusting  # noqa: F401 - keys: what its file is signed with
from test_module_added_pages import _get
from test_module_controls import firm  # noqa: F401  (the modules alpha and beta; Lee and Kai are its policy owners)
from test_module_kept import _organization, shipped_modules
from test_overlay_scripts import AUTOMATE, HERE, IGNORE, _overlay

WHY = "nobody else is in today"
PLAIN = [setup_flow.EXCUSED]   # as Nova comes
NO_OWNER = [setup_flow.SECOND]


def say(hub, by: str = "lee", other: str = "kai", **move) -> None:
    """Another Modules and connectors workflow, proposed by one policy owner and approved by the other, by Setup's."""
    doc = remarks.raw(hub.ask_flow(MODULES).source)
    doc["move"][0].update(move)
    n = hub.propose(KIND, M(hub, by), json.dumps(doc), "as we do it")["version"]
    hub.approve(M(hub, other), KIND, MODULES, n)


@pytest.fixture
def gamma(firm, modules_dir):  # noqa: F811
    """The same, with the module gamma there to install."""
    make_module(modules_dir, "gamma")
    return firm


def owner(hub, mid: str = "lee") -> None:
    hub.authz.write([("organization:main", "owner", member_ref(mid))])


def installed_event(hub, action: str = "module.installed") -> dict:
    return hub.track.trusted({"subject": "module:gamma", "action": action}, sort=[("seq", -1)], limit=1)[0]["data"]


def waits(hub, who: str, alone: bool = False) -> list[str]:
    return [w["what"] for w in hub.waiting_approvals(M(hub, who), alone=alone)]


def test_it_comes_with_both_gates_and_setup_says_so(gamma):
    assert gamma.ask_rule(MODULES) == [True, True]
    said = {what: (rule, flow) for what, rule, flow in approval_rules.listed(gamma)}
    for what in ("Installing or upgrading a module, an overlay or a connector", "Removing a module", "Changing where a connector reaches"):
        assert said[what][1].id == MODULES and ("other than" in said[what][0])


def test_a_module_is_installed_and_removed_by_the_same_people_as_before(gamma):
    """Kai is a policy owner and not the organization's owner here (Lee is)."""
    gamma.authz.delete([("organization:main", "owner", member_ref("kai"))])
    with pytest.raises(Denied, match="has not been reviewed by another policy owner"):
        gamma.install_module(M(gamma, "kai"), "gamma")
    gamma.approve_module_code(M(gamma, "kai"), "gamma")
    assert waits(gamma, "lee") == ["The gamma module, version 1, to put into force"] and not waits(gamma, "kai")
    with pytest.raises(Denied, match="has not been reviewed by another policy owner"):
        gamma.install_module(M(gamma, "kai"), "gamma")
    with pytest.raises(Denied, match="only the organization's owner"):
        gamma.install_module(M(gamma, "kai"), "gamma", WHY)
    gamma.install_module(M(gamma, "lee"), "gamma")
    gamma.uninstall_module(M(gamma, "kai"), "gamma", "not used")
    with pytest.raises(Denied, match="does not approve it"):
        gamma.approve_module_removal(M(gamma, "kai"), "gamma")
    with pytest.raises(Denied, match="only the organization's owner"):
        gamma.approve_module_removal(M(gamma, "kai"), "gamma", WHY)
    gamma.approve_module_removal(M(gamma, "lee"), "gamma")
    assert "gamma" not in gamma.installed_modules() and gamma.verify()["ok"]


def test_with_the_gate_off_one_policy_owner_reviews_installs_and_removes(gamma):
    say(gamma, gates=[])
    with pytest.raises(Denied, match="has not been reviewed yet"):   # the review is still signed
        gamma.install_module(M(gamma, "lee"), "gamma")
    gamma.approve_module_code(M(gamma, "lee"), "gamma")
    assert waits(gamma, "lee") == ["The gamma module, version 1, to put into force"]
    gamma.install_module(M(gamma, "lee"), "gamma")
    assert "alone" not in installed_event(gamma)
    gamma.uninstall_module(M(gamma, "lee"), "gamma", "not used")
    assert waits(gamma, "lee") == ["Removing the gamma module"]
    gamma.approve_module_removal(M(gamma, "lee"), "gamma")
    assert "gamma" not in gamma.installed_modules() and gamma.verify()["ok"]


def test_the_owner_alone_installs_and_removes_with_a_reason(gamma):
    owner(gamma)
    gamma.approve_module_code(M(gamma, "lee"), "gamma")
    assert waits(gamma, "lee", alone=True) == ["The gamma module, version 1, to put into force"]
    with pytest.raises(Denied, match="another policy owner"):
        gamma.install_module(M(gamma, "lee"), "gamma")
    gamma.install_module(M(gamma, "lee"), "gamma", WHY)
    assert installed_event(gamma)["alone_reason"] == WHY
    gamma.uninstall_module(M(gamma, "lee"), "gamma", "not used")
    gamma.approve_module_removal(M(gamma, "lee"), "gamma", WHY)
    assert installed_event(gamma, "module.removed")["alone_reason"] == WHY


def test_without_the_owners_gate_the_owner_does_neither_alone(gamma):
    owner(gamma)
    say(gamma, gates=NO_OWNER)
    gamma.approve_module_code(M(gamma, "lee"), "gamma")
    assert not waits(gamma, "lee", alone=True)
    with pytest.raises(Denied, match="another policy owner"):
        gamma.install_module(M(gamma, "lee"), "gamma", WHY)
    gamma.install_module(M(gamma, "kai"), "gamma")
    gamma.uninstall_module(M(gamma, "lee"), "gamma", "not used")
    assert not waits(gamma, "lee", alone=True)
    with pytest.raises(Denied, match="does not approve it"):
        gamma.approve_module_removal(M(gamma, "lee"), "gamma", WHY)


def test_a_review_that_waits_keeps_its_rule(gamma):
    gamma.approve_module_code(M(gamma, "lee"), "gamma")
    say(gamma, gates=[])
    gamma.approve_module_code(M(gamma, "lee"), "gamma")   # reviewed again: nothing of what the first one kept is lost
    with pytest.raises(Denied, match="another policy owner"):
        gamma.install_module(M(gamma, "lee"), "gamma")
    assert not waits(gamma, "lee")
    gamma.install_module(M(gamma, "kai"), "gamma")


def test_a_review_from_before_asks_for_both(gamma, monkeypatch):
    with monkeypatch.context() as before:
        before.setattr(Hub, "_review_kept", lambda *a: None)
        gamma.approve_module_code(M(gamma, "lee"), "gamma")
    say(gamma, gates=[])
    with pytest.raises(Denied, match="another policy owner"):
        gamma.install_module(M(gamma, "lee"), "gamma")
    gamma.install_module(M(gamma, "kai"), "gamma")


def test_a_removal_that_waits_keeps_its_rule(gamma):
    gamma.approve_module_code(M(gamma, "lee"), "gamma")
    gamma.install_module(M(gamma, "kai"), "gamma")
    gamma.uninstall_module(M(gamma, "lee"), "gamma", "not used")
    say(gamma, gates=[])
    with pytest.raises(Denied, match="does not approve it"):
        gamma.approve_module_removal(M(gamma, "lee"), "gamma")
    req = gamma.module_removal_request("gamma")   # one from before asks for both
    gamma.db.set_setting("module_removal:gamma", {k: v for k, v in req.items() if k != "rule"})
    with pytest.raises(Denied, match="does not approve it"):
        gamma.approve_module_removal(M(gamma, "lee"), "gamma")
    gamma.approve_module_removal(M(gamma, "kai"), "gamma")


def test_the_groups_of_the_move_review_install_and_remove(gamma):
    group = sorted({"alpha-lead", "beta-lead"} & set(gamma.group_names()) or set(gamma.group_names()) - {"everyone"})[0]
    gamma.authz.write([(f"group:{group}", "member", member_ref("kai"))])
    owner(gamma)
    gamma.authz.write([(f"group:{group}", "member", member_ref("lee"))])
    gamma.approve_module_code(M(gamma, "lee"), "gamma")
    say(gamma, groups=[group])
    gamma.authz.delete([(f"group:{group}", "member", member_ref("lee"))])
    for go in (lambda: gamma.approve_module_code(M(gamma, "lee"), "gamma"), lambda: gamma.install_module(M(gamma, "lee"), "gamma", WHY)):
        with pytest.raises(Denied, match="approved by the"):
            go()
    assert not waits(gamma, "lee", alone=True)
    gamma.install_module(M(gamma, "kai"), "gamma")
    gamma.uninstall_module(M(gamma, "kai"), "gamma", "not used")
    assert not waits(gamma, "lee", alone=True)
    with pytest.raises(Denied, match="approved by the"):
        gamma.approve_module_removal(M(gamma, "lee"), "gamma")


APPROVE = 'action="/modules/gamma/approve-removal"'
INSTALL = 'class="primary" data-confirm="Install gamma? You sign it in."'


def test_the_pages_offer_the_second_person_while_one_is_asked(gamma):
    gamma.authz.delete([("organization:main", "owner", member_ref("kai"))])
    gamma.approve_module_code(M(gamma, "kai"), "gamma")
    assert INSTALL in _get(gamma, "lee", "/modules/gamma")
    mine = _get(gamma, "kai", "/modules/gamma")
    assert INSTALL not in mine and "another policy owner puts it into force" in mine
    gamma.install_module(M(gamma, "lee"), "gamma")
    gamma.uninstall_module(M(gamma, "kai"), "gamma", "not used")
    assert APPROVE in _get(gamma, "lee", "/modules/gamma")
    mine = _get(gamma, "kai", "/modules/gamma")
    assert "A second policy owner approves it." in mine and APPROVE not in mine


def test_the_pages_offer_one_policy_owner_everything_with_the_gate_off(gamma):
    say(gamma, gates=[])
    assert "a policy owner reviews the module (its code and definitions) before it is put into force" in _get(gamma, "lee", "/modules/gamma")
    gamma.approve_module_code(M(gamma, "lee"), "gamma")
    mine = _get(gamma, "lee", "/modules/gamma")
    assert INSTALL in mine and "another policy owner" not in mine
    gamma.install_module(M(gamma, "lee"), "gamma")
    gamma.uninstall_module(M(gamma, "lee"), "gamma", "not used")
    mine = _get(gamma, "lee", "/modules/gamma")
    assert APPROVE in mine and "A policy owner approves it." in mine


def test_the_overlay_goes_by_it_too(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    shutil.copytree(HERE / "thin-modules", tmp_path / "thin", ignore=IGNORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "thin")
    d = _overlay(tmp_path, {"automate.py": AUTOMATE})
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d))
    by, other = [m["id"] for m in hub.policy_owners()][:2]
    say(hub, by, other, gates=[])
    (d / "scripts" / "automate.py").write_text(AUTOMATE + "\n# again\n")
    again = Hub(tmp_path / "state", pack=str(d))
    with pytest.raises(Denied, match="has not been reviewed$"):
        again.upgrade_pack(M(again, by))
    again.review_pack(M(again, by))
    again.upgrade_pack(M(again, by))
    assert again.verify()["ok"]


def test_where_a_connector_reaches_goes_by_it(tmp_path, keys, monkeypatch):  # noqa: F811
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_RELAY_TOKEN", "kept-in-the-environment-only")
    trusting(keys, tmp_path, monkeypatch)
    _, hub = _organization(tmp_path, shipped_modules(tmp_path, monkeypatch))
    _installed(hub, mp.build(_files(tmp_path / "made"), key=keys["acme"].file, publisher="acme")[1])

    def ask(server: str) -> None:
        hub.set_connector_settings(M(hub, "lee"), "relay", {"server": server})

    def approve() -> None:
        hub.approve_connector_settings(M(hub, "lee"), "relay")
    ask("https://halifax.example.org")
    with pytest.raises(Denied, match="does not approve it"):
        approve()
    say(hub, gates=[])
    with pytest.raises(Denied, match="does not approve it"):   # it keeps the rule it was asked under
        approve()
    ask("https://fredericton.example.org")   # asked again in its place: no less than the one that waited
    with pytest.raises(Denied, match="does not approve it"):
        approve()
    hub.withdraw_connector_settings(M(hub, "lee"), "relay")
    ask("https://fredericton.example.org")
    assert "New settings of the relay connector" in waits(hub, "lee")
    approve()
    assert hub.connector_values("relay") == {"server": "https://fredericton.example.org"}


def gave_a_way_in(hub, by: str, to: str) -> None:
    hub.db.setup_codes.insert({"_id": f"{by}-for-{to}", "member": to, "issued_by": by, "code_hash": f"{by}-for-{to}", "used_at": None, "expires_at": "2099-01-01T00:00:00Z"})


def test_a_review_by_whoever_signs_in_by_what_you_gave_them_is_no_second_person(gamma):  # noqa: F811
    gave_a_way_in(gamma, "lee", "kai")
    gamma.approve_module_code(M(gamma, "kai"), "gamma")
    assert waits(gamma, "lee") == [] and waits(gamma, "lee", alone=True) == ["The gamma module, version 1, to put into force"]
    assert "Whoever reviewed it signs in by what you gave them" in _get(gamma, "lee", "/modules/gamma")
    with pytest.raises(Denied, match="has not been reviewed by another policy owner"):
        gamma.install_module(M(gamma, "lee"), "gamma")
    gamma.install_module(M(gamma, "lee"), "gamma", WHY)
    assert installed_event(gamma)["alone"] == "owner"


def test_who_is_told_that_it_can_be_installed_can_install_it(gamma):
    gave_a_way_in(gamma, "lee", "kai")
    gamma.approve_module_code(M(gamma, "kai"), "gamma")
    assert not [t for t in notices_told(gamma, {"kind": "notice", "status": "open", "assignee": "lee"}) if "gamma" in t["title"]]
