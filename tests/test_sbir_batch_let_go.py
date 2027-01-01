"""SBIR batches say no states; their workflow does (#768). At each point of a month's work, an organization from before has the same
people editing the batch, the same lock and the same ways, with the module's workflow and with one of its own."""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from builders.sbir import ORG
from nova import pack as packmod
from test_dms_documents_let_go import BEFORE as DMS_BEFORE, said
from test_dms_packages_let_go import same, shown
from test_dms_states_let_go import module_files
from test_sbir import firm_of, kept, opened, proposed, reviewed, batches, ref_of
from test_sbir_package_let_go import reviewed_by
from test_sbir import pytestmark, collabora  # noqa: F401

BEFORE = Path(__file__).parent / "data" / "sbir_before_documents"
AT = {"collecting": opened, "deciding": reviewed, "assigning": kept, "released": proposed}


def old_firm(tmp_path, monkeypatch, own: bool):
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    module_files(tmp_path / "modules" / "dms", DMS_BEFORE)
    module_files(tmp_path / "modules" / "sbir", BEFORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    stamp = hashlib.sha256(b"".join(f.read_bytes() for d in (BEFORE, DMS_BEFORE) for f in sorted(d.rglob("*.json")))).hexdigest()[:8]
    org = tmp_path / f"batches-{stamp}"
    shutil.copytree(Path(ORG), org)
    h = firm_of(monkeypatch, str(org))
    if own:
        owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
        doc = json.loads((BEFORE / "workflows" / "sbir-batch.json").read_text())
        doc["title"] += " (ours)"
        version = h.propose_workflow(h.member(owners[0]), json.dumps(doc))["version"]
        h.approve_workflow(h.member(owners[-1]), "sbir-batch", version)
    return h, now


@pytest.mark.parametrize("own", [False, True], ids=["as-shipped", "with-a-workflow-of-its-own"])
@pytest.mark.parametrize("at", list(AT))
def test_a_batch_is_as_before_wherever_its_month_stands(tmp_path, monkeypatch, at, own):
    h, now = old_firm(tmp_path, monkeypatch, own)
    AT[at](h)
    (b,) = batches(h)
    refs = {("SbirBatch", at): ref_of("SbirBatch", b)}
    was = said(h, refs)
    for module, before in (("dms", DMS_BEFORE), ("sbir", BEFORE)):
        module_files(tmp_path / "modules" / module, now / module)
    for f in ("dms-not-numbered", "dms-was-released"):
        shutil.copy(now / "dms" / "gates" / f"{f}.json", tmp_path / "modules" / "dms" / "gates")
    who = reviewed_by(h, "dms", "sbir")
    h.upgrade_module(h.member(who), "dms")
    same(was, said(h, refs))
    h.upgrade_module(h.member(who), "sbir")
    after = said(h, refs)
    print(shown(was))
    assert h.record_type("Document").written is not None and (own or h.record_type("SbirBatch").written is not None)
    if at == "released":   # what is new since: a released batch may be archived, and its refusal of an edit says so
        for k in was:
            if k[2] in ("asked", "moves"):
                after[k] = [way for way in after[k] if way[0] != "archived"]
            elif k[2] == "edits":
                assert str(after[k]).replace("It is not reopened: it only moves on (Archive).", "It is kept as it is.") == str(was[k]), k
                after[k] = was[k]
    same(was, after)
