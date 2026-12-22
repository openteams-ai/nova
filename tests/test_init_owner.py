"""``nova init --overlay X --owner "<name>"``: an install without Tapas names its first owner, made by the installer."""

import pytest

import station
from nova import cli
from nova.hub import Hub


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    return tmp_path / "state"


def test_init_with_no_owner_makes_no_people(state, capsys):
    cli.main(["--state", str(state), "init", "--overlay", station.NAME])
    assert "0 members" in capsys.readouterr().out
    hub = Hub(state)
    assert hub.members() == [] and hub.policy_owner_count() == 0


def test_init_owner_makes_the_first_owner_and_the_agents_the_overlay_sponsors_by_the_first_owner(state, capsys):
    cli.main(["--state", str(state), "init", "--overlay", station.NAME, "--owner", "Olivia Owner"])
    assert "2 members" in capsys.readouterr().out
    hub = Hub(state)
    owner = hub.member("olivia-owner")
    assert hub.is_policy_owner(owner) and hub.can(owner, "member_admin", "organization:main") and not owner.get("external_id")
    assert ("organization:main", "owner", "member:olivia-owner") in hub.authz.read(obj="organization:main", relation="owner")
    assert hub.member(station.AGENT)["sponsor"] == "olivia-owner"
    event = hub.db.events.find_one({"action": "member.owner_first"})
    assert event["actor_kind"] == "installer" and event["data"]["by"] == "nova init --owner"
    assert hub.track.verify()["ok"]


def test_init_owner_with_a_seed_is_refused(state, tmp_path):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--state", str(state), "init", "--overlay", station.NAME, "--seed", str(tmp_path), "--owner", "Olivia Owner"])
    assert str(exc.value) == ("a seed holds its own people: pass --seed or --owner, not both (`nova seed load --owner` links one)")


def test_init_owner_is_refused_when_the_overlay_already_names_a_policy_owner(state):
    from conftest import workshop_overlay
    with pytest.raises(SystemExit) as exc:
        cli.main(["--state", str(state), "init", "--overlay", workshop_overlay(), "--owner", "Olivia Owner"])
    assert str(exc.value) == "--owner was not used: the overlay already names a policy owner, so name none here"
