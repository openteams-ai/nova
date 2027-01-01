"""Each module's records are walked by their own workflow: the record type names it (``workflow = {id, when}``),
making a record starts it, and the record's lifecycle state is the run's position. One run per pass of the
lifecycle, one item per run, reassigned at each step; a lifecycle that loops (a revision, a document sent back) is walked by the next run, which knows who did what before. Workflows that are not a lifecycle (a
scheduled sweep, a reaction) start on their schedule or event and never move a state another workflow owns."""

from builders import dms as dms_data
import json
import re
import shutil
from pathlib import Path

import defs
import pytest

from conftest import words_file, give_workflow_to, M, item_for, dms_org, make_doc as _make_doc, remove_module, notices_told
from nova import pack as packmod
from nova.hub import Denied, Invalid
from test_web import call, server, token  # noqa: F401 - server is a fixture: the pages a signer reads


def make_doc(hub, actor, data):
    """A controlled document with its file (a document is its file: none is sent for review without one)."""
    from nova import office_write
    if not data.get("file"):
        title = data.get("title") or "Document"
        data = {**data, "file": hub.add_file(actor, "Document", office_write.docx(title, [("h1", title), ("p", data.get("words") or title)]),
                                             f"{title}.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    return _make_doc(hub, actor, {k: v for k, v in data.items() if k != "words"})


def install(hub, name, by="rana"):
    hub.approve_module_code(M(hub, "amara" if by != "amara" else "rana"), name)
    return hub.install_module(M(hub, by), name)


def runs(hub, wid, ref, status=None):
    q = {"workflow_id": wid, "record": ref, **({"status": status} if status else {})}
    return sorted(hub.db.runs.find(q), key=lambda r: r["created_at"])


def open_run(hub, wid, ref):
    got = runs(hub, wid, ref, "running")
    assert len(got) == 1, f"{len(got)} open {wid} runs about {ref}"
    return got[0]


def step_state(hub, run, sid):
    return hub.engine.run(run["id"])["steps"][sid]["state"]


def items_of(hub, run):
    return list(hub.db.items.find({"run_id": run["id"], "kind": {"$nin": ["notice", "hold"]}}))


@pytest.fixture
def docs(hub):
    def build(h):
        install(h, "dms")
        dms_data.build(h)
    dms_org(hub)
    return hub


# ------------------------------------------------------------------------------------------- dms: Document
def test_a_document_revision_is_walked_by_its_own_workflow_from_draft_to_in_force(docs):
    hub = docs
    rana, amara = M(hub, "rana"), M(hub, "amara")
    d = make_doc(hub, rana, {"title": "Hand hygiene", "words": "Wash.", "keeper": "rana"})
    ref = f"Document/{d['id']}"
    run = open_run(hub, "dms-document", ref)  # making it started its workflow, about it
    assert step_state(hub, run, "revise") == "active"  # a task, with its owner (or a document author)
    w = hub.engine.item(item_for(hub, run, "revise"))
    assert w["role"] == "document-author" and w.get("due_at") and w["assignee"] == "rana"  # its owner, who made it (default_to: no move picked anyone)
    hub.update_record(rana, ref, {"status": "review"})  # sent for review on its page: that does the task
    assert step_state(hub, run, "revise") == "done"
    i = item_for(hub, run, "approve")
    with pytest.raises(Denied):  # whoever wrote the revision does not approve it
        hub.engine.claim(rana, i)
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "approve")
    rec = hub.records.read("Document", d["id"])
    assert rec["status"] == "released" and rec["effective"]
    assert step_state(hub, run, "in-force") == "waiting"
    assert len(items_of(hub, run)) == 1  # one item walked the whole revision
    with pytest.raises(Denied):  # a person never approves it by hand
        hub.update_record(rana, ref, {"status": "review"})
    # revised: this revision's run ends, numbering the new revision, and the next one walks it, knowing who did what
    before = hub.records.read("Document", d["id"]).get("revision") or 0
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Revised"})
    assert hub.engine.run(run["id"])["status"] == "completed"
    assert hub.records.read("Document", d["id"])["revision"] == before + 1
    nxt = open_run(hub, "dms-document", ref)
    assert nxt["ctx"]["run"]["previous"] == run["id"] and step_state(hub, nxt, "revise") == "active"
    hub.update_record(amara, ref, {"file": words_file(hub, amara, "Wash for 20 seconds.")})  # amara writes this revision
    hub.engine.take_over(amara, item_for(hub, nxt, "revise"), "Amara wrote it", to="amara")
    hub.update_record(amara, ref, {"status": "review"})
    i = item_for(hub, nxt, "approve")
    with pytest.raises(Denied):
        hub.engine.claim(amara, i)


def test_a_returned_document_goes_back_to_its_author_and_the_next_pass_is_reviewed_again(docs):
    hub = docs
    rana, amara = M(hub, "rana"), M(hub, "amara")
    d = make_doc(hub, rana, {"title": "Sharps", "words": "Bin."})
    ref = f"Document/{d['id']}"
    hub.update_record(rana, ref, {"status": "review"})
    first = open_run(hub, "dms-document", ref)
    i = item_for(hub, first, "approve")
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "return", "Say which bin")
    rec = hub.records.read("Document", d["id"])
    assert rec["status"] == "draft" and rec["returned_because"] == "Say which bin"  # the reason, on the document
    assert not rec.get("revision")  # returned, not revised after approval: the same revision
    assert hub.engine.run(first["id"])["status"] == "completed"
    second = open_run(hub, "dms-document", ref)
    hub.update_record(rana, ref, {"file": words_file(hub, rana, "The yellow bin.")})
    hub.update_record(rana, ref, {"status": "review"})
    i = item_for(hub, second, "approve")
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "approve")
    assert hub.records.read("Document", d["id"])["returned_because"] == ""  # approved: no longer returned
    # the history of each pass keeps who decided, when, how, and what they signed
    hist = hub.db.items.get(items_of(hub, first)[0]["id"])["history"]
    gate = next(h for h in hist if h["step"] == "approve")
    assert gate["by"] == "amara" and gate.get("outcome") == "return"


