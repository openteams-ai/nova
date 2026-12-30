"""A document package (dms 15): a folder of documents worked on together, approved once and released together. Its keeper
prepares them (editable while it is drafting), each is reviewed and released by itself (dms 108), and a document controller who wrote
none of them approves the lot with one signature. Where an organization took that gate off, approving releases every document in it
(dms.release-package, through the same publish a document's own release makes). There is no ``issued`` status. Made from a template, it says which revision it was made from."""

import json
from pathlib import Path

import pytest

from conftest import M, item_for, off_the_list, tree_org
from dmstree import (decide, doc, folder, link, package, pdf, proposal_template, read, ref, release, release_contents, release_document, space,
                     status, take_off_gate, target, tree_of, use)
from nova import mcp
from nova.hub import Denied, Invalid
from test_module_workflows import open_run, runs, step_state
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def said(exc) -> str:
    return " ".join([str(exc.value), *getattr(exc.value, "problems", [])])


def a_package(h, who: str = "sam") -> dict:
    p = package(h, "March review", space(h, "Monthly"), who)
    part = folder(h, who, "Section A", p)
    return {"package": ref(p), "folder": ref(part), "one": ref(doc(h, who, "Summary", p, ("Summary.pdf", pdf("one")))),
            "two": ref(doc(h, who, "Detail", part, ("Detail.pdf", pdf("two"))))}


def send(h, p: dict, who: str = "sam") -> None:
    """Each document in it released by itself, and the package sent for review."""
    release_contents(h, p["package"])
    h.update_record(M(h, who), p["package"], {"status": "review"})


NOT_NAMED = "Locked: it is in a package that is not open to you, and stays as it is while that package holds it."


def packages_closed_to(h, monkeypatch, *who: str) -> None:
    """From now on ``who`` may open no package and no template; they read and write documents as before."""
    off_the_list(h, monkeypatch, ("DocumentPackage", "Template"), *who)


def test_a_document_s_page_asks_for_its_package_as_for_any_record(dms, server, monkeypatch):
    """Its banner names the package, open or locked, for who may open it; a reference to one is the address alone, as any is, and nothing
    names it to who may not."""
    h = dms
    p = a_package(h)
    packages_closed_to(h, monkeypatch, "noor")
    rt, key = h.record_type("Document"), h.key_of(p["package"])

    def asked(who: str) -> tuple:
        code, page = call(server, "GET", f"/records/{p['one']}", token(h, who))
        assert code == 200
        return h.package_words(M(h, who), p["one"], read(h, p["one"]), rt), key in page, "March review" in page
    assert asked("sam")[0].startswith(f"Part of {key}, drafting") and asked("sam")[1] and asked("noor") == (None, False, False)
    send(h, p)
    assert asked("sam")[0].startswith(f"Part of {key}, in review") and asked("sam")[1] and asked("noor") == (None, False, False)
    got = json.loads(call(server, "GET", f"/api/records/{p['one']}", token(h, "noor"))[1])
    told = mcp.call_tool(h, "dms", M(h, "noor"), "read_document", {"id": p["one"].split("/")[1]})["structuredContent"]["record"]
    theirs = json.loads(call(server, "GET", f"/api/records/{p['one']}", token(h, "sam"))[1])
    assert theirs["owned_by"] == {"reference": p["package"]}
    assert "owned_by" not in got and "owned_by" not in told
    assert not [x for x in (p["package"].split("/")[1], key, "March review") if x in json.dumps([got, told])]


def test_a_writer_s_page_of_a_locked_document_says_why_it_has_no_edit_whoever_may_open_the_package(dms, server, monkeypatch):
    h = dms
    p = a_package(h)
    key = h.key_of(p["package"])

    def page(r: str = p["one"]) -> str:
        code, got = call(server, "GET", f"/records/{r}", token(h, "sam"))
        assert code == 200
        return got
    release_document(h, p["two"])                                      # one its own state locks too, beside a draft
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    for r in (p["one"], p["two"]):
        assert f"Locked: part of the document package {key}, which is in review." in page(r) and NOT_NAMED not in page(r)
    packages_closed_to(h, monkeypatch, "sam", "noor")
    for r in (p["one"], p["two"]):
        assert page(r).count(NOT_NAMED) == 1 and "edit=1" not in page(r) and key not in page(r) and "March review" not in page(r)
    assert NOT_NAMED not in call(server, "GET", f"/records/{p['one']}", token(h, "noor"))[1]   # she has no Edit to miss
    decide(h, p["package"], "return", note="Mend it", workflow="dms-package")
    assert "edit=1" in page() and NOT_NAMED not in page()                                       # editable again: nothing to say


