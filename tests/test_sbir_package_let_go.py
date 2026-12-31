"""SBIR submissions say no states; their workflow does (#768). In each state of a submission, an organization from before has the same
people editing it, the same hold on what is in it, the same signatures and the same ways, with the module's workflow and with one of
its own."""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from builders.sbir import ORG
from nova import pack as packmod
from test_dms_packages_let_go import BEFORE as DMS_BEFORE, keyless, same, said, shown
from test_dms_states_let_go import module_files
from test_sbir import WF, decide, firm_of, pref, proposed, released_for_the_agency, submitted_to_the_agency, to_management

BEFORE = Path(__file__).parent / "data" / "sbir_before_49"
TOPICS = ("DEMO-C01-01", "DEMO-N02-01", "DEMO-C01-03", "DEMO-N02-02")


def old_firm(tmp_path, monkeypatch, own: bool):
    """The firm, installed with document control and SBIR as they were when their package types said their states."""
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    module_files(tmp_path / "modules" / "dms", DMS_BEFORE)
    module_files(tmp_path / "modules" / "sbir", BEFORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    stamp = hashlib.sha256(b"".join(f.read_bytes() for d in (BEFORE, DMS_BEFORE) for f in sorted(d.rglob("*.json")))).hexdigest()[:8]
    org = tmp_path / f"before-{stamp}"
    shutil.copytree(Path(ORG), org)
    h = firm_of(monkeypatch, str(org))
    if own:
        owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
        doc = json.loads((BEFORE / "workflows" / f"{WF}.json").read_text())
        doc["title"] += " (ours)"
        version = h.propose_workflow(h.member(owners[0]), json.dumps(doc))["version"]
        h.approve_workflow(h.member(owners[-1]), WF, version)
    return h, now


def new_files(tmp_path, now) -> None:
    for module in ("dms", "sbir"):
        module_files(tmp_path / "modules" / module, now / module)


def reviewed_by(h, *modules) -> str:
    """Each module reviewed by one policy owner; the one who puts it in."""
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    for module in modules:
        h.approve_module_code(h.member(owners[0]), module)
    return owners[-1]


def in_each_state(h) -> dict:
    """A submission being filled, one with management, one released and with the agency, one withdrawn."""
    proposed(h, numbers=TOPICS, smes=("ethan", "chloe", "ethan", "chloe"))
    out = {("SbirPackage", "drafting"): pref(h, TOPICS[0])}
    out["SbirPackage", "review"] = to_management(h, TOPICS[1], who="chloe")
    ref = out["SbirPackage", "released"] = to_management(h, TOPICS[2])
    released_for_the_agency(h, ref)
    submitted_to_the_agency(h, ref)
    ref = out["SbirPackage", "withdrawn"] = pref(h, TOPICS[3])
    to_management(h, TOPICS[3], who="chloe")
    decide(h, "daniel", ref, WF, "manage", "withdraw-review", comment="No longer wanted")
    return out


def waiting_types(out: dict) -> list[str]:
    return [w["id"] for w in out["proposed"] if w["kind"] == "type"]


@pytest.mark.parametrize("own", [False, True], ids=["as-shipped", "with-a-workflow-of-its-own"])
def test_every_state_of_a_submission_is_as_before_at_every_step(tmp_path, monkeypatch, own):
    h, now = old_firm(tmp_path, monkeypatch, own)
    refs = in_each_state(h)
    was = said(h, refs, "priya", "ethan")
    new_files(tmp_path, now)
    who = reviewed_by(h, "dms", "sbir")
    # document control's package type waits: SBIR's kind of it, as installed, cannot be read under it
    assert waiting_types(h.upgrade_module(h.member(who), "dms")) == ["DocumentPackage"]
    same(was, said(h, refs, "priya", "ethan"))
    assert [(m, label) for m, label, _ in h.module_plan("sbir")["held"]] == [("dms", "type DocumentPackage")]
    h.upgrade_module(h.member(who), "sbir")   # and goes in with the upgrade that makes it readable
    print(shown(was))
    assert h.record_type("DocumentPackage").written is not None and (own or h.record_type("SbirPackage").written is not None)
    assert not h.db.type_versions.find_one({"type_id": "DocumentPackage", "status": "proposed"})
    same(was, said(h, refs, "priya", "ethan"))


def test_upgrading_all_that_waits_puts_both_in_at_once(tmp_path, monkeypatch):
    h, now = old_firm(tmp_path, monkeypatch, False)
    refs = in_each_state(h)
    was = said(h, refs, "priya", "ethan")
    new_files(tmp_path, now)
    h.upgrade_all_that_waits(h.member(reviewed_by(h, "dms", "sbir")))
    assert h.record_type("DocumentPackage").written is not None and h.record_type("SbirPackage").written is not None
    assert not h.db.type_versions.find_one({"type_id": "DocumentPackage", "status": "proposed"})
    same(was, said(h, refs, "priya", "ethan"))
