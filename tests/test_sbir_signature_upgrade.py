"""An organization whose modules' types said who signs, upgraded to those whose workflows say it (#783): on every type, in every
state, the same people may give the same signatures, also with its own copy of a module's workflow, which says nothing of who,
and with a kind of its own."""
import json
import shutil
from pathlib import Path

import pytest

from builders.sbir import ORG
from nova import pack as packmod, remarks, state_moves
from nova.hub import Invalid
from test_sbir import collabora, firm_of, pytestmark  # noqa: F401
from test_sbir_package_let_go import reviewed_by

RELEASE = "I approve these documents for release"
CONTROL = {"roles": ["document-controller"], "not_by": ["record.editors"]}
# module -> type -> (its workflow, the signatures the type said)
SAID = {"dms": {"DocumentPackage": ("dms-package", [{"meaning": RELEASE, **CONTROL}]),
                "Template": ("dms-template", [{"meaning": "I release this template for use", **CONTROL}])},
        "sbir": {"SbirPackage": ("sbir-submission", [{"meaning": "I approve this submission for the agency", "roles": ["sbir-manager"]},
                                                     {"meaning": "I withdraw this submission",
                                                      "roles": ["sbir-manager", "document-controller"]}])}}
COVERS = {"DocumentPackage": RELEASE, "Template": "I release this template for use"}   # the signature over what each holds
KIND = {"id": "Handover", "extends": "DocumentPackage", "label": "Handover", "plural": "Handovers", "key": "HND",
        "signature": [{"meaning": "I take these over", "roles": ["sbir-manager"]}]}


def as_before(modules: Path) -> list[str]:
    """The modules as they were: each type says its signatures and its workflow lists their meanings. The files changed."""
    changed = []
    for module, types in SAID.items():
        for tid, (wid, signatures) in types.items():
            kind, path = modules / module / "types" / f"{tid}.json", modules / module / "workflows" / f"{wid}.json"
            doc = remarks.loads(kind.read_text())
            assert "signature" not in doc
            if tid in COVERS:
                doc["package"] = {**doc["package"], "signed": COVERS[tid]}
            kind.write_text(json.dumps({**doc, "signature": signatures}))
            flow = remarks.loads(path.read_text())
            for state in flow["state"]:
                if "signatures" in state:
                    state["signatures"] = [x["meaning"] for x in state["signatures"]]
            path.write_text(json.dumps(flow))
            changed += [str(x.relative_to(modules)) for x in (kind, path)]
    return changed


def who(h, rt) -> dict:
    return {str(state): sorted((g["meaning"], tuple(sorted(g["roles"])), tuple(g["not_by"]))
                               for g in rt.signatures if not g["states"] or state in g["states"]) if rt.signatures else "any words"
            for state in (rt.lifecycle or {}).get("states") or [None]}


def said(h) -> dict:
    """Of every type, as its records are read: who may give which signature in each state."""
    types = [(tid, rt) for tid, rt in sorted(h.record_types().items()) if not rt.abstract]
    return {**{tid: who(h, rt) for tid, rt in types},
            **{f"{tid}, what is held": (rt.package["signed"], sorted(rt.package["sign_before"])) for tid, rt in types if rt.package}}


def approve_flow(h, owners, wid, doc):
    try:
        version = h.propose_workflow(h.member(owners[0]), json.dumps(doc))["version"]
    except Invalid as x:
        raise AssertionError(x.problems) from None
    row = h.db.workflow_versions.get(f"{wid}@{version}")
    if state_moves.of_version(h, wid, h.workflow_of(row)[0]):
        state_moves.say_for_version(h, h.member(owners[0]), wid, version, False, {})
    h.approve_workflow(h.member(owners[-1]), wid, version)


def own_kind(h, owners):
    """A kind of its own, on a workflow of its own, which lists the meaning and says nothing of who."""
    def handover(**more):
        h.approve(h.member(owners[-1]), "type", "Handover",
                  h.propose("type", h.member(owners[0]), json.dumps({**KIND, **more}))["version"])

    handover()
    flow = remarks.loads(h.workflow("dms-package")[1]["source"])
    flow.pop("usual")
    for state in flow["state"]:
        state.pop("work", None)   # (who takes its work is no matter here)
        if "signatures" in state:
            state["signatures"] = [*(x if isinstance(x, str) else x["meaning"] for x in state["signatures"]), "I take these over"]
    approve_flow(h, owners, "ours", {**flow, "id": "ours", "record": "Handover", "title": "Handovers, our way"})
    handover(workflow="ours")


