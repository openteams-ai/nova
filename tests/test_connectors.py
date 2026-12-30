"""Connectors: what comes from outside Nova attaches to an organization's overlay and is not a module in its stack
(``nova/connectors.py``). The fixture is tests/packs/connectors/beacon (invented, neutral) over the kit module of
tests/packs/thin-modules, attached to a copy of the thin root (tests/packs/thin-root) in each test."""

import json
import shutil
import tomllib
from pathlib import Path

import pytest

from nova import connectors as conn
from nova import definitions
from nova import pack as packmod
from nova.hub import Hub

import defs

HERE = Path(__file__).parent / "packs"
ROOT = Path(__file__).resolve().parent.parent
IGNORE = shutil.ignore_patterns("__pycache__")


@pytest.fixture(autouse=True)
def places(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", HERE / "thin-modules")
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [HERE / "connectors"])


def _overlay(tmp_path, attach: str = 'connectors = ["beacon"]\n', name: str = "marina") -> Path:
    """A copy of the thin root with ``attach`` (TOML text, read as data) added to its pack.json."""
    d = tmp_path / "overlays" / name
    shutil.copytree(HERE / "thin-root", d, ignore=IGNORE)
    _attach(d, attach)
    if "beacon" in attach:   # the connector declares its scheme and its group; who may view it is the organization's say
        defs.edit(d / "pack", lambda doc: doc["access"]["schemes"].update(beacon={"view": ["beacon-reader", "kit-lead"]}))
    return d


def _attach(root: Path, text: str) -> None:
    """Add what the TOML ``text`` says to the overlay's pack.json."""
    defs.edit(root / "pack", lambda d: d.update(tomllib.loads(text)))


def _connector(tmp_path, edit=None) -> Path:
    """A copy of the beacon connector in a directory of its own, found there; ``edit(dir)`` changes it."""
    top = tmp_path / "outside"
    shutil.copytree(HERE / "connectors" / "beacon", top / "beacon", ignore=IGNORE)
    if edit:
        edit(top / "beacon")
    conn.CONNECTORS_DIRS[:] = [top]
    return top / "beacon"


def _sed(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def _connector_says(d: Path, **changes) -> None:
    """Change what the connector's own table says (``needs``, ``id``...)."""
    defs.edit(d / "connector", lambda data: data["connector"].update(changes))


# ------------------------------------------------------------------------------------------------ the loader
def test_a_connector_loads_as_a_connector_not_a_module():
    c = conn.load_connector("beacon")
    assert c.kind == "connector" and c.id == "beacon" and c.requires == ["kit"] and c.subjects == []
    assert set(c.type_sources) == {"BeaconSignal"} and set(c.workflow_sources) == {"beacon-follow"}
    assert set(c.skills) == {"beacon-note"} and set(c.view_sources) == {"beacon-signals"}
    assert set(c.extensions) == {("type", "Widget"), ("view", "kit-board")}
    assert set(c.actions) == {"beacon.ping"} and set(c.ticks) == {"beacon.sync"} and set(c.panels) == {"beacon.state"}
    assert set(c.pages) == {"beacon.stand-in"} and set(c.outside) == {"beacon-signals"}
    assert c.actions["beacon.ping"](None, None, None, None, None) == {"said": "PING!"}  # its lib/ ran
    assert {r["id"] for r in c.roles} == {"beacon-reader"} and c.event_label("beacon.synced") == "Beacons synced"
    # read without running its code: definitions only
    r = conn.load_connector("beacon", run_code=False)
    assert r.module is None and r.actions == {} and set(r.type_sources) == {"BeaconSignal"}


def test_a_connector_is_found_in_the_connector_directories_and_never_in_the_modules(tmp_path, monkeypatch):
    assert conn.find("beacon") == (HERE / "connectors" / "beacon").resolve()
    assert conn.find(str(HERE / "connectors" / "beacon")) == (HERE / "connectors" / "beacon").resolve()
    with pytest.raises(FileNotFoundError):
        conn.find("kit")  # a module is not a connector
    with pytest.raises(FileNotFoundError):
        packmod.load_module("beacon")  # nor a connector a module
    other = tmp_path / "other"
    shutil.copytree(HERE / "connectors" / "beacon", other / "beacon", ignore=IGNORE)
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [HERE / "connectors", other])
    with pytest.raises(ValueError, match="more than one place"):
        conn.find("beacon")
    assert conn.find(str(other / "beacon")) == (other / "beacon").resolve()  # by path, the one meant


