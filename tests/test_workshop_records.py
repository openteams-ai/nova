"""Each workshop workflow walks its own record from open to closed: the record type names the workflow, creating the
record starts it, the record's lifecycle state is where the work is, and the customer is the record's subject, never
the workflow's record. The visit (Visit) is in test_record_workflow.py; these are the rest of the
workshop organization's: a reorder request, a reading, a customer's question, a referral, a registration and a
privacy directive."""
import pytest

from nova import clock
from nova.hub import Denied, Invalid
from tests.conftest import M, item_for, notices_told, quiet, run_all_local, run_of
from tests.workshop_shapes import LAB, _pat  # noqa: F401  (also imported from here by other files, until they move)


def _read(hub, ref):
    return hub.records.read(*ref.split("/", 1))


def _items(hub, run):
    return list(hub.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"}}))


# ------------------------------------------------------------------------------------------- parts reorder
def test_a_reorder_request_is_a_proposal_that_becomes_the_order_it_renews(hub, worked):
    """Asked for on the customer, the run makes the request (a proposal on the chart) and walks it, the request's own
    status saying where it is: reordered, the same record is the active order, and the order it replaces is completed.
    One run, one item."""
    pat = _pat(hub)
    run = run_of(hub, "workshop-parts-reorder")  # the test data's: the supplier asked through the portal
    ref = run["record"]
    assert ref.startswith("PartsOrder/") and run["subject"] == pat and run["ctx"]["run"]["subject"] == pat
    req = _read(hub, ref)
    assert req["status"] == "deciding" and req["intent"] == "proposal" and req["subject"]["reference"] == pat
    assert run.get("at") is None  # where it is, is on the record: the run keeps no stop of its own
    assert req["medicationCodeableConcept"]["text"] == "Gasket kit 5 mm"
    hub.engine.decide(M(hub, "amara"), item_for(hub, run, "decide"), "reorder", "")
    run_all_local(hub, log=quiet)
    req = _read(hub, ref)
    assert req["status"] == "active" and req["intent"] == "order" and req["authoredOn"]
    assert req["dispenseRequest"]["quantity"]["value"]
    prior = _read(hub, req["priorPrescription"]["reference"])
    assert prior["status"] == "completed"
    assert hub.engine.run(run["id"])["status"] == "completed"
    assert len([i for i in _items(hub, run) if i["parent_id"] is None]) == 1
    fax = hub.db.outbox.find_one({"channel": "fax"}, sort="id")["body"]
    assert ref in fax and "Ellen MacLeod" in fax


def test_nobody_issues_a_reorder_request_by_hand_and_a_hand_written_one_only_by_a_technicians_signature(hub):
    """A reorder request is issued only by its workflow. An order a technician writes by hand starts no workflow and
    is issued by their signature, "I order this part as written", with its directions and quantity: never
    by setting its status, and never by an assistant's signature."""
    amara, noor = M(hub, "amara"), M(hub, "noor")
    run = run_of(hub, "workshop-parts-reorder")
    with pytest.raises((Denied, Invalid)):
        hub.update_record(amara, run["record"], {"status": "active"})
    assert _read(hub, run["record"])["status"] == "preparing"
    rx = hub.create_record(amara, "PartsOrder", {
        "status": "draft", "intent": "order", "subject": {"reference": _pat(hub)},
        "medicationCodeableConcept": {"text": "Drive belt 500 mm piece"}})
    ref = f"PartsOrder/{rx['id']}"
    assert not hub.engine.runs(record=ref)
    with pytest.raises((Denied, Invalid)):
        hub.update_record(amara, ref, {"status": "active"})
    meaning = "I order this part as written"
    with pytest.raises((Denied, Invalid)):  # no directions or quantity yet: nothing to sign for
        hub.sign_record(amara, ref, meaning)
    hub.update_record(amara, ref, {"dosageInstruction": [{"text": "1 piece three times daily for 7 days"}],
                                   "dispenseRequest": {"quantity": {"value": 21, "unit": "piece"}}})
    with pytest.raises(Denied):
        hub.sign_record(noor, ref, meaning)
    hub.sign_record(amara, ref, meaning)
    assert _read(hub, ref)["status"] == "active"
    sig = hub.signatures(amara, ref)
    assert any(x["meaning"] == meaning and x["by"] == amara["id"] for x in sig)


def test_a_reorder_not_on_the_chart_is_written_signed_as_written_sent_and_the_customer_told(hub):
    """No current order on the chart: the technician chooses to write one, writes it (part, directions,
    quantity, repeats, days supply), signs it as written; the request becomes that order, it goes to the supplier
    and the customer is told. Not written, the customer is told too."""
    amara = M(hub, "amara")
    pat = _pat(hub)
    run = hub.engine.start(M(hub, "jo"), "workshop-parts-reorder", record=pat,
                           inputs={"part": "Hose clamp 50 mm", "supplier": "Spring Garden Supplier"})
    run_all_local(hub, log=quiet)
    hub.engine.decide(amara, item_for(hub, run, "decide"), "reorder", "")
    run_all_local(hub, log=quiet)
    hub.engine.complete(amara, item_for(hub, run, "not-on-history"), {"outcome": "write-it", "notes": "new start"})
    hub.engine.complete(amara, item_for(hub, run, "write-rx"), {
        "part": "Hose clamp 50 mm piece", "directions": "1 piece per service every morning",
        "quantity": 90, "unit": "piece", "repeats": 3, "days_supply": 90})
    hub.engine.decide(amara, item_for(hub, run, "sign-new"), "order", "")
    run_all_local(hub, log=quiet)
    ref = hub.engine.run(run["id"])["record"]
    rx = _read(hub, ref)
    assert rx["status"] == "active" and rx["intent"] == "order"
    assert rx["dosageInstruction"][0]["text"] == "1 piece per service every morning"
    assert rx["medicationCodeableConcept"]["text"] == "Hose clamp 50 mm piece"
    assert hub.engine.run(run["id"])["status"] == "completed"
    sent = list(hub.db.outbox.find({"run_id": run["id"]}))
    assert any(m["channel"] == "fax" and "Hose clamp 50 mm piece" in m["body"] for m in sent), sent
    assert any(m["channel"] == "customer-portal" and "sent to your supplier" in m["body"] for m in sent), sent


def test_a_reorder_not_on_the_chart_not_written_closes_and_tells_the_customer(hub):
    amara = M(hub, "amara")
    run = hub.engine.start(M(hub, "jo"), "workshop-parts-reorder", record=_pat(hub),
                           inputs={"part": "Hose clamp 50 mm", "supplier": "Spring Garden Supplier"})
    run_all_local(hub, log=quiet)
    hub.engine.decide(amara, item_for(hub, run, "decide"), "reorder", "")
    run_all_local(hub, log=quiet)
    hub.engine.complete(amara, item_for(hub, run, "not-on-history"), {"outcome": "not-writing", "notes": "see me"})
    run_all_local(hub, log=quiet)
    assert _read(hub, run["record"])["status"] == "cancelled"
    assert hub.engine.run(run["id"])["status"] == "completed"
    sent = list(hub.db.outbox.find({"run_id": run["id"], "channel": "customer-portal"}))
    assert any("has not written a parts order" in m["body"] for m in sent), sent


@pytest.mark.parametrize("outcome", ["decline", "book-visit"])
def test_a_reorder_not_given_closes_its_request(hub, worked, outcome):
    pat = _pat(hub)
    run = run_of(hub, "workshop-parts-reorder")
    asked_for = ("requested", "reading", "callback")  # asked for, not booked yet (read by an assistant, or called back)
    visits = len([v for v in hub.records.search("Visit", limit=None) if v["status"] in asked_for])
    hub.engine.decide(M(hub, "amara"), item_for(hub, run, "decide"), outcome, "see me first")
    run_all_local(hub, log=quiet)
    assert _read(hub, run["record"])["status"] == "cancelled"
    assert hub.engine.run(run["id"])["status"] == "completed"
    asked = [v for v in hub.records.search("Visit", limit=None) if v["status"] in asked_for]
    if outcome == "book-visit":  # the visit asked for is about the customer, not the parts order
        assert len(asked) == visits + 1 and any(v["subject"]["reference"] == pat for v in asked)
    else:
        assert len(asked) == visits


def test_a_second_reorder_for_the_same_drug_is_flagged_to_the_technician(hub, worked):
    """The supplier asked for Gasket kit; the customer asks again on the portal later (not the same submission, so its
    own request). Its preparation names the other open request, and an answer that leaves it out is refused."""
    first = run_of(hub, "workshop-parts-reorder")
    hub.db.runs.set(first["id"], {"created_at": "2000-01-01T00:00:00"})  # asked a while ago
    second =hub.engine.start(M(hub, "jo"), "workshop-parts-reorder", record=_pat(hub),
                              inputs={"part": "Gasket kit 5 mm", "supplier": "Quinpool Supplier"})
    assert second["record"] != first["record"]
    run_all_local(hub, log=quiet)
    prep = hub.engine.run(second["id"])["ctx"]["prepare"]
    assert any(first["record"] in c and "open" in c for c in prep["concerns"]), prep["concerns"]
    guard = hub.pack.guards["workshop-reorder-prep"]
    ctxview = hub.engine.context(M(hub, "amara"), item_for(hub, second, "decide"))
    ctxview["context"]["record:service"] = [hub.records.read(*first["record"].split("/", 1)) | {
        "resourceType": "PartsOrder", "id": first["record"].split("/", 1)[1]}]
    ctxview["context"]["input.part"] = "Gasket kit 5 mm"
    problems = guard({**prep, "concerns": []}, ctxview)
    assert problems and first["record"] in problems[0]
    assert not guard({**prep, "found_in_history": False, "current_order": ""}, ctxview)


def test_a_reorder_request_marked_entered_in_error_stops_its_run(hub, worked):
    """The request was filed on the wrong customer: marked entered in error, its run stops (the technician's decision
    goes with it) and the track says who stopped it; nothing reorders it afterwards."""
    run = run_of(hub, "workshop-parts-reorder")
    iid = item_for(hub, run, "decide")
    hub.update_record(M(hub, "noor"), run["record"], {"status": "entered-in-error"})
    assert hub.engine.run(run["id"])["status"] == "cancelled"
    assert hub.db.items.get(iid)["status"] == "cancelled"
    assert hub.db.events.find_one({"action": "run.stopped", "run_id": run["id"]})
    with pytest.raises((Denied, Invalid)):
        hub.engine.decide(M(hub, "amara"), iid, "reorder", "")
    assert _read(hub, run["record"])["status"] == "entered-in-error"


def test_a_new_reorder_request_made_by_hand_starts_its_workflow(hub):
    noor = M(hub, "noor")
    rx = hub.create_record(noor, "PartsOrder", {
        "status": "draft", "intent": "proposal", "subject": {"reference": _pat(hub)},
        "medicationCodeableConcept": {"text": "Filter pack 500 ml"}})
    ref = f"PartsOrder/{rx['id']}"
    (run,) = hub.engine.runs(record=ref, status="running")
    assert run["workflow_id"] == "workshop-parts-reorder" and run["ctx"]["input"]["part"] == "Filter pack 500 ml"


# ------------------------------------------------------------------------------------------------ reading review


def _meter_obs(hub, pat, **extra):
    rec = hub.create_record(M(hub, "meter-feed"), "Reading", {
        "status": "preliminary", "category": [{"text": "meter"}], "subject": {"reference": pat},
        "code": {"text": "Pressure"}, "valueQuantity": {"value": 131, "unit": "kPa"},
        "referenceRange": [{"text": "135-145"}], "interpretation": [{"text": "abnormal"}], **extra})
    return f"Reading/{rec['id']}"


def test_a_result_sent_for_the_customer_is_filed_and_walked_from_to_sort_to_closed(hub):
    """The meter sends a result for the customer: the run files it and walks it: to sort, in review, closed by the
    technician's decision, with one item. The review is the result's own state; the meter's status is the meter's."""
    pat = _pat(hub)
    run = hub.engine.run(hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=pat, inputs=LAB)["id"])
    ref = run["record"]
    assert ref.startswith("Reading/") and run["subject"] == pat
    ob = _read(hub, ref)
    assert ob["review"] == "sorting" and ob["subject"]["reference"] == pat
    assert ob["code"]["text"] == "Pressure" and ob["valueQuantity"]["value"] == 139
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "normal", "rationale": "in range"})
    run_all_local(hub, log=quiet)
    assert _read(hub, ref)["review"] == "received"
    hub.engine.decide(M(hub, "amara"), item_for(hub, run, "review"), "file-normal", "")
    run_all_local(hub, log=quiet)
    ob = _read(hub, ref)
    assert ob["review"] == "closed" and ob["status"] == "final"
    assert hub.engine.run(run["id"])["status"] == "completed"
    assert len([i for i in _items(hub, run) if i["parent_id"] is None]) == 1


