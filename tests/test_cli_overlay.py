"""`nova init --overlay <path | example name>` and `nova overlay status|review|upgrade`."""
from pathlib import Path

import pytest

from nova import cli
from nova import pack as packmod

PACKS = Path(__file__).parent / "packs"


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [PACKS])   # the invented organizations, found by name
    return tmp_path / "state"


def test_init_overlay_by_example_name_stores_the_overlay(scratch, capsys):
    from nova.hub import Hub
    cli.main(["--state", str(scratch), "init", "--overlay", "station"])
    assert "station overlay" in capsys.readouterr().out
    hub = Hub(scratch)
    assert hub.db.get_setting("overlay").endswith("station") and hub.db.get_setting("pack")
    cli.main(["--state", str(scratch), "overlay", "status"])
    assert "in force" in capsys.readouterr().out


def test_init_says_no_access_warning_for_lists_whose_workflows_are_installed_by_the_init(scratch, capsys):
    """The access lists are checked once the organization is installed, not on the empty database before it: nothing is
    in force then, and every workflow they name would be warned of."""
    cli.main(["--state", str(scratch), "init", "--overlay", "station"])
    err = capsys.readouterr().err
    assert "warning: access" not in err, err


def test_init_overlay_by_path(scratch):
    from nova.hub import Hub
    path = PACKS / "station"
    cli.main(["--state", str(scratch), "init", "--overlay", str(path)])
    assert Hub(scratch).db.get_setting("overlay") == str(path.resolve())


def test_unknown_overlay_and_missing_one(scratch, capsys):
    with pytest.raises(SystemExit, match="no overlay at nowhere"):
        cli.main(["--state", str(scratch), "init", "--overlay", "nowhere"])
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--state", str(scratch), "init"])
    assert stopped.value.code == 2 and "name what to set up" in capsys.readouterr().err


def test_init_takes_an_overlay_only(scratch, capsys):
    with pytest.raises(SystemExit) as stopped:  # the pack option is gone
        cli.main(["--state", str(scratch), "init", "--pack", "station"])
    assert stopped.value.code == 2 and "--pack" in capsys.readouterr().err


def test_an_overlay_that_does_not_stand_on_the_base_is_refused_before_anything_is_dropped(scratch, tmp_path):
    d = tmp_path / "yard"
    d.mkdir()
    (d / "pack.toml").write_text('[organization]\nname = "Yard"\ntimezone = "America/Halifax"\n')
    with pytest.raises(SystemExit, match="names no base"):
        cli.main(["--state", str(scratch), "init", "--overlay", str(d), "--force"])


def test_overlay_commands_need_an_overlay(scratch):
    from nova.hub import Hub
    neutral = str(PACKS / "neutral")   # installed without the CLI: no overlay recorded
    Hub(scratch, pack=neutral).install(neutral)
    with pytest.raises(SystemExit, match="no overlay is installed"):
        cli.main(["--state", str(scratch), "overlay", "status"])