def test_the_repository_directory_and_the_environment_name_where_connectors_are_found():
    import os
    import subprocess
    import sys
    code = "from nova import connectors; print(*connectors.CONNECTORS_DIRS, sep='\\n')"
    env = {k: v for k, v in os.environ.items() if k != "NOVA_CONNECTORS"}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert out.stdout.split() == [str(ROOT / "connectors")], out.stderr
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**env, "NOVA_CONNECTORS": "/a:/b"},
                         capture_output=True, text=True)
    assert out.stdout.split() == ["/a", "/b", str(ROOT / "connectors")], out.stderr


def test_what_comes_with_nova_is_found_where_its_image_keeps_it(tmp_path):
    """The image installs the nova package away from the folders beside its source and says in its environment where they are:
    what an organization is offered there is what it is offered from the source."""
    import json
    import os
    import re
    import shutil
    import subprocess
    import sys
    shutil.copytree(ROOT / "nova", tmp_path / "site" / "nova", ignore=shutil.ignore_patterns("__pycache__"))
    said = dict(re.findall(r"\b(NOVA_[A-Z_]+)=/app/(\w+)", (ROOT / "Dockerfile").read_text()))
    env = {k: v for k, v in os.environ.items() if not k.startswith("NOVA_")}
    code = ("import json; from nova import connectors, pack; print(json.dumps([connectors.shipped(), pack.module_folder('collabora').name, "
            "sorted(p.name for p in pack.MODULES_DIR.iterdir() if p.is_dir() and not p.name.startswith('_'))]))")
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True,
                         env={**env, "PYTHONPATH": str(tmp_path / "site"), **{k: str(ROOT / d) for k, d in said.items()}})
    assert out.returncode == 0, out.stderr
    shipped, found, modules = json.loads(out.stdout)
    assert "collabora" in shipped and found == "collabora" and "dms" in modules


def test_a_connector_names_its_needs_not_its_requires(tmp_path):
    _connector(tmp_path, lambda d: defs.edit(d / "connector", lambda x: x["connector"].update(
        requires=x["connector"].pop("needs"))))
    with pytest.raises(ValueError, match="says needs, not requires"):
        conn.load_connector("beacon", run_code=False)


@pytest.mark.parametrize("path, new, message", [
    ("workflows/beacon-follow", "follow", "workflow ids start with 'beacon-'"),
    ("views/beacon-signals", "signals", "view ids start with 'beacon-'"),
    ("skills/beacon-note", "note", "skill ids start with 'beacon-'"),
    ("types/BeaconSignal", "Signal", "type ids start with the connector's name"),
    ("connector", "beacon2", "calls itself beacon2"),
])
def test_a_connector_s_own_definitions_carry_its_name(tmp_path, path, new, message):
    def rename(data):
        (data["connector"] if path == "connector" else data)["id"] = new
    _connector(tmp_path, lambda d: defs.edit(d / path, rename))
    with pytest.raises(ValueError, match=message):
        conn.load_connector("beacon", run_code=False)


def test_a_connector_s_hook_ids_start_with_its_id(tmp_path):
    _connector(tmp_path, lambda d: _sed(d / "pack.py", '"beacon.sync"', '"other.sync"'))
    with pytest.raises(ValueError, match="must start with the module's id and a dot"):
        conn.load_connector("beacon")


def test_a_connector_adds_no_subjects(tmp_path):
    _connector(tmp_path, lambda d: defs.edit(d / "connector", lambda x: x.update(subjects=[{"type": "Widget"}])))
    with pytest.raises(ValueError, match="adds to an organization"):
        conn.load_connector("beacon", run_code=False)


def test_a_connector_s_files_are_held_to_the_digest_that_was_reviewed(tmp_path):
    d = _connector(tmp_path)
    c = conn.load_connector("beacon")
    assert conn.load_connector("beacon", expect_sha256=c.module_sha256, expect_digest=c.digest).digest == c.digest
    (d / "lib" / "helper.py").write_text("def shout(word):\n    return 'changed'\n")
    with pytest.raises(packmod.ModuleChanged, match="not the ones that were reviewed"):
        conn.load_connector("beacon", expect_digest=c.digest)
    with pytest.raises(packmod.ModuleChanged, match="not the code that was installed"):
        conn.load_connector("beacon", expect_sha256=c.module_sha256)
    defs.edit(d / "views" / "beacon-signals", lambda x: x["widget"][0].update(title="Things"))  # a definition, not code: the digest sees it
    with pytest.raises(packmod.ModuleChanged, match="not the ones that were reviewed"):
        conn.load_connector("beacon", expect_digest=c.digest, run_code=False)


