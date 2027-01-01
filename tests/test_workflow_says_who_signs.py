"""Who may sign what is the workflow's to say (#783): a state's ``signatures`` says the groups and who of the record's people may
not. A record that follows a workflow that says so is signed as it says; one whose workflow says nothing, as its type's usual one
says or as its type does."""
import json

import pytest

from conftest import M, dms_org, make_doc, words_file
from specs import space
from test_check_together import in_force
from nova import approved, workflow_says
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
        f"“{ACK}” on a controlled document: nobody may sign it: no state of the workflow has it (until now: anyone who may read it "
        f"may sign it while released, as the Controlled document record type said)."]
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
                         (dict(meaning=ACK, by=["everyone"], not_by=["record.nothing"]), "not_by"),
                         (dict(meaning=ACK, not_by=["record.editors"]), "say who"),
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
    approve(hub, signing(copy_of(hub, "dms-document", "register-check"), [*said, ACK]))
    told = approve(hub, signing(copy_of(hub, "dms-document", "register-check"),
                                [{"meaning": CHECKED, "by": ["everyone"]}, ACK]))
    assert told[0] == (f"“{CHECKED}” on a controlled document: anyone who may read it may sign it while released (until now: Document "
                       f"controller group may sign it while released; not whoever wrote or changed it).")


SEEN = "I have seen it"


def leases(hub, *states_say, readers: bool = False, signed: bool = True):
    """A type whose signatures are two groups', under a workflow of its own whose written state lists ``states_say``, and one lease."""
    kind = {"id": "Lease", "extends": "Page", "owner": ["Space"], "key": "LEASE", "label": "Lease", "plural": "Leases",
            "scheme": "documents", "field": [{"name": "status", "type": "choice", "choices": ["written", "agreed"]}],
            "lifecycle": {"field": "status", "initial": "written", "abandoned": {"written": "written"}}, "workflow": {"id": "lease-flow"},
            "signature": [{"meaning": CHECKED, "roles": ["document-controller"]}, {"meaning": "released", "roles": ["document-author"]},
                          *([{"meaning": SEEN, "readers": True}] if readers else [])]}
    if not signed:
        del kind["signature"]
    flow = {"id": "lease-flow", "title": "Lease", "record": "Lease", "usual": True, "summary": "A lease, written and agreed.",
            "start": {"to": "written"}, "state": [{"id": "written", "label": "Written"}, {"id": "agreed", "label": "Agreed", "terminal": True}],
            "edge": [{"id": "agree", "from": "written", "to": "agreed", "label": "Agree", "sign": "released"}]}
    try:
        in_force(hub, ("type", kind), ("workflow", flow))
    except Invalid as x:
        raise AssertionError(x.problems) from None
    if states_say:
        approve(hub, {**flow, "state": [{**flow["state"][0], "signatures": list(states_say)}, flow["state"][1]]})
    return flow


def lease(hub) -> str:
    hub.authz.write([("group:document-controller", "member", member_ref("amara"))])
    hub.authz.write([("group:document-author", "member", member_ref("rana"))])
    try:
        made = hub.create_record(M(hub, "rana"), "Lease", {"title": "The shed", "owned_by": {"reference": space(hub, "Yard")}})
    except Invalid as x:
        raise AssertionError(x.problems) from None
    return f"Lease/{made['id']}"


def signed_out(hub, who: str, ref: str) -> bool:
    """Whether ``who`` is refused the signed way out for not being of the signature's group."""
    rt = hub.record_type("Lease")
    why = hub.move_refusal(M(hub, who), rt, ref, hub.records.read(*ref.split("/", 1)), rt.transition("written", "agreed"))
    return "needs the" in (why or "")


def test_a_meaning_the_workflow_says_nobody_of_keeps_the_types_group(docs):
    hub = docs
    flow = leases(hub, {"meaning": CHECKED, "by": ["everyone"]}, "released")
    ref = lease(hub)
    assert may(hub, "sam", ref, CHECKED)      # the workflow says: anyone
    assert not may(hub, "sam", ref, "released") and signed_out(hub, "sam", ref)   # the type's group, on the tab and on the way out
    assert not signed_out(hub, "rana", ref) and may(hub, "rana", ref, "released")
    approve(hub, {**flow, "state": [{**flow["state"][0], "signatures": [CHECKED]}, flow["state"][1]]})
    other = lease(hub)
    assert not may(hub, "sam", other, CHECKED)     # the type's group again, not everybody
    assert not may(hub, "sam", other, "released")   # listed nowhere now: given nowhere on its own
    assert signed_out(hub, "sam", other) and not signed_out(hub, "rana", other)