def test_an_agent_s_choice_that_differs_from_an_allowed_value_only_in_case_is_taken_as_the_allowed_one(hub):
    """Claude's structured output may change the case of a value it chooses: the agent's ``Normal `` is the step's
    ``normal``, which is what is stored; a value that is none of them is still refused."""
    pat = _pat(hub)
    run = hub.engine.run(hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=pat, inputs=LAB)["id"])
    item = item_for(hub, run, "sort")
    with pytest.raises(Invalid):
        hub.engine.complete(M(hub, "service-admin-agent"), item, {"category": "Norm", "rationale": "in range"})
    hub.engine.complete(M(hub, "service-admin-agent"), item, {"category": " Normal ", "rationale": "in range"})
    assert hub.engine.item(item)["output"]["category"] == "normal"


def test_a_result_the_meter_files_starts_its_review_and_the_meter_still_corrects_it(hub):
    """Filing a reading starts its review on that result; the same result sent again walks the same run; the meter
    may still move its own status while it is reviewed; a vital sign starts no review."""
    pat = _pat(hub)
    ref = _meter_obs(hub, pat)
    (run,) = hub.engine.runs(record=ref, status="running")
    assert run["workflow_id"] == "workshop-reading-review" and run["subject"] == pat
    same = {**LAB, "value": "131", "flag": "abnormal", "observation": ref}  # the result as filed, sent again
    hub.engine.emit(M(hub, "meter-feed"), "meter.reading", record=pat, data=same)
    assert len(hub.engine.runs(record=ref)) == 1
    hub.update_record(M(hub, "meter-feed"), ref, {"status": "final"})  # the meter's final report, mid-review
    assert _read(hub, ref)["review"] == "sorting"
    with pytest.raises((Denied, Invalid)):
        hub.update_record(M(hub, "amara"), ref, {"review": "closed"})  # its review closes it, not a hand move
    vital = hub.create_record(M(hub, "noor"), "Reading", {
        "status": "final", "category": [{"text": "vital-signs"}], "subject": {"reference": pat},
        "code": {"text": "Oil pressure"}, "valueString": "128/82"})
    assert not hub.engine.runs(record=f"Reading/{vital['id']}")