def test_a_documents_revision_and_effective_date_are_its_workflows_never_typed(docs, frozen_clock):
    """Only dms-document writes a document's Revision (revising it numbers the next) and Released on (approving it
    puts that revision in force): no form or tool offers either, a person who writes one is refused, at create as in
    a draft's edit, and a draft never lists them as not filled in."""
    from nova import mcp
    from nova.web.server import App
    hub = docs
    rana, amara = M(hub, "rana"), M(hub, "amara")
    app = App(hub, dev=False)
    new = str(app.page_record_new({"me": rana, "query": {}, "path": "/records/Document/new"}, "Document"))
    assert 'name="title"' in new and 'name="revision"' not in new and 'name="effective"' not in new
    for typed in ({"revision": 9}, {"effective": "2020-01-01"}):
        with pytest.raises(Denied, match="changes only through a workflow"):
            make_doc(hub, rana, {"title": "Spill kit", **typed})
    d = make_doc(hub, rana, {"title": "Spill kit", "words": "Absorb.", "keeper": "rana"})
    ref = f"Document/{d['id']}"
    page = str(app.page_record({"me": rana, "query": {}, "path": f"/records/{ref}"}, *ref.split("/", 1)))
    empty = "".join(re.findall(r"<th>Not filled in</th><td[^>]*>([^<]*)</td>", page))
    assert "Revision" not in empty and "Released on" not in empty
    tools = {t["name"]: t for sv in mcp.servers(hub) if not sv.get("unavailable")
             for t in mcp.tools(hub, sv["id"], rana)}
    for tool in ("create_document", "update_document"):
        props = tools[tool]["inputSchema"]["properties"]
        assert "title" in props and "revision" not in props and "effective" not in props
    def _approve():
        hub.update_record(rana, ref, {"status": "review"})
        i = item_for(hub, open_run(hub, "dms-document", ref), "approve")
        hub.engine.claim(amara, i)
        hub.engine.decide(amara, i, "approve")
    _approve()
    approved = hub.records.read("Document", d["id"])
    assert approved["effective"] == hub.engine.now().date().isoformat()   # the day its approval put it in force
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Revised"})   # Revise: the workflow numbers the new revision
    draft = hub.records.read("Document", d["id"])
    assert draft["revision"] == int(approved.get("revision") or 0) + 1
    edit = str(app.page_record({"me": rana, "query": {"edit": "1"}, "path": f"/records/{ref}"}, *ref.split("/", 1)))
    form = edit[edit.index('id="edit"'):]
    form = form[:form.index("</form>")]
    assert 'name="body"' not in form and 'name="change_summary"' in form   # what the author writes this revision (its words are its file)
    assert 'name="revision"' not in form and 'name="effective"' not in form
    for typed in ({"revision": 9}, {"effective": "2020-01-01"}):
        with pytest.raises(Denied, match="changes only through a workflow"):
            hub.update_record(rana, ref, typed)
    hub.update_record(rana, ref, {"file": words_file(hub, rana, "Absorb, then bag it.")})   # the rest of the draft is still hers to write
    kept = hub.records.read("Document", d["id"])
    assert kept["revision"] == draft["revision"] and not kept.get("effective")   # the draft has no date: not in force
    assert hub.in_use_version(rana, ref)["data"]["effective"] == approved["effective"]   # the one in force keeps its own
    _approve()   # in force again from the day of this approval
    assert hub.records.read("Document", d["id"])["effective"] == hub.engine.now().date().isoformat()


def test_only_the_document_workflow_moves_it_and_another_workflow_only_through_a_move_it_waits_on(docs):
    hub = docs
    rana = M(hub, "rana")
    d = make_doc(hub, rana, {"title": "Rota"})
    ref = f"Document/{d['id']}"
    hub.update_record(rana, ref, {"status": "review"})
    rt = hub.record_type("Document")
    other = next(r for r in hub.db.runs.find({"status": "running"}) if r["workflow_id"] != "dms-document")
    t = rt.transition("review", "released")
    assert "its own workflow" in hub.state_move_refusal(rt, ref, t, hub.records.read("Document", d["id"]),
                                                        other["id"])
    with pytest.raises(Invalid):  # one run of its own workflow at a time
        hub.engine.start(rana, "dms-document", record=ref, via_automation=True)


def test_a_document_in_force_is_proposed_obsolete_with_its_reason_and_nothing_else_changes(docs):
    """An approved document is locked: it is not edited. A person still moves it on, and the move writes what its
    dialog asks for (the reason it is withdrawn) and nothing else."""
    hub = docs
    rana, amara = M(hub, "rana"), M(hub, "amara")
    d = make_doc(hub, rana, {"title": "Sharps", "words": "Use the yellow bin."})
    ref = f"Document/{d['id']}"
    hub.update_record(rana, ref, {"status": "review"})
    i = item_for(hub, open_run(hub, "dms-document", ref), "approve")
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "approve")
    assert hub.records.read("Document", d["id"])["status"] == "released"
    with pytest.raises(Invalid, match="is not edited"):
        hub.update_record(rana, ref, {"file": words_file(hub, rana, "Use any bin.")})
    with pytest.raises(Invalid, match="is not edited"):  # the move does not carry an edit with it
        hub.update_record(rana, ref, {"status": "retiring", "obsolete_reason": "Replaced", "file": words_file(hub, rana, "Use any bin.")})
    with pytest.raises(Invalid):  # and its reason is still required: spaces say nothing
        hub.move_record(rana, ref, "retiring", {"obsolete_reason": "   "})
    hub.move_record(rana, ref, "retiring", {"obsolete_reason": "Replaced by the sharps procedure"})
    rec = hub.records.read("Document", d["id"])
    assert rec["status"] == "retiring" and rec["obsolete_reason"] == "Replaced by the sharps procedure"
    assert rec["file"] == d["file"]


