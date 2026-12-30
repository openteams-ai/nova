"""Document control keeps training records (ISO 13485 6.2, kept as records 4.2.5): a document says who must read it
(``trainees``: roles, or people by name). When a revision comes into force each active person it names, or who holds
a role it names, and has not signed that revision is asked to read it: one TrainingRecord per person per revision,
walked by dms-training, its work theirs alone and done only by their own signature (on the record, or on the document
itself). Not read by its due date it is overdue and the document's owner is told; a revision replaced, or a document
made obsolete, before it was read withdraws what was waiting; someone given a role later is asked the next morning.
Agents and services are never asked."""

from builders import dms as dms_data
from datetime import date, datetime, timedelta

import pytest

from conftest import M, item_for, dms_org, make_doc, notices_told
from dmstree import MIME, office
from nova.hub import Denied, Invalid
from test_module_workflows import install, items_of, open_run, runs, step_state

READ = "I have read and understood this document"


@pytest.fixture
def dms(hub):
    def build(h):
        install(h, "dms")
        dms_data.build(h)
    dms_org(hub)
    return hub


def _in_force(hub, title, trainees, **more):
    """A document owned by rana, written by her and approved by amara: its first revision is in force."""
    rana = M(hub, "rana")
    word = hub.add_file(rana, "Document", office("docx", title), f"{title}.docx", MIME["docx"])   # a document is its file before review
    d = make_doc(hub, rana, {"title": title, "words": "Read it all.", "keeper": "rana", "file": word,
                                             **({"trainees": trainees} if trainees is not None else {}), **more})
    ref = f"Document/{d['id']}"
    _approve(hub, ref)
    return ref


def _approve(hub, ref):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    run = open_run(hub, "dms-document", ref)
    hub.update_record(rana, ref, {"status": "review"})
    i = item_for(hub, run, "approve")
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "approve")
    assert hub.records.read(*ref.split("/", 1))["status"] == "released"
    return run


def _trainings(hub, ref, **where):
    """{trainee: record} of the document's training records (with ``ref``), those matching ``where``."""
    refs = [r["from_ref"] for r in hub.db.links.find({"to_ref": ref, "rel": "document"})
            if r["from_ref"].startswith("TrainingRecord/")]
    out = {}
    found = [(r, hub.records.read(*r.split("/", 1))) for r in refs]
    # in the order they were made: by their key's number (TRN-1, TRN-2...), not by their ids
    for r, rec in sorted(found, key=lambda x: int(str(x[1]["meta"]["key"]).rsplit("-", 1)[1])):
        if all(rec.get(k) == v for k, v in where.items()):
            out.setdefault(rec["trainee"], []).append({**rec, "ref": r})
    return out


def _one(hub, ref, who, **where):
    got = _trainings(hub, ref, trainee=who, **where).get(who) or []
    assert len(got) == 1, f"{len(got)} training records for {who} on {ref} ({where})"
    return got[0]


def _notices(hub, to, words):
    return [r for r in notices_told(hub, {"kind": "notice", "assignee": to}) if words in (r.get("title") or "")]


# -------------------------------------------------------------------------------------------------- asked to read it
def test_a_revision_coming_into_force_asks_each_person_it_names_and_never_an_agent_or_a_service(dms, frozen_clock):
    hub = dms
    ref = _in_force(hub, "Cold chain", ["workshop-billing", "noor", "workshop-meter-interface", "intake-agent", "no-such-one"])
    got = _trainings(hub, ref)
    # billing is held by sam and by the billing agent; workshop-meter-interface by the meter feed (a service); intake-agent is an
    # agent named by name: only the people are asked, each once
    assert sorted(got) == ["noor", "sam"]
    today = hub.engine.now().date()
    sam, noor = got["sam"][0], got["noor"][0]
    assert sam["asked_as"] == "Billing" and noor["asked_as"] == "Named on the document"
    for rec, name in ((sam, "Sam"), (noor, "Noor")):
        assert rec["status"] == "assigned" and rec["revision"] == 1 and rec["document"] in (ref, {"reference": ref})
        assert rec["due_on"] == (today + timedelta(days=30)).isoformat()   # 30 days, the module's
        assert rec["document_title"] == "Cold chain" and rec["trainee_name"].startswith(name)
    # each reading is walked by its own run, one item, given to that person alone: nobody else, no agent, takes it
    run = open_run(hub, "dms-training", sam["ref"])
    (item,) = items_of(hub, run)
    assert item["assignee"] == "sam" and not item["role"] and step_state(hub, run, "read") == "active"
    for other in ("rana", "billing-agent", "noor"):
        with pytest.raises(Denied):
            hub.engine.claim(M(hub, other), item["id"])
    assert not hub.engine.may_reassign(M(hub, "rana"), hub.engine.item(item["id"]))
    # a document that names nobody asks nobody, as before
    plain = _in_force(hub, "Plain", None)
    assert not _trainings(hub, plain)