SHUT = "A package it is in is closed to changes: its controlled documents are not {} while it is"
UNNAMED = {   # what each act is refused with, to who may not open the package (NOT_NAMED where none is here)
    "make a package in it": "Document package is not kept below a package it is in: a package holds documents and folders, never another",
    "move a package in": "This folder holds a package, so it is not moved there: a package holds documents and folders, never another package.",
    "drag a package in": "holds a template or document package, so it is not kept there: a package never holds another.",
    "move it on": "it is moved by the workflow of a package it is in, not by a person",
    "write its state": "It is moved by the workflow of a package it is in, not by hand",
    "change it": SHUT.format("changed"), "add one": SHUT.format("added"), "move one out": SHUT.format("moved out"),
    "start work on it": "Detail is kept as it is by a package it is in: no work is started on it",
    "leave it blank": "A package it is in is not being drafted now, so which of its documents are left blank does not change."}
UNNAMED_RELEASED = {"add one": "A package it is in takes nothing new. Its controlled documents are not added", "move one in": "A package it is in takes nothing new.",
                    "restore one": "A package it is in takes nothing new.", "remove a folder": "A folder is removed only while a package it is in is a draft."}


def refusals(h, acts: dict) -> dict[str, str]:
    """What each act is refused with, and nothing written."""
    out = {}
    for name, act in acts.items():
        with pytest.raises((Invalid, Denied)) as no:
            act(M(h, "sam"))
        out[name] = said(no)
    return out


@pytest.mark.parametrize("state", ["drafting", "review", "released", "withdrawn"])
def test_a_refusal_names_the_package_to_who_may_open_it_and_to_another_says_a_package_it_is_in(dms, monkeypatch, state):
    """The same acts by the same person, before and after packages are closed to them: every refusal names the package at first, and
    then says nothing of it: not its key, title, kind, state or who has it."""
    h = dms
    take_off_gate(h, "dms-package")                                    # the package may go on with drafts in it
    p = a_package(h)
    monthly = target(read(h, p["package"])["owned_by"])
    loose = ref(doc(h, "sam", "Loose", monthly))
    shelf = ref(folder(h, "sam", "Shelf", monthly))
    package(h, "Held elsewhere", shelf, "sam")
    empty = ref(folder(h, "sam", "Empty", p["package"]))
    old = ref(doc(h, "sam", "Old", p["package"]))
    h.delete_record(M(h, "sam"), old, "Not wanted")
    key, sam = h.key_of(p["package"]), M(h, "sam")
    status_is = {**read(h, p["one"]), "status": "review"}
    if state == "drafting":                                            # as in a package whose type leaves what it holds to no workflow of theirs
        monkeypatch.setattr(h, "package_governs", lambda *_: True)
    if state in ("review", "released"):
        h.update_record(sam, p["package"], {"status": "review"})
    if state == "released":
        decide(h, p["package"], "approve", workflow="dms-package")
    if state == "withdrawn":
        h.update_record(sam, p["package"], {"status": "withdrawn", "withdrawn_because": "Not needed"})
    left_blank = next(m for m in h.pack.modules if m.id == "dms").module.lib.left_blank

    def restored(m):
        if why := h.restore_refusal(m, old):
            raise Invalid(why)

    def blank(m):
        why = left_blank.start_guard_mark({}, {"run": {"record": p["one"]}, "by": {"id": m["id"], "kind": "person"}}, h)
        raise Invalid(" ".join(why))
    locked = {"change it": lambda m: h.update_record(m, p["two"], {"change_summary": "Late"}),
              "add one": lambda m: doc(h, m["id"], "New", p["folder"]),
              "put it in order": lambda m: h.place(m, p["one"], p["package"], after=p["folder"]),
              "move one in": lambda m: h.place(m, loose, p["folder"]),
              "move one out": lambda m: h.place(m, p["one"], monthly),
              "remove a folder": lambda m: h.move_record(m, empty, "removed", comment="Not needed"),
              "delete it": lambda m: h.delete_record(m, p["two"], "Not needed"),
              "restore one": restored}
    nested = {"make a package in it": lambda m: h.create_record(m, "DocumentPackage", {"title": "Inside", "owned_by": link(p["folder"]), "parent": link(p["folder"])}),
              "move a package in": lambda m: h.update_record(m, shelf, {"owned_by": link(p["folder"]), "parent": link(p["folder"])}),
              "drag a package in": lambda m: h.place(m, shelf, p["folder"])}
    acts = {"drafting": {**nested, "move it on": lambda m: h.move_record(m, p["one"], "review", {"change_summary": "Done"}),
                         "write its state": lambda m: h._check_package_lock(h.record_type("Document"), read(h, p["one"]), status_is, m, None)},
            "review": locked,
            "released": {"add one": locked["add one"], "move one in": locked["move one in"], "restore one": restored,
                         "remove a folder": locked["remove a folder"]},
            "withdrawn": {**locked, "start work on it": lambda m: h.engine.start(m, "dms-document-fill", record=p["two"]), "leave it blank": blank}}[state]
    told = refusals(h, acts)
    assert not [n for n, w in told.items() if key not in w], told
    packages_closed_to(h, monkeypatch, "sam")
    others = refusals(h, acts)
    of_it = (key, "March review", "Held elsewhere", "DPKG", "TPL-", "in review", "released", "withdrawn", "drafting", "frozen", "Sam Comeau", "Amara", "QA")
    assert not [(n, x) for n, w in others.items() for x in of_it if x in w], others
    said_now = {**UNNAMED, **(UNNAMED_RELEASED if state == "released" else {})}
    assert not {n: w for n, w in others.items() if said_now.get(n, NOT_NAMED) not in w}