def test_a_result_named_for_another_customer_is_refused(hub):
    from nova.hub import Invalid
    other = next(p for p in hub.records.search("Customer", limit=None) if p["name"][0]["family"] != "MacLeod")
    ref = _meter_obs(hub, f"Customer/{other['id']}")
    with pytest.raises(Invalid) as refused:
        hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub), inputs={**LAB, "observation": ref})
    assert any("someone else" in p for p in refused.value.problems)


def _flagged_review(hub, outcome, comment=""):
    """An abnormal sodium the technician has reviewed with ``outcome``: (run, result ref)."""
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    run_all_local(hub, log=quiet)
    hub.engine.decide(M(hub, "amara"), item_for(hub, run, "review"), outcome, comment)
    run_all_local(hub, log=quiet)
    return run, hub.engine.run(run["id"])["record"]


def _follow_ups(hub, ref):
    return [t for t in hub.records.search("Task", limit=None) if (t.get("focus") or {}).get("reference") == ref]


def test_an_abnormal_result_is_never_offered_as_normal(hub):
    """Filing as normal is an edge offered only when the meter, the sort and the range check all call it normal: for
    an abnormal result the technician is not offered it, and choosing it anyway is refused."""
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    run_all_local(hub, log=quiet)
    run = hub.engine.run(run["id"])
    wf, _ = hub.workflow("workshop-reading-review")
    step = wf.step("review")
    assert hub.engine.open_outcomes(run, step) == ["no-action-needed", "call-customer", "book-visit"]
    with pytest.raises(Exception):
        hub.engine.decide(M(hub, "amara"), item_for(hub, run, "review"), "file-normal", "")