def _in_force(hub, doc, by="rana", controller="amara"):
    """The document sent for review by its author and approved by a controller: in force."""
    ref = f"Document/{doc['id']}"
    hub.update_record(M(hub, by), ref, {"status": "review"})
    i = item_for(hub, open_run(hub, "dms-document", ref), "approve")
    hub.engine.claim(M(hub, controller), i)
    hub.engine.decide(M(hub, controller), i, "approve")
    assert hub.records.read("Document", doc["id"])["status"] == "released"
    return ref


def test_making_a_document_obsolete_is_a_controllers_signed_decision_with_a_reason(docs):
    hub = docs
    rana, amara = M(hub, "rana"), M(hub, "amara")
    d = make_doc(hub, rana, {"title": "Old form"})
    ref = f"Document/{d['id']}"
    with pytest.raises((Denied, Invalid)):  # nobody makes it obsolete by hand: no move from draft goes there
        hub.update_record(rana, ref, {"status": "superseded"})
    with pytest.raises(Invalid, match="never released"):  # a draft that was never released is discarded, not withdrawn
        hub.update_record(rana, ref, {"status": "retiring", "obsolete_reason": "Replaced by the online form"})
    _in_force(hub, d)
    run = open_run(hub, "dms-document", ref)
    with pytest.raises(Invalid):  # proposing it needs a reason
        hub.update_record(rana, ref, {"status": "retiring"})
    hub.update_record(rana, ref, {"status": "retiring", "obsolete_reason": "Replaced by the online form"})
    nxt = open_run(hub, "dms-document", ref)  # the run of the revision in force goes on to the decision
    assert nxt["id"] == run["id"]
    g = item_for(hub, nxt, "retire")
    assert hub.engine.item(g)["role"] == "document-controller"
    hub.engine.claim(amara, g)
    hub.engine.decide(amara, g, "supersede")
    assert hub.records.read("Document", d["id"])["status"] == "superseded"
    assert hub.engine.run(nxt["id"])["status"] == "completed"
    assert not runs(hub, "dms-document", ref, "running")
    # kept: it goes back to where it was
    d2 = make_doc(hub, rana, {"title": "Still used"})
    ref2 = _in_force(hub, d2)
    hub.update_record(rana, ref2, {"status": "retiring", "obsolete_reason": "Maybe old"})
    g = item_for(hub, open_run(hub, "dms-document", ref2), "retire")
    hub.engine.claim(amara, g)
    hub.engine.decide(amara, g, "keep", "Still used at reception")
    assert hub.records.read("Document", d2["id"])["status"] == "released"


def test_the_signer_reads_the_record_and_what_changed_and_each_pass_says_how_the_one_before_ended(docs, server):
    hub = docs
    i, third, ref = _three_passes(hub)
    amara = token(hub, "amara")
    page = call(server, "GET", f"/items/{i}", amara)[1]  # open work is done on its record's page: it goes there
    assert 'id="work"' in page and "Sharps bins" in page
    # how the 2nd time ended, in a box of its own; which time it is, the status says (never "Pass 3")
    assert "Say where the bins are" in page and "The time before ended at" in page
    assert "<b>Return to the author</b> by" in page   # in the words of the button that was pressed
    assert "Pass 3" not in page and "pass before" not in page
    assert "Sharps bins by the sink.docx" in page  # the record is the page; beside Decide, what changed in it
    sign = page.split('id="work"')[1]
    assert "What changed since the version in use" in sign and "Sharps bins.docx" in sign  # against the approved one (its file, by name)
    run_page = page  # the run's page is the record's
    status = run_page.split('class="wf-strip"', 1)[1].split('id="work"', 1)[0]  # the workflow strip above the work, in words
    # re-walk 3: the status carries no count of the times the record was walked ("Control a document, 5th time" after a few
    # revisions read like something had gone wrong); the time before is told beside the step, and which time is in History
    assert "3rd time" not in status and "Control a document" not in status and "pass 3" not in status
    assert "The time before ended at" in sign
    hist = call(server, "GET", f"/records/{ref}?tab=history", token(hub, "rana"))[1]
    table = hist.split("<table class='history-table'>", 1)[1].split("</table>", 1)[0] if "<table class='history-table'>" in hist \
        else hist.split('<table class="history-table">', 1)[1].split("</table>", 1)[0]
    assert "Yellow bin.docx" in table and "Sharps bins by the sink.docx" in table   # the File: what it was, what it became
    assert ", pass " not in hist and "<th>Pass</th>" not in hist
    stages = call(server, "GET", f"/records/{ref}?tab=history&hv=stages", token(hub, "rana"))[1]
    assert "Say where the bins are" in stages  # decisions, by which time, in the record told by stage
    from nova.web.server import App  # the work's own heading says which time the same way
    wf = hub.workflow(third["workflow_id"], third["version"])[0]
    assert App(hub, dev=False)._run_heading(hub.member("rana"), third, wf).endswith(", 3rd time")
    assert "the Control a document workflow" in table and ">module:dms<" not in hist   # what a run wrote is the workflow's, by name
    assert "<summary>Raw</summary>" not in hist and "Each version, in detail" not in hist