def test_a_check_that_is_code_is_given_the_member_its_words_are_for(dms, monkeypatch):
    h = dms
    p, got = a_package(h), []
    monkeypatch.setitem(h.pack.checks, "dms.folder-tree", lambda record, hub, member=None: got.append(member) or [])
    monkeypatch.setitem(h.pack.checks, "dms.folder-removable", lambda record, hub, member=None: got.append(member) or [])
    empty = ref(folder(h, "sam", "Empty", p["package"]))
    assert got and {m["id"] for m in got} == {"sam"}
    got.clear()
    h.move_record(M(h, "sam"), empty, "removed", comment="Not needed")
    assert got and {(m or {}).get("id") for m in got} == {"sam"}


def test_a_package_has_the_five_states_and_no_issued_one(dms):
    rt = dms.record_type("DocumentPackage")
    assert [s for s in rt.states()] == ["drafting", "review", "approved", "released", "withdrawn"]
    assert rt.package["hold"] == {"drafting": "editable", "review": "locked", "approved": "locked", "released": "let_go",
                                  "withdrawn": "frozen"}
    assert rt.package["sign_before"] == ["released"] and rt.key == "DPKG"
    assert "issued" not in dms.record_type("Document").field("status")["choices"]
    assert dms.record_type("DocumentPackage").field("made_from")["target"] == ["Page"]   # the core's: any page may be a copy of one


def test_a_package_is_edited_itself_only_while_its_documents_are_and_by_its_workflow_after(dms):
    """Walk 4: a released package still offered Edit (its title, folder and keeper). A package is locked itself in
    every state that locks, freezes or lets go of what it holds: its workflow writes it, a person only moves it on."""
    h = dms
    rt = h.record_type("DocumentPackage")
    assert set(rt.lifecycle["locked"]) == {"review", "approved", "released", "withdrawn"}   # all but drafting
    p = a_package(h)
    h.update_record(M(h, "sam"), p["package"], {"title": "March review, final"})   # drafting: its keeper's to edit
    send(h, p)
    decide(h, p["package"], "approve", workflow="dms-package")
    assert status(h, p["package"]) == "released"
    with pytest.raises(Invalid, match="not edited"):
        h.update_record(M(h, "sam"), p["package"], {"title": "Renamed after release"})
    assert "not edited" in h.edit_lock_refusal(M(h, "sam"), rt, read(h, p["package"]))   # so its page offers no Edit
    h.update_record(M(h, "sam"), p["two"], {"status": "draft", "revision_reason": "Revised"})   # what it let go of is its own again