# ------------------------------------------------------------------------------------------------ attaching
def test_an_overlay_attaches_a_connector_by_name(tmp_path):
    p = packmod.load(str(_overlay(tmp_path)))
    assert [c.id for c in p.connectors] == ["beacon"] and [m.id for m in p.modules] == ["spaces", "kit"]
    assert p.all_parts()[-1].id == "beacon" and p.connector_settings == {}
    assert {"beacon-reader", "kit-lead"} <= p.role_ids() and "beacon-note" in p.all_skills()
    assert p.actions["beacon.ping"] and "beacon.sync" in p.ticks and "beacon.state" in p.panels
    assert "beacon.stand-in" in p.pages and p.outside["beacon-signals"]
    assert p.event_label("beacon.synced") == "Beacons synced"
    # a connector is not in the stack: nothing requires it, and it is not among the modules
    assert "beacon" not in p.requires and all(m.kind == "module" for m in p.modules)
    assert p.connectors[0].kind == "connector"


def test_an_overlay_gives_a_connector_its_settings_as_a_table(tmp_path):
    p = packmod.load(str(_overlay(tmp_path, attach="")), run_code=False)
    assert p.connectors == []  # the connector is not attached unless the overlay names it
    root = _overlay(tmp_path, attach='', name="withsettings")
    _attach(root, '[connectors.beacon]\nsite = "north"\nlimit = 3\n')
    p = packmod.load(str(root))
    assert [c.id for c in p.connectors] == ["beacon"]
    assert p.connector_settings == {"beacon": {"site": "north", "limit": 3}}
    assert conn.settings(p, "beacon") == {"site": "north", "limit": 3} and conn.settings(p, "other") == {}


@pytest.mark.parametrize("attach, message", [
    ('connectors = "beacon"\n', "connectors is a list"),
    ('connectors = ["beacon", "beacon"]\n', "names a connector twice"),
    ('connectors = ["Beacon!"]\n', "by id"),
    ('connectors = ["nothing-like-it"]\n', "no connector at nothing-like-it"),
    ('connectors = [3]\n', "by id"),
])
def test_a_badly_named_connector_is_refused_in_words(tmp_path, attach, message):
    with pytest.raises((ValueError, FileNotFoundError), match=message):
        packmod.load(str(_overlay(tmp_path, attach=attach)), run_code=False)


def test_a_table_of_settings_must_be_tables(tmp_path):
    root = _overlay(tmp_path, attach="")
    _attach(root, '[connectors]\nbeacon = 3\n')
    with pytest.raises(ValueError, match="connectors.beacon is a table"):
        packmod.load(str(root), run_code=False)


def test_a_connector_is_refused_by_an_overlay_without_the_modules_it_needs(tmp_path):
    _connector(tmp_path, lambda d: _connector_says(d, needs=["kit", "accounts"]))
    with pytest.raises(ValueError, match=r"the connector beacon needs accounts, which the overlay does not require"):
        packmod.load(str(_overlay(tmp_path)), run_code=False)


def test_a_connector_is_refused_when_what_it_needs_is_too_old(tmp_path):
    _connector(tmp_path, lambda d: _connector_says(d, needs=["kit>=9"]))
    with pytest.raises(ValueError, match=r"the connector beacon needs kit 1 \(needs 9 or later\)"):
        packmod.load(str(_overlay(tmp_path)), run_code=False)


def test_a_connector_may_not_have_a_modules_id(tmp_path, monkeypatch):
    modules = tmp_path / "modules"
    shutil.copytree(HERE / "thin-modules", modules, ignore=IGNORE)
    shutil.copytree(modules / "kit", modules / "beacon")
    defs.write(modules / "beacon" / "module", {"module": {"id": "beacon", "name": "Beacon", "version": "1",
                                                          "requires_core": "1", "requires": []}})
    for sub in ("types", "workflows", "views"):
        shutil.rmtree(modules / "beacon" / sub)
    (modules / "beacon" / "pack.py").unlink()
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)
    root = _overlay(tmp_path)
    defs.edit(root / "pack", lambda d: d["organization"].update(requires=["kit", "beacon"]))
    with pytest.raises(ValueError, match="has the id of a module the organization has"):
        packmod.load(str(root), run_code=False)


