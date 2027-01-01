"""Who may sign what is the workflow's to say (#783): a state's ``signatures`` says the groups and who of the record's people may
not. A record that follows a workflow that says so is signed as it says; one whose workflow says nothing, as its type's usual one
says or as its type does."""
import html
import json

import pytest

from conftest import M, dms_org, make_doc, words_file
from specs import space
from dmstree import doc, link, office, ref
from test_check_together import in_force
from nova import approved, workflow_says
from nova.hub import Denied, Hub, Invalid, member_ref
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


def remarks_of(hub, kind: str, did: str) -> dict:
    from nova import remarks
    return remarks.loads(hub._active_row(kind, did)["source"])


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


def leases(hub, *states_say, readers: bool = False, signed: bool = True, named: bool = True):
    """A type whose signatures are two groups', under a workflow of its own whose written state lists ``states_say``, and one lease."""
    kind = {"id": "Lease", "extends": "Page", "owner": ["Space"], "key": "LEASE", "label": "Lease", "plural": "Leases",
            "scheme": "documents", "field": [{"name": "status", "type": "choice", "choices": ["written", "agreed"]}],
            "lifecycle": {"field": "status", "initial": "written", "abandoned": {"written": "written"}}, "workflow": {"id": "lease-flow"},
            "signature": [{"meaning": CHECKED, "roles": ["document-controller"]}, {"meaning": "released", "roles": ["document-author"]},
                          *([{"meaning": SEEN, "readers": True}] if readers else [])]}
    if not signed:
        del kind["signature"]
    if not named:   # (which workflow new leases follow is then the usual mark's alone to say)
        del kind["workflow"]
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


RELEASE_TEMPLATE = "I release this template for use"
FORM = {"id": "Form", "extends": "Template", "label": "Form", "plural": "Forms", "key": "FRM"}


def template_copy(hub, said: str, **says) -> dict:
    """The module's template workflow under another name, without who takes its work and what an event starts."""
    flow = copy_of(hub, "dms-template", said, **says)
    flow["edge"] = [e for e in flow["edge"] if e["id"] not in ("revised", "proposed-withdrawal")]
    for state in flow["state"]:
        state.pop("work", None)
    return flow


def propose_type(hub, doc: dict):
    version = hub.propose("type", M(hub, "rana"), json.dumps(doc))["version"]
    hub.approve(M(hub, "amara"), "type", doc["id"], version)


def who_signs(hub, tid: str) -> dict:
    return {g["meaning"]: (sorted(g["roles"]), g["not_by"]) for g in hub.record_type(tid).signatures}


def test_a_kind_whose_workflow_says_nothing_has_the_signatures_of_the_type_above(docs):
    hub = docs
    propose_type(hub, FORM)
    flow = template_copy(hub, "forms", record="Form")
    for state in flow["state"]:
        if "signatures" in state:
            state["signatures"] = [x if isinstance(x, str) else x["meaning"] for x in state["signatures"]]
    approve(hub, flow)
    propose_type(hub, {**FORM, "workflow": "forms"})
    assert "signature" not in hub.record_type("Template").doc and hub.record_type("Form").workflow["id"] == "forms"
    assert who_signs(hub, "Form") == {RELEASE_TEMPLATE: (["document-controller"], ["record.editors"])}
    assert next(g for g in hub.record_type("Form").signatures if g["meaning"] == RELEASE_TEMPLATE)["states"] == ["review"]
    # a type under it still adds signatures and never changes one; one it drops is not lent back
    with pytest.raises(Invalid) as no:
        hub.propose("type", M(hub, "rana"), json.dumps({**FORM, "signature": [{"meaning": RELEASE_TEMPLATE}]}))
    assert any("is Template's: a type under it adds signatures, never changes one" in p for p in no.value.problems)
    note = json.dumps({"id": "Note", "extends": "Template", "label": "Note", "plural": "Notes", "key": "NTE",
                       "signature": [{"meaning": RELEASE_TEMPLATE, "drop": True}]})
    assert not workflow_says.signatures_lent(hub, hub._def_parse("type", note, hub)).signatures
    with pytest.raises(Invalid) as no:   # a package whose signature over what it holds is none of its own
        hub.propose("type", M(hub, "rana"), note)
    assert any("not a signature the type carries" in p for p in no.value.problems), no.value.problems