@pytest.mark.parametrize("outcome,told", [("no-action-needed", True), ("call-customer", False), ("book-visit", False)])
def test_a_reviewed_result_closes_once_what_follows_is_set_going(hub, outcome, told):
    """The technician's decision closes the result on the way out: the customer told it was reviewed, or a call (a
    follow-up of its own, naming the result) or a visit asked for. The result does not wait on the call or visit."""
    run, ref = _flagged_review(hub, outcome, "please call about the sodium")
    ob = _read(hub, ref)
    assert ob["review"] == "closed" and ob["status"] == "final"
    assert hub.engine.run(run["id"])["status"] == "completed"
    assert any(x.get("valueString") == outcome for x in ob.get("extension", []))
    calls = _follow_ups(hub, ref)
    assert len(calls) == (1 if outcome == "call-customer" else 0)
    if calls:
        (call,) = calls
        assert call["businessStatus"]["text"] == "to-call" and call["priority"] == "routine"
        assert call["note"][0]["text"] == "please call about the sodium"
        (fu,) = hub.engine.runs(record=f"Task/{call['id']}", status="running")
        assert fu["workflow_id"] == "workshop-customer-follow-up"


@pytest.mark.parametrize("action", ["reached-the-customer", "letter-sent", "called-emergency-contact",
                                    "no-further-action"])
def test_a_follow_up_nobody_reached_is_done_by_the_technicians_choice(hub, action):
    """The assistant could not reach the customer: the follow-up waits on a technician, whose choice ends it."""
    _, ref = _flagged_review(hub, "call-customer")
    (call,) = _follow_ups(hub, ref)
    task = f"Task/{call['id']}"
    (fu,) = hub.engine.runs(record=task, status="running")
    hub.engine.complete(M(hub, "noor"), item_for(hub, fu, "call"), {"outcome": "could-not-reach", "notes": "no answer"})
    run_all_local(hub, log=quiet)
    assert _read(hub, task)["businessStatus"]["text"] == "not-reached"
    hub.engine.complete(M(hub, "amara"), item_for(hub, fu, "not-reached"), {"outcome": action, "notes": "done"})
    run_all_local(hub, log=quiet)
    assert _read(hub, task)["businessStatus"]["text"] == "done"
    assert hub.engine.run(fu["id"])["status"] == "completed"


def _visit_asked_about(hub, ref):
    """The appointment request asked for because of ``ref``: its run."""
    (run,) = [r for r in hub.engine.runs(limit=1000) if r["workflow_id"] == "workshop-appointment-request"
              and r["ctx"]["input"].get("because_of") == ref]
    return run


def test_every_visit_a_technician_asks_for_says_who_asked_and_what_for(hub, worked):
    """A visit asked for by a technician's decision (reviewing a result, after a call that reached nobody, instead of
    a reorder) carries what it is about and who asked: what its workflow needs to give the work back to that
    technician if the visit is not held (tests/test_record_workflow.py walks that)."""
    # reviewing a result
    _, result = _flagged_review(hub, "book-visit")
    asked = _visit_asked_about(hub, result)["ctx"]["input"]
    assert asked["asked_by"] == "amara" and asked["because_of"] == result
    # after a call that reached nobody: the technician who decided to book, about the same result
    _, other = _flagged_review(hub, "call-customer")
    (call,) = _follow_ups(hub, other)
    (fu,) = hub.engine.runs(record=f"Task/{call['id']}", status="running")
    hub.engine.complete(M(hub, "noor"), item_for(hub, fu, "call"), {"outcome": "could-not-reach", "notes": "no answer"})
    run_all_local(hub, log=quiet)
    hub.engine.complete(M(hub, "liam"), item_for(hub, fu, "not-reached"), {"outcome": "book-a-visit", "notes": "book"})
    run_all_local(hub, log=quiet)
    asked = _visit_asked_about(hub, other)["ctx"]["input"]
    assert asked["asked_by"] == "liam"
    # instead of a reorder: about the reorder request, which the visit names
    reorder = run_of(hub, "workshop-parts-reorder")
    hub.engine.decide(M(hub, "amara"), item_for(hub, reorder, "decide"), "book-visit", "due for a review")
    run_all_local(hub, log=quiet)
    visit = _visit_asked_about(hub, reorder["record"])
    assert visit["ctx"]["input"]["asked_by"] == "amara"
    assert _read(hub, visit["record"])["reasonReference"][0]["reference"] == reorder["record"]
    assert _read(hub, reorder["record"])["status"] == "cancelled"  # the request closes on the visit asked for


def test_a_result_in_review_is_its_own_work_and_a_visit_booked_from_it_names_it(hub):
    """A result's review is the result's work: it reads "To sort", its work is named for the result (the test and
    its value), not for the workflow. The technician asking to see the customer asks for a visit that names the result
    it was asked for, and the result's page lists it."""
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    ref = hub.engine.run(run["id"])["record"]
    rt = hub.record_type("Reading")
    assert _read(hub, ref)["review"] == "sorting" and rt.state_label("sorting") == "To sort"
    assert rt.state_label("received") == "In review"
    title = hub.run_title(M(hub, "amara"), hub.engine.run(run["id"]))
    assert title.startswith(f"Reading {LAB['test']} 131") and "MacLeod" in title and "review" not in title
    theirs = hub.run_title(M(hub, "scheduling-agent"), hub.engine.run(run["id"]))   # no reading: the workflow, and the customer it may read
    assert theirs.startswith("Reading review: Ellen MacLeod") and "131" not in theirs
    run, ref = _flagged_review(hub, "book-visit")
    (visit,) = [v for v in hub.records.search("Visit", limit=None)
                if (v.get("reasonReference") or [{}])[0].get("reference") == ref]
    assert visit["status"] in ("requested", "planned") and visit["reasonCode"][0]["text"].startswith("Follow-up on")
    assert any(x["ref"] == f"Visit/{visit['id']}" and x["rel"] == "reason"
               for x in hub.linked(M(hub, "amara"), ref))