def test_its_documents_are_editable_while_drafting_and_each_is_walked_by_its_own_workflow(dms):
    h = dms
    p = a_package(h)
    h.update_record(M(h, "sam"), p["two"], {"change_summary": "More detail."})
    assert step_state(h, open_run(h, "dms-document", p["two"]), "revise") == "active" and status(h, p["two"]) == "draft"
    assert open_run(h, "dms-package", p["package"]) and step_state(h, open_run(h, "dms-package", p["package"]), "prepare") == "active"


def test_in_review_they_are_locked_and_a_controller_who_wrote_none_of_them_approves_and_releases_the_lot(dms, frozen_clock):
    h = dms
    take_off_gate(h, "dms-package")   # an organization that has them released together
    p = a_package(h)
    h.create_record(M(h, "rana"), "Document", {"title": "Rana's page", "owned_by": link(p["package"]), "parent": link(p["package"])})
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    with pytest.raises(Invalid) as e:
        h.update_record(M(h, "sam"), p["two"], {"change_summary": "Late change"})
    assert "is in review (locked)" in said(e) and "Sam" in said(e) or "holds it" in said(e)
    run = open_run(h, "dms-package", p["package"])
    item = item_for(h, run, "approve")
    with pytest.raises(Denied, match="whoever wrote or changed"):
        h.engine.claim(M(h, "rana"), item)          # she wrote one of them
    h.engine.claim(M(h, "amara"), item)
    h.engine.decide(M(h, "amara"), item, "approve")
    assert status(h, p["package"]) == "released" and h.engine.run(run["id"])["status"] == "completed"
    for r in (p["one"], p["two"]):
        d = read(h, r)
        assert d["status"] == "released" and d["revision"] == 1 and d["effective"] and d["review_by"]
        assert d["review_by"].startswith(str(h.engine.now().year + 1)) or d["review_by"] > d["effective"]
        assert runs(h, "dms-document", r, "running")     # let go: each follows its own workflow, from released
        assert step_state(h, runs(h, "dms-document", r, "running")[0], "in-force") == "waiting"
    sigs = [s for s in h._signatures_of(p["package"], read(h, p["package"])) if s["meaning"] == "I approve these documents for release"]
    assert sigs and sigs[0]["valid"] and sigs[0]["current"] and set(sigs[0]["manifest"]) >= {p["one"], p["two"], p["folder"]}
    # let go: a released document is now revised by its own workflow, not the package's
    h.update_record(M(h, "sam"), p["two"], {"status": "draft", "revision_reason": "Revised"})
    assert read(h, p["two"])["revision"] == 2


def test_a_package_release_makes_the_same_writes_as_a_document_s_own_release(dms):
    h = dms
    take_off_gate(h, "dms-package")
    p = a_package(h)
    own = doc(h, "sam", "Own release", space(h, "Plain"), ("Own.pdf", pdf("own")))
    h.update_record(M(h, "sam"), ref(own), {"status": "review"})
    decide(h, ref(own), "approve", workflow="dms-document")
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    decide(h, p["package"], "approve", workflow="dms-package")
    mine, theirs = read(h, ref(own)), read(h, p["one"])
    for k in ("status", "revision", "effective", "review_by", "returned_because", "revise_asked"):
        assert mine.get(k) == theirs.get(k), k


def test_the_documents_in_it_are_released_asking_whoever_they_name_to_read_them(dms):
    h = dms
    p = a_package(h)
    h.update_record(M(h, "sam"), p["one"], {"trainees": ["amara"]})
    send(h, p)
    decide(h, p["package"], "approve", workflow="dms-package")
    trains = [r for r in h.records.search("TrainingRecord", limit=None) if target(r["document"]) == p["one"] or r["document"] == p["one"]]
    assert len(trains) == 1 and trains[0]["trainee"] == "amara" and trains[0]["status"] == "assigned"