def test_an_empty_list_counts_in_the_version_a_record_follows_only(docs):
    hub = docs
    approve(hub, signing(copy_of(hub, "dms-document", "no-signing"), []))
    told = approve(hub, copy_of(hub, "dms-document", "no-signing"))   # the newer one says nothing
    assert [x for x in told if ACK in x and "(until now: nobody may sign it" in x], told
    flow = leases(hub, CHECKED, "released")   # the usual one lets them be given while a lease is written
    other = other_flow(flow)
    approve(hub, {**other, "state": [{**other["state"][0], "signatures": []}, other["state"][1]]})
    approve(hub, other)
    ref = followed(hub, "other-flow")
    assert may(hub, "rana", ref, "released")
    hub.records.update("Lease", ref.split("/")[1], {**hub.records.read(*ref.split("/")), "status": "agreed"})
    assert not may(hub, "amara", ref, CHECKED)   # as the type's usual workflow has it, not as the type is written


def other_flow(flow: dict) -> dict:
    return {k: v for k, v in {**flow, "id": "other-flow", "title": "Lease, another way",
                              "state": [{"id": "written", "label": "Written"}, flow["state"][1]]}.items() if k != "usual"}


def followed(hub, wid: str) -> str:
    ref = lease(hub)
    hub.records.pin("Lease", ref.split("/")[1], wid)
    return ref


def test_a_meaning_once_said_never_becomes_words_of_ones_own(docs):
    hub = docs
    other = other_flow(leases(hub, signed=False))
    said = {"meaning": CHECKED, "by": ["everyone"]}
    approve(hub, {**other, "state": [{**other["state"][0], "signatures": [said]}, other["state"][1]]})
    assert may(hub, "sam", followed(hub, "other-flow"), CHECKED)
    approve(hub, other)   # the newer one lists nothing
    ref = followed(hub, "other-flow")
    assert not may(hub, "sam", ref, CHECKED) and not may(hub, "rana", ref, "Anything at all")


def test_whoever_approves_reads_that_a_readers_signature_can_be_given_no_longer_and_again(docs):
    hub = docs
    flow = leases(hub, readers=True)
    def listing(*said):
        return {**flow, "state": [{**flow["state"][0], "signatures": list(said)}, flow["state"][1]]}
    checked = {"meaning": CHECKED, "by": ["document-controller"]}
    told = approve(hub, listing(checked, "released"))
    assert [x for x in told if SEEN in x] == [f"The signature {SEEN!r} can be given in no state of this workflow."], told
    told = approve(hub, listing(checked, "released", SEEN))
    assert f"“{SEEN}” on a lease: it may be signed again, while written." in told, told
    told = approve(hub, flow)   # a version with no list at all: what is listed nowhere is given nowhere
    assert f"“{SEEN}” on a lease: nobody can sign it any more: no state of this workflow has it." in told, told


def test_a_group_that_is_retired_signs_nothing_and_opens_nothing(docs):
    hub = docs
    hub.db.roles.insert({"_id": "temps", "id": "temps", "name": "Temps", "description": "Temporary staff.", "module": "",
                         "made_by": "amara"})
    hub.authz.write([("group:temps", "member", member_ref("sam"))])
    approve(hub, signing(copy_of(hub, "dms-document", "temps-check"), [{"meaning": CHECKED, "by": ["temps"]}]))
    ref = released(hub, "temps-check")
    assert may(hub, "sam", ref, CHECKED)
    hub.db.roles.update({"_id": "temps"}, {"$set": {"made_by": None}})   # no definition offers it any more
    hub._defs_reset()
    again = released(hub, "temps-check")
    assert not may(hub, "sam", again, CHECKED) and not may(hub, "rana", again, CHECKED)


def test_the_permission_page_says_who_signs_as_a_usual_workflow_says(docs):
    hub = docs
    said = [{"meaning": CHECKED, "by": ["document-controller"]}]
    approve(hub, signing(copy_of(hub, "dms-document", "register-check"), said))
    rt = hub.type_following(hub.record_type("Document"), hub.workflow("register-check")[0])
    assert workflow_says.who_signs_lines(hub, rt, "register-check")[-1] == (
        f"“{CHECKED}”: Document controller group may sign it while released.")
    from nova import remarks
    usual = signing(remarks.loads(hub.workflow("dms-document")[1]["source"]), said)
    approve(hub, usual)
    page = App(hub, dev=True).handle("GET", "/records/PermissionSpecification/standard",
                                     {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin"}, b"")[2]
    assert "Document controller group may sign it while released".encode() in page
