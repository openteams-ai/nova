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
OWN = ("dms-document", "sbir-batch", "sbir-submission")
NOT_SO = ("follow no workflow", "follow the", "is removed", "lifecycle changes")


def files(module: Path) -> dict[str, tuple[Path, dict]]:
    """Each workflow of the module that says it is usual, by the type it is about."""
    out = {}
    for path in sorted((module / "workflows").glob("*.json")):
        doc = remarks.loads(path.read_text())
        if doc.get("usual"):
            out[doc["record"]] = (path, doc)
    return out


def as_before(modules: Path, which=tuple(NAMED)) -> list[str]:
    """The modules ``which`` as they were: each type names its workflow, with which records start it. The files changed."""
    changed = []
    for module, types in ((m, NAMED[m]) for m in which):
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
@pytest.mark.parametrize("how", ["one at a time", "all that waits", "sbir alone"])   # (one at a time: document control before SBIR)
def test_nothing_starts_or_stops_over_the_upgrade(tmp_path, monkeypatch, how, own):
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    modules = ("sbir",) if how == "sbir alone" else tuple(NAMED)
    changed = as_before(tmp_path / "modules", modules)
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
    for module in modules:
        for name in (x for x in changed if x.startswith(f"{module}/")):
            shutil.copy(now / name, tmp_path / "modules" / name)
        path = tmp_path / "modules" / module / "module.json"
        manifest = json.loads(path.read_text())
        manifest["module"]["version"] = str(int(manifest["module"]["version"]) + 1)
        path.write_text(json.dumps(manifest))
        if how == "all that waits" and module != modules[-1]:
            continue   # (every module's files are in place before anything is upgraded)
        who = reviewed_by(h, *(modules if how == "all that waits" else [module]))
        types = [f"type {t}" for t in NAMED[module] if t in was]
        told = h.upgrade_impact(h.module_looked_at(module), types)
        # every type follows what it followed, so the review has nothing to say of workflows
        assert {t: x for t, said_ in told.items() if (x := [n for n in said_ if any(y in n for y in NOT_SO)])} == {}, module
        page = App(h, dev=True).handle("GET", f"/modules/{module}", {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")[2]
        assert b"follow no workflow" not in page and b"lifecycle changes" not in page, module
        if how == "all that waits":
            h.upgrade_all_that_waits(h.member(who))
        else:
            h.upgrade_module(h.member(who), module)
        assert {t: x for t, x in said(h).items() if x != was.get(t)} == {}, module
    # nothing waits for a person: a version of yours of a module's workflow keeps no module's type out
    assert [(r["type_id"], r.get("note")) for r in h.db.type_versions.find({"status": "proposed"})] == []
    # (alone, SBIR's types still hold what document control's say, which name theirs until it is upgraded)
    assert how == "sbir alone" or "workflow" not in h.record_type("Document").doc
    assert h.record_type("SbirPackage").workflow["id"] == "sbir-submission"
    if own:
        assert h.workflow("dms-document")[0].title.endswith("(ours)") and not h.workflow("dms-document")[0].usual
