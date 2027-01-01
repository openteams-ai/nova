"""An organization whose modules' types named their workflows, upgraded to those whose workflows say they are the usual ones (#783):
every type follows the same workflow, starts a run of it for the same records, and has the same states and moves. So does one that
has its own version of a module's workflow, which says nothing of it."""
import json
import shutil
from pathlib import Path

import pytest

from builders.sbir import ORG
from nova import pack as packmod, remarks, schema, state_moves
from nova.web.server import App
from test_sbir import collabora, firm_of, pytestmark  # noqa: F401
from test_sbir_package_let_go import reviewed_by

# module -> the types that named a workflow
NAMED = {"tasks": ["Task"], "dms": ["Document", "DocumentFolder", "DocumentPackage", "Template", "TrainingRecord"],
         "sbir": ["SbirBatch", "SbirPackage", "SbirSolicitation", "SolicitationPage"]}
OWN = ("dms-document", "sbir-batch")
NOT_SO = ("follow no workflow", "follow the", "is removed", "lifecycle changes")


def files(module: Path) -> dict[str, tuple[Path, dict]]:
    """Each workflow of the module that says it is usual, by the type it is about."""
    out = {}
    for path in sorted((module / "workflows").glob("*.json")):
        doc = remarks.loads(path.read_text())
        if doc.get("usual"):
            out[doc["record"]] = (path, doc)
    return out


def as_before(modules: Path) -> list[str]:
    """The modules as they were: each type names its workflow, with which records start it. The files changed."""
    changed = []
    for module, types in NAMED.items():
        flows = files(modules / module)
        assert sorted(flows) == sorted(types)
        for tid, (path, flow) in flows.items():
            flow.pop("usual")
            when = flow["start"].pop("when", None)
            path.write_text(json.dumps(flow))
            kind = modules / module / "types" / f"{tid}.json"
            kind.write_text(json.dumps({**remarks.loads(kind.read_text()), "workflow": {"id": flow["id"], **({"when": when} if when else {})}}))
            changed += [str(x.relative_to(modules)) for x in (path, kind)]
    return changed


def said(h) -> dict:
    out = {}
    for tid, rt in sorted(h.record_types().items()):
        lc = rt.lifecycle or {}
        states = lc.get("states") or []
        out[tid] = (rt.workflow and {k: rt.workflow.get(k) for k in ("id", "when", "again")}, rt.walks, states, lc.get("locked"),
                    [(x.get("from"), x.get("to"), x.get("by"), x.get("only_by")) for x in lc.get("transition") or []],
                    [schema.starts_workflow(rt, {"resourceType": tid, "status": s}) for s in [*states, ""]])
    return out


@pytest.mark.parametrize("own", [False, True], ids=["the module's workflows", "its own versions"])
def test_nothing_starts_or_stops_over_the_upgrade(tmp_path, monkeypatch, own):
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    changed = as_before(tmp_path / "modules")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    org = tmp_path / "naming-firm"
    shutil.copytree(Path(ORG), org)
    pack = remarks.loads((org / "pack.json").read_text())
    pack["requires"] = [*pack["requires"], "tasks>=1"]
    (org / "pack.json").write_text(json.dumps(pack))
    h = firm_of(monkeypatch, str(org))
    if own:
        owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
        for wid in OWN:
            flow = remarks.loads(h.workflow(wid)[1]["source"])
            version = h.propose_workflow(h.member(owners[0]), json.dumps({**flow, "title": flow["title"] + " (ours)"}))["version"]
            row = h.db.workflow_versions.get(f"{wid}@{version}")
            if state_moves.of_version(h, wid, h.workflow_of(row)[0]):   # (records follow it: they are left as they are)
                state_moves.say_for_version(h, h.member(owners[0]), wid, version, False, {})
            h.approve_workflow(h.member(owners[-1]), wid, version)
    was = said(h)
    assert all(was[t][0] for types in NAMED.values() for t in types if t in was) and was["Document"][0] and was["Task"][0]
    for module in NAMED:
        for name in (x for x in changed if x.startswith(f"{module}/")):
            shutil.copy(now / name, tmp_path / "modules" / name)
        path = tmp_path / "modules" / module / "module.json"
        manifest = json.loads(path.read_text())
        manifest["module"]["version"] = str(int(manifest["module"]["version"]) + 1)
        path.write_text(json.dumps(manifest))
        who = reviewed_by(h, module)
        types = [f"type {t}" for t in NAMED[module] if t in was]
        told = h.upgrade_impact(h.module_looked_at(module), types)
        # every type follows what it followed, so the review has nothing to say of workflows
        assert {t: x for t, said_ in told.items() if (x := [n for n in said_ if any(y in n for y in NOT_SO)])} == {}, module
        page = App(h, dev=True).handle("GET", f"/modules/{module}", {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")[2]
        assert b"follow no workflow" not in page and b"lifecycle changes" not in page, module
        h.upgrade_module(h.member(who), module)
        assert {t: x for t, x in said(h).items() if x != was.get(t)} == {}, module
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    for row in sorted(h.db.type_versions.find({"status": "proposed"}), key=lambda r: len(h.record_type(r["type_id"]).ancestors)):
        h.approve(h.member(next(x for x in owners if x != row["author"])), "type", row["type_id"], row["version"])   # (what waits for a person to approve it)
        assert {t: x for t, x in said(h).items() if x != was.get(t)} == {}, row["type_id"]
    assert "workflow" not in h.record_type("Document").doc and "workflow" not in h.record_type("SbirBatch").doc
    if own:
        assert h.workflow("dms-document")[0].title.endswith("(ours)") and not h.workflow("dms-document")[0].usual
