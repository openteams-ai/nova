"""The shipped types' checks are gates of their workflows (#768): a check is asked when a record moves, a draft with a mistake is
saved, and a move whose way out lists no gate for a check the type once had is still asked it."""
import json
from pathlib import Path

import pytest

from builders import dms as dms_data
from conftest import M, dms_org, make_doc
from dmstree import MIME, office
from gates_yard import a_yard, job_flow
from nova import gates, schema
from nova.hub import Invalid
from nova.shipped import NOVA
from test_gates_asked import FILES, a_job, stored, the_job, the_yard
from test_module_workflows import install

NO_FILE = "it has no file yet. Write or attach the document's file before sending it for review"


@pytest.fixture
def dms(hub):
    def build(h):
        install(h, "dms")
        dms_data.build(h)
    dms_org(hub)
    return hub


def source(hub, kind, did):
    return json.loads(hub._active_row(kind, did)["source"])


def put(hub, kind, did, doc, module):
    """``doc`` in force, as an upgrade puts it."""
    cause = hub.track.append(NOVA, "organization.checks_to_gates", "organization:test", data={})
    hub._put_version(NOVA, kind, did, json.dumps(doc), "test", module, cause, f"{kind}.upgraded")


def had_checks(hub):
    """The Document type's history as an organization from before has it: a version that lists its states, with the check on the move,
    then the one in force."""
    now = source(hub, "type", "Document")
    old = json.loads((Path(__file__).parent / "data" / "dms_before_documents" / "types" / "Document.json").read_text())
    next(t for t in old["lifecycle"]["transition"] if t["to"] == "review")["check"] = [{"must": "record.file != null", "message": NO_FILE}]
    put(hub, "type", "Document", old, "dms")
    put(hub, "type", "Document", now, "dms")


def own_workflow(hub):
    """The organization's version of the documents workflow, whose Send for review asks no gate."""
    flow = source(hub, "workflow", "dms-document")
    next(e for e in flow["edge"] if e["id"] == "send").pop("gates")
    put(hub, "workflow", "dms-document", flow, "dms")


def draft(hub, **more):
    return f"Document/{make_doc(hub, M(hub, 'rana'), {'title': 'Fridge log', 'keeper': 'rana', **more})['id']}"


def status(hub, ref):
    return hub.records.read(*ref.split("/", 1))["status"]


def test_no_shipped_type_names_the_checks_its_workflow_asks(dms):
    rt = dms.record_type("Document")
    assert not rt.checks and not rt.transition("draft", "review").get("check")


def test_a_draft_without_its_file_is_saved_and_refused_when_it_is_sent_on(dms):
    ref = draft(dms)
    with pytest.raises(Invalid, match=NO_FILE):
        dms.update_record(M(dms, "rana"), ref, {"status": "review"})
    assert status(dms, ref) == "draft"
    word = dms.add_file(M(dms, "rana"), "Document", office("docx", "x"), "x.docx", MIME["docx"])
    dms.update_record(M(dms, "rana"), ref, {"file": word})
    dms.update_record(M(dms, "rana"), ref, {"status": "review"})
    assert status(dms, ref) == "review"


@pytest.mark.parametrize("history", [had_checks, None], ids=["upgraded", "new"])
def test_a_way_out_with_no_gate_is_asked_the_check_the_type_had(dms, history):
    if history:
        history(dms)
    own_workflow(dms)
    ref = draft(dms)
    if history is None:   # nothing to keep: the workflow is all that says what is asked
        dms.update_record(M(dms, "rana"), ref, {"status": "review"})
        return
    with pytest.raises(Invalid, match=NO_FILE):
        dms.update_record(M(dms, "rana"), ref, {"status": "review"})
    assert status(dms, ref) == "draft"


def test_the_check_is_asked_once_where_the_way_out_has_the_gate(dms):
    had_checks(dms)
    ref = draft(dms)
    with pytest.raises(Invalid) as e:
        dms.update_record(M(dms, "rana"), ref, {"status": "review"})
    assert str(e.value).count("it has no file yet") == 1