def test_the_documents_page_says_who_was_asked_in_the_modules_words_and_links_each_training_record(dms):
    """The approve move's block on the document says what asking did, in the action's own words, and lists each
    training record it made, linked: not only "done"."""
    from nova.web.server import App
    hub = dms
    rana = M(hub, "rana")
    ref = _in_force(hub, "Cold chain", ["workshop-billing", "noor"])
    made = [rows[0]["ref"] for _, rows in sorted(_trainings(hub, ref).items())]
    (asked,) = [r for m in hub.record_activity(rana, ref) for r in m["ran"] if r["step"] == "ask-trainees"]
    assert asked["state"] == "done" and asked["said"] == "Asked 2 people to read it."
    assert sorted(s["ref"] for s in asked["started"]) == sorted(made) and all(s["run"] for s in asked["started"])
    app = App(hub, dev=False)
    block = app._activity_html(rana, ref, "/x")
    assert "<b>Ask whoever must read it</b>" in block and "Asked 2 people to read it." in block
    assert all(f'href="{app.record_href(t)}"' in block for t in made)
    # the History says the same of that move
    (said,) = [s["said"] for st in hub.record_journey(rana, ref)["stages"] for mv in st["moves"]
               for s in mv.get("steps") or [] if s["title"] == "Ask whoever must read it"]
    assert said == "Asked 2 people to read it."


def test_a_document_says_how_long_its_readers_have(dms, frozen_clock):
    hub = dms
    ref = _in_force(hub, "Spill kit", ["noor"], training_days=7)
    assert _one(hub, ref, "noor")["due_on"] == (hub.engine.now().date() + timedelta(days=7)).isoformat()


def test_a_reading_is_due_by_its_training_records_due_date(dms):
    """The reading's work is due when its record says (dms-training's read: ``due = "{{record.due_on}}"``), at the end
    of that day in the organization: Your work and the record's page show when it is due, and that it is late after."""
    from nova import clock
    from nova import workflows as wfmod
    hub = dms
    ref = _in_force(hub, "Spill kit", ["noor"], training_days=7)
    rec = _one(hub, ref, "noor")
    run = open_run(hub, "dms-training", rec["ref"])
    item = hub.engine.item(item_for(hub, run, "read"))
    tz = hub.engine.zone()
    end = clock.utc(datetime.fromisoformat(rec["due_on"] + "T23:59:00"), tz)
    assert item["assignee"] == "noor" and item["due_at"] == clock.stamp(end, tz)
    wf, _ = hub.workflow("dms-training", run["version"])
    assert wfmod.due_words(wf.step("read").due, {"due_on": "Due"}) == "by the date in Due"
    # the morning after, the clock finds it late, as the record's own sweep does: the reading is still hers alone
    day = date.fromisoformat(rec["due_on"]) + timedelta(days=1)
    assert item["id"] in hub.engine.tick(datetime(day.year, day.month, day.day, 7, 0))["overdue"]
    assert hub.records.read(*rec["ref"].split("/", 1))["status"] == "overdue"
    late = hub.engine.item(item["id"])
    assert late["assignee"] == "noor" and late["status"] == "open"


def test_training_records_are_made_only_by_document_control(dms):
    hub = dms
    ref = _in_force(hub, "Fridge log", ["noor"])
    with pytest.raises((Denied, Invalid)):   # its fields are document control's: nobody files one by hand
        hub.create_record(M(hub, "rana"), "TrainingRecord", {"document": ref, "revision": 0, "trainee": "jo",
                                                              "status": "assigned"})
    rec = _one(hub, ref, "noor")
    with pytest.raises((Denied, Invalid)):   # nor moves it on, but by the trainee's signature
        hub.update_record(M(hub, "rana"), rec["ref"], {"status": "overdue"})
    with pytest.raises((Denied, Invalid)):
        hub.update_record(M(hub, "rana"), rec["ref"], {"status": "withdrawn", "withdrawn_because": "no"})


