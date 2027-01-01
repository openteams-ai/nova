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
    return {tid: who(h, rt) for tid, rt in sorted(h.record_types().items()) if not rt.abstract}


def approve_flow(h, owners, wid, doc):
    try:
        version = h.propose_workflow(h.member(owners[0]), json.dumps(doc))["version"]
    except Invalid as x:
        raise AssertionError(x.problems) from None
    row = h.db.workflow_versions.get(f"{wid}@{version}")
    if state_moves.of_version(h, wid, h.workflow_of(row)[0]):
        state_moves.say_for_version(h, h.member(owners[0]), wid, version, False, {})
    h.approve_workflow(h.member(owners[-1]), wid, version)


@pytest.mark.parametrize("own", [False, True], ids=["the module's workflows", "its own copy of one"])
def test_the_same_people_sign_the_same_over_the_upgrade(tmp_path, monkeypatch, own):
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    changed = as_before(tmp_path / "modules")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    h = firm_of(monkeypatch, str(ORG))
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    # a kind of its own, on a workflow of its own, which lists the meaning and says nothing of who
    def handover(**more):
        h.approve(h.member(owners[-1]), "type", "Handover",
                  h.propose("type", h.member(owners[0]), json.dumps({**KIND, **more}))["version"])

    handover()
    flow = remarks.loads(h.workflow("dms-package")[1]["source"])
    flow.pop("usual")
    for state in flow["state"]:
        state.pop("work", None)   # (who takes its work is no matter here)
        if "signatures" in state:
            state["signatures"] = [*state["signatures"], "I take these over"]
    approve_flow(h, owners, "ours", {**flow, "id": "ours", "record": "Handover", "title": "Handovers, our way"})
    handover(workflow="ours")
    if own:
        flow = remarks.loads(h.workflow("dms-package")[1]["source"])
        approve_flow(h, owners, "dms-package", {**flow, "title": flow["title"] + " (ours)"})
    was = said(h)
    assert h.record_type("Handover").workflow["id"] == "ours" and len(was["Handover"]["review"]) == 2 and was["SbirPackage"]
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
        assert "signature" not in h.record_type(tid).doc
    assert (h.workflow("dms-package")[0].title.endswith("(ours)")) == own
    # and with its own version of the module's workflow from now on, which says nothing of who: as the module's last said
    flow = remarks.loads(h.workflow("dms-template")[1]["source"])
    for state in flow["state"]:
        if "signatures" in state:
            state["signatures"] = [x if isinstance(x, str) else x["meaning"] for x in state["signatures"]]
    approve_flow(h, owners, "dms-template", {**flow, "title": flow["title"] + " (bare)"})
    assert {t: x for t, x in said(h).items() if x != was.get(t)} == {}