def _three_passes(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    d = make_doc(hub, rana, {"title": "Sharps bins", "words": "Use a bin.", "keeper": "rana"})
    ref = f"Document/{d['id']}"
    hub.update_record(rana, ref, {"status": "review"})
    first = open_run(hub, "dms-document", ref)
    i = item_for(hub, first, "approve")
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "approve")
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Revised"})  # Revise
    hub.update_record(rana, ref, {"file": words_file(hub, rana, "Use the yellow bin.", "Yellow bin")})
    hub.update_record(rana, ref, {"status": "review"})
    second = open_run(hub, "dms-document", ref)
    i = item_for(hub, second, "approve")
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "return", "Say where the bins are")
    third = open_run(hub, "dms-document", ref)
    hub.update_record(rana, ref, {"file": words_file(hub, rana, "Use the yellow bin by the sink.", "Sharps bins by the sink")})
    hub.update_record(rana, ref, {"status": "review"})
    i = item_for(hub, third, "approve")
    return i, third, ref


def test_when_separation_of_duties_keeps_every_holder_out_a_policy_owner_is_told_who_and_why(docs):
    hub = docs
    rana = M(hub, "rana")
    holders = hub.active_holders("document-controller", persons_only=True)
    d = make_doc(hub, rana, {"title": "Nobody to approve", "words": "B"})
    ref = f"Document/{d['id']}"
    for m in holders:  # every document controller writes part of it
        hub.update_record(M(hub, m["id"]), ref, {"file": words_file(hub, M(hub, m["id"]), f"B, {m['id']}")})
    hub.update_record(rana, ref, {"status": "review"})
    run = open_run(hub, "dms-document", ref)
    i = item_for(hub, run, "approve")
    blocked = hub.engine.blocked_holders(hub.engine.item(i))
    assert blocked and {m["id"] for m, _ in blocked} == {m["id"] for m in holders}
    ev = hub.db.events.find_one({"action": "item.blocked", "subject": f"item:{i}"})
    assert ev and {k["member"] for k in ev["data"]["kept_out"]} == {m["id"] for m in holders}
    told = list(notices_told(hub, {"kind": "notice", "run_id": run["id"]}))
    assert any("Nobody may take" in (n.get("note") or n.get("title") or n.get("step_title") or str(n)) for n in told)


# ------------------------------------------------------------------------------------------- dms: upgraded, rolled back
@pytest.fixture
def earlier_dms(hub, tmp_path, monkeypatch):
    """The hub with an earlier version of document control installed, made from the files shipped today: its Document
    type does not name its workflow yet, and that workflow starts itself when a document is made
    (``record.created:Document``), as modules did before types named their workflows. Calling it puts today's files
    in the modules directory, has them reviewed and upgrades to them: what became of its definitions."""
    from nova import pack as packmod
    shipped, d = packmod.MODULES_DIR / "dms", tmp_path / "modules" / "dms"

    def copy():
        shutil.rmtree(d, ignore_errors=True)
        shutil.copytree(shipped, d, ignore=shutil.ignore_patterns("__pycache__"))

    def earlier_files():   # as shipped while the Document type listed its states
        for part in ("types/Document.json", "workflows/dms-document.json"):
            shutil.copy(Path(__file__).parent / "data" / "dms_before_documents" / part, d / part)

    def earlier_version(m):
        m["module"]["version"] = str(int(m["module"]["version"]) - 1)

    copy()
    earlier_files()
    defs.edit(d / "types" / "Document", lambda t: t.pop("workflow") and None)
    defs.edit(d / "workflows" / "dms-document", lambda w: w.update(trigger={"event": "record.created:Document"}))
    defs.edit(d / "module", earlier_version)
    monkeypatch.setattr(packmod, "MODULES_DIR", d.parent)
    install(hub, "dms")
    dms_data.build(hub)  # the policy owners hold its roles

    def upgrade(changed=lambda: None):
        copy()
        changed()   # (what this upgrade brings besides)
        hub.approve_module_code(M(hub, "amara"), "dms")
        return hub.upgrade_module(M(hub, "rana"), "dms")
    return upgrade


def _document(hub, title, by="rana"):
    d = make_doc(hub, M(hub, by), {"title": title, "words": "B.", "keeper": by})
    return f"Document/{d['id']}"


def _versions(hub, wid, ref):
    return [r["version"] for r in runs(hub, wid, ref)]


