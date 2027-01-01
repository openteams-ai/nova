"""SBIR's types no longer say which workflow makes them; the month's workflow does (#783, ``only_makes``). An organization from
before keeps that nobody makes a batch or a submission by hand, with the module's workflow and with one of its own."""
import json
import shutil
from pathlib import Path

import pytest

from builders.sbir import ORG
from nova import pack as packmod, remarks
from nova.hub import HubError
from test_sbir import firm_of
from test_sbir_package_let_go import reviewed_by
from test_sbir import pytestmark, collabora  # noqa: F401

KINDS = ("SbirBatch", "SbirPackage")
MADE_BY = {"SbirBatch": "the workflow Review a month's new topics opens each month's batch",
           "SbirPackage": "accepting a topic in a month's batch makes its submission (Review a month's new topics)"}
FLOW = "workflows/sbir-batch.json"


def refused(h, kind: str) -> list[str]:
    """What each person who tries to make one of ``kind`` by hand is told."""
    out = []
    for m in sorted(h.members("person"), key=lambda m: m["id"]):
        with pytest.raises(HubError) as exc:
            h.create_record(h.member(m["id"]), kind, {"title": "By hand"})
        out.append(f"{m['id']}: {type(exc.value).__name__}: {exc.value}")
    return out


def upgraded(tmp_path, monkeypatch, own: bool):
    """An organization whose module's types said ``made_by`` and whose workflow said nothing of it, then upgraded; where ``own``, it
    had changed the workflow itself."""
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    sbir = tmp_path / "modules" / "sbir"
    for kind, says in MADE_BY.items():
        path = sbir / "types" / f"{kind}.json"
        path.write_text(json.dumps({**remarks.loads(path.read_text()), "made_by": {"workflow": "sbir-batch", "says": says}}))
    flow = {k: v for k, v in remarks.loads((sbir / FLOW).read_text()).items() if k != "only_makes"}
    (sbir / FLOW).write_text(json.dumps(flow))
    module = json.loads((sbir / "module.json").read_text())
    shipped = module["module"]["version"]
    module["module"]["version"] = str(int(shipped) - 1)
    (sbir / "module.json").write_text(json.dumps(module))
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    org = tmp_path / "made-by-firm"
    shutil.copytree(Path(ORG), org)
    h = firm_of(monkeypatch, str(org))
    if own:
        owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
        version = h.propose_workflow(h.member(owners[0]), json.dumps({**flow, "title": flow["title"] + " (ours)"}))["version"]
        h.approve_workflow(h.member(owners[-1]), "sbir-batch", version)
    was = {k: refused(h, k) for k in KINDS}
    assert all("Denied" in line and MADE_BY[k] in line for k, lines in was.items() for line in lines), was
    for name in ("module.json", FLOW, *(f"types/{k}.json" for k in KINDS)):   # the module as it is shipped now
        shutil.copy(now / "sbir" / name, sbir / name)
    h.upgrade_module(h.member(reviewed_by(h, "sbir")), "sbir")
    assert {k: refused(h, k) for k in KINDS} == was
    return h


def test_with_the_modules_workflow_the_workflow_says_it(tmp_path, monkeypatch):
    h = upgraded(tmp_path, monkeypatch, own=False)
    assert [h.record_type(k).made_by for k in KINDS] == [{"workflow": "sbir-batch", "says": MADE_BY[k]} for k in KINDS]


def test_with_a_workflow_of_its_own_the_type_goes_on_with_what_it_said(tmp_path, monkeypatch):
    h = upgraded(tmp_path, monkeypatch, own=True)
    assert [h.record_type(k).made_by["lent"] for k in KINDS] == [True, True]
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    doc = remarks.loads(h.workflow("sbir-batch")[1]["source"])
    doc["only_makes"] = {"SbirBatch": "the month's workflow opens it"}
    version = h.propose_workflow(h.member(owners[0]), json.dumps(doc))["version"]
    h.approve_workflow(h.member(owners[-1]), "sbir-batch", version)
    assert h.record_type("SbirBatch").made_by == {"workflow": "sbir-batch", "says": "the month's workflow opens it"}
    assert h.record_type("SbirPackage").made_by["lent"]   # (its own version says nothing of submissions yet)