def test_a_first_issue_is_revision_1_on_the_document_as_on_its_training_records(dms):
    """A document approved with no revision is numbered 0 by that approval, the revision its readers are asked to read:
    its page says "Revision 1", never that its revision is not filled in, beside training records titled "revision 1".
    One whose revision was given keeps it."""
    import re
    from nova.web.server import App
    hub = dms
    rana = M(hub, "rana")
    ref = _in_force(hub, "Eyewash", ["noor"])
    doc, rec = hub.records.read(*ref.split("/", 1)), _one(hub, ref, "noor")
    assert doc["revision"] == 1 and rec["revision"] == 1
    assert hub.short_title(rec) == f"Eyewash, revision 1: {rec['trainee_name']}"
    page = str(App(hub, dev=False).page_record({"me": rana, "query": {}, "path": "/records/" + ref},
                                               *ref.split("/", 1)))
    assert "<tr><th>Revision</th><td>1</td></tr>" in page
    assert "Revision" not in "".join(re.findall(r"<th>Not filled in</th><td[^>]*>([^<]*)</td>", page))
    # brought under control at its own revision: only a workflow writes one (no person types it), here an import
    importer = {"id": "import:dms", "kind": "automation", "name": "Import", "status": "active"}
    word = hub.add_file(rana, "Document", office("docx", "Spill kit"), "Spill kit.docx", MIME["docx"])
    d = make_doc(hub, importer, {"title": "Spill kit", "words": "Read it all.", "keeper": "rana", "file": word,
                                                 "trainees": ["noor"], "revision": 3})
    given = f"Document/{d['id']}"
    _approve(hub, given)
    assert hub.records.read(*given.split("/", 1))["revision"] == 3 and _one(hub, given, "noor")["revision"] == 3
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Revised"})   # revised: the next revision is 1
    assert hub.records.read(*ref.split("/", 1))["revision"] == 2


def test_no_page_offers_new_training_record_since_document_control_makes_them(dms):
    """A training record's check names its document, revision and reader, all document control's: no page offers
    New or Create for one (the document's training list, the list, Create's pick, MCP), and its address says why
    instead of opening an empty form that Create refuses."""
    from nova import mcp
    from nova.web.server import App
    hub, rana = dms, M(dms, "rana")
    ref = _in_force(hub, "Fridge log", ["noor"])
    app = App(hub, dev=False)
    doc = app.page_record({"me": rana, "query": {}, "path": f"/records/{ref}"}, *ref.split("/", 1))
    assert "Training records" in doc and "New training record" not in doc and "/records/TrainingRecord/new" not in doc
    listed = app.page_records({"me": rana, "query": {}, "path": "/records/TrainingRecord"}, "TrainingRecord")
    assert 'href="/records/TrainingRecord/new"' not in listed
    assert "/records/TrainingRecord/new" not in app._create_pick(rana)
    with pytest.raises(Denied, match="^A training record is made by a workflow, not by hand: a training record names "
                                     "the document, its revision and who reads it: document control makes it$"):
        app.page_record_new({"me": rana, "query": {"document": ref}, "path": "/records/TrainingRecord/new"},
                            "TrainingRecord")
    tools = {t["name"] for sv in mcp.servers(hub) if not sv.get("unavailable") for t in mcp.tools(hub, sv["id"], rana)}
    assert "read_trainingrecord" in tools and "create_trainingrecord" not in tools
    assert "create_document" in tools   # a document is still made by hand