@pytest.mark.parametrize("outcome", ["no-action-needed", "book-visit"])
def test_a_reviewed_result_the_meter_corrects_is_reviewed_again(hub, outcome):
    """The meter corrects a result already reviewed and sends it again naming it: a new review walks it from the
    start, and the technician reviews the corrected value."""
    run, ref = _flagged_review(hub, outcome)
    assert _read(hub, ref)["review"] == "closed" and hub.engine.run(run["id"])["status"] == "completed"
    hub.update_record(M(hub, "meter-feed"), ref, {"status": "corrected", "valueQuantity": {"value": 128, "unit": "kPa"}})
    pat = _read(hub, ref)["subject"]["reference"]
    (again,) = hub.engine.emit(M(hub, "meter-feed"), "meter.reading", record=pat,
                               data={**LAB, "value": "128", "flag": "abnormal", "observation": ref})
    assert again["id"] != run["id"] and hub.engine.run(again["id"])["record"] == ref
    assert _read(hub, ref)["review"] == "sorting"
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, again, "sort"),
                        {"category": "abnormal", "rationale": "lower still"})
    run_all_local(hub, log=quiet)
    hub.engine.decide(M(hub, "liam"), item_for(hub, again, "review"), "no-action-needed", "")
    run_all_local(hub, log=quiet)
    assert _read(hub, ref)["review"] == "closed" and hub.engine.run(again["id"])["status"] == "completed"


def test_a_critical_result_skips_the_sort_and_its_call_is_urgent(hub):
    """A critical potassium pages the technicians and goes straight to an urgent review; asked to call, the result
    closes and the follow-up is urgent."""
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={"test": "Voltage", "value": "6.9", "unit": "kPa", "range": "3.5-5.0",
                                   "flag": "critical"})
    ref = hub.engine.run(run["id"])["record"]
    assert _read(hub, ref)["review"] == "received"
    assert hub.engine.run(run["id"])["steps"]["sort"]["state"] == "skipped"
    hub.engine.decide(M(hub, "amara"), item_for(hub, run, "review-critical"), "call-customer", "call now")
    run_all_local(hub, log=quiet)
    assert _read(hub, ref)["review"] == "closed"
    (call,) = _follow_ups(hub, ref)
    assert call["priority"] == "urgent"
    (fu,) = hub.engine.runs(record=f"Task/{call['id']}", status="running")
    assert hub.engine.item(item_for(hub, fu, "call-now"))["priority"] == "urgent"


def test_a_late_critical_review_reaches_the_medical_director_by_name_and_a_chaser(hub):
    """A critical review nobody has taken waits on every technician. Overdue, it still names the workshop director
    (who is one of those technicians), and since that tells no one outside the technicians, the workshop manager
    hears too. With the workshop manager away it still reaches the director: never nobody. Told again, each person
    keeps one notice row, which counts the repeats."""
    from datetime import timedelta
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub), inputs={**LAB, "value": "118"})
    iid = item_for(hub, run, "review-critical")
    hub.db.items.set(iid, {"due_at": "2000-01-01T01:00:00Z", "created_at": "2000-01-01T00:00:00Z"})
    now = clock.real() + timedelta(minutes=1)
    assert iid in hub.engine.tick(now)["overdue"]

    def notes():
        return notices_told(hub, {"kind": "notice", "run_id": run["id"], "escalates": iid})
    first = notes()
    assert {(n["assignee"], n["role"]) for n in first} >= {("amara", None)}
    assert any(n["role"] == "workshop-manager" or n["assignee"] == "rana" for n in first)
    assert all(n["assignee"] != "liam" for n in first)  # the pool is not told it is late, the director is
    hub.db.members.set("rana", {"status": "inactive"})
    for hours in (2, 4):
        assert iid in hub.engine.tick(now + timedelta(hours=hours))["overdue"]
    amara = [n for n in notes() if n["assignee"] == "amara"]
    assert len(amara) == 1 and amara[0]["repeats"] == 3 and amara[0]["title"].startswith("Still not done (3)")
    assert amara[0]["priority"] == "urgent"


