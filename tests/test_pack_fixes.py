"""A running hub runs a module only as it was reviewed and installed, and swaps modules in whole."""
import shutil

import pytest

import defs
from conftest import M, remove_module, workshop_overlay
from nova.hub import Invalid
from oldhub import lose_copies


def _served(tmp_path, monkeypatch):
    """A served hub and a command line on the same database, with a copy of the dms module that the test may edit."""
    from nova import pack as packmod
    from nova.hub import Hub
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    mods = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR / "dms", mods / "dms", ignore=shutil.ignore_patterns("__pycache__"))  # the module under test
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    overlay = workshop_overlay()
    served = Hub(tmp_path / "served", pack=overlay)
    served.install(overlay)
    return served, Hub(tmp_path / "cli"), mods / "dms"


def test_a_module_whose_definitions_changed_on_disk_runs_as_reviewed_and_never_as_changed(tmp_path, monkeypatch):
    """pack.py is the same, but a definition was edited after the review: the copy that was reviewed runs; without it the module
    is not run, and it says why."""
    from nova.hub import Hub
    served, cli, d = _served(tmp_path, monkeypatch)
    cli.approve_module_code(M(cli, "amara"), "dms")
    cli.install_module(M(cli, "rana"), "dms")
    defs.edit(d / "workflows" / "dms-document", lambda w: w.update(title=w["title"] + " (edited)"))  # edited after the review
    kept = Hub(tmp_path / "kept")
    m = next(m for m in kept.pack.modules if m.id == "dms")
    assert "dms" not in kept.module_problems and "(edited)" not in m.workflow_sources["dms-document"]
    lose_copies(cli, "dms")
    st = served.module_status("dms")
    assert st["state"] == "not_running" and "reviewed" in st["why"]
    assert "dms" not in {m.id for m in served.pack.modules}
    assert any(e["action"] == "module.refused" for e in served.track.list(limit=20))
    again = Hub(tmp_path / "again")  # a hub that starts now refuses it too
    assert "dms" in again.module_problems and "dms" not in {m.id for m in again.pack.modules}


def test_a_reload_puts_the_new_modules_in_place_whole(tmp_path, monkeypatch):
    """Another thread holding the organization while modules reload sees the old modules or the new, never half."""
    served, cli, _ = _served(tmp_path, monkeypatch)
    before = served.pack
    had = (list(before.modules), dict(before.actions), dict(before.guards))
    cli.approve_module_code(M(cli, "amara"), "dms")
    cli.install_module(M(cli, "rana"), "dms")
    assert served.sync_modules()
    assert served.pack is not before and "dms" in {m.id for m in served.pack.modules}
    assert (before.modules, before.actions, before.guards) == had  # what a reader held is as it was
    loaded = served.pack
    remove_module(cli, M(cli, "rana"), "dms", "not used")
    assert served.sync_modules()
    assert "dms" in {m.id for m in loaded.modules} and "dms" not in {m.id for m in served.pack.modules}


# ------------------------------------------------------------------------------------------- a module whose folder is gone
def _tiny(mods, name, version="1", requires=()):
    """A one-type module of its own in the scratch modules directory (``TinyA`` for ``tiny-a``)."""
    import json
    type_id = "".join(part.title() for part in name.split("-"))
    (mods / name / "types").mkdir(parents=True, exist_ok=True)
    (mods / name / "module.json").write_text(json.dumps({
        "module": {"requires_core": "1.1", "id": name, "name": name, "version": version, "changes": [f"Version {version}."],
                   "summary": "A tiny module.", "requires": list(requires)},
        "schemes": [{"id": name, "name": name, "description": "Tiny.", "record_types": [type_id]}]}))
    (mods / name / "types" / f"{type_id}.json").write_text(json.dumps({
        "id": type_id, "key": "TY" + type_id[-1].upper(), "label": type_id, "plural": type_id + "s", "scheme": name,
        "title": "{name}", "field": [{"name": "name", "required": True}]}))
    (mods / name / "pack.py").write_text("X = 1\n")
    return type_id


def _firm_with(tmp_path, monkeypatch, *names):
    """The workshop with the tiny modules ``names`` (each requiring the one before it) installed, from a scratch modules
    directory; the state is ``tmp_path / "state"``."""
    from nova import pack as packmod
    from nova.hub import Hub
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    mods = tmp_path / "modules"
    mods.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    overlay = workshop_overlay()
    hub = Hub(tmp_path / "state", pack=overlay)
    hub.install(overlay)
    for i, name in enumerate(names):
        _tiny(mods, name, requires=names[i - 1:i] if i else ())
        hub.approve_module_code(M(hub, "amara"), name)
        hub.install_module(M(hub, "rana"), name)
    return hub, mods


def test_a_module_whose_folder_is_gone_starts_named_keeps_its_records_and_may_be_removed(tmp_path, monkeypatch):
    """A module the database says is installed but whose folder is no longer in the modules directory (a module the
    release dropped): it runs from the copy the database keeps. With no copy either, the hub starts, names it in
    ``module_problems``, keeps its definitions and records readable, and a policy owner removes it."""
    from nova.hub import Hub
    hub, mods = _firm_with(tmp_path, monkeypatch, "tiny-a")
    made = hub.create_record({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, "TinyA", {"name": "first"})
    shutil.rmtree(mods / "tiny-a")
    again = Hub(tmp_path / "state")
    assert not again.module_problems and "tiny-a" in {m.id for m in again.pack.modules}
    lose_copies(again, "tiny-a")
    again = Hub(tmp_path / "state")
    assert "tiny-a" in again.installed_modules() and "tiny-a" in again.module_problems
    assert "tiny-a" not in {m.id for m in again.pack.modules}
    assert again.record_type("TinyA") is not None and again.records.read("TinyA", made["id"])["name"] == "first"
    remove_module(again, M(again, "rana"), "tiny-a", "no longer shipped")
    assert "tiny-a" not in again.installed_modules() and again.records.read("TinyA", made["id"])["name"] == "first"
    after = Hub(tmp_path / "state")
    assert "tiny-a" not in after.installed_modules() and "tiny-a" not in after.module_problems


def test_a_missing_module_another_one_was_upgraded_away_from_needing_does_not_hold_it_in(tmp_path, monkeypatch):
    """tiny-b needed tiny-a when it was installed; its next version does not (a module may stop needing one that is later
    dropped). Once tiny-a's folder and copy are gone, tiny-b still runs and tiny-a is removed without removing tiny-b first."""
    from nova.hub import Hub
    hub, mods = _firm_with(tmp_path, monkeypatch, "tiny-a", "tiny-b")
    with pytest.raises(Invalid, match="tiny-b builds on tiny-a"):  # while it needs it, it is held in
        hub.uninstall_module(M(hub, "rana"), "tiny-a", "not used")
    _tiny(mods, "tiny-b", version="2")  # no requires
    hub.approve_module_code(M(hub, "amara"), "tiny-b")
    hub.upgrade_module(M(hub, "rana"), "tiny-b")
    shutil.rmtree(mods / "tiny-a")
    lose_copies(hub, "tiny-a")
    again = Hub(tmp_path / "state")
    assert "tiny-a" in again.module_problems and "tiny-b" not in again.module_problems
    assert "tiny-b" in {m.id for m in again.pack.modules} and again.record_type("TinyB") is not None
    remove_module(again, M(again, "rana"), "tiny-a", "no longer shipped")
    assert "tiny-a" not in again.installed_modules() and "tiny-b" in again.installed_modules()
    assert "tiny-b" in {m.id for m in again.pack.modules}