# ----------------------------------------------------------------------------------------- done by their signature
def test_only_the_trainee_completes_their_training_and_only_by_their_own_signature(dms, frozen_clock):
    hub = dms
    ref = _in_force(hub, "Needle stick", ["workshop-billing"])
    rec = _one(hub, ref, "sam")
    run = open_run(hub, "dms-training", rec["ref"])
    item = item_for(hub, run, "read")
    with pytest.raises(Invalid, match="signed"):   # the queue does not sign for them: they sign on the record's page
        hub.engine.complete(M(hub, "sam"), item, {})
    with pytest.raises(Denied, match="is assigned to Sam Comeau"):   # a document controller does not sign for sam: it is his
        hub.move_record(M(hub, "rana"), rec["ref"], "completed", signature=READ)
    with pytest.raises((Denied, Invalid)):   # agents never sign
        hub.move_record(M(hub, "billing-agent"), rec["ref"], "completed", signature=READ)
    with pytest.raises(Invalid):   # it is signed with its meaning
        hub.move_record(M(hub, "sam"), rec["ref"], "completed")
    assert hub.records.read(*rec["ref"].split("/", 1))["status"] == "assigned"
    hub.move_record(M(hub, "sam"), rec["ref"], "completed", signature=READ)
    done = hub.records.read(*rec["ref"].split("/", 1))
    assert done["status"] == "completed" and done["completed_by"] == "sam"
    assert done["completed_on"] == hub.engine.now().date().isoformat()
    run = hub.engine.run(run["id"])
    assert run["status"] == "completed" and run["steps"]["read"]["state"] == "done"
    assert len(items_of(hub, run)) == 1
    moved = hub.db.events.find_one({"action": "record.transitioned", "subject": rec["ref"], "data.to": "completed"})
    assert moved["actor"] == "sam"
    with pytest.raises((Denied, Invalid)):   # kept as it is: the evidence
        hub.update_record(M(hub, "rana"), rec["ref"], {"completed_on": "2020-01-01"})


def test_signing_the_document_itself_as_read_completes_the_readers_training_for_that_revision(dms):
    hub = dms
    ref = _in_force(hub, "Hand hygiene", ["workshop-assistant"])
    rec = _one(hub, ref, "noor")
    seq = hub.sign_record(M(hub, "noor"), ref, READ)["event"]
    done = hub.records.read(*rec["ref"].split("/", 1))
    assert done["status"] == "completed" and done["completed_by"] == "noor"
    moved = hub.db.events.find_one({"action": "record.transitioned", "subject": rec["ref"], "data.to": "completed"})
    assert moved["actor"] == "noor"   # moved as her, by her own signature on the document
    signed = runs(hub, "dms-read-signed", ref)
    assert len(signed) == 1 and signed[0]["status"] == "completed" and signed[0]["started_by"] == "noor"
    (reading,) = runs(hub, "dms-training", rec["ref"])
    assert reading["status"] == "completed" and reading["steps"]["read"]["state"] == "done"
    assert moved["cause"] == seq or hub.db.events.get(moved["cause"])["cause"] == seq   # made by that signature
    # someone not asked may sign it too: nothing is made or moved for them
    hub.sign_record(M(hub, "liam"), ref, READ)
    assert sorted(_trainings(hub, ref)) == ["noor"]
    assert all(r["status"] == "completed" for r in runs(hub, "dms-read-signed", ref))


def test_a_signature_made_otherwise_completes_no_training(dms):
    """record.update by_signature moves a record only through a move signed with the meaning of the signature that
    started the run, as its signer; the trainee's record is theirs, so another's signature on the document does not
    complete it."""
    hub = dms
    ref = _in_force(hub, "Waste", ["noor"])
    rec = _one(hub, ref, "noor")
    hub.sign_record(M(hub, "jo"), ref, READ)   # jo was not asked: noor's reading is still hers
    assert hub.records.read(*rec["ref"].split("/", 1))["status"] == "assigned"