def test_a_technician_takes_over_a_late_critical_call_from_its_notice(hub):
    """A critical potassium: the technician asks for the customer to be called, the assistant gives the call back, and it
    goes overdue. The technician's notice offers Take it over first (Acknowledge second), and it hands them the call."""

    from nova.web.server import App, Redirect
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={"test": "Voltage", "value": "6.9", "unit": "kPa", "range": "3.5-5.0",
                                   "flag": "critical"})
    hub.engine.decide(M(hub, "amara"), item_for(hub, run, "review-critical"), "call-customer", "call now")
    run_all_local(hub, log=quiet)
    (task,) = _follow_ups(hub, hub.engine.run(run["id"])["record"])
    (fu,) = hub.engine.runs(record=f"Task/{task['id']}", status="running")
    call = item_for(hub, fu, "call-now")
    hub.engine.claim(M(hub, "noor"), call)
    hub.engine.release(M(hub, "noor"), call, "Going on break; please take this one")
    hub.db.items.set(call, {"due_at": "2000-01-01T01:00:00Z", "created_at": "2000-01-01T00:00:00Z"})
    hub.engine.tick(clock.real())
    liam = M(hub, "liam")
    note = next(n for n in hub.db.items.find({"kind": "notice", "escalates": call})
                if hub.engine.eligibility(liam, hub.engine.item(n["_id"]))[0])
    app = App(hub, dev=False)
    page = app.page_item({"me": liam, "query": {}, "path": f"/items/{note['_id']}"}, note["_id"])
    assert page.index("Take it over") < page.index("Acknowledge")
    assert '<button class="secondary">Acknowledge' in page
    with pytest.raises(Redirect) as went:
        app.post_item({"me": liam, "body": b"", "path": f"/items/{note['_id']}/take-over"}, note["_id"], "take-over")
    assert went.value.to == f"/items/{call}"
    assert hub.engine.item(call)["claimed_by"] == "liam"


# ------------------------------------------------------------------------------------------------ customer question
def _handling(hub, ref):
    return _read(hub, ref)["handling"]


def test_a_customers_message_is_filed_and_walked_from_received_to_closed(hub):
    """The customer writes in: the run files the message on their chart and walks it: screened as it arrives (a
    paperwork question goes to an agent's draft), the reply checked, answered when it goes, closed. One run, one item;
    the customer is the message's subject."""
    pat = _pat(hub)
    run = hub.engine.run(hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=pat,
                                          inputs={"question": "What are your hours on Saturday?"})["id"])
    ref = run["record"]
    assert ref.startswith("Communication/") and run["subject"] == pat
    msg = _read(hub, ref)
    assert msg["body"] == "What are your hours on Saturday?" and msg["direction"] == "in" and msg["channel"] == "portal"
    assert msg["owned_by"]["reference"] == pat and _handling(hub, ref) == "drafting"
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "draft"),
                        {"reply": "We are open 9 to 12 on Saturdays.", "needs_technician": False})
    hub.engine.decide(M(hub, "jo"), item_for(hub, run, "review"), "send", "")
    run_all_local(hub, log=quiet)
    assert _handling(hub, ref) == "closed" and _read(hub, ref)["status"] == "completed"
    assert hub.engine.run(run["id"])["status"] == "completed"
    assert len([i for i in _items(hub, run) if i["parent_id"] is None]) == 1
    moves = [e["data"]["to"] for e in hub.db.events.find({"subject": ref, "action": "record.transitioned"}, sort="seq")]
    assert moves == ["drafting", "to-check", "answered", "closed"]


def test_a_new_question_is_its_own_message_but_the_same_one_twice_is_one(hub):
    """A second question while the first waits is its own message and run, screened like any (an urgent one is
    never refused or folded in); only the same words sent twice a moment ago are refused, naming the first."""
    from nova.hub import Duplicate
    jo, pat = M(hub, "jo"), _pat(hub)
    first = hub.engine.start(jo, "workshop-customer-question", record=pat, inputs={"question": "Can I book a service?"})
    with pytest.raises(Duplicate) as exc:
        hub.engine.start(jo, "workshop-customer-question", record=pat, inputs={"question": "Can I book a service?"})
    assert exc.value.run["id"] == first["id"]
    urgent = hub.engine.run(hub.engine.start(jo, "workshop-customer-question", record=pat, inputs={
        "question": "Heavy smoke or fire since this morning"})["id"])
    assert urgent["record"] != hub.engine.run(first["id"])["record"] and urgent["ctx"]["screen"]["red_flag"] is True
    # the customer's page says what waits on each open message, the urgent one marked as such and first
    from nova.web.server import App
    app = App(hub, dev=False)
    noor = M(hub, "noor")
    app._local.me = noor
    panel = app.waiting_now(noor, pat)
    assert "Urgent" in panel and panel.count('<td class="c-name"') >= 2


@pytest.mark.parametrize("action,want", [("reached-the-customer", ["to-call", "not-reached", "answered", "closed"]),
                                         ("welfare-check", ["to-call", "not-reached", "closed"])])
def test_a_red_flag_nobody_reached_is_answered_only_if_the_technician_reaches_them(hub, action, want):
    run = hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=_pat(hub),
                           inputs={"question": "I have had heavy smoke or fire since this morning"})
    ref = hub.engine.run(run["id"])["record"]
    hub.engine.complete(M(hub, "noor"), item_for(hub, run, "urgent"),
                        {"outcome": "could-not-reach", "notes": "no answer"})
    hub.engine.complete(M(hub, "amara"), item_for(hub, run, "not-reached"), {"outcome": action, "notes": "done"})
    moves = [e["data"]["to"] for e in hub.db.events.find({"subject": ref, "action": "record.transitioned"}, sort="seq")]
    assert moves == want and hub.engine.run(run["id"])["status"] == "completed"
    assert _read(hub, ref)["status"] == "completed"


def test_a_message_filed_by_hand_for_handling_starts_its_workflow_and_a_letter_does_not(hub):
    jo, pat = M(hub, "jo"), _pat(hub)
    msg = hub.create_record(jo, "Communication", {"status": "in-progress", "owned_by": {"reference": pat},
                                                  "direction": "in", "channel": "phone", "subject": "Forms",
                                                  "body": "Please call me about my forms", "handling": "received"})
    (run,) = hub.engine.runs(record=f"Communication/{msg['id']}")
    assert run["workflow_id"] == "workshop-customer-question" and run["ctx"]["input"]["question"] == "Please call me about my forms"
    letter = hub.create_record(jo, "Communication", {"status": "completed", "owned_by": {"reference": pat},
                                                     "direction": "in", "channel": "letter", "subject": "Depot letter",
                                                     "body": "Letter from the depot"})
    assert not hub.engine.runs(record=f"Communication/{letter['id']}")
    with pytest.raises(Denied):
        hub.update_record(jo, f"Communication/{msg['id']}", {"handling": "closed"})  # its run closes it