def test_an_upgrade_hands_documents_over_and_work_under_way_keeps_its_version(hub, earlier_dms):
    """Rule: an upgrade after which a record type names its workflow puts both into force at once, for the workflow's version stops
    starting itself (``Hub._check_hand_over``). A record nothing walks (its earlier run ended) is picked up where it is, once
    (``Hub.walk_unwalked``), and a run under way keeps the version it started on: the version in force walks the record's next pass."""
    rana, amara = M(hub, "rana"), M(hub, "amara")
    ref, ended = _document(hub, "Cover rota"), _document(hub, "Sharps")
    old = open_run(hub, "dms-document", ref)  # the earlier version: started by its own event when a document is made
    was = open_run(hub, "dms-document", ended)
    hub.engine.cancel(rana, was["id"], "not written yet")  # nothing walks this one when the upgrade comes
    out = earlier_dms()
    assert out["changed"] == ["type Document", "workflow dms-document"] and out["proposed"] == []
    new = hub.workflow("dms-document")[1]["version"]
    assert hub.record_type("Document").workflow["id"] == "dms-document" and new == old["version"] + 1
    # the document nothing walked is picked up where it is, at the upgrade and once; work under way is left alone
    picked = open_run(hub, "dms-document", ended)
    assert picked["version"] == new and picked["ctx"]["run"]["previous"] == was["id"]
    assert step_state(hub, picked, "revise") == "active"
    assert hub.walk_unwalked() == {}
    assert _versions(hub, "dms-document", ref) == [old["version"]]
    assert _versions(hub, "dms-document", _document(hub, "Rota")) == [new]  # a new one: started by its type, once
    # the run under way keeps its version, and finishes its review as it began
    hub.update_record(rana, ref, {"status": "review"})
    i = item_for(hub, old, "approve")
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "approve")
    assert hub.records.read(*ref.split("/"))["status"] == "released"
    assert open_run(hub, "dms-document", ref)["id"] == old["id"] and step_state(hub, old, "in-force") == "waiting"
    assert hub.engine.run(old["id"])["version"] == old["version"]
    # revised: the pass the earlier version walked ends there, and the version in force walks the next one
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Revised"})
    assert hub.engine.run(old["id"])["status"] == "completed"
    nxt = open_run(hub, "dms-document", ref)
    assert nxt["version"] == new and nxt["ctx"]["run"]["previous"] == old["id"]


def test_rolling_back_an_upgrade_proposes_the_earlier_versions_and_the_newer_runs_go_on(hub, earlier_dms):
    """Rule: rolling back a module upgrade proposes again what was in force before its definitions
    (``Hub.roll_back_module``), for another policy owner to approve as any change. A document made in between
    keeps the workflow it was made with, and its open run goes on, once the type in force no longer names it (#577);
    the earlier workflow, approved again, starts itself on new ones as it did."""
    rana, amara = M(hub, "rana"), M(hub, "amara")
    earlier_dms()
    ref = _document(hub, "Cover rota")
    walk = open_run(hub, "dms-document", ref)  # walked by the newer version, started by its type
    for who in (hub.engine.automation_actor(walk), M(hub, "sam")):  # a person who is a policy owner rolls back
        with pytest.raises(Denied):
            hub.roll_back_module(who, "dms")
    back = hub.roll_back_module(rana, "dms", "the new review is not ready")
    got = {(p["kind"], p["id"]): p["version"] for p in back["proposed"]}
    assert set(got) == {("type", "Document"), ("workflow", "dms-document")} and not back["withdrawn"]
    for (kind, did), version in got.items():  # the text in force before the upgrade, as a new version
        table, col = hub.KINDS[kind]
        assert hub.db[table].find_one({col: did, "version": version})["source"] == \
            hub.db[table].find_one({col: did, "version": 1})["source"]
    said = hub.db.events.find_one({"action": "module.rolled_back", "subject": "module:dms"})
    assert said["actor"] == "rana" and said["data"]["reason"] == "the new review is not ready"
    assert hub.engine.run(walk["id"])["status"] == "running"  # proposed only: nothing changes until it is approved
    # the type of then names no workflow, so the one that no longer says it is the usual one goes back with it, as one change
    (together,) = {p["together"] for p in back["proposed"]}
    with pytest.raises(Denied):  # whoever rolled it back does not also approve
        hub.approve_together(rana, together)
    hub.approve_together(amara, together)
    assert hub.engine.run(walk["id"])["status"] == "running"  # its type no longer names it: the document still follows it
    assert hub.db.records.get(ref)["workflow"] == "dms-document" and _versions(hub, "dms-document", ref) == [walk["version"]]
    assert not hub.record_type("Document").workflow  # its type starts nothing: its own event does, as before
    assert _versions(hub, "dms-document", _document(hub, "Interim")) == [got[("workflow", "dms-document")]]


def test_the_review_says_that_new_records_of_a_type_the_organization_changed_follow_the_modules_usual_workflow(hub, earlier_dms):
    """A copy of the type that names no workflow gets the module's usual one by the upgrade, which whoever reviews it reads."""
    ours = json.loads(hub._active_row("type", "Document")["source"])
    ours["field"].append({"name": "shelf", "label": "Shelf"})
    hub.approve(M(hub, "amara"), "type", "Document", hub.propose("type", M(hub, "rana"), json.dumps(ours))["version"])
    said = []
    earlier_dms(lambda: said.extend(hub.upgrade_impact(hub.module_looked_at("dms"), ["workflow dms-document"])["workflow dms-document"]))
    assert [x for x in said if x.startswith("From then on new controlled documents")] == [
        "From then on new controlled documents, in every space whose workflow specification says nothing of them and in no space, "
        "follow this one; records that are there keep theirs."]
    assert hub.record_type("Document").workflow["id"] == "dms-document"