# -------------------------------------------------------------------------------------- a new revision, made obsolete
def test_a_new_revision_withdraws_what_was_not_read_and_asks_everyone_to_read_it(dms):
    hub = dms
    rana = M(hub, "rana")
    ref = _in_force(hub, "Autoclave", ["workshop-billing", "noor"])
    first = {who: rows[0] for who, rows in _trainings(hub, ref).items()}
    hub.sign_record(M(hub, "noor"), ref, READ)   # noor read revision 1; sam did not
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Revised"})   # revision 2 is written: revision 1 is still in force
    assert hub.records.read(*ref.split("/", 1))["revision"] == 2
    assert hub.records.read(*first["sam"]["ref"].split("/", 1))["status"] == "assigned"
    _approve(hub, ref)
    old = hub.records.read(*first["sam"]["ref"].split("/", 1))
    assert old["status"] == "withdrawn" and "revision 2" in old["withdrawn_because"]
    assert not runs(hub, "dms-training", first["sam"]["ref"], "running")   # its reading is over
    assert hub.records.read(*first["noor"]["ref"].split("/", 1))["status"] == "completed"   # what was read is kept
    for who in ("sam", "noor"):   # both read the new revision
        new = _one(hub, ref, who, revision=2)
        assert new["status"] == "assigned"
        assert open_run(hub, "dms-training", new["ref"])
    # asked again (the morning's sweep), nobody is asked twice
    hub.engine.tick(_morning(hub, 1))
    assert {w: len(rows) for w, rows in _trainings(hub, ref, revision=2).items()} == {"sam": 1, "noor": 1}
    # the Training view says what the withdrawn one came to, and shows no due date for it as if it were still owed
    from nova import views as viewmod
    w = {x["title"]: x for x in viewmod.compute(hub, rana, hub.view("dms-training"))}
    table = w["Training records, by document"]
    assert "due_on" not in [c["path"] for c in table["columns"]]
    gone = next(r for r in table["rows"] if f"TrainingRecord/{r['id']}" == first["sam"]["ref"])
    assert gone["status"] == "withdrawn" and "revision 2" in gone["withdrawn_because"]
    assert all(r["status"] in ("assigned", "overdue")   # when one is due is said only where it is still owed
               for b in ("Still to read, by person", "Still to read, by document")
               for g in w[b]["groups"].values() for r in g)


def test_making_a_document_obsolete_withdraws_the_training_still_waiting_and_keeps_what_was_read(dms):
    hub = dms
    rana, amara = M(hub, "rana"), M(hub, "amara")
    ref = _in_force(hub, "Old fax", ["noor", "jo"])
    hub.sign_record(M(hub, "noor"), ref, READ)
    hub.update_record(rana, ref, {"status": "retiring", "obsolete_reason": "We no longer fax"})
    g = item_for(hub, open_run(hub, "dms-document", ref), "retire")
    hub.engine.claim(amara, g)
    hub.engine.decide(amara, g, "supersede")
    jo, noor = _one(hub, ref, "jo"), _one(hub, ref, "noor")
    assert jo["status"] == "withdrawn" and jo["withdrawn_because"] == "the document was superseded"
    assert noor["status"] == "completed"
    assert not runs(hub, "dms-training", jo["ref"], "running")


# ------------------------------------------------------------------------------------------------- overdue, the clock
def _morning(hub, days):
    day = hub.engine.now().date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, 7, 0)


def test_training_not_read_by_its_due_date_is_overdue_and_the_documents_owner_is_told(dms):
    hub = dms
    ref = _in_force(hub, "Eye wash", ["noor"], training_days=5)
    rec = _one(hub, ref, "noor")
    hub.engine.tick(_morning(hub, 5))   # due today: not yet overdue
    assert hub.records.read(*rec["ref"].split("/", 1))["status"] == "assigned"
    hub.engine.tick(_morning(hub, 6))
    late = hub.records.read(*rec["ref"].split("/", 1))
    assert late["status"] == "overdue"
    assert _notices(hub, "rana", "Training overdue")   # the document's owner is told
    assert _notices(hub, "noor", "Overdue: read")      # and she is reminded
    run = open_run(hub, "dms-training", rec["ref"])   # the reading is still hers
    item = hub.engine.item(item_for(hub, run, "read"))
    assert item["assignee"] == "noor" and step_state(hub, run, "read") == "active"
    hub.engine.tick(_morning(hub, 7))   # told once
    assert len(_notices(hub, "rana", "Training overdue")) == 1
    hub.move_record(M(hub, "noor"), rec["ref"], "completed", signature=READ)   # read late, still read
    assert hub.records.read(*rec["ref"].split("/", 1))["status"] == "completed"
    assert hub.engine.run(run["id"])["status"] == "completed"


def test_a_reader_who_may_not_open_it_any_more_is_not_reminded_and_nobody_is_in_their_place(dms):
    hub = dms
    rec = _one(hub, _in_force(hub, "Eye wash", ["noor"], training_days=5), "noor")
    hub.write_limit({"id": "hub", "kind": "automation", "name": "Nova"}, rec["ref"], "see", ["rana"], [])   # (nova/limits.py)
    hub.engine.tick(_morning(hub, 6))
    assert hub.records.read(*rec["ref"].split("/", 1))["status"] == "overdue" and _notices(hub, "rana", "Training overdue")
    assert not hub.db.items.exists({"kind": "notice", "title": {"$regex": "^Overdue: read"}})