def test_what_the_organizations_own_type_says_counts_until_a_workflow_of_its_own_says_it(docs):
    hub = docs
    from nova import remarks
    source = remarks.loads(hub._active_row("type", "Template")["source"])
    propose_type(hub, {**source, "signature": [{"meaning": RELEASE_TEMPLATE, "roles": ["document-author"]}]})
    assert who_signs(hub, "Template")[RELEASE_TEMPLATE] == (["document-author"], [])   # not the module workflow's group
    flow = template_copy(hub, "forms")
    next(s for s in flow["state"] if s["id"] == "review")["signatures"] = [{"meaning": RELEASE_TEMPLATE, "by": ["document-controller"]}]
    approve(hub, flow)
    rec = {"resourceType": "Template", "meta": {"workflow": "forms"}}
    assert hub.signing_type("Template", rec).signature(RELEASE_TEMPLATE)["roles"] == ["document-controller"]


def test_a_pack_installs_whose_kind_says_its_own_signature_beside_one_a_workflow_says(monkeypatch):
    # the types go in before the workflows: what the package above is signed with is what the module's workflow ships
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    station = Hub(None, pack="tests/packs/station")
    station.install("tests/packs/station")
    assert sorted(who_signs(station, "SitePack")) == ["I approve these documents for release", "I approve this pack"]


def entry(*groups) -> dict:
    return {"meaning": CHECKED, "by": list(groups)}


def written(flow: dict, signatures: list, **says) -> dict:
    return {**flow, "state": [{**flow["state"][0], "signatures": signatures}, flow["state"][1]], **says}


def two_leases(hub) -> tuple[dict, str]:
    """A lease type that says no signature, its usual workflow that says who signs, and a lease on another that says nothing."""
    flow = leases(hub, entry("document-controller"), signed=False, named=False)
    approve(hub, other_flow(flow))
    return flow, followed(hub, "other-flow")


def controllers(hub, ref: str) -> list[str]:
    return sorted(hub.signing_type("Lease", hub.records.read(*ref.split("/"))).signature(CHECKED)["roles"])


WAS = "Document controller group may sign it while written"
BOTH = "Document controller group or Document author group may sign it while written"


def test_records_on_another_workflow_that_says_nothing_are_named_with_the_change(docs):
    hub = docs
    flow, ref = two_leases(hub)
    told = approve(hub, written(flow, [entry("document-controller", "document-author")]))
    assert told[0] == f"“{CHECKED}” on a lease and those on Lease, another way: {BOTH} (until now: {WAS}).", told
    assert controllers(hub, ref) == ["document-author", "document-controller"]


def passing(flow: dict) -> tuple[dict, dict]:
    """``flow`` no longer the usual one, and a second that is (the mark passes between two versions approved together)."""
    gone = written(flow, [entry("document-controller")])
    del gone["usual"]
    return gone, written({**flow, "id": "lease-two", "title": "Lease, the new way"}, [entry("document-author")])


def items(*flows) -> list[dict]:
    return [{"kind": "workflow", "id": x["id"], "source": json.dumps(x)} for x in flows]


def together(hub, *flows):
    hub.approve_together(M(hub, "amara"), hub.propose_together(M(hub, "rana"), items(*flows))["together"])


def test_the_usual_mark_passing_to_another_workflow_says_what_it_does_to_the_others(docs):
    hub = docs
    flow, ref = two_leases(hub)
    gone, newer = passing(flow)
    told = [line for x in hub.check_together(items(gone, newer), member=M(hub, "amara")) for line in x["impact"]]
    assert any(x.startswith(f"“{CHECKED}” on a lease and those on Lease, another way: Document author group may sign it")
               for x in told), told
    assert controllers(hub, ref) == ["document-controller"]
    together(hub, gone, newer)
    assert controllers(hub, ref) == ["document-author"]