def test_what_the_organization_changed_itself_stays_and_rolling_back_withdraws_what_was_proposed_beside_it(hub, earlier_dms):
    """Rule: a type the organization changed itself stays as it is, the module's is proposed, and so is the workflow that only
    fits with it. Rolling back the upgrade withdraws both and proposes nothing: the versions in force stay in force, and work
    under way goes on. A module never upgraded has nothing to roll back."""
    rana, amara = M(hub, "rana"), M(hub, "amara")
    ref = _document(hub, "Cover rota")
    old = open_run(hub, "dms-document", ref)
    with pytest.raises(Invalid):
        hub.roll_back_module(rana, "dms")
    ours = json.loads(hub._active_row("type", "Document")["source"])
    ours["field"].append({"name": "shelf", "label": "Shelf"})
    hub.approve(amara, "type", "Document", hub.propose("type", rana, json.dumps(ours))["version"])
    coming = Path(packmod.MODULES_DIR) / "dms"

    def new_field():   # the new workflow asks for a field the new type gains: it only fits with that type
        defs.edit(coming / "types" / "Document", lambda t: t["field"].append({"name": "cabinet", "label": "Cabinet"}))
        defs.edit(coming / "workflows" / "dms-document", lambda w: w["edge"][0].setdefault("gates", []).append({"gate": "field-value", "field": "cabinet", "is": "filled"}))
    out = earlier_dms(new_field)
    proposed = {(p["kind"], p["id"]): p["version"] for p in out["proposed"]}
    assert set(proposed) == {("type", "Document"), ("workflow", "dms-document")} and out["changed"] == []
    assert "compare before approving" in hub._def_row("type", "Document", proposed["type", "Document"])["note"]
    assert "does not fit with what the organization has of its own" in hub.db.workflow_versions.get(f"dms-document@{proposed['workflow', 'dms-document']}")["note"]
    back = hub.roll_back_module(rana, "dms")
    assert {(w["kind"], w["id"]): w["version"] for w in back["withdrawn"]} == proposed and not back["proposed"]
    for (kind, did), version in proposed.items():
        table, col = hub.KINDS[kind]
        assert hub.db[table].find_one({col: did, "version": version})["status"] == "withdrawn"
        assert not hub.db[table].find_one({col: did, "status": "proposed"})
    with pytest.raises(Invalid):  # withdrawn: no longer there to approve
        hub.approve(amara, "type", "Document", proposed[("type", "Document")])
    assert not hub.record_type("Document").workflow and hub.record_type("Document").field("shelf")
    assert hub.workflow("dms-document")[1]["version"] == old["version"]
    assert open_run(hub, "dms-document", ref)["id"] == old["id"]
    assert _versions(hub, "dms-document", _document(hub, "Interim")) == [old["version"]]  # started as it was


FORM = 'id = "Form"\nlabel = "Form"\nscheme = "documents"\n[[field]]\nname = "title"\nrequired = true\n'
FORM_CHECK = ('id = "dms-form-check"\ntitle = "Check a form"\nrecord = "Form"\n'
              '[start]\nto = "checking"\n[[state]]\nid = "checking"\n'
              '[[state.work]]\nid = "check"\nkind = "task"\n'
              '[[state.work.fields]]\nname = "note"\ntype = "text"\n'
              '[[edge]]\nid = "checked"\nfrom = "checking"\nto = "checked"\n[[state]]\nid = "checked"\nterminal = true\n')


def test_an_upgrade_retires_a_type_the_module_no_longer_ships_and_the_workflow_about_it(hub, tmp_path, monkeypatch):
    """Rule: what a module no longer ships is retired by the upgrade itself, not proposed: a record type too, after
    the workflows about it (a type an active workflow is about is never retired)."""
    from nova import pack as packmod
    from nova.hub import NotFound
    mods = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR / "dms", mods / "dms", ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    gone = {"types/Form.toml": FORM, "workflows/dms-form-check.toml": FORM_CHECK}
    for name, source in gone.items():  # the earlier version: today's, with a type and a workflow about it besides
        (mods / "dms" / name).write_text(source)
    install(hub, "dms")
    assert hub.record_type("Form") and hub.workflow("dms-form-check")
    for name in gone:  # today's module no longer ships them
        (mods / "dms" / name).unlink()
    assert sorted(hub.module_plan("dms")["removed"]) == ["type Form", "workflow dms-form-check"]
    hub.approve_module_code(M(hub, "amara"), "dms")
    out = hub.upgrade_module(M(hub, "rana"), "dms")
    assert not out["proposed"] and hub.record_type("Form") is None
    with pytest.raises(NotFound):
        hub.workflow("dms-form-check")


def _board(hub, run, step, who, outcome, note=None):
    i = item_for(hub, run, step)
    hub.engine.claim(who, i)
    hub.engine.decide(who, i, outcome, note)


# ------------------------------------------------------------------------------------------- dms: periodic review
def test_a_controlled_documents_periodic_review_confirms_it_or_asks_for_a_revision_and_never_moves_it(docs, server, frozen_clock):
    from datetime import datetime, timedelta
    hub = docs
    rana, amara = M(hub, "rana"), M(hub, "amara")
    d = make_doc(hub, rana, {"title": "Sharps", "number": "SOP-090", "keeper": "rana",
                                             "words": "Use the yellow bin."})
    ref = f"Document/{d['id']}"
    first = open_run(hub, "dms-document", ref)
    hub.update_record(rana, ref, {"change_summary": "First issue.", "status": "review"})
    _board(hub, first, "approve", amara, "approve")
    rec = hub.records.read("Document", d["id"])
    today = hub.engine.now().date()
    assert rec["status"] == "released" and rec["review_by"] == today.replace(year=today.year + 1).isoformat()
    assert step_state(hub, first, "in-force") == "waiting"
    # a year and a day on, the clock asks its owner to review it: they confirm it
    due = datetime.fromisoformat(rec["review_by"]) + timedelta(days=1, hours=8)
    hub.engine.tick(due)
    review = open_run(hub, "dms-periodic-review", ref)
    assert hub.records.read("Document", d["id"])["review_asked"] == rec["review_by"]
    page = call(server, "GET", f"/records/{ref}", token(hub, "rana"))[1]  # its owner reviews it on its page
    assert 'id="work"' in page and "Still right" in page
    assert "Review asked for" not in page  # the review's own note is not on the page,
    assert "<summary><b>What changed since" not in page and "Unchanged since" not in page  # nor a change box: it is the one in use (the field's own label is the page's)
    _board(hub, review, "review", rana, "confirm")
    assert hub.engine.run(review["id"])["status"] == "completed"
    assert hub.records.read("Document", d["id"])["status"] == "released"
    # the next one asks for a revision: the document's own run opens it, numbered; the review moves nothing
    rec = hub.records.read("Document", d["id"])
    rec = {k: x for k, x in rec.items() if k != "meta"}
    hub.records.update("Document", d["id"], {**rec, "review_by": (today - timedelta(days=2)).isoformat()})
    hub.engine.tick(due + timedelta(days=1))
    review = open_run(hub, "dms-periodic-review", ref)
    _board(hub, review, "review", rana, "revise", "The bins changed colour")
    rec = hub.records.read("Document", d["id"])
    assert rec["status"] == "draft" and rec["revise_asked"] is False
    moved = hub.db.events.find_one({"action": "record.transitioned", "subject": ref, "data.to": "draft"})
    assert moved["run_id"] == first["id"]  # moved by its own run, never by the review
    second = open_run(hub, "dms-document", ref)
    assert second["ctx"]["run"]["previous"] == first["id"]