def test_a_connector_adds_only_to_the_modules_it_needs(tmp_path, monkeypatch):
    modules = tmp_path / "modules"
    shutil.copytree(HERE / "thin-modules", modules, ignore=IGNORE)
    extra = modules / "extra"
    (extra / "types").mkdir(parents=True)
    defs.write(extra / "module", {"module": {"id": "extra", "name": "Extra", "version": "1", "requires_core": "1",
                                              "requires": []}})
    (extra / "types" / "Gizmo.toml").write_text('id = "Gizmo"\nlabel = "Gizmo"\nextends = "Record"\n'
                                                '[[field]]\nname = "name"\nlabel = "Name"\ntype = "string"\n')
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)
    root = _overlay(tmp_path)
    defs.edit(root / "pack", lambda d: d["organization"].update(requires=["kit", "extra"]))

    def adds_to_gizmo(d):
        (d / "extends" / "types" / "Gizmo.toml").write_text('[[field]]\nname = "tag"\nlabel = "Tag"\ntype = "string"\n')
    _connector(tmp_path, adds_to_gizmo)
    # the overlay has the extra module, but the connector does not need it: refused
    with pytest.raises(ValueError, match=r"adds to the type Gizmo, which is the extra's: a connector adds only to "
                                         r"those of the modules it needs"):
        packmod.load(str(root), run_code=False)
    # once it needs it, it may
    _connector_says(tmp_path / "outside" / "beacon", needs=["kit", "extra"])
    assert [c.id for c in packmod.load(str(root), run_code=False).connectors] == ["beacon"]


def test_a_connector_may_not_add_to_what_no_module_it_needs_has(tmp_path):
    def adds(d):
        (d / "extends" / "types" / "Nothing.toml").write_text('[[field]]\nname = "x"\nlabel = "X"\ntype = "string"\n')
    _connector(tmp_path, adds)
    with pytest.raises(ValueError, match=r"adds to the type Nothing, which is no part of the organization's"):
        packmod.load(str(_overlay(tmp_path)), run_code=False)


def test_a_connector_may_not_add_to_the_overlay_s_own_definitions(tmp_path):
    root = _overlay(tmp_path)
    (root / "types").mkdir()
    (root / "types" / "Own.toml").write_text('id = "Own"\nlabel = "Own"\nextends = "Record"\n'
                                             '[[field]]\nname = "name"\nlabel = "Name"\ntype = "string"\n')

    def adds(d):
        (d / "extends" / "types" / "Own.toml").write_text('[[field]]\nname = "x"\nlabel = "X"\ntype = "string"\n')
    _connector(tmp_path, adds)
    with pytest.raises(ValueError, match=r"adds to the type Own, which is the organization's"):
        packmod.load(str(root), run_code=False)


def test_a_connector_may_not_add_what_the_organization_already_has(tmp_path):
    _connector(tmp_path, lambda d: defs.edit(d / "connector", lambda x: x["groups"][0].update(id="kit-lead")))
    with pytest.raises(ValueError, match="groups kit-lead already exist"):
        packmod.load(str(_overlay(tmp_path)))


# ------------------------------------------------------------------------------------------------ in a hub
def _installed(tmp_path, attach='connectors = ["beacon"]\n'):
    root = _overlay(tmp_path, attach=attach)
    state = tmp_path / "state"
    hub = Hub(state, pack=str(root))
    hub.install(str(root))
    return state, root, hub


def test_an_installed_connector_brings_its_definitions_and_its_additions(tmp_path):
    _, _, hub = _installed(tmp_path)
    assert hub.db.get_setting("modules") == ["spaces", "kit"] and hub.db.get_setting("connectors") == ["beacon"]
    assert hub._owner_of("type", "BeaconSignal") == "beacon" and hub._owner_of("workflow", "beacon-follow") == "beacon"
    assert hub._owner_of("skill", "beacon-note") == "beacon" and hub._owner_of("view", "beacon-signals") == "beacon"
    assert {r["id"] for r in hub.roles()} >= {"beacon-reader", "kit-lead"}
    widget = hub._def_row("type", "Widget")["source"]
    assert "beacon_state" in widget and definitions.added_by(widget) == ["beacon"]  # what it adds to a module's type
    assert hub._owner_of("type", "Widget") == "kit"
    ev = hub.track.trusted({"action": "connector.installed"})
    assert [e["subject"] for e in ev] == ["connector:beacon"]
    assert ev[0]["data"]["digest"] == hub.pack.connectors[0].digest
    assert hub.module_requires("beacon") == ["kit"]  # its types stand on the module it needs
    assert hub.code_not_running("type", "BeaconSignal") is None
    assert hub.track.verify()["ok"]