def test_a_reader_who_may_not_change_it_any_more_is_told_so_by_their_work_as_by_its_page(dms):
    """Signing it moves the record, so a limit on changing the record keeps them from the work too: it is raised, and nobody reads for them."""
    hub = dms
    rec = _one(hub, _in_force(hub, "Eye wash", ["noor"]), "noor")
    hub.write_limit({"id": "hub", "kind": "automation", "name": "Nova"}, rec["ref"], "change", ["rana"], [])
    item = hub.engine.item(item_for(hub, open_run(hub, "dms-training", rec["ref"]), "read"))
    assert hub.engine.eligibility(M(hub, "noor"), item) == (False, "you may not change what it is about: who may is limited to some people")
    with pytest.raises(Denied, match="who may change it is limited"):
        hub.move_record(M(hub, "noor"), rec["ref"], "completed", signature=READ)
    assert item["assignee"] == "noor" and any("who cannot do it now" in r["title"] for r in notices_told(hub, {"kind": "notice", "status": "open"}))


def test_an_overdue_readings_notices_are_done_once_it_is_read_or_withdrawn(dms):
    """The owner's "Training overdue" and the reader's "Overdue: read" are about the training record: once it is
    read, or withdrawn (here, the document made obsolete), nothing is left to do about them, and they are done."""
    hub = dms
    rana, amara = M(hub, "rana"), M(hub, "amara")
    ref = _in_force(hub, "Eye wash", ["noor", "jo"], training_days=5)
    noor, jo = _one(hub, ref, "noor"), _one(hub, ref, "jo")
    hub.engine.tick(_morning(hub, 6))

    def open_about(rec):   # who still has an open notice about this one reading: the owner, the reader
        return sorted(r["assignee"] for r in _notices(hub, "rana", f"Training overdue: {rec['trainee_name']} ")
                      + _notices(hub, rec["trainee"], "Overdue: read") if r["status"] == "open")
    assert open_about(noor) == ["noor", "rana"] and open_about(jo) == ["jo", "rana"]
    hub.move_record(M(hub, "noor"), noor["ref"], "completed", signature=READ)   # read late: done
    assert open_about(noor) == [] and open_about(jo) == ["jo", "rana"]
    closed = hub.db.events.find({"action": "notice.closed", "actor": "noor"})
    # four different notices, each closed once: the owner's and the reader's overdue notices and the reader's "is yours to
    # do" notice (told when the reading was given to them), all about the record, and the one that went to the step's
    # escalation role for the late reading item, about work that is no longer open
    assert len(closed) == 4 and len({e["subject"] for e in closed}) == 4
    # the "is yours to do" notice goes when the reading is done (the work it gave is no longer theirs) or when the record is read,
    # whichever comes first
    whys = ["the training record it is about is read and understood" if "no longer theirs" in e["data"]["why"] else e["data"]["why"]
            for e in closed]
    assert sorted(whys) == sorted(
        ["the training record it is about is read and understood"] * 3 + ["the work it was about is no longer open"])
    still = [r for r in hub.db.items.find({"kind": "notice", "status": "open", "escalates": {"$ne": None}})
             if r["step_id"] == "read"]
    assert len(still) == 1   # jo's reading is still late: its escalation notice stays open
    hub.update_record(rana, ref, {"status": "retiring", "obsolete_reason": "We no longer use it"})
    g = item_for(hub, open_run(hub, "dms-document", ref), "retire")
    hub.engine.claim(amara, g)
    hub.engine.decide(amara, g, "supersede")
    assert hub.records.read(*jo["ref"].split("/", 1))["status"] == "withdrawn"
    assert open_about(jo) == []


def test_whoever_is_given_a_role_later_is_asked_the_next_morning_unless_they_signed_it(dms):
    hub = dms
    rana = M(hub, "rana")
    ref = _in_force(hub, "Triage", ["workshop-assistant"])
    assert sorted(_trainings(hub, ref)) == ["noor"]
    hub.sign_record(M(hub, "liam"), ref, READ)   # he read it before he was an assistant
    for who in ("jo", "liam"):
        hub.set_roles(rana, who, [*M(hub, who)["roles"], "workshop-assistant"])
        if hub.role_request(who):   # beyond the workshop manager's own reach: a second policy owner gives it
            hub.approve_roles(M(hub, "amara"), who)
        assert "workshop-assistant" in M(hub, who)["roles"]
    hub.engine.tick(_morning(hub, 1))
    got = _trainings(hub, ref)
    assert sorted(got) == ["jo", "noor"]   # liam signed this revision already; an agent is never asked
    jo = got["jo"][0]
    assert jo["asked_as"] == "Assistant" and jo["revision"] == 1
    assert jo["due_on"] == (_morning(hub, 1).date() + timedelta(days=30)).isoformat()
    assert open_run(hub, "dms-training", jo["ref"])