def test_a_controlled_documents_periodic_review_ends_with_the_document_made_obsolete(docs):
    """A periodic review still open when its document is made obsolete is withdrawn (``step.withdrawn``, caused by
    the move) and its run ends: nobody is asked whether an obsolete document is still right. While a proposal to
    make it obsolete is decided the document is in force, and a proposal kept leaves the review open."""
    from datetime import datetime, timedelta
    hub = docs
    rana, amara = M(hub, "rana"), M(hub, "amara")
    d = make_doc(hub, rana, {"title": "Sharps", "number": "SOP-091", "keeper": "rana",
                                             "words": "Use the yellow bin."})
    ref = f"Document/{d['id']}"
    first = open_run(hub, "dms-document", ref)
    hub.update_record(rana, ref, {"change_summary": "First issue.", "status": "review"})
    _board(hub, first, "approve", amara, "approve")
    rec = hub.records.read("Document", d["id"])
    hub.engine.tick(datetime.fromisoformat(rec["review_by"]) + timedelta(days=1, hours=8))
    review = open_run(hub, "dms-periodic-review", ref)
    retire = {"status": "retiring", "obsolete_reason": "Replaced by SOP-092."}
    hub.update_record(rana, ref, retire)
    _board(hub, open_run(hub, "dms-document", ref), "retire", amara, "keep")
    assert hub.records.read("Document", d["id"])["status"] == "released"
    assert step_state(hub, review, "review") == "active"
    hub.update_record(rana, ref, retire)
    assert step_state(hub, review, "review") == "active"  # still in force while that is decided
    _board(hub, open_run(hub, "dms-document", ref), "retire", amara, "supersede")
    assert hub.records.read("Document", d["id"])["status"] == "superseded"
    moved = hub.db.events.find_one({"action": "record.transitioned", "subject": ref, "data.to": "superseded"})
    gone = hub.db.events.find_one({"action": "step.withdrawn", "run_id": review["id"], "data.step": "review"})
    assert gone and gone["cause"] == moved["seq"]
    assert hub.engine.run(review["id"])["status"] == "completed"
    assert not hub.db.items.find_one({"run_id": review["id"], "kind": {"$ne": "notice"},
                                      "status": {"$in": ["open", "claimed", "waiting"]}})  # nobody is asked
    assert not hub.db.runs.find_one({"record": ref, "status": "running"})


OLD_CHECK = ('id = "dms-old-check"\ntitle = "Check a document the old way"\nrecord = "Document"\n'
             '[start]\nto = "checking"\n[[state]]\nid = "checking"\n'
             '[[state.work]]\nid = "check"\nkind = "task"\n'
             '[[state.work.fields]]\nname = "note"\ntype = "text"\n'
             '[[edge]]\nid = "checked"\nfrom = "checking"\nto = "checked"\n[[state]]\nid = "checked"\nterminal = true\n')
CARRY = '''

def carry_on(hub, actor):
    hub.db.set_setting("test_carried", [*(hub.db.get_setting("test_carried") or []), "dms-carry"])
    hub.db.set_setting("test_started_by", hub._groups_on("workflow:dms-old-check", "starter"))
    return {"carried": 1}


UPGRADES = {"dms-carry": carry_on}
'''