def test_a_hub_opens_with_its_connector_running_as_reviewed(tmp_path):
    state, _, hub = _installed(tmp_path)
    again = Hub(state)
    assert again.connector_problems == {} and [c.id for c in again.pack.connectors] == ["beacon"]
    assert "beacon.ping" in again.pack.actions and "beacon.sync" in again.pack.ticks
    assert again.pack.connectors[0].digest == hub.pack.connectors[0].digest


def test_a_connector_that_changed_on_disk_is_not_run_until_reviewed(tmp_path):
    d = _connector(tmp_path)
    state, root, hub = _installed(tmp_path)
    (d / "lib" / "helper.py").write_text("def shout(word):\n    return 'changed'\n")
    again = Hub(state)
    assert "beacon" in again.connector_problems and "not run" in again.connector_problems["beacon"]
    assert "beacon.ping" not in again.pack.actions and again.pack.connectors[0].module is None
    assert "not the code that was installed" in again.code_not_running("type", "BeaconSignal") \
        or "beacon" in again.code_not_running("type", "BeaconSignal")
    assert "beacon connector" in again.provider_missing("beacon-signals")
    assert again.track.trusted({"action": "connector.refused"})
    assert Hub(state).connector_problems  # still, and said once on the track
    assert len(again.track.trusted({"action": "connector.refused"})) == 1


def _upgraded(state):
    """The overlay as its folder now says it, reviewed by one policy owner, put into force by another, opened again."""
    from conftest import M
    hub = Hub(state)
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.review_pack(M(hub, owners[0]))
    hub.upgrade_pack(M(hub, owners[1]))
    return Hub(state)


def test_a_connector_the_overlay_names_but_nobody_installed_is_left_out(tmp_path):
    state, root, hub = _installed(tmp_path, attach="")
    _attach(root, 'connectors = ["beacon"]\n')
    again = _upgraded(state)  # the overlay that names it is put into force; the connector itself is still not installed
    assert "never installed" in again.connector_problems["beacon"] and again.pack.connectors == []
    assert "beacon.ping" not in again.pack.actions


def test_the_connector_s_settings_are_pinned_with_the_overlay_s_own(tmp_path):
    root = _overlay(tmp_path, attach="")
    _attach(root, '[connectors.beacon]\nsite = "north"\n')
    state = tmp_path / "state"
    hub = Hub(state, pack=str(root))
    hub.install(str(root))
    assert hub.db.get_setting("pack_config")["connector_settings"] == {"beacon": {"site": "north"}}
    assert conn.settings(hub.pack, "beacon") == {"site": "north"}
    # the files then change: what was put into force holds until a reviewed upgrade
    defs.edit(root / "pack", lambda d: d["connectors"]["beacon"].update(site="south"))
    again = Hub(state)
    assert conn.settings(again.pack, "beacon") == {"site": "north"} and again.overlay_state()["differs"]


def test_a_changed_connector_is_reviewed_by_one_policy_owner_and_put_into_force_by_another(tmp_path):
    from conftest import M
    from nova.hub import Denied, Invalid
    d = _connector(tmp_path)
    state, root, hub = _installed(tmp_path)
    assert [(c["id"], c["changed"], c["running"]) for c in hub.connector_status()] == [("beacon", False, True)]
    # new code, and a new skill and a changed one on disk
    (d / "lib" / "helper.py").write_text("def shout(word):\n    return 'changed'\n")
    (d / "skills" / "beacon-extra.json").write_text((d / "skills" / "beacon-note.json").read_text()
                                                    .replace("beacon-note", "beacon-extra"))
    again = Hub(state)
    assert "beacon" in again.connector_problems and "beacon.ping" not in again.pack.actions
    (status,) = again.connector_status()
    assert status["changed"] and not status["running"] and status["reviewed_by"] == []
    owners = [m["id"] for m in again.members("person") if again.is_policy_owner(m)]
    assert len(owners) == 2
    with pytest.raises(Denied, match="has not been reviewed by another"):
        again.upgrade_connector(M(again, owners[1]), "beacon")
    again.approve_connector_code(M(again, owners[0]), "beacon")
    with pytest.raises(Denied, match="has not been reviewed by another"):
        again.upgrade_connector(M(again, owners[0]), "beacon")  # the reviewer does not also put it into force
    out = again.upgrade_connector(M(again, owners[1]), "beacon")
    assert out["connector"] == "beacon" and "skill beacon-extra" in out["added"]
    assert not again.connector_problems and \
        again.pack.actions["beacon.ping"](None, None, None, None, None) == {"said": "changed"}
    after = Hub(state)  # a later start runs the code that was reviewed and put into force
    assert after.connector_problems == {} and not after.connector_status()[0]["changed"]
    assert [e["subject"] for e in after.track.trusted({"action": "connector.upgraded"})] == ["connector:beacon"]
    assert after.track.verify()["ok"]
    with pytest.raises(Invalid, match="is the one in force"):
        after.upgrade_connector(M(after, owners[1]), "beacon")