@pytest.mark.parametrize("now", [[], [{"meaning": "released", "by": ["document-author"]}]], ids=["says none", "drops the meaning"])
def test_a_usual_workflow_that_takes_a_signature_away_says_so_of_the_records_that_say_nothing(docs, now):
    hub = docs
    flow, ref = two_leases(hub)
    told = approve(hub, written(flow, now))
    assert any(x.startswith(f"“{CHECKED}” on a lease and those on Lease, another way: nobody may sign it") for x in told), told
    assert hub.signing_type("Lease", hub.records.read(*ref.split("/"))).signature(CHECKED)["states"] == [None]


def test_whoever_approves_that_a_workflow_is_not_used_here_reads_who_then_signs(docs):
    hub = docs
    hub.propose_leave_out(M(hub, "rana"), "workflow", "dms-template", "Templates are kept elsewhere")
    app = App(hub, dev=True)
    page = app.handle("GET", "/workflows/dms-template", {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    assert ("Once approved:" in page and f"“{RELEASE_TEMPLATE}” on a template: Document controller group may sign it in any state; "
            f"not whoever wrote or changed it (until now: Document controller group may sign it while in review;" in html.unescape(page))
    assert hub.record_type("Template").signature(RELEASE_TEMPLATE)["states"] == ["review"]   # reading it changes nothing
    hub.approve_leave_out(M(hub, "amara"), "workflow", "dms-template")
    assert hub.record_type("Template").signature(RELEASE_TEMPLATE)["states"] in ([], [None])


def test_putting_back_the_modules_type_keeps_the_signatures_the_organizations_own_said(docs):
    hub = docs
    kind = remarks_of(hub, "type", "DocumentPackage")
    kind["signature"] = [{"meaning": "I take these over", "roles": ["document-controller"]}]
    kind["package"]["signed"] = "I take these over"
    in_force(hub, ("type", kind))
    version = hub.propose_default(M(hub, "rana"), "type", "DocumentPackage")["type_id"]
    row = hub.db.type_versions.find_one({"type_id": "DocumentPackage", "status": "proposed"})
    hub.approve(M(hub, "amara"), "type", version, row["version"])
    rt = hub.record_type("DocumentPackage")
    assert rt.package["signed"] == "I approve these documents for release"
    assert rt.signature("I take these over")["roles"] == ["document-controller"]


def test_a_modules_own_text_proposed_again_also_has_what_is_in_force(docs, monkeypatch):
    hub = docs
    from nova import remarks
    kind = remarks.loads(hub.default_text("type", "DocumentPackage")[0])
    kind["package"]["signed"] = "I approve these documents for release"
    shipped = json.dumps(kind)
    monkeypatch.setattr(workflow_says, "modules_text", lambda h, tid, row: row["source"] == shipped)
    monkeypatch.setattr(workflow_says, "signatures_lent", lambda h, rt: rt)   # (nothing lent: a workflow of its own, from before)
    written = hub._def_parse("type", shipped, None)
    held = hub.record_type("DocumentPackage")
    monkeypatch.setattr(hub, "record_type", lambda tid, *a, **k: held)
    assert written.package["signed"] and not written.signature(written.package["signed"])
    assert hub._unsigned_package(written, shipped) == []
    assert hub._unsigned_package(written, shipped.replace("Document package", "Our package"))


# ---------------------------------------------------------------- which signature covers what a package holds
HANDED_ON = "I take these over"
RELEASE_PACKAGE = "I approve these documents for release"


def handover(hub, *entries) -> dict:
    """A kind of document package on a workflow of its own, whose review state lists ``entries``."""
    flow = remarks_of(hub, "workflow", "dms-package")
    flow.pop("usual")
    flow.update(id="handover-flow", record="Handover", title="Handovers, our way")
    next(s for s in flow["state"] if s["id"] == "review")["signatures"] = list(entries)
    in_force(hub, ("type", {"id": "Handover", "extends": "DocumentPackage", "label": "Handover", "plural": "Handovers", "key": "HND"}))
    approve(hub, flow)
    in_force(hub, ("type", {"id": "Handover", "extends": "DocumentPackage", "label": "Handover", "plural": "Handovers", "key": "HND",
                            "workflow": "handover-flow"}))
    return flow


def over(meaning: str, **more) -> dict:
    return {"meaning": meaning, "by": ["document-controller"], "not_by": ["record.editors"], **more}


def test_a_kind_whose_workflow_marks_none_keeps_the_signature_over_what_it_holds_of_the_type_above(docs):
    hub = docs
    handover(hub, RELEASE_PACKAGE)
    rt = hub.record_type("Handover")
    assert rt.package["signed"] == RELEASE_PACKAGE and "released" in rt.package["sign_before"]


def test_a_workflow_says_which_signature_covers_what_a_package_holds_and_the_approver_reads_it(docs):
    hub = docs
    flow = handover(hub, RELEASE_PACKAGE)
    other = json.loads(json.dumps(flow))
    next(s for s in other["state"] if s["id"] == "review")["signatures"] = [RELEASE_PACKAGE, over(HANDED_ON, covers="contents")]
    told = approve(hub, other)
    assert f"“{HANDED_ON}” on a handover: it now covers what is held in it: whoever wrote that counts as a writer of the record until it is signed." in told, told
    assert f"“{RELEASE_PACKAGE}” on a handover: it no longer covers what is held in it: a change there no longer asks for it again." in told, told
    assert hub.record_type("Handover").package["signed"] == HANDED_ON
    assert hub.record_type("DocumentPackage").package["signed"] == RELEASE_PACKAGE


@pytest.mark.parametrize("entries, why", [([over("One", covers="contents"), over("Two", covers="contents")], "each say they do"),
                                          ([{"meaning": "One", "covers": "contents"}], "said with who signs it")],
                         ids=["two of them", "of nobody"])
def test_one_signature_covers_a_package_and_it_is_said_with_who(docs, entries, why):
    flow = remarks_of(docs, "workflow", "dms-package")
    next(s for s in flow["state"] if s["id"] == "review")["signatures"] = entries
    with pytest.raises(Invalid) as x:
        docs.propose_workflow(M(docs, "rana"), json.dumps(flow))
    assert why in " ".join(x.value.problems), x.value.problems


def test_a_record_that_keeps_none_has_no_signature_over_it(docs):
    flow = remarks_of(docs, "workflow", "dms-document")
    next(s for s in flow["state"] if s["id"] == "released")["signatures"] = [over("I have read and understood this document", covers="contents")]
    with pytest.raises(Invalid) as x:
        docs.propose_workflow(M(docs, "rana"), json.dumps(flow))
    assert "keeps no records of its own" in " ".join(x.value.problems), x.value.problems


def test_what_an_organizations_own_type_says_covers_counts_against_a_modules_workflow(docs):
    hub = docs
    kind = remarks_of(hub, "type", "DocumentPackage")
    kind["package"]["signed"] = HANDED_ON
    kind["signature"] = [{"meaning": HANDED_ON, "roles": ["document-controller"]}]
    in_force(hub, ("type", kind))
    assert hub.record_type("DocumentPackage").package["signed"] == HANDED_ON


def test_writers_are_counted_from_the_signature_the_records_own_workflow_says_covers_it(docs):
    hub = docs
    hub.set_roles(M(hub, "rana"), "liam", sorted(set(M(hub, "liam")["roles"]) | {"document-controller"}))
    hub.set_roles(M(hub, "rana"), "sam", sorted(set(M(hub, "sam")["roles"]) | {"document-author"}))
    flow = remarks_of(hub, "workflow", "dms-package")
    flow.pop("usual")
    flow.update(id="handover-flow", record="Handover", title="Handovers, our way")
    next(s for s in flow["state"] if s["id"] == "review")["signatures"] = [over(HANDED_ON, covers="contents")]
    in_force(hub, ("type", {"id": "Handover", "extends": "DocumentPackage", "label": "Handover", "plural": "Handovers", "key": "HND"}))
    approve(hub, flow)
    package = ref(hub.create_record(M(hub, "sam"), "Handover", {"title": "The shed", "owned_by": link(space(hub, "Yard"))}))
    rid = package.split("/")[1]
    hub.records.pin("Handover", rid, "handover-flow")
    doc(hub, "sam", "Written by Sam", package, ("A.docx", office("docx", "sam")))
    hub.records.update("Handover", rid, {**hub.records.read("Handover", rid), "status": "review"})
    assert hub._wrote_in_package(package, "sam")
    hub.sign_record(M(hub, "liam"), package, HANDED_ON)
    assert not hub._wrote_in_package(package, "sam")   # nothing was written since that signature