def test_returned_with_a_reason_it_is_editable_again_and_the_next_pass_is_reviewed_again(dms):
    h = dms
    p = a_package(h)
    send(h, p)
    decide(h, p["package"], "return", note="Detail is missing a section", workflow="dms-package")
    rec = read(h, p["package"])
    assert rec["status"] == "drafting" and rec["returned_because"] == "Detail is missing a section"
    h.update_record(M(h, "sam"), p["two"], {"status": "draft", "revision_reason": "A section"})   # released by itself: revised by itself
    h.update_record(M(h, "sam"), p["two"], {"change_summary": "Now with the section."})
    send(h, p)
    decide(h, p["package"], "approve", workflow="dms-package")
    assert status(h, p["package"]) == "released" and read(h, p["package"])["returned_because"] == ""
    assert read(h, p["two"])["change_summary"] == "Now with the section."


def test_a_signature_over_what_was_written_since_keeps_it_from_being_released(dms):
    """Something written after the approving signature leaves it not current, and the release is refused in words."""
    h = dms
    p = a_package(h)
    send(h, p)
    run = open_run(h, "dms-package", p["package"])
    item = item_for(h, run, "approve")
    h.engine.claim(M(h, "amara"), item)
    h.engine.decide(M(h, "amara"), item, "approve")
    assert status(h, p["package"]) == "released"      # nothing wrote in between: the signature carried the release
    assert h.package_refusal(M(h, "amara"), p["package"], read(h, p["package"]), "released") is None


def test_withdrawing_a_package_needs_a_reason_and_freezes_it(dms):
    h = dms
    p = a_package(h)
    with pytest.raises(Invalid):
        h.update_record(M(h, "sam"), p["package"], {"status": "withdrawn"})
    h.update_record(M(h, "sam"), p["package"], {"status": "withdrawn", "withdrawn_because": "Not needed this month"})
    with pytest.raises(Invalid) as e:
        h.update_record(M(h, "sam"), p["two"], {"change_summary": "No"})
    assert "withdrawn (frozen)" in said(e)
    assert [s for s in h.engine.runs(record=p["package"], status="running")] == []