def test_what_a_connector_changes_counts_for_nobody_else_until_it_is_committed(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from conftest import M
    from test_change_apart import undone_then_made
    from test_reach_core import AT_FIRST
    d = _connector(tmp_path)
    state, root, _ = _installed(tmp_path, attach="")
    _attach(root, 'connectors = ["beacon"]\n')
    hub = _upgraded(state)
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    with ThreadPoolExecutor(1) as other:
        hub.approve_connector_code(M(hub, owners[0]), "beacon")
        undone_then_made(hub, other, monkeypatch, lambda: hub.install_connector(M(hub, owners[1]), "beacon"), "type.installed")
        assert hub.scoped_types() == AT_FIRST
        (d / "types" / "BeaconCrew.json").write_text(json.dumps({
            "id": "BeaconCrew", "label": "Beacon crew", "plural": "Beacon crews", "scheme": "beacon", "title": "{name}",
            "members": {"field": "people"},
            "field": [{"name": "name", "required": True}, {"name": "people", "type": "member", "list": True}]}))
        hub = Hub(state)
        hub.approve_connector_code(M(hub, owners[0]), "beacon")
        undone_then_made(hub, other, monkeypatch, lambda: hub.upgrade_connector(M(hub, owners[1]), "beacon"), "type.installed")
    assert hub.scoped_types() == {**AT_FIRST, "BeaconCrew": "people"}


def test_a_connector_s_screens_go_in_before_the_types_that_name_them(tmp_path):
    from conftest import M
    d = _connector(tmp_path)
    state, root, hub = _installed(tmp_path)
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]

    def upgraded(field):
        """The connector with one more type and one more screen, which shows the type's ``field``."""
        signal = json.loads((HERE / "connectors" / "beacon" / "types" / "BeaconSignal.json").read_text())
        signal["field"].append({"name": field, "label": field.title(), "type": "string", "required": True})
        (d / "types" / "BeaconPing.json").write_text(json.dumps({
            **signal, "id": "BeaconPing", "label": "Ping", "plural": "Pings", "screens": {"create": "beacon-intake"}}))
        (d / "screens").mkdir(exist_ok=True)
        (d / "screens" / "beacon-intake.json").write_text(json.dumps(
            {"id": "beacon-intake", "title": "Beacon intake", "tab": [{"fields": ["name", field]}]}))
        again = Hub(state)
        again.approve_connector_code(M(again, owners[0]), "beacon")
        return again, again.upgrade_connector(M(again, owners[1]), "beacon")
    again, out = upgraded("colour")
    assert out["added"] == ["screen beacon-intake", "type BeaconPing"] and out["proposed"] == []
    assert "colour" in again.screen_for(again.record_type("BeaconPing"), "create").fields
    again, out = upgraded("tone")   # both change, and neither fits the other as it was: they come into force as one
    assert out["changed"] == ["screen beacon-intake", "type BeaconPing"] and out["proposed"] == []
    assert "tone" in again.screen_for(again.record_type("BeaconPing"), "create").fields
    (d / "screens" / "beacon-intake.json").rename(d / "screens" / "intake.json")
    (d / "screens" / "intake.json").write_text((d / "screens" / "intake.json").read_text().replace("beacon-intake", "intake"))
    with pytest.raises(ValueError, match="screen ids start with 'beacon-': intake"):
        conn.load_connector("beacon")


