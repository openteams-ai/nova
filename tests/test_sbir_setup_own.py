"""Setting up a submission by an organization's own workflow (#770): its own action finds the template, document control's ``dms.use-template``
makes the documents in the submission. The same batch, on the same invented organization, is accepted with the module's submission workflow
and with that one, and what is left behind is compared."""
import json
from pathlib import Path

import pytest

from builders.sbir_own import APPROVER
from conftest import say_access
from test_dms_templates import document_xml, dotx, para, sdt
from nova import remarks, schema
from test_sbir import firm, firm_of, read  # noqa: F401
from test_sbir_agency_templates import A, B, agency_template, batch_of, navy  # noqa: F401
from test_sbir_submission import comments_on, package_docs, stage
from test_sbir_template_missing import NASA, NAVY, accept_only, mine

OWN = Path(__file__).resolve().parents[1] / "modules" / "sbir" / "own"
ALONE = "the only policy owner of this organization"


KNOWN = ("topic_number", "topic_title", "agency", "solicitation_number", "program_phase", "close_date", "sme", "proposal_key")


def volume_with_facts():
    """A volume with a field the analyst agent fills, and one for each thing Nova knows of a topic when it makes it."""
    parts = [para(f"{tag}: ", sdt(10 + i, tag, tag)) for i, tag in enumerate(KNOWN)]
    return ("Technical volume.dotx", dotx(para("Objectives: ", sdt(2, "objectives", "Technical objectives")), *parts))


def own_in_force(h):
    """The organization's own version of the submission's workflow, as far as its setup goes."""
    boss = h.member(APPROVER)
    doc = remarks.raw((OWN / "use-template.json").read_text(encoding="utf-8"))
    doc.update(id="use-template", code=(OWN / "use-template.py").read_text(encoding="utf-8"))
    try:
        got = h.propose_action(boss, remarks.dumps(doc))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_action(boss, "use-template", got["version"], alone=ALONE)
    reads = ["Agency", "SbirTemplate", "SbirBatch", "SbirSolicitation"]
    make = {"into": "{{run.record}}", "template": "{{find.template}}", "values": "{{find.values}}", "values_from": "{{find.batch_key}}",
            "key_field": "proposal_key",
            "key_said": "the submission's own key"}
    wf = {"id": "sbir-submission", "title": "Take an SBIR submission to the agency's answer", "record": "SbirPackage", "start": {
        "to": "filling", "label": "Submission made", "do": [
            {"id": "find", "title": "Find the released template of its agency and phase", "action": "own.use-template", "reads": reads, "params": {"by": "{{record.lead}}"}},
            {"id": "no-template", "title": "Wait for a template", "to": "template-missing", "when": "find.found == false"},
            {"id": "make", "title": "Make the documents from the template", "action": "dms.use-template", "when": "find.found == true", "params": make},
            {"id": "say", "title": "Say what bears on the submission", "action": "own.use-template", "reads": reads, "when": "find.found == true",
             "params": {"made": True, "by": "{{record.lead}}", "problem": "{{make.problem}}"}}]},
        "state": [{"id": "template-missing", "label": "Template missing", "work": [{"id": "pick", "title": "Choose a template", "kind": "task",
                                                                                   "assign_to": "{{record.lead}}",
                                                                                   "gates": [{"gate": "a-person"}]}]},
                  {"id": "filling", "label": "Being filled", "terminal": True}],
        "edge": [{"id": "chosen", "label": "Go on", "from": "template-missing", "to": "filling"}]}
    try:
        got = h.propose_workflow(boss, json.dumps(wf))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, "sbir-submission", got["version"], alone=ALONE)


def said(h, ref):
    return sorted((c.get("body") or str(c)) for c in comments_on(h, ref))