def test_a_document_left_blank_and_written_in_is_refused_when_it_is_sent_on(dms):
    rana = M(dms, "rana")
    word = lambda words: dms.add_file(rana, "Document", office("docx", words), "x.docx", MIME["docx"])  # noqa: E731
    ref = draft(dms, file=word("blank"))
    dms.update_record(NOVA, ref, {"left_blank": "Not needed here"})
    dms.update_record(rana, ref, {"file": word("written in")})   # saved
    with pytest.raises(Invalid, match="is marked as intentionally left blank, so nothing is written in it"):
        dms.update_record(rana, ref, {"status": "review"})


def test_a_training_record_that_says_nothing_is_not_made_and_nobody_is_offered_one(dms):
    with pytest.raises(Invalid, match="a training record names the document"):
        dms.create_record(NOVA, "TrainingRecord", {"status": "assigned"})
    assert schema.made_only_by_workflow(dms.record_type("TrainingRecord"))


def test_an_address_that_is_no_web_address_is_refused_in_the_same_words():
    f = {"type": "string", "label": "Page address", "format": "web-address"}
    assert schema._check_value(f, "https://example.org/notices") is None
    assert schema._check_value(f, "https://a b.example.org") == \
        "The page address must be an https web address (https://...): Nova reads only public pages, and only over https."


# ------------------------------------------------------------------------------------------------ an organization's own type
CHECKS = [{"must": "record.what != 'nothing'", "message": "Say what to do"}]


@pytest.fixture
def yard(tmp_path, monkeypatch):
    h = a_yard(tmp_path, monkeypatch, job=the_job(), files=FILES, edit=the_yard)
    put(h, "workflow", "yard-job", job_flow(), "")
    put(h, "type", "Job", {**the_job(), "check": CHECKS}, "")
    h.db.set_setting(h.CHECKS_DONE, False)
    return h


def test_the_upgrade_writes_an_own_type_s_check_as_gates(yard):
    yard.run_pack_upgrades()
    assert not yard.record_type("Job").checks
    wf = yard.workflow("yard-job")[0]
    listed = {e["id"] for e in gates.entered(wf.shape) if e.get("gates")}
    assert {"start", "ask", "pass"} <= {e if e else "start" for e in listed}
    done = [e["data"] for e in yard.track.trusted({"action": "organization.upgrade_applied"})]
    assert done[-1]["moved"] == "Job: Say what to do" and done[-1]["left"] == ""
    with pytest.raises(Invalid, match="Say what to do"):   # the start of its workflow asks it
        a_job(yard, what="nothing")
    ref = a_job(yard)
    yard.update_record(M(yard, "una"), ref, {"what": "nothing"})   # a draft with a mistake is saved
    with pytest.raises(Invalid, match="Say what to do"):
        yard.update_record(M(yard, "una"), ref, {"stage": "checking"})
    assert stored(yard, ref)["stage"] == "asked"


def test_a_check_with_no_workflow_to_list_it_stays_and_is_named(yard):
    put(yard, "workflow", "yard-job", job_flow(), "yard")   # the module's, not the organization's to write
    yard.run_pack_upgrades()
    assert yard.record_type("Job").checks
    done = [e["data"] for e in yard.track.trusted({"action": "organization.upgrade_applied"})]
    assert done[-1]["moved"] == "" and done[-1]["left"].startswith("Job: Say what to do (")


def test_a_new_check_on_a_type_is_refused_and_one_that_is_there_is_kept(yard):
    una = M(yard, "una")
    added = {"must": "record.what != 'later'", "message": "Say it now"}
    with pytest.raises(Invalid) as no:
        yard.propose("type", una, json.dumps({**the_job(), "check": [*CHECKS, added]}))
    assert no.value.problems == ['check "record.what != \'later\'": a record type has no checks. Put a gate on the way out in the '
                                 "workflow, or on its start"]
    assert yard.propose("type", una, json.dumps({**the_job(), "check": CHECKS, "summary": "One job."}))["version"]
    got = yard.check_together([{"kind": "type", "id": "Job", "source": json.dumps({**the_job(), "check": [*CHECKS, added]})}])
    assert [p for p in got[0]["problems"] if "has no checks" in p]


def test_a_check_on_a_module_s_type_stays_and_is_named(yard):
    put(yard, "type", "Job", {**the_job(), "check": CHECKS}, "yard")
    yard.run_pack_upgrades()
    assert yard.record_type("Job").checks
    done = [e["data"] for e in yard.track.trusted({"action": "organization.upgrade_applied"})]
    assert done[-1]["moved"] == "" and done[-1]["left"] == "Job: Say what to do (a module's type, which stays as it is)"