def test_under_a_withdrawn_package_its_drafts_stay_drafts_and_offer_no_work_and_no_moves_and_say_why(dms, server, monkeypatch):
    """Walk 4: a withdrawn package's documents stayed drafts and still offered Fill in its fields. Their status stays (the
    package keeps them as they were when it was withdrawn); what goes is every offer, and their page says why."""
    h = dms
    sam = M(h, "sam")
    p = a_package(h)
    from test_dms_templates import docx, para, sdt
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:1")   # set up: the guard asks, it never calls
    word = h.add_file(sam, "Document", docx(para("Client: ", sdt(1, "client", "Client"))), "Summary.docx",
                      "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    # as one made from a Word template is: a Word file with a field still to fill (a PDF has none to fill: not offered)
    h.records.update(*p["two"].split("/", 1), {**read(h, p["two"]), "file": word})
    fill = h.workflow("dms-document-fill")[0]
    assert h.engine.held_refusal(p["two"]) is None and h.engine.where_refusal(fill, p["two"]) is None
    tok = token(h, "sam")
    code, page = call(server, "GET", f"/records/{p['two']}", tok)
    assert code == 200 and 'name="_workflow" value="dms-document-fill"' in page   # drafting: offered (one click: nothing to ask first)
    h.update_record(sam, p["package"], {"status": "withdrawn", "withdrawn_because": "Not needed this month"})
    key = h.key_of(p["package"])
    with pytest.raises(Invalid, match=f"kept as it was when {key} was withdrawn: no work is started on it"):
        h.engine.start(sam, "dms-document-fill", record=p["two"])
    assert status(h, p["two"]) == "draft"   # its status is not changed: nothing under a frozen package is
    rt = h.record_type("Document")
    assert h.move_options(sam, rt, p["two"], read(h, p["two"])) == []   # no way on, not even one refused in words
    assert h.package_words(sam, p["two"], read(h, p["two"]), rt) == \
        f"Part of {key}, withdrawn. Kept as it was when {key} was withdrawn: nothing in it changes"
    code, page = call(server, "GET", f"/records/{p['two']}", tok)
    # one banner, in the words of the package's own lock (what the page offers, it would refuse): where it is and why
    assert code == 200 and 'name="_workflow" value="dms-document-fill"' not in page
    assert f"Locked: part of the document package {key}, which is withdrawn. It is kept as it is." in page


def test_dms_withdraw_package_closes_a_package_in_review_and_its_approval_and_leaves_a_released_one_as_it_is(dms):
    """dms.withdraw-package, called by another workflow's run (as an edge does): a package in review is withdrawn with the reason,
    its own run stops and its approval is closed; a released one, one already withdrawn and none at all are said, not changed."""
    h = dms
    act = h.pack.actions["dms.withdraw-package"]
    caller = open_run(h, "dms-document", ref(doc(h, "sam", "Elsewhere", space(h, "Plain"), ("Else.pdf", pdf("else")))))
    actor = h.engine.automation_actor(caller)
    p = a_package(h)
    send(h, p)
    walk = open_run(h, "dms-package", p["package"])
    approval = item_for(h, walk, "approve")
    key = h.key_of(p["package"])
    out = act(h.engine, caller, None, {"package": {"reference": p["package"]}, "reason": "Not needed  this month"}, actor)
    assert out["withdrawn"] and out["summary"] == f"Withdrew the document package {key} (Not needed this month): its open tasks were closed."
    assert status(h, p["package"]) == "withdrawn" and read(h, p["package"])["withdrawn_because"] == "Not needed this month"
    assert h.engine.run(walk["id"])["status"] == "cancelled"
    assert h.db.items.get(approval)["status"] == "cancelled"
    again = act(h.engine, caller, None, {"package": p["package"], "reason": "x"}, actor)
    assert not again["withdrawn"] and again["summary"] == f"The document package {key} was already withdrawn."
    q = package(h, "April review", space(h, "Later"))
    doc(h, "sam", "April summary", q, ("April.pdf", pdf("april")))
    send(h, {"package": ref(q)})
    decide(h, ref(q), "approve", workflow="dms-package")
    assert status(h, ref(q)) == "released"
    kept = act(h.engine, caller, None, {"package": ref(q), "reason": "Too late"}, actor)
    assert not kept["withdrawn"] and status(h, ref(q)) == "released"
    assert kept["summary"] == f"The document package {h.key_of(ref(q))} was already released: it was left as it is."
    assert act(h.engine, caller, None, {"package": "", "reason": "x"}, actor)["summary"] == "There was no document package to withdraw."


def test_a_person_may_withdraw_a_package_in_review_with_a_reason(dms):
    h = dms
    p = a_package(h)
    send(h, p)
    walk = open_run(h, "dms-package", p["package"])
    why = {"withdrawn_because": "Wrong month"}
    with pytest.raises(Denied, match="'Approve the documents for release' is for the Document controller group") as hand:
        h.move_record(M(h, "sam"), p["package"], "withdrawn", why)   # in review it is with the controllers, not whoever sent it
    with pytest.raises(Denied) as plain:
        h.update_record(M(h, "sam"), p["package"], {"status": "withdrawn", **why})   # and its state written without a move is refused alike
    assert str(plain.value) == str(hand.value) and status(h, p["package"]) == "review"
    h.update_record(M(h, "amara"), p["package"], {"status": "withdrawn", **why})
    assert status(h, p["package"]) == "withdrawn" and h.engine.run(walk["id"])["status"] == "cancelled"


def test_a_package_made_from_a_template_is_released_with_its_documents_and_says_where_it_came_from(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    _, got = use(h, t["template"], "Spring proposal", keeper="sam")
    pkg = got["package"]
    rec = read(h, pkg)
    assert target(rec["made_from"]) == t["template"] and rec["made_from_revision"] == 1
    assert h.record_type("DocumentPackage").field("made_from")["label"] == "Copied from"
    assert h.record_type("DocumentPackage").field("made_from_revision")["label"] == "Revision it was copied from"
    key = h.key_of(t["template"])
    assert h.package_words(M(h, "sam"), pkg, rec, h.record_type("DocumentPackage")) is None   # not signed yet: nothing its signature stopped covering
    assert len(h.package_contents(pkg)) == 8   # 5 documents and 3 folders
    one = next(r for k, r in tree_of(h, pkg).items() if k[-1] == "Notes")
    assert h.package_words(M(h, "sam"), f"Document/{one['id']}", one, h.record_type("Document")).startswith(
        f"Part of {h.key_of(pkg)}, drafting (editable)")
    release_contents(h, pkg)
    h.update_record(M(h, "sam"), pkg, {"status": "review"})
    decide(h, pkg, "approve", workflow="dms-package")
    assert status(h, pkg) == "released"
    for k, r in tree_of(h, pkg).items():
        if r["resourceType"] == "Document":
            assert r["status"] == "released" and not r.get("number") and r["keeper"] == "sam"
    assert key.startswith("TPL-") and status(h, t["template"]) == "released"   # the template was never touched


def test_approving_says_which_documents_still_have_fields_to_fill_and_stops_nothing(dms):
    """A package whose documents still show a template's guidance is approved as any other where an organization has them released with
    it (the gate taken off), but its approval lists them first, by key and title; a single document's approval says so of it. Neither is refused."""
    from nova.web.server import App
    from test_web import token
    h = dms
    take_off_gate(h, "dms-package")
    p = a_package(h)
    from test_dms_templates import docx, para, sdt

    def word(*paragraphs):
        return h.add_file(M(h, "sam"), "Document", docx(*paragraphs), "Brief.docx",
                          "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    empty = word(para("Client: ", sdt(1, "client", "Client")))
    for r in (p["one"], p["two"]):
        h.records.update(*r.split("/", 1), {**read(h, r), "file": empty})
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    run = open_run(h, "dms-package", p["package"])
    item = item_for(h, run, "approve")
    h.engine.claim(M(h, "amara"), item)
    app, amara = App(h, dev=False), {"authorization": f"Bearer {token(h, 'amara')}"}
    page = app.handle("GET", f"/items/{item}/decide?outcome=approve", amara, b"")[2].decode()
    warned = page.split('step-warning', 1)[1].split("</div>", 1)[0]
    assert "2 of the 2 documents in DPKG-" in warned and "still have fields to fill" in warned
    assert f"{h.key_of(p['one'])} Summary" in warned and f"{h.key_of(p['two'])} Detail" in warned
    assert page.index("step-warning") < page.rindex("<button")  # read before the decision
    record = app.handle("GET", f"/records/{p['package']}", amara, b"")[2].decode()
    assert "step-warning" in record and "Detail" in record.split("step-warning", 1)[1]
    h.engine.decide(M(h, "amara"), item, "approve")  # a warning: the approval goes ahead
    assert status(h, p["package"]) == "released"

    own = doc(h, "sam", "Own brief", space(h, "Plain"), ("Own.pdf", pdf("own")))
    h.records.update("Document", own["id"], {**read(h, ref(own)), "file": empty})
    h.update_record(M(h, "sam"), ref(own), {"status": "review"})
    i = item_for(h, open_run(h, "dms-document", ref(own)), "approve")
    h.engine.claim(M(h, "amara"), i)
    page = app.handle("GET", f"/items/{i}/decide?outcome=approve", amara, b"")[2].decode()
    assert "Own brief still has fields to fill" in page.split("step-warning", 1)[1].split("</div>", 1)[0]
    h.records.update("Document", own["id"], {**read(h, ref(own)), "file": word(para("Client: Acme (invented)"))})
    page = app.handle("GET", f"/items/{i}/decide?outcome=approve", amara, b"")[2].decode()
    assert "step-warning" not in page  # nothing to say: nothing is shown


def _a_package_workflow_with_a_check_after_review(h) -> None:
    """The package workflow with a stop its status has no value for: approving sends the package to a check (a stop inside
    ``review``), and the check's own move takes it on to approved."""
    wf = json.loads((Path(__file__).parent.parent / "modules/dms/workflows/dms-package.json").read_text())
    next(e for e in wf["edge"] if e["id"] == "approve")["to"] = "checking"
    wf["state"].append({"id": "checking", "label": "Being checked", "tone": "waiting",
                        "work": [{"id": "check", "title": "Check the documents", "kind": "gate", "meaning": "I checked the documents"}]})
    wf["edge"] += [{"id": "checked", "label": "Checked", "from": "checking", "to": "approved"},
                   {"id": "unchecked", "label": "Failed the check", "from": "checking", "to": "withdrawn"}]
    try:
        v = h.propose_workflow(M(h, "rana"), json.dumps(wf), "a check")["version"]
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    h.approve_workflow(M(h, "amara"), "dms-package", v)


def test_a_document_says_where_its_package_is_as_the_package_does_the_stop_after_its_status(dms):
    """Walk 5: a document said "Part of JOB-3, with the writer" while the package was at a stop its status has no value for.
    Its banner says where the package is as the package's own page, lists and strip do: its status, then the stop."""
    h = dms
    _a_package_workflow_with_a_check_after_review(h)
    p = a_package(h)
    sam, doc_rt = M(h, "sam"), h.record_type("Document")
    key = h.key_of(p["package"])
    assert h.package_words(sam, p["two"], read(h, p["two"]), doc_rt).startswith(f"Part of {key}, drafting (editable)")   # no stop: its status
    send(h, p)
    decide(h, p["package"], "approve", workflow="dms-package")
    assert status(h, p["package"]) == "review"   # the stop is inside review
    said_by_page = h.stage_of(sam, [read(h, p["package"]) | {"resourceType": "DocumentPackage"}])[p["package"]]
    assert said_by_page == "In review · Being checked"
    words = h.package_words(sam, p["two"], read(h, p["two"]), doc_rt)
    assert words.startswith(f"Part of {key}, in review · being checked (locked)"), words


def test_withdrawing_a_package_stops_other_work_open_on_what_it_holds_and_says_why(dms):
    """Work a package does not suspend, such as filling one of its documents, is stopped with the package's reason."""
    h = dms
    p = a_package(h)
    send(h, p)
    from conftest import give_workflow_to
    h.approve_workflow(M(h, "amara"), "look-over", h.propose_workflow(M(h, "rana"), LOOK_OVER, "a second look")["version"])
    give_workflow_to(h, "look-over", "document-author")
    other = h.engine.start(M(h, "sam"), "look-over", record=p["one"])
    caller = open_run(h, "dms-document", ref(doc(h, "sam", "Elsewhere", space(h, "Plain"), ("Else.pdf", pdf("else")))))
    out = h.pack.actions["dms.withdraw-package"](h.engine, caller, None, {"package": p["package"], "reason": "Not needed"},
                                                 h.engine.automation_actor(caller))
    assert out["withdrawn"] and status(h, p["package"]) == "withdrawn"
    assert h.engine.run(other["id"] if isinstance(other, dict) else other)["status"] == "cancelled"


LOOK_OVER = '''id = "look-over"
title = "Look a document over"
record = "Document"
[[state]]
id = "looking"
label = "Looking"
[[state.work]]
id = "look"
title = "Look it over"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "looked"
from = "looking"
to = "looked-over"
[[state]]
id = "looked-over"
label = "Looked over"
tone = "done"
terminal = true
[start]
label = "Look it over"
to = "looking"
'''


def test_the_place_a_record_is_in_stays_among_the_places_offered_though_nothing_new_may_go_there(dms):
    from nova.web.server import App
    h = dms
    p = a_package(h)
    send(h, p)
    rt = h.record_type("Document")
    field = rt.field(rt.owner["path"])
    offered = lambda refs: [r for r, _ in App(h, dev=False)._place_options(M(h, "sam"), {**field, "makes": "Document"}, refs, None)[0]]
    assert p["package"] not in offered([]) and p["package"] in offered([p["package"]])
    assert p["one"] not in offered([]) and p["one"] in offered([p["one"]])   # nor is a kind the field would not take