def left_behind(h, ref):
    """A submission as setting it up left it."""
    p = read(h, ref)
    out = {"state": stage(h, ref), "status": p.get("status"), "made_from": read(h, schema.ref_of(p["made_from"]))["title"] if p.get("made_from") else None,
           "revision": p.get("made_from_revision"), "gaps": p.get("gaps"), "comments": said(h, ref)}
    docs = []
    for title, did in package_docs(h, ref).items():
        rec = read(h, did)
        docs.append((title, rec["file"]["name"], document_xml(h.db.get_file(rec["file"]["blob"])[0]), rec.get("status"), rec.get("keeper"),
                     (h.row_of(did) or {}).get("limits"), sorted(e["data"].get("comment") or "" for e in h.db.events.find({"subject": did, "action": "record.updated"}))))
    out["documents"] = sorted(docs, key=repr)
    out["history"] = sorted((e["action"], e["actor_kind"]) for e in h.db.events.find({"subject": ref})
                            if "dossier_note" not in (e.get("data") or {}).get("changed", ()) and e["action"] in ("record.created", "record.updated", "record.transitioned", "comment.added"))
    return out


def set_up(navy, how, rows, agencies=("everyone",)):
    h, dod, nav = navy
    tpl = agency_template(h, nav, "I", "Navy Phase I", file=volume_with_facts())
    if agencies:   # what the action reads goes into the submission: everybody who reads documents has to be able to read it
        say_access(h, "sbir", {"view": list(agencies)}, by="priya", approver=APPROVER)
    if how == "own":
        own_in_force(h)
    ref = batch_of(h, rows)
    accept_only(h, ref)
    return h, tpl


@pytest.mark.parametrize("how", ["module", "own"])
def test_a_submission_is_set_up_alike(navy, how):
    h, tpl = set_up(navy, how, {A: NAVY, B: NASA})
    made, waiting = (left_behind(h, f"SbirPackage/{mine(h, n)['id']}") for n in (A, B))
    assert made["state"] == "filling" and made["status"] == "drafting" and made["made_from"] == "Navy Phase I" and made["revision"] == 1
    assert made["documents"] and all(d[3] == "draft" and d[4] == mine(h, A)["sme"] for d in made["documents"])
    words = made["documents"][0][2]
    assert mine(h, A)["topic_number"] in words and h.key_of(f"SbirPackage/{mine(h, A)['id']}") in words and h.member(mine(h, A)["sme"])["name"] in words
    assert any("No solicitation record was in force" in c for c in made["comments"])
    assert waiting["state"] == "template-missing" and not waiting["documents"] and waiting["made_from"] is None
    assert any("No released Phase I template for National Aeronautics and Space Administration" in c for c in waiting["comments"])


def test_the_own_way_leaves_what_the_module_leaves(monkeypatch):
    """Word for word, the same batch on two organizations made alike."""
    got = {}
    for how in ("module", "own"):
        h, _ = set_up(navy.__wrapped__(firm_of(monkeypatch)), how, {A: NAVY, B: NASA})
        got[how] = {n: left_behind(h, f"SbirPackage/{mine(h, n)['id']}") for n in (A, B)}
    # where they differ: the module's step that sees whether to research says why it did not, on the record (research is not part of this);
    # and what it says in Template missing is written by Nova, where an organization's own action's comment is a named person's (the lead's)
    theirs, ours = got["module"][B]["history"], got["own"][B]["history"]
    assert ("comment.added", "automation") in theirs and ("comment.added", "person") in ours
    theirs.remove(("comment.added", "automation"))
    ours.remove(("comment.added", "person"))
    assert got["module"][A]["made_from"] and got["own"] == got["module"]


@pytest.mark.parametrize("phase", ["Phase I", "PHASE II", "Phase III", "I", "II", "III", "1", "2", "3", "BOTH", "Phase I and II", "phase-ii",
                                   "Phase  2", "SBIR", "", None, "II/III", "Year 21", "iv"])
def test_the_own_action_reads_a_phase_as_the_module_does(firm, phase):
    own = {}
    exec((OWN / "use-template.py").read_text(encoding="utf-8"), own)   # noqa: S102 - the module's own file
    module = next(m.module for m in firm.pack.modules if m.id == "sbir").lib.solicitation
    assert own["asked_phase"](phase) == module.asked_phase(phase)
