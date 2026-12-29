"""Document control ships no group, no grant and no access class of its own: it declares its schemes (a name and a
description each) and its types name them, and the organization's access lists say who views, creates, edits, deletes
and moves what, who starts each workflow and who takes each exit. The groups and the lists these tests run on are the
test organizations' (tests/packs/workshop and tests/packs/flows), as a client overlay's are its own."""
from builders import dms as dms_data
import json
import shutil
from pathlib import Path

import pytest

from conftest import M, workshop_overlay
from nova import pack as packmod, remarks
from nova.contract import CORE_CONTRACT
from nova.hub import Hub



def install(hub, name):
    hub.approve_module_code(M(hub, "amara"), name)
    return hub.install_module(M(hub, "rana"), name)


MODULE = Path(packmod.MODULES_DIR) / "dms"


def test_the_module_ships_schemes_and_no_roles_grants_or_access_classes():
    doc = json.loads((MODULE / "module.json").read_text())
    assert not {"roles", "groups", "grants", "data_classes", "access"} & set(doc)
    assert [s["id"] for s in doc["schemes"]] == ["documents"]
    assert all(s["name"] and s["description"] for s in doc["schemes"])
    needs, has = ([int(n) for n in v.split(".")] for v in (doc["module"]["requires_core"], CORE_CONTRACT))
    assert [1, 146] <= needs <= has   # the core whose spaces it keeps its documents in (#555) at least, and none that isn't there yet
    m = packmod.load_module("dms", run_code=False)
    assert m.roles == [] and [d["id"] for d in m.data_classes] == ["documents"]


def test_its_types_name_a_scheme_and_none_an_access_class():
    for path in sorted((MODULE / "types").glob("*.json")):
        doc = json.loads(path.read_text())
        assert "data_class" not in doc and doc["scheme"] == "documents", path.name


def test_its_workflows_name_no_role_for_their_work_and_no_starter():
    for path in sorted((MODULE / "workflows").glob("*.json")):
        doc = remarks.raw(path.read_text())
        assert "starters" not in (doc.get("trigger") or {}), path.name
        for state in doc.get("state") or []:
            assert not [w["id"] for w in state.get("work") or [] if "role" in w], (path.name, state.get("id"))


def test_the_test_data_puts_the_policy_owners_in_the_groups_its_work_is_for(hub):
    install(hub, "dms")
    rana = M(hub, "rana")
    assert not {"document-controller", "document-author"} & set(hub.member("rana")["roles"])
    dms_data.build(hub)
    assert {"document-controller", "document-author"} <= set(hub.member("rana")["roles"])
    assert hub.allowed(rana, "edit", ("type", "Document")) and hub.allowed(rana, "create", ("type", "Space"))


def _person_in(hub, group):
    probe = {"id": f"probe-{group}", "kind": "person", "status": "active", "roles": [group]}
    hub.authz.write([(f"group:{group}", "member", f"member:{probe['id']}")])
    return probe


def test_the_test_organization_gives_the_lists_a_module_that_names_none(hub):
    install(hub, "dms")
    assert hub.exit_groups("dms-document", "approve") == ["document-controller"]
    assert hub.exit_groups("dms-document", "send") == ["document-author"]
    author, controller = _person_in(hub, "document-author"), _person_in(hub, "document-controller")
    assert hub.allowed(author, "edit", ("type", "Document")) and hub.allowed(controller, "edit", ("type", "Document"))
    assert hub.allowed(controller, "create", ("type", "Space"))
    assert not hub.allowed(author, "create", ("type", "Space"))   # only a controller makes a space
    assert hub.allowed(author, "start", ("workflow", "dms-use-template"))
    assert not hub.allowed(author, "start", ("workflow", "dms-folder-to-template"))


def test_an_organization_may_list_the_groups_of_a_scheme_whose_module_it_installs_later_and_not_one_nothing_declares(tmp_path):
    here = Path(workshop_overlay())
    assert "documents" in remarks.raw((here / "pack.json").read_text())["access"]["schemes"]
    assert packmod.load(str(here), run_code=False).access["schemes"]["documents"]["edit"]   # no dms installed: still read
    copy = tmp_path / "workshop"
    shutil.copytree(here, copy)
    doc = remarks.raw((copy / "pack.json").read_text())
    doc["access"]["schemes"]["documnts"] = doc["access"]["schemes"].pop("documents")
    (copy / "pack.json").write_text(remarks.dumps(doc))
    with pytest.raises(ValueError, match=r"there is no scheme 'documnts' \(did you mean 'documents'\?\)"):
        packmod.load(str(copy), run_code=False)


def test_a_hub_without_the_module_still_opens_with_its_lists(hub):
    assert isinstance(hub, Hub) and not any(m.id == "dms" for m in hub.pack.modules)
    assert hub.exit_groups("dms-document", "approve") == ["document-controller"]   # the lists wait for the module