# ------------------------------------------------------------------------------------------------ privacy request
REQUEST = {"request": "Please keep my readings from the assistants."}


def _results_of(hub, pat):
    return next(f"Reading/{o['id']}" for o in hub.records.search("Reading", subject=pat)
                if o.get("status") == "final")


def test_a_privacy_request_is_a_directive_walked_from_requested_to_in_force(hub):
    """Asked for at the desk, the run files the request as a directive (requested: nothing is withheld yet); the
    privacy officer reviews it and puts it in force, on that same record. One run, one item."""
    pat = _pat(hub)
    obs = _results_of(hub, pat)
    run = hub.engine.run(hub.engine.start(M(hub, "jo"), "workshop-privacy-request", record=pat, inputs=REQUEST)["id"])
    ref = run["record"]
    assert ref.startswith("Consent/") and run["subject"] == pat
    c = _read(hub, ref)
    assert c["status"] == "requested" and c["customer"]["reference"] == pat and c["request"] == REQUEST["request"]
    assert hub.read_record(M(hub, "noor"), obs).get("valueQuantity")  # not in force: nothing withheld
    with pytest.raises((Denied, Invalid)):
        hub.update_record(M(hub, "rana"), ref, {"status": "active"})  # its review puts it in force
    hub.engine.complete(M(hub, "rana"), item_for(hub, run, "directive"), {
        "outcome": "put-in-force", "withhold": ["workshop-service"], "allow_roles": ["workshop-technician"],
        "told": "Assistants will not see your results; your technician still does."})
    run_all_local(hub, log=quiet)
    c = _read(hub, ref)
    assert c["status"] == "active" and c["withhold_classes"] == ["workshop-service"]
    assert "valueQuantity" not in hub.read_record(M(hub, "noor"), obs)
    assert hub.engine.run(run["id"])["status"] == "completed"
    assert len([i for i in _items(hub, run) if i["parent_id"] is None]) == 1
    moves = [e["data"]["to"] for e in hub.db.events.find({"subject": ref, "action": "record.transitioned"}, sort="seq")]
    assert moves == ["active"]  # put in force straight from requested: the edge is the move
    assert len(hub.records.search("Consent", subject=pat)) == 1  # the request is the directive, not a second one


def test_a_privacy_request_the_officer_refuses_is_refused_and_the_customer_told(hub):
    pat = _pat(hub)
    run = hub.engine.start(M(hub, "jo"), "workshop-privacy-request", record=pat, inputs=REQUEST)
    ref = hub.engine.run(run["id"])["record"]
    hub.engine.complete(M(hub, "rana"), item_for(hub, run, "directive"), {
        "outcome": "refuse", "told": "The request came from someone who is not you or your decision-maker."})
    run_all_local(hub, log=quiet)
    assert _read(hub, ref)["status"] == "refused" and hub.engine.run(run["id"])["status"] == "completed"
    sent = hub.db.outbox.find_one({"run_id": run["id"]}, sort="id")
    assert "could not record" in sent["body"]


# ------------------------------------------------------------------------------------------------ referral
REFERRAL = {"specialty": "Cardiology", "reason": "Palpitations on exertion", "urgency": "routine"}


def _referral_signed(hub, outcome="send"):
    amara = M(hub, "amara")
    run = hub.engine.run(hub.engine.start(amara, "workshop-referral", record=_pat(hub), inputs=REFERRAL)["id"])
    run_all_local(hub, log=quiet)  # the assistant drafts the letter
    hub.engine.complete(amara, item_for(hub, run, "finalize"), {"letter": "Dear colleague, please see this customer."})
    hub.engine.decide(amara, item_for(hub, run, "sign"), outcome, "")
    run_all_local(hub, log=quiet)
    return hub.engine.run(run["id"])


def test_a_referral_is_its_own_record_walked_from_draft_to_report_received(hub):
    """Started on the customer, the run writes the referral (a draft order about them) and walks it through its
    stages: written, finalized, signed and sent (status active), booked, report received once the specialist's report
    is in (status completed). One run, one item; the customer is its subject."""
    pat = _pat(hub)
    run = _referral_signed(hub)
    ref = run["record"]
    assert ref.startswith("ServiceRequest/") and run["subject"] == pat
    rec = _read(hub, ref)
    assert rec["subject"]["reference"] == pat and rec["status"] == "active" and rec["intent"] == "order"
    assert rec["stage"] == "sent"
    with pytest.raises(Denied):  # its workflow moves it
        hub.update_record(M(hub, "amara"), ref, {**rec, "stage": "booked"})
    hub.engine.complete(M(hub, "jo"), item_for(hub, run, "booked"), {"outcome": "booked", "appointment": "2027-01-12T10:00"})
    noor = M(hub, "noor")
    assert hub.engine.context(noor, item_for(hub, run, "report"))["step"]["needs"] == ["specialist's report"]
    with pytest.raises(Invalid, match="specialist's report"):  # closed only with the report linked to it
        hub.engine.complete(noor, item_for(hub, run, "report"), {"summary": "Holter normal; no follow-up."})
    report = hub.create_record(M(hub, "amara"), "InspectionReport", {
        "status": "final", "code": {"text": "Holter monitor"}, "subject": {"reference": pat}})
    hub.link(noor, ref, "report", f"InspectionReport/{report['id']}")
    hub.engine.complete(noor, item_for(hub, run, "report"), {"summary": "Holter normal; no follow-up."})
    run_all_local(hub, log=quiet)
    assert _read(hub, ref)["status"] == "completed" and hub.engine.run(run["id"])["status"] == "completed"
    assert hub.hand_links(noor, ref) == {"report": [f"InspectionReport/{report['id']}"]}  # kept through its saves
    moves = [e["data"]["to"] for e in hub.db.events.find({"subject": ref, "action": "record.transitioned"}, sort="seq")]
    assert moves == ["drafting", "finalizing", "signing", "sent", "booked", "report-received"]
    assert len([i for i in _items(hub, run) if i["parent_id"] is None]) == 1