def test_a_connector_the_overlay_names_later_is_reviewed_and_installed_by_two_policy_owners(tmp_path):
    from conftest import M
    from nova.hub import Denied
    state, root, hub = _installed(tmp_path, attach="")
    _attach(root, 'connectors = ["beacon"]\n')
    (status,) = Hub(state).connector_status()  # the folder names it, not yet the overlay in force: already to be reviewed
    assert status["id"] == "beacon" and status["waiting"] and status["installed"] is False
    again = _upgraded(state)
    assert "never installed" in again.connector_problems["beacon"]
    (status,) = again.connector_status()
    assert status["id"] == "beacon" and not status["running"] and status["installed"] is False
    owners = [m["id"] for m in again.members("person") if again.is_policy_owner(m)]
    with pytest.raises(Denied, match="has not been reviewed by another"):
        again.install_connector(M(again, owners[1]), "beacon")
    again.approve_connector_code(M(again, owners[0]), "beacon")
    again.install_connector(M(again, owners[1]), "beacon")
    assert not again.connector_problems and "beacon.ping" in again.pack.actions
    assert again._owner_of("type", "BeaconSignal") == "beacon" and "beacon_state" in again._def_row("type", "Widget")["source"]
    after = Hub(state)
    assert after.connector_problems == {} and [c.id for c in after.pack.connectors] == ["beacon"]
    assert after.db.get_setting("connectors") == ["beacon"] and after.track.verify()["ok"]


def test_a_connector_that_renames_a_type_keeps_its_records_through_the_upgrade(tmp_path):
    """``replaces_types`` in a connector's ``[connector]``: the upgrade turns each record of the old type into one of the
    new, in place (same id and key), and retires the old type."""
    from conftest import M
    d = _connector(tmp_path)
    state, root, hub = _installed(tmp_path)
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    made = hub.create_record(M(hub, owners[0]), "BeaconSignal", {"name": "North light", "serial": "N-1", "strength": 3})
    old_ref, key = f"BeaconSignal/{made['id']}", hub.key_of(f"BeaconSignal/{made['id']}")
    for path in [d / "types" / "BeaconSignal.json", d / "views" / "beacon-signals.json"]:
        path.write_text(path.read_text().replace("BeaconSignal", "BeaconPing"))
    (d / "types" / "BeaconSignal.json").rename(d / "types" / "BeaconPing.json")
    _connector_says(d, replaces_types={"BeaconPing": "BeaconSignal"})
    again = Hub(state)
    again.approve_connector_code(M(again, owners[0]), "beacon")
    out = again.upgrade_connector(M(again, owners[1]), "beacon")
    assert out["retyped"] == {"BeaconPing": 1}
    new_ref = f"BeaconPing/{made['id']}"
    assert again.records.read("BeaconPing", made["id"])["resourceType"] == "BeaconPing"
    assert again.db.records.exists({"_id": new_ref}) and not again.db.records.exists({"_id": old_ref})
    assert again.key_of(new_ref) == key and again.renamed_type("BeaconSignal") == "BeaconPing"
    assert again.record_type("BeaconSignal") is None or again.record_type("BeaconSignal").id == "BeaconPing"
    assert again.track.verify()["ok"] and again.track.trusted({"action": "record.retyped"})
    assert not Hub(state).connector_problems


def test_nova_overlay_status_review_and_upgrade_cover_the_connectors(tmp_path, monkeypatch, capsys):
    from nova import cli
    d = _connector(tmp_path)
    state, root, hub = _installed(tmp_path)
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
    monkeypatch.setattr(cli, "_need_overlay", lambda args: None)
    args = type("A", (), {"as_member": None, "lock_out": False})()
    cli.cmd_overlay_status(args)
    assert "connector beacon" in capsys.readouterr().out
    (d / "lib" / "helper.py").write_text("def shout(word):\n    return 'changed'\n")
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    cli.cmd_overlay_status(args)
    assert "not reviewed yet" in capsys.readouterr().out
    args.as_member = owners[0]
    cli.cmd_overlay_review(args)
    assert "reviewed the beacon connector" in capsys.readouterr().out
    args.as_member = owners[1]
    cli.cmd_overlay_upgrade(args)
    assert "the beacon connector 1 is in force" in capsys.readouterr().out


def test_a_connector_is_read_as_a_connector_with_its_settings_without_running_any_code(tmp_path):
    """What ``nova overlay status`` and a plan read: the connector's definitions and the overlay's table of settings for
    it, with no code run (neither the connector's nor the modules'), and never as a module."""
    c = conn.load_connector("beacon", run_code=False)
    assert c.kind == "connector" and c.id == "beacon" and c.requires == ["kit"] and c.module is None
    assert set(c.type_sources) == {"BeaconSignal"} and set(c.extensions) >= {("type", "Widget")}
    with pytest.raises(FileNotFoundError):
        packmod.load_module("beacon")  # it is not a module
    root = _overlay(tmp_path, attach="")
    _attach(root, '[connectors.beacon]\nsite = "north"\nstand_in = true\n')
    p = packmod.load(str(root), run_code=False, run_modules=False)
    assert [c.id for c in p.connectors] == ["beacon"] and "beacon" in p.connector_settings
    assert "beacon" not in {m.id for m in p.modules} and p.panels == {} and p.pages == {}  # nothing of its code
    assert conn.settings(p, "beacon")["stand_in"] is True and conn.settings(p, "beacon")["site"] == "north"