def test_the_asking_says_whom_it_asked_to_read_what_never_counting_a_document_that_asked_nobody(dms):
    """Its words, on the document and the track, are what it did: whom it asked (by name when it is one person) to
    read what, the readings when the two counts do not say how many, and the readings it withdrew. The morning's sweep
    looks at every document in force; one that needed nobody asked is not among those it asked anyone to read (it
    said "Asked 1 person to read 4 documents in force" when it asked one person to read one)."""
    hub = dms
    rana = M(hub, "rana")
    jo = M(hub, "jo")["name"]

    def approvals(ref):   # what asking said on each approval of the document, the first first
        return [r["ctx"]["ask-trainees"]["summary"] for r in sorted(runs(hub, "dms-document", ref),
                                                                   key=lambda r: r["root_event"])
                if "ask-trainees" in (r.get("ctx") or {})]

    def morning(days):
        started = hub.engine.tick(_morning(hub, days))["started"]
        (said,) = [hub.engine.run(r)["ctx"]["ask"]["summary"] for r in started
                   if hub.engine.run(r)["workflow_id"] == "dms-training-ask"]
        return said

    autoclave = _in_force(hub, "Autoclave", ["workshop-billing", "noor"])
    hub.sign_record(M(hub, "noor"), autoclave, READ)   # noor read revision 0; sam did not
    hub.update_record(rana, autoclave, {"status": "draft", "revision_reason": "Revised"})
    _approve(hub, autoclave)
    assert approvals(autoclave) == [
        "Asked 2 people to read it.",
        "Asked 2 people to read it; withdrew 1 reading whose revision was replaced before it was read."]
    sharps = _in_force(hub, "Sharps", ["jo"])
    assert approvals(sharps) == [f"Asked {jo} to read it."]
    # every document in force has asked its readers: the morning asks nobody, and counts none of them
    assert morning(1) == "Asked nobody to read a document in force."
    triage = _in_force(hub, "Triage", ["workshop-assistant"])   # noor, asked on its approval
    hub.set_roles(rana, "jo", [*M(hub, "jo")["roles"], "workshop-assistant"])
    if hub.role_request("jo"):
        hub.approve_roles(M(hub, "amara"), "jo")
    assert morning(2) == f"Asked {jo} to read 1 document in force."   # four in force: one asked her
    assert sorted(_trainings(hub, triage)) == ["jo", "noor"]
    _in_force(hub, "Masks", ["workshop-assistant"])
    for who in ("sam", "liam"):
        hub.set_roles(rana, who, [*M(hub, who)["roles"], "workshop-assistant"])
        if hub.role_request(who):
            hub.approve_roles(M(hub, "amara"), who)
    assert morning(3) == "Asked 2 people to read 2 documents in force: 4 readings."


# ---------------------------------------------------------------------------------------------------- the view
def test_the_training_view_shows_what_is_still_to_read_by_person_document_and_role(dms):
    hub = dms
    ref = _in_force(hub, "Masks", ["workshop-billing", "noor"])
    hub.sign_record(M(hub, "noor"), ref, READ)
    from nova import views as viewmod
    w = {x["title"]: x for x in viewmod.compute(hub, M(hub, "rana"), hub.view("dms-training"))}
    assert w["Still to read"]["total"] == 1 and w["Overdue"]["total"] == 0   # sam's; noor read it
    assert w["Still to read, by group"]["counts"] == {"Billing": 1}
    assert list(w["Still to read, by person"]["groups"]) == ["Sam Comeau"]
    assert list(w["Still to read, by document"]["groups"]) == ["Masks"]
    assert sorted(r["trainee"] for r in w["Training records, by document"]["rows"]) == ["noor", "sam"]
    signed = w["Signed as read"]["rows"]
    assert [(r["by"], r["record"]) for r in signed] == [("noor", ref)]
