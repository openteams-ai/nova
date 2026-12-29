"""``nova init --name "<name>" --timezone <zone>``: an organization that starts without an overlay (#753)."""

import json
from collections import Counter
from pathlib import Path

import pytest

from nova import cli, overlay_store
from nova.hub import Hub

NAMED = ["init", "--name", "Northside Station", "--timezone", "America/Halifax"]


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    return lambda *args: cli.main(["--state", str(tmp_path / "state"), *args])


def test_it_holds_setup_and_its_first_owner_and_nothing_else(run, tmp_path):
    run(*NAMED, "--owner", "Olivia Owner")
    hub = Hub(tmp_path / "state")
    assert (hub.organization["name"], hub.organization["timezone"], hub.organization["id"]) == \
        ("Northside Station", "America/Halifax", "northside-station")
    (owner,) = hub.members()
    assert owner["id"] == "olivia-owner" and owner["roles"] == ["agent-sponsor"] == [r["id"] for r in hub.roles()]
    assert hub.is_policy_owner(owner) and hub.is_organization_owner(owner) and hub.can(owner, "member_admin", "organization:main")
    assert hub.installed_modules() == ["spaces"] and hub.workflows() == []   # what the base organization itself needs
    made = Counter(r["type"] for r in hub.db.records.find({}))
    assert {t: n for t, n in made.items() if t in hub.space_types()} == {} and made["Setup"] == 1 and made["Person"] == 1
    assert not set(made) - {"Setup", "Person"} - hub.definition_types().keys() - hub.types_found_in_setup().keys() - {"UserGroup"} and made["NovaModule"] == 1
    assert hub.track.verify()["ok"]


def test_its_overlay_is_kept_and_exported_as_any_other(run, tmp_path):
    run(*NAMED, "--owner", "Olivia Owner")
    hub = Hub(tmp_path / "state")
    kept = overlay_store.KEPT + "northside-station"
    assert hub.db.get_setting("pack") == hub.db.get_setting("overlay") == kept   # no folder to go back to
    run("overlay", "export", str(tmp_path / "out" / "northside-station"))
    said = json.loads((tmp_path / "out" / "northside-station" / "pack.json").read_text())
    assert said == {"version": "1", "base": "base",
                    "organization": {"id": "northside-station", "name": "Northside Station", "timezone": "America/Halifax"}}


def test_a_second_start_changes_nothing(run, tmp_path, capsys):
    run(*NAMED)
    run("init", "--if-new", "--name", "Another", "--timezone", "UTC")
    assert "nothing to set up" in capsys.readouterr().out
    assert Hub(tmp_path / "state").organization["name"] == "Northside Station"


@pytest.mark.parametrize("args, says", [
    (["init", "--name", "Northside Station"], 2),
    (["init", "--timezone", "UTC"], 2),
    (["init", "--name", "Northside Station", "--timezone", "Mars/One"], "is not a time zone name"),
    (["init", "--overlay", "workshop", "--name", "Northside Station"], "an overlay or a seed says its own")])
def test_what_is_missing_or_too_much_is_refused_in_words(run, args, says, capsys):
    with pytest.raises(SystemExit) as stopped:
        run(*args)
    assert stopped.value.code == says if says == 2 else says in str(stopped.value)
    assert says != 2 or '--name "<the organization\'s name>" --timezone' in capsys.readouterr().err