# --------------------------------------------------------------------------------- declared parameters and the own. name
def _append(d: Path, text: str) -> None:
    (d / "pack.py").write_text((d / "pack.py").read_text() + text)


def test_a_connector_declares_the_parameters_of_its_own_actions_only(tmp_path):
    _connector(tmp_path, lambda d: _append(d, '\nACTION_PARAMS = {"beacon.ping": [{"name": "to", "type": "string"}]}\n'))
    assert conn.load_connector("beacon").action_params["beacon.ping"][0]["name"] == "to"
    # the load is the only check a connector gets (add_connector makes none): a core action, or a bad spec, is refused there
    _connector(tmp_path / "b", lambda d: _append(d, '\nACTION_PARAMS = {"message.send": []}\n'))
    with pytest.raises(ValueError, match="ACTION_PARAMS names message.send"):
        conn.load_connector("beacon")
    _connector(tmp_path / "c", lambda d: _append(d, '\nACTION_PARAMS = {"beacon.ping": [{"name": "a", "type": "table"}]}\n'))
    with pytest.raises(ValueError, match="unknown type 'table'"):
        conn.load_connector("beacon")


def test_the_table_a_part_declares_is_the_table_that_runs(tmp_path):
    _connector(tmp_path, lambda d: _append(d, '\nACTION_PARAMS = {}\nACTION_PARAMS["beacon.ping"] = []\n'))
    with pytest.raises(ValueError, match="ACTION_PARAMS as pack.py runs it is not the literal table it declares"):
        conn.load_connector("beacon")


def test_a_table_built_in_code_is_named_when_the_code_is_not_run(tmp_path):
    _connector(tmp_path, lambda d: _append(d, '\nACTION_PARAMS = dict(a=1)\n'))
    assert any("ACTION_PARAMS" in b for b in conn.load_connector("beacon", run_code=False).built)
    assert not conn.load_connector("beacon", run_code=False).action_params


def test_own_is_reserved_and_no_connector_takes_it_by_name_or_by_an_action(tmp_path):
    _connector(tmp_path, lambda d: _append(d, '\nACTIONS["own.sneaky"] = _ping\n'))
    with pytest.raises(ValueError, match="own is reserved.*own.sneaky"):
        conn.load_connector("beacon")
    top = tmp_path / "named" / "own"
    shutil.copytree(HERE / "connectors" / "beacon", top, ignore=IGNORE)
    with pytest.raises(ValueError, match="own is reserved"):
        conn.load_connector(str(top), run_code=False)


def test_the_owner_upgrades_and_installs_a_connector_alone_on_their_own_review(tmp_path):
    """Issue 121: the owner's own review and a reason put a connector into force; the events say so."""
    from conftest import M
    from nova.hub import Denied
    d = _connector(tmp_path)
    state, root, hub = _installed(tmp_path)
    (d / "lib" / "helper.py").write_text("def shout(word):\n    return 'changed'\n")
    again = Hub(state)
    lee = M(again, "lee")
    again.approve_connector_code(lee, "beacon")
    with pytest.raises(Denied, match="has not been reviewed by another"):
        again.upgrade_connector(lee, "beacon")
    again.upgrade_connector(lee, "beacon", "the other owner is away")
    ev = again.track.trusted({"action": "connector.upgraded"})[-1]
    assert ev["data"]["alone"] == "owner" and "approved alone" in ev["data"]["signed"]["meaning"]


def test_the_owner_installs_a_connector_the_overlay_names_later_alone_on_their_own_review(tmp_path):
    from conftest import M
    from nova.hub import Denied
    state2, root2, hub2 = _installed(tmp_path, attach="")
    _attach(root2, 'connectors = ["beacon"]\n')
    third = _upgraded(state2)
    lee = M(third, "lee")
    with pytest.raises(Denied, match="has not been reviewed by another"):
        third.install_connector(lee, "beacon", "unreviewed")
    third.approve_connector_code(lee, "beacon")
    third.install_connector(lee, "beacon", "the other owner is away")
    assert third.track.trusted({"action": "connector.installed"})[-1]["data"]["alone"] == "owner"
