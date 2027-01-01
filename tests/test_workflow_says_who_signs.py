"""Who may sign what is the workflow's to say (#783): a state's ``signatures`` says the groups and who of the record's people may
not. A record that follows a workflow that says so is signed as it says; one whose workflow says nothing, as its type's usual one
says or as its type does."""
import json

import pytest

from conftest import M, dms_org, make_doc, words_file
from nova import approved
from nova.hub import Denied, Invalid, member_ref
from nova.web.server import App
from nova.workflows import DefinitionError

ACK = "I have read and understood this document"
CHECKED = "I checked this against the register"


@pytest.fixture
def docs(hub):
    dms_org(hub)
    return hub


def copy_of(hub, wid: str, said: str, **says) -> dict:
    """The module's workflow ``wid`` under another name, about the same type, whose released state lists ``signatures``."""
    from nova import remarks
    flow = remarks.loads(hub.workflow(wid)[1]["source"])
    for own in ("usual", "change_kind_by", "only_makes", "stands_in", "agent_drafts"):   # (one workflow's alone to say)
        flow.pop(own, None)
    flow.update(id=said, title=f"Controlled, as {said}", **says)
    return flow


def signing(flow: dict, signatures: list) -> dict:
    next(s for s in flow["state"] if s["id"] == approved.IN_FORCE or s.get("in_force"))["signatures"] = signatures
    return flow


def approve(hub, flow: dict) -> list[str]:
    try:
        version = hub.propose_workflow(M(hub, "rana"), json.dumps(flow))["version"]
    except Invalid as x:
        print("PROB", x.problems)
        raise
    row = hub.db.workflow_versions.get(f"{flow['id']}@{version}")
    told = hub.agent_impact_of(hub._workflow_in_force(flow["id"]), hub.workflow_of(row)[0])
    from nova import state_moves
    if state_moves.of_version(hub, flow["id"], hub.workflow_of(row)[0]):
        state_moves.say_for_version(hub, M(hub, "rana"), flow["id"], version, False, {})
    hub.approve_workflow(M(hub, "amara"), flow["id"], version)
    return told


def released(hub, flow: str | None = None) -> str:
    """A controlled document in force, that follows ``flow`` where one is said."""
    doc = make_doc(hub, M(hub, "rana"), {"title": f"Hand hygiene {flow}", "keeper": "rana",
                                        "file": words_file(hub, M(hub, "rana"), "Wash.", "h.docx")})
    ref = f"Document/{doc['id']}"
    hub.records.update("Document", doc["id"], {**hub.records.read("Document", doc["id"]), "status": "released"})
    if flow:
        hub.records.pin("Document", doc["id"], flow)
    return ref


def may(hub, who: str, ref: str, meaning: str) -> bool:
    try:
        hub.sign_record(M(hub, who), ref, meaning)
    except (Denied, Invalid):
        return False
    return True


def test_a_record_is_signed_as_the_workflow_it_follows_says_and_else_as_today(docs):
    hub = docs
    told = approve(hub, signing(copy_of(hub, "dms-document", "register-check"),
                                [{"meaning": CHECKED, "by": ["document-controller"], "not_by": ["record.editors"]}]))
    assert told[:2] == [
        f"“{CHECKED}” on a controlled document: Document controller group may sign it while released; not whoever wrote or changed it (until now: nobody by this name).",
        f"“{ACK}” on a controlled document: anyone who may read it may sign it in no state (until now: anyone who may read it may sign "
        f"it while released, as the Controlled document record type said)."]
    usual, other = released(hub), released(hub, "register-check")
    assert not may(hub, "sam", usual, CHECKED) and may(hub, "sam", usual, ACK)   # as it was: the usual workflow says nothing
    hub.authz.write([("group:document-controller", "member", member_ref("amara"))])
    assert not may(hub, "sam", other, CHECKED)        # not of the group
    assert not may(hub, "rana", other, CHECKED)       # wrote it
    assert not may(hub, "sam", other, ACK)            # what it says is all there is
    assert not may(hub, "sam", other, "Anything at all")   # and no meaning is free text
    assert may(hub, "amara", other, CHECKED)
    app = App(hub, dev=True)
    page = app.handle("GET", f"/records/{other}?tab=signatures", {"cookie": "nova_as=sam", "sec-fetch-site": "same-origin"}, b"")[2]
    assert b"You cannot sign it now" in page and ACK.encode() in page


def test_saying_none_keeps_the_types_meaning_given_nowhere_and_never_free_words(docs):
    hub = docs
    approve(hub, signing(copy_of(hub, "dms-document", "no-signing"), []))
    ref = released(hub, "no-signing")
    assert not may(hub, "sam", ref, ACK) and not may(hub, "sam", ref, "Anything at all")


def test_what_a_workflow_says_of_signing_is_checked(docs):
    hub = docs
    for entry, words in ((dict(meaning=ACK, by=["nobodies"]), f"signatures: {ACK!r}: there is no group 'nobodies'"),
                         (dict(meaning=ACK, not_by=["record.nothing"]), "not_by"),
                         (dict(meaning=ACK, groups=["x"]), "signatures is a list of the meanings")):
        with pytest.raises(DefinitionError) as no:
            hub.check_workflow(json.dumps(signing(copy_of(hub, "dms-document", "wrong"), [entry])))
        assert any(words in p for p in no.value.problems), no.value.problems


def test_what_was_said_once_stays_all_there_is(docs):
    hub = docs
    approve(hub, signing(copy_of(hub, "dms-document", "register-check"), [{"meaning": CHECKED, "by": ["document-controller"]}]))
    ref = released(hub, "register-check")
    approve(hub, signing(copy_of(hub, "dms-document", "register-check"), []))
    assert not may(hub, "sam", ref, ACK) and not may(hub, "sam", ref, CHECKED) and not may(hub, "sam", ref, "Anything")


def test_whoever_approves_reads_first_that_more_people_may_sign(docs):
    hub = docs
    said = [{"meaning": CHECKED, "by": ["document-controller"], "not_by": ["record.editors"]}]
    approve(hub, signing(copy_of(hub, "dms-document", "register-check"), [*said, {"meaning": ACK}]))
    told = approve(hub, signing(copy_of(hub, "dms-document", "register-check"), [{"meaning": CHECKED}, {"meaning": ACK}]))
    assert told[0] == (f"“{CHECKED}” on a controlled document: anyone who may read it may sign it while released (until now: Document "
                       f"controller group may sign it while released; not whoever wrote or changed it).")
