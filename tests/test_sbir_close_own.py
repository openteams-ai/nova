"""``own/person-fields``, ``dms.fill-document`` and ``own/close-fill`` in place of ``sbir.close-fill``: the closing comment an organization's
own actions write says what the module's words say of the same files."""
import json

import pytest

from builders.sbir_own import APPROVER
from conftest import M
from nova import acting
from nova.limits import SEE
from test_limits import may_limit
from test_sbir import firm, package_docs, run_of  # noqa: F401
from test_sbir_dossier_own import WF
from test_sbir_rw_fill import answering, closing_of, comments_on, filled_with_notes
from test_sbir_submission import DEF_HEAD, DEFINITIONS, accepted, accepted_defined, states_of
from test_sbir_setup_own import ALONE, OWN, own_action


def swapped(wf):
    count = 0
    for state in wf["state"]:
        work = state.get("work") or []
        for n, step in enumerate(work):
            if step.get("action") == "sbir.close-fill":
                work[n:n + 1] = [
                    {"id": "persons", "title": "What is left to mark", "kind": "automation", "action": "own.person-fields", "reads": ["Document"]},
                    {"id": "mark-persons", "title": "Mark it", "kind": "automation", "action": "dms.fill-document",
                     "params": {"documents": "{{persons.documents}}", "mark": True, "notes": "{{persons.notes}}"}, "when": "persons.count > 0"},
                    {**step, "action": "own.close-fill", "reads": ["Document"],
                     "params": {"by": "{{record.lead}}"}}]
                count += 1
                break
    assert count == 1
    return wf


@pytest.fixture
def team(firm, monkeypatch):  # noqa: F811
    boss = firm.member(APPROVER)
    for name in ("person-fields", "close-fill"):
        own_action(firm, name)
    wf = swapped(json.loads((OWN.parent / "workflows" / f"{WF}.json").read_text(encoding="utf-8")))
    try:
        got = firm.propose_workflow(boss, json.dumps(wf))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    firm.approve_workflow(boss, WF, got["version"], alone=ALONE)
    monkeypatch.setattr(firm._lib.fill, "_close", lambda *a, **k: "")   # the module's own count, out of the way
    return firm


def test_the_count_says_what_the_module_s_words_say_of_the_same_files(team, monkeypatch):
    ref, docs = filled_with_notes(team, monkeypatch)
    closing = closing_of(team, ref)
    assert len(closing) == 1, comments_on(team, ref)
    assert closing[0]["body"] == team._lib.fill._closing(team, ref)


def again(h):
    """A workflow that only runs the two actions on a submission, so that they can be asked after a limit is set."""
    steps = [{"id": "persons", "title": "What is left to mark", "action": "own.person-fields", "reads": ["Document"]},
             {"id": "say", "title": "Say it", "action": "own.close-fill", "reads": ["Document"], "params": {"by": "{{record.lead}}"}}]
    wf = {"id": "close-again", "title": "Close again", "record": "SbirPackage", "trigger": {}, "start": {"to": "done", "do": steps},
          "state": [{"id": "done", "label": "Done", "terminal": True}]}
    boss = h.member(APPROVER)
    try:
        got = h.propose_workflow(boss, json.dumps(wf))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, "close-again", got["version"], alone=ALONE)
    row = h.propose_access(boss, ("workflow", "close-again"), {"start": list(M(h, "priya")["roles"])})
    h.approve_policy(boss, "access", "workflow:close-again", row["version"], alone=ALONE)


@pytest.mark.parametrize("also", ["the submission is open", "the submission is limited too"])
def test_the_count_says_nothing_of_a_document_fewer_may_see_than_the_submission_and_counts_the_rest(team, also):
    h = team
    ref = accepted(h, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    may_limit(h, "Document", "sbir-lead")
    may_limit(h, "SbirPackage", "sbir-lead")
    docs = package_docs(h, ref)
    key = h.key_of(docs["Cost workbook"])
    again(h)
    with acting.at_a_page(M(h, "priya")):
        if "too" in also:
            h.set_limit(M(h, "priya"), ref, SEE, people=["priya", "ethan", "sophie"], why="Fewer")
        h.set_limit(M(h, "priya"), docs["Cost workbook"], SEE, people=["priya", "ethan"], why="Fewer still")
    before = len(closing_of(h, ref))
    run = h.engine.start(M(h, "priya"), "close-again", record=ref)
    said = [c["body"] for c in closing_of(h, ref)][before:]
    steps = h.engine.run(run["id"])["steps"]
    assert not [w for w in said if key in w], (said, steps)
    assert [steps[s]["state"] for s in ("persons", "say")] == ["done", "done"], steps
    assert said == [h._lib.fill._closing(h, ref)] and key not in said[0] and h.key_of(docs["Cover sheet"]) in said[0], said


def test_a_template_only_a_person_answers_has_its_fields_marked(team):
    """No part is filled, so nothing but these actions marks them. A document is a draft by the name document control gives that state."""
    def certifications(h, ref):
        from dmstree import doc
        from test_dms_templates import dotx, para, sdt
        doc(h, "priya", "Certifications", ref, ("Certifications.dotx", dotx(para("Signed: ", sdt(11, "signer", "Signer")))))
        lib = next(m for m in h.pack.modules if m.id == "dms").module.lib
        sheet = lib.xlsx_write.workbook([{"header": c} for c in DEF_HEAD], [r for r in DEFINITIONS if r[0] == "signer"])
        h.update_record(M(h, "priya"), ref, {"field_definitions": h.add_file(
            M(h, "priya"), "Template", sheet, "definitions.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    ref = accepted_defined(team, build=certifications)["DEMO-C01-01"]
    assert states_of(team, ref) == {("Certifications", "signer"): "marked"}