@pytest.mark.parametrize("own", [False, True], ids=["the module's workflows", "its own copy of one"])
def test_the_same_people_sign_the_same_over_the_upgrade(tmp_path, monkeypatch, own):
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    changed = as_before(tmp_path / "modules")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    org = tmp_path / "signing-before"   # (a name of its own: a firm is copied by its folder's name, and this one is of old modules)
    shutil.copytree(Path(ORG), org)
    h = firm_of(monkeypatch, str(org))
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    own_kind(h, owners)
    if own:
        flow = remarks.loads(h.workflow("dms-package")[1]["source"])
        approve_flow(h, owners, "dms-package", {**flow, "title": flow["title"] + " (ours)"})
    was = said(h)
    assert h.record_type("Handover").workflow["id"] == "ours" and len(was["Handover"]["review"]) == 2 and was["SbirPackage"]
    assert was["Handover, what is held"][0] == RELEASE
    for module in SAID:
        for name in (x for x in changed if x.startswith(f"{module}/")):
            shutil.copy(now / name, tmp_path / "modules" / name)
        path = tmp_path / "modules" / module / "module.json"
        manifest = json.loads(path.read_text())
        manifest["module"]["version"] = str(int(manifest["module"]["version"]) + 1)
        path.write_text(json.dumps(manifest))
        part = h.module_looked_at(module)
        review = h.upgrade_impact(part, [f"workflow {wid}" for wid, _ in SAID[module].values()]
                                  + [f"type {tid}" for tid in SAID[module]])
        print(module, json.dumps(review, indent=1, ensure_ascii=False))
        for what, lines in review.items():
            # what the review says of who signs is what is so: nothing is said to change
            assert not [n for n in lines if "until now" in n or "any words" in n or "is removed" in n
                        or "stays the usual" in n], (what, lines)
        h.upgrade_module(h.member(reviewed_by(h, module)), module)
        assert {t: x for t, x in said(h).items() if x != was.get(t)} == {}, module
    for row in sorted(h.db.type_versions.find({"status": "proposed"}), key=lambda r: len(h.record_type(r["type_id"]).ancestors)):
        h.approve(h.member(next(x for x in owners if x != row["author"])), "type", row["type_id"], row["version"])
        assert {t: x for t, x in said(h).items() if x != was.get(t)} == {}, row["type_id"]
    for tid in ("DocumentPackage", "Template", "SbirPackage"):
        assert "signature" not in h.record_type(tid).doc and "signed" not in h.record_type(tid).doc["package"]
    assert (h.workflow("dms-package")[0].title.endswith("(ours)")) == own
    # and with its own version of the module's workflow from now on, which says nothing of who: as the module's last said
    flow = remarks.loads(h.workflow("dms-template")[1]["source"])
    for state in flow["state"]:
        if "signatures" in state:
            state["signatures"] = [x if isinstance(x, str) else x["meaning"] for x in state["signatures"]]
    approve_flow(h, owners, "dms-template", {**flow, "title": flow["title"] + " (bare)"})
    assert {t: x for t, x in said(h).items() if x != was.get(t)} == {}


# ---------------------------------------------------------------- whoever approves reads every type whose signers change
MANAGERS = [{"meaning": RELEASE, "by": ["sbir-manager", "sbir-sme"], "not_by": []}]
HANDED = (f"“{RELEASE}” on a handover: SBIR manager group or SBIR subject-matter expert group may sign it while in review (until now: Document controller "
          f"group may sign it while in review; not whoever wrote or changed it).")


def firm_with_a_kind(monkeypatch):
    h = firm_of(monkeypatch, str(ORG))
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    own_kind(h, owners)
    return h, owners


def who_releases(h) -> list[str]:
    typ = h.signing_type("Handover", {"resourceType": "Handover", "meta": {"workflow": "ours"}})
    return sorted(typ.signature(RELEASE)["roles"])


def releasing(flow: dict, signatures: list) -> dict:
    next(s for s in flow["state"] if s["id"] == "review")["signatures"] = signatures
    return flow


def test_a_new_version_of_the_usual_workflow_above_says_what_it_does_to_a_kind_on_its_own(monkeypatch):
    h, owners = firm_with_a_kind(monkeypatch)
    assert who_releases(h) == ["document-controller"]
    flow = releasing(remarks.loads(h.workflow("dms-package")[1]["source"]), MANAGERS)
    version = h.propose_workflow(h.member(owners[0]), json.dumps(flow))["version"]
    assert HANDED in h.agent_impact("dms-package", version)
    assert who_releases(h) == ["document-controller"]   # reading it changes nothing
    approve_flow(h, owners, "dms-package", flow)
    assert who_releases(h) == ["sbir-manager", "sbir-sme"]


