"""Spaces are a module every organization has, because the base organization requires it (#555): a type says that its records are spaces,
whatever they hold, and the core knows them by that."""

import json
import shutil
from pathlib import Path

import pytest

import defs
from conftest import M
from nova import pack as packmod
from nova import schema
from nova.hub import member_ref
from nova.workflows import DefinitionError
from test_module_added_pages import _get

MODULE = Path(__file__).resolve().parent.parent / "modules" / "spaces"


def test_an_organization_that_requires_no_module_has_spaces_and_says_who_makes_one(hub):
    """The workshop: no document control, so all a space may hold is the module's own pictures."""
    assert hub.installed_modules() == ["spaces"] and hub._owner_of("type", "Space") == "spaces"
    assert hub.space_types() == ["Space"] and hub.outline_kinds("Space") == ["SpacePicture"]
    assert hub.may_read(M(hub, "liam"), "Space") and not hub.allowed(M(hub, "liam"), "create", ("type", "Space"))   # by its lists
    hub.authz.write([("group:document-controller", "member", member_ref("rana"))])
    made = hub.create_record(M(hub, "rana"), "Space", {**hub.space_defaults("Space"), "name": "Spring open house", "description": "What we plan for it."})
    assert hub.key_of(f"Space/{made['id']}") == "SPACE-1"
    assert [n["rec"]["name"] for n in hub.outline(M(hub, "liam"), "Space")] == ["Spring open house"]
    page = _get(hub, "liam", "/records/Space")
    assert 'data-tree="Space"' in page and "<table" not in page and "Spring open house" in page and "<h1>Spaces" in page


def test_a_type_says_its_records_are_spaces_and_a_space_is_kept_in_nothing():
    yard = {"id": "Yard", "extends": "Record", "label": "Yard", "scheme": "yards", "title": "{name}", "space": True,
            "field": [{"name": "name", "label": "Name", "required": True}]}
    assert schema.parse(json.dumps(yard)).space is True
    assert schema.parse(json.dumps({k: v for k, v in yard.items() if k != "space"})).space is False
    dock = {"id": "Dock", "extends": "Yard", "label": "Dock"}
    assert schema.parse_all({"Yard": json.dumps(yard), "Dock": json.dumps(dock)})["Dock"].space is True   # a type under one is one too
    for more, says in (({"owner": "Yard"}, "a space is above everything it holds"), ({"space": "yes"}, "space")):
        with pytest.raises(DefinitionError) as err:
            schema.parse(json.dumps({**yard, **more}))
        assert says in str(err.value) + str(getattr(err.value, "problems", ""))


def test_a_module_the_base_requires_is_found_beside_it_when_the_modules_directory_has_it_not(tmp_path, monkeypatch):
    mods, base = tmp_path / "elsewhere", tmp_path / "nova" / "base"
    mods.mkdir()
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    assert packmod.module_folder("spaces").name == "spaces" and packmod.module_folder("dms") is None   # required, and not
    shutil.copytree(packmod.BASE_DIR, base)
    monkeypatch.setattr(packmod, "BASE_DIR", base)
    assert packmod.module_folder("spaces") is None   # it is looked for beside the base organization in use
    shutil.copytree(MODULE, mods / "spaces")
    assert packmod.module_folder("spaces") == mods / "spaces"   # the directory in use comes first
    defs.edit(base / "base", lambda x: x.update(requires=[]))
    assert packmod.base_requires() == []