def test_a_referral_not_sent_or_declined_by_the_specialist_is_cancelled(hub):
    run = _referral_signed(hub, "cancel")
    assert _read(hub, run["record"])["status"] == "revoked" and run["status"] == "completed"
    assert _read(hub, run["record"])["stage"] == "cancelled"
    run = _referral_signed(hub)
    hub.engine.complete(M(hub, "jo"), item_for(hub, run, "booked"), {"outcome": "declined", "notes": "not accepting"})
    hub.engine.complete(M(hub, "amara"), item_for(hub, run, "declined"), {"notes": "will refer elsewhere"})
    run_all_local(hub, log=quiet)
    assert _read(hub, run["record"])["status"] == "revoked" and _read(hub, run["record"])["stage"] == "cancelled"


def test_a_referral_whose_work_is_cancelled_before_it_is_sent_is_cancelled_and_a_sent_one_stays_sent(hub):
    """Its stage is where the work is; its status follows: cancelled unsent, it is revoked (the workflow's
    on_cancel); cancelled once sent, the specialist has it, so it stays sent (active)."""
    amara = M(hub, "amara")
    run = hub.engine.run(hub.engine.start(amara, "workshop-referral", record=_pat(hub), inputs=REFERRAL)["id"])
    hub.engine.cancel(amara, run["id"], "asked for by mistake")
    rec = _read(hub, run["record"])
    assert rec["stage"] == "cancelled" and rec["status"] == "revoked"
    run = _referral_signed(hub)
    hub.engine.cancel(amara, run["id"], "the customer moved away")
    rec = _read(hub, run["record"])
    assert rec["stage"] == "sent" and rec["status"] == "active"


def test_the_call_a_decision_starts_goes_to_the_assistant_chosen_in_it(hub):
    """Work goes to a person, chosen where the move is made: "Call the customer" asks the technician which assistant
    calls, offering only active people who hold the role. A page refuses the decision without that choice, and
    the call is then that assistant's, not the whole assistants' group."""
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    run_all_local(hub, log=quiet)
    run = hub.engine.run(run["id"])
    step = hub.workflow("workshop-reading-review")[0].step("review")
    (need,) = hub.engine.assignments_needed(run, step, "call-customer")
    assert need["key"] == "workshop-customer-follow-up/call" and need["role"] == "workshop-assistant"
    assistants = {m["id"] for m in need["people"]}
    assert "noor" in assistants and all(M(hub, n)["kind"] == "person" for n in assistants)
    assert hub.engine.assignments_needed(run, step, "no-action-needed") == []
    iid = item_for(hub, run, "review")
    with pytest.raises(Invalid, match="choose who does"):
        hub.engine.decide(M(hub, "amara"), iid, "call-customer", "", assign_required=True)
    with pytest.raises(Invalid, match="is done by someone who is in the Assistant group"):
        hub.engine.decide(M(hub, "amara"), iid, "call-customer", "", assign={"workshop-customer-follow-up/call": "amara"})
    hub.engine.decide(M(hub, "amara"), iid, "call-customer", "", assign={"workshop-customer-follow-up/call": "noor"},
                      assign_required=True)
    run_all_local(hub, log=quiet)
    (call,) = _follow_ups(hub, hub.engine.run(run["id"])["record"])
    (fu,) = hub.engine.runs(record=f"Task/{call['id']}", status="running")
    item = hub.engine.item(item_for(hub, fu, "call"))
    assert item["assignee"] == "noor" and item["role"] == "workshop-assistant"


def test_reviewing_a_result_again_asks_which_technician(hub):
    """A move that sets people's work going asks for its person too: "Review again" sends the result back to a
    technician chosen on the move's screen, never to the technicians' group."""
    _, ref = _flagged_review(hub, "no-action-needed")
    needs = hub.move_assignments(ref, "received")
    assert [n["key"] for n in needs] == ["workshop-reading-review/review"]
    assert {m["id"] for m in needs[0]["people"]} >= {"amara"}
    with pytest.raises(Invalid, match="choose who does"):
        hub.move_record(M(hub, "amara"), ref, "received", assign={}, assign_required=True)
    (move,) = [m for m in hub.transition_screen(M(hub, "amara"), ref)["may"] if m["to"] == "received"]
    assert move["assign"] == needs
    hub.move_record(M(hub, "amara"), ref, "received", assign={"workshop-reading-review/review": "amara"},
                    assign_required=True, comment="The customer rang about it again")
    run_all_local(hub, log=quiet)
    (again,) = hub.engine.runs(record=ref, status="running")
    item = hub.engine.item(item_for(hub, again, "review"))
    assert item["assignee"] == "amara"
