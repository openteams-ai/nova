"""A module's record type that waits only because another installed module's type under it cannot be read goes into force with the
upgrade of that module, in one step, or neither does (#768)."""
import json
import shutil

import pytest

from conftest import M, tree_org
from nova import pack as packmod
from nova.hub import Invalid
from specs import space

BINDER_OLD = {"id": "Binder", "extends": "Folder", "key": "BIN", "label": "Binder", "plural": "Binders", "scheme": "documents", "owner": ["Space"],
              "title": "{title}",
              "field": [{"name": "status", "type": "choice", "choices": ["open", "shut"]}],
              "lifecycle": {"field": "status", "initial": "open", "locked": ["shut"],
                            "transition": [{"from": ["open"], "to": "shut", "label": "Shut it"},
                                           {"from": ["shut"], "to": "open", "label": "Open it"}]},
              "package": {"contents": ["Leaf"], "editable": ["open"], "locked": ["shut"]}}
BINDER_NEW = {**{k: v for k, v in BINDER_OLD.items() if k not in ("field", "lifecycle")}, "package": {"contents": ["Leaf"]},
              "workflow": {"id": "binder-keep"}}
LEAF = {"id": "Leaf", "extends": "Page", "key": "LEAF", "label": "Leaf", "plural": "Leaves", "scheme": "documents", "owner": ["Binder"],
        "title": "{title}"}
FLOW = {"id": "binder-keep", "title": "Keep a binder", "record": "Binder", "summary": "A binder, open or shut.", "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open", "contents": "open"}, {"id": "shut", "label": "Shut", "locked": True,
                                                                          "contents": "locked"}],
        "edge": [{"id": "shut", "from": "open", "to": "shut", "label": "Shut it"},
                 {"id": "open", "from": "shut", "to": "open", "label": "Open it"}]}
SEALED = {"id": "SealedBinder", "extends": "Binder", "key": "SEAL", "label": "Sealed binder", "plural": "Sealed binders", "title": "{title}"}
SEALED_OLD = {**SEALED, "lifecycle": {"abandoned": {"open": "open"}}}


def module(root, mid: str, version: str, requires: list, types: list, flows: list = ()) -> None:
    d = root / mid
    for sub, docs in (("types", types), ("workflows", list(flows))):
        shutil.rmtree(d / sub, ignore_errors=True)
        (d / sub).mkdir(parents=True)
        for doc in docs:
            (d / sub / f"{doc['id']}.json").write_text(json.dumps(doc))
    (d / "module.json").write_text(json.dumps({"module": {"requires_core": "1.333", "id": mid, "name": mid.title(), "version": version,
                                                          "summary": "Binders.", "changes": [f"{version}."], "requires": requires}}))


def put_in(hub, mid: str):
    hub.approve_module_code(M(hub, "amara"), mid)
    return hub.upgrade_module(M(hub, "rana"), mid) if mid in hub.installed_modules() else hub.install_module(M(hub, "rana"), mid)


@pytest.fixture
def shelf(hub, tmp_path, monkeypatch):
    """Both modules as they were, a binder and a sealed one, and then both new."""
    root = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR, root, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(packmod, "MODULES_DIR", root)
    tree_org(hub)
    module(root, "binder", "1", [], [BINDER_OLD, LEAF])
    module(root, "seals", "1", ["binder"], [SEALED_OLD])
    put_in(hub, "binder")
    put_in(hub, "seals")
    where = space(hub, "Yard")
    kept = {}
    for kind in ("Binder", "SealedBinder"):
        for state in ("open", "shut"):
            try:
                r = f"{kind}/" + hub.create_record(M(hub, "rana"), kind, {"title": f"{kind} {state}", "owned_by": {"reference": where}})["id"]
            except Invalid as exc:
                raise AssertionError(exc.problems) from None
            if state == "shut":
                hub.update_record(M(hub, "rana"), r, {"status": "shut"})
            kept[kind, state] = r
    module(root, "binder", "2", [], [BINDER_NEW, LEAF], [FLOW])
    module(root, "seals", "2", ["binder>=2"], [SEALED])
    return hub, kept


def holds(hub, kept: dict) -> dict:
    out = {}
    for (kind, state), r in kept.items():
        rec = hub.records.read(*r.split("/", 1))
        rt = hub.type_for(hub.record_type(kind), rec)
        out[kind, state] = (rec["status"], hub.package_hold(rt, rt.state_of(rec)), hub.package_governs(rt, rt.state_of(rec)),
                            hub.may(M(hub, "rana"), "edit", rec))
    return out


def test_it_goes_in_with_the_upgrade_that_makes_the_type_under_it_readable(shelf):
    hub, kept = shelf
    was = holds(hub, kept)
    out = put_in(hub, "binder")
    assert [w["id"] for w in out["proposed"] if w["kind"] == "type"] == ["Binder"], out
    assert holds(hub, kept) == was
    assert [(m, label) for m, label, _ in hub.module_plan("seals")["held"]] == [("binder", "type Binder")]
    assert hub.module_plan("seals")["held"][0][2]   # what it changes, in words
    put_in(hub, "seals")
    assert hub.record_type("Binder").written is not None and "lifecycle" not in json.loads(
        hub.db.type_versions.find_one({"type_id": "SealedBinder", "status": "active"})["source"])
    assert not hub.db.type_versions.find_one({"type_id": "Binder", "status": "proposed"})
    assert holds(hub, kept) == was


def test_refused_whole_where_it_still_cannot_be_read(shelf):
    hub, kept = shelf
    own = {"id": "ShedBinder", "extends": "Binder", "key": "SHED", "label": "Shed binder", "plural": "Shed binders", "title": "{title}",
           "lifecycle": {"abandoned": {"open": "open"}}}
    hub.approve(M(hub, "amara"), "type", "ShedBinder", hub.propose("type", M(hub, "rana"), json.dumps(own))["version"])
    put_in(hub, "binder")
    was = holds(hub, kept)
    hub.approve_module_code(M(hub, "amara"), "seals")
    with pytest.raises(Invalid) as e:
        hub.upgrade_module(M(hub, "rana"), "seals")
    assert "ShedBinder" in f"{e.value} {e.value.problems}"
    assert hub.module_version("seals") == "1" and holds(hub, kept) == was
    assert hub.db.type_versions.find_one({"type_id": "Binder", "status": "proposed"})


def test_a_type_the_organization_has_since_changed_is_not_overwritten(shelf):
    hub, kept = shelf
    put_in(hub, "binder")
    changed = {**BINDER_OLD, "plural": "Our binders"}
    hub.approve(M(hub, "amara"), "type", "Binder", hub.propose("type", M(hub, "rana"), json.dumps(changed))["version"])
    hub.approve_module_code(M(hub, "amara"), "seals")
    with pytest.raises(Invalid, match="changed that type itself"):
        hub.upgrade_module(M(hub, "rana"), "seals")
    assert hub.record_type("Binder").plural == "Our binders" and hub.module_version("seals") == "1"