def test_a_new_version_of_the_type_above_that_says_it_again_says_what_it_does_to_the_kind(monkeypatch):
    h, owners = firm_with_a_kind(monkeypatch)
    kind = remarks.loads(h._active_row("type", "DocumentPackage")["source"])
    kind["signature"] = [{"meaning": RELEASE, "roles": ["sbir-manager", "sbir-sme"]}]
    version = h.propose("type", h.member(owners[0]), json.dumps(kind))["version"]
    told = h.impact("type", "DocumentPackage", version)
    assert [x for x in told if "on a handover" in x and "SBIR manager group or SBIR subject-matter expert group" in x], told
    h.approve(h.member(owners[-1]), "type", "DocumentPackage", version)
    assert who_releases(h) == ["sbir-manager", "sbir-sme"]


def test_a_modules_upgrade_says_what_it_does_to_a_kind_on_its_own(tmp_path, monkeypatch):
    shutil.copytree(packmod.MODULES_DIR, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    h, owners = firm_with_a_kind(monkeypatch)
    path = tmp_path / "modules" / "dms" / "workflows" / "dms-package.json"
    path.write_text(json.dumps(releasing(remarks.loads(path.read_text()), MANAGERS)))
    manifest = tmp_path / "modules" / "dms" / "module.json"
    doc = json.loads(manifest.read_text())
    doc["module"]["version"] = str(int(doc["module"]["version"]) + 1)
    manifest.write_text(json.dumps(doc))
    review = h.upgrade_impact(h.module_looked_at("dms"), ["workflow dms-package"])
    assert HANDED in review["workflow dms-package"], review


# ---------------------------------------------------------------- the module's type put back, beside an organization's own workflows
PACKAGES = ("DocumentPackage", "Template", "SbirPackage", "Handover", "BlankForm")


def held(h) -> dict:
    return {tid: (h.record_type(tid).package["signed"], sorted(h.record_type(tid).package["sign_before"])) for tid in PACKAGES}


def test_putting_the_modules_type_back_keeps_what_the_signature_over_a_package_covers(tmp_path, monkeypatch):
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    changed = as_before(tmp_path / "modules")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    org = tmp_path / "covering-before"
    shutil.copytree(Path(ORG), org)
    h = firm_of(monkeypatch, str(org))
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]

    def put(doc):
        try:
            h.approve(h.member(owners[-1]), "type", doc["id"], h.propose("type", h.member(owners[0]), json.dumps(doc))["version"])
        except Invalid as x:
            raise AssertionError((doc["id"], x.problems)) from None

    for tid, parent, key in (("Handover", "DocumentPackage", "HND"), ("BlankForm", "Template", "BLF")):
        put({"id": tid, "extends": parent, "label": tid, "plural": f"{tid}s", "key": key})
    for tid in ("DocumentPackage", "Template", "SbirPackage"):   # the organization's own versions of the modules' types
        doc = remarks.loads(h._active_row("type", tid)["source"])
        put({**doc, "label": f"Our {doc['label']}"})
    for wid in ("dms-package", "dms-template", "sbir-submission"):   # and its own copies of their workflows, from before
        flow = remarks.loads(h.workflow(wid)[1]["source"])
        approve_flow(h, owners, wid, {**flow, "title": flow["title"] + " (ours)"})
    was, signing = held(h), said(h)
    assert all(signed and before for signed, before in was.values()), was
    for module in SAID:
        for name in (x for x in changed if x.startswith(f"{module}/")):
            shutil.copy(now / name, tmp_path / "modules" / name)
        path = tmp_path / "modules" / module / "module.json"
        manifest = json.loads(path.read_text())
        manifest["module"]["version"] = str(int(manifest["module"]["version"]) + 1)
        path.write_text(json.dumps(manifest))
        h.upgrade_module(h.member(reviewed_by(h, module)), module)
    assert held(h) == was
    for tid in ("DocumentPackage", "Template", "SbirPackage"):
        for row in list(h.db.type_versions.find({"type_id": tid, "status": "proposed"})):
            h.withdraw(h.member(owners[0]), "type", tid, row["version"], "kept ours")
        version = h.propose_default(h.member(owners[0]), "type", tid)["type_id"]
        row = h.db.type_versions.find_one({"type_id": tid, "status": "proposed"})
        h.approve(h.member(owners[-1]), "type", version, row["version"])
        assert h.record_type(tid).doc["label"][:4] != "Our " and "signed" not in h.record_type(tid).doc.get("package", {}), tid
        assert held(h) == was, tid
        assert {t: x for t, x in said(h).items() if x != signing.get(t)} == {}, tid
    put({"id": "LaterHandover", "extends": "DocumentPackage", "label": "Later handover", "plural": "Later handovers", "key": "LHND"})
    assert h.record_type("LaterHandover").package["signed"] == RELEASE   # one only lent is not refused