def test_a_module_upgrade_stops_the_runs_of_a_workflow_it_replaces_and_carries_records_on_with_its_upgrades(
        hub, tmp_path, monkeypatch):
    """Rule: an upgrade that drops a workflow with runs under way is refused, unless the new version says it replaces
    that workflow (``[module] replaces``): then those runs are stopped, with the reason. A module's ``UPGRADES`` run when
    it is installed (each is idempotent: records an earlier install left may be there) and once when a newer version
    comes in, as an organization pack's do (contract 1.12)."""
    from nova import pack as packmod
    shipped, d = packmod.MODULES_DIR / "dms", tmp_path / "modules" / "dms"
    monkeypatch.setattr(packmod, "MODULES_DIR", d.parent)

    def copy():
        shutil.rmtree(d, ignore_errors=True)
        shutil.copytree(shipped, d, ignore=shutil.ignore_patterns("__pycache__"))

    copy()  # the earlier version: one workflow more, and a version less
    (d / "workflows" / "dms-old-check.toml").write_text(OLD_CHECK)
    defs.edit(d / "module", lambda m: m["module"].update(version=str(int(m["module"]["version"]) - 1)))
    install(hub, "dms")
    dms_data.build(hub)
    ref = _document(hub, "Cover rota")
    give_workflow_to(hub, "dms-old-check", "workshop-manager")   # the workflow is the organization's to give: its manager starts it
    old = hub.engine.start(M(hub, "rana"), "dms-old-check", record=ref)
    assert open_run(hub, "dms-old-check", ref)["id"] == old["id"]
    copy()  # today's: without it, and with an upgrade of its own
    (d / "pack.py").write_text((d / "pack.py").read_text() + CARRY)
    hub.approve_module_code(M(hub, "amara"), "dms")
    with pytest.raises(Invalid) as refused:  # no word that it does that work another way: refused
        hub.upgrade_module(M(hub, "rana"), "dms")
    assert any("dms-old-check" in p and "under way" in p for p in refused.value.problems), refused.value.problems
    assert not hub.db.get_setting("test_carried") and open_run(hub, "dms-old-check", ref)
    defs.edit(d / "module", lambda m: m["module"].update(replaces=["dms-review", "dms-old-check"]))
    hub.approve_module_code(M(hub, "amara"), "dms")
    hub.upgrade_module(M(hub, "rana"), "dms")
    (stopped,) = runs(hub, "dms-old-check", ref)
    assert stopped["status"] != "running" and "the dms module" in str(hub.engine.run(stopped["id"]).get("stopped_reason") or
                                                                    [e for e in hub.db.events.find({"run_id": stopped["id"]})])
    assert hub.db.get_setting("test_carried") == ["dms-carry"]  # carried on once, by the module's own code
    assert "dms-carry" in hub.db.get_setting("pack_upgrades_done")
    assert hub.db.get_setting("test_started_by") == ["workshop-manager"]   # who might start the old one, still there to be carried over
    assert hub._active_row("workflow", "dms-old-check") is None
    hub.run_pack_upgrades()
    assert hub.db.get_setting("test_carried") == ["dms-carry"]  # and not again


def test_a_module_may_not_say_it_replaces_a_workflow_it_still_has_or_one_that_is_not_its_own(tmp_path):
    from nova import pack as packmod
    d = tmp_path / "modules" / "dms"
    shutil.copytree(packmod.MODULES_DIR / "dms", d, ignore=shutil.ignore_patterns("__pycache__"))
    for bad in (["dms-document"], ["other-workflow"], "dms-old"):
        defs.edit(d / "module", lambda m: m["module"].update(replaces=bad))
        with pytest.raises(ValueError, match="replaces"):
            packmod.load_module(str(d))


def test_a_module_s_upgrades_run_when_it_is_installed_and_again_when_it_is_installed_again(hub, tmp_path, monkeypatch):
    """Rule: a module's ``UPGRADES`` run on install (records an earlier install left may be there; each is idempotent),
    not marked done unrun, and a second install runs them again."""
    from nova import pack as packmod
    shipped, d = packmod.MODULES_DIR / "dms", tmp_path / "modules" / "dms"
    monkeypatch.setattr(packmod, "MODULES_DIR", d.parent)
    shutil.copytree(shipped, d, ignore=shutil.ignore_patterns("__pycache__"))
    (d / "pack.py").write_text((d / "pack.py").read_text() + CARRY)
    install(hub, "dms")
    assert hub.db.get_setting("test_carried") == ["dms-carry"] and "dms-carry" in hub.db.get_setting("pack_upgrades_done")
    remove_module(hub, M(hub, "rana"), "dms")
    install(hub, "dms")
    assert hub.db.get_setting("test_carried") == ["dms-carry", "dms-carry"]



def test_an_upgrade_whose_new_types_need_a_changed_type_puts_that_change_in_force_with_them(hub, tmp_path, monkeypatch):
    """Rule: a new type that may only be owned through a type the module changed (a document folder that may now sit
    in a template) is checked against that changed text, which goes into force with it, as reviewed with the module;
    otherwise the upgrade could never pass its own check."""
    import json
    from nova import pack as packmod
    mods = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR / "dms", mods / "dms", ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    d = mods / "dms"
    later = {p: p.read_text() for p in [*d.glob("types/*.json"), *d.glob("workflows/*.json"), *d.glob("gates/*.json"),
                                        *d.glob("screens/*"), *d.glob("actions/*")]}
    for name in ("types/Template.json", "types/DocumentPackage.json", "workflows/dms-package.json",
                 "workflows/dms-template.json", "workflows/dms-template-definitions.json", "workflows/dms-use-template.json",
                 "workflows/dms-folder-to-template.json",
                 "workflows/dms-leave-blank.json", "workflows/dms-needed-after-all.json",
                 "types/WatchedPage.json", "workflows/dms-check-page-now.json", "workflows/dms-page-changed.json",
                 "workflows/dms-page-unreadable.json", "gates/dms-package-filled.json", "gates/dms-template-ready.json",
                 "screens/dms-package-beside.json", "screens/dms-page-beside.json", "actions/page-change.json", "actions/page-change.py"):
        (d / name).unlink()   # the earlier version: no templates, no packages, no watched pages (they point at a template)
    for name in ("types/DocumentFolder.json", "types/Document.json"):
        p = d / name
        p.write_text(p.read_text().replace(', "Template", "DocumentPackage"', ""))
    install(hub, "dms")
    assert hub.record_type("Template") is None
    for p, text in later.items():
        p.write_text(text)
    hub.approve_module_code(M(hub, "amara"), "dms")
    out = hub.upgrade_module(M(hub, "rana"), "dms")
    assert hub.record_type("Template") and hub.record_type("DocumentPackage")
    folder = json.loads(hub._active_row("type", "DocumentFolder")["source"])
    assert "Template" in folder["owner"]
    assert not {p["id"] for p in out["proposed"]} & {"DocumentFolder", "Document"}
