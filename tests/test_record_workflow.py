"""A record type names the workflow that moves it from open to closed: creating the record starts it, about that
record; the record's lifecycle state is where the work is; one run, one item, one record for the whole of its life.
The workshop's visit (Visit) and its appointment workflow are the worked example."""
import re

import pytest

from nova import schema
from tests.conftest import M, item_for, quiet, run_all_local


TRANSCRIPT = "\n".join([
    "Customer: Noisy fan for four days, no overheating, otherwise running fine.",
    "Exam: Temp 37.1. Throat mildly red, no exudate.",
    "Assessment: Worn fan bearing.",
    "Plan: Fluids, rest, lozenges. No antibiotics.",
    "Follow-up: if not better in a week."])


def _pat(hub, family=None):
    pats = hub.records.search("Customer")
    pat = next(p for p in pats if not family or p["name"][0]["family"] == family)
    return f"Customer/{pat['id']}"


def _status(hub, ref):
    return hub.records.read(*ref.split("/", 1))["status"]


def _items(hub, run):
    """The run's work items (its one item and any children), notices apart."""
    return list(hub.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"}}))


def _at_the_visit(hub, ref, minutes=0):
    """The organization's clock at the time the visit is booked for (``minutes`` after it): a check-in opens two hours
    before, a no-show at its time."""
    from datetime import datetime, timedelta
    start = datetime.fromisoformat(hub.records.read(*ref.split("/", 1))["plannedStartDate"][:16])
    hub.engine._now = start + timedelta(minutes=minutes)


def test_starting_a_request_makes_the_requested_visit_on_the_chart(hub):
    from nova.web.server import App
    jo = M(hub, "jo")
    pat = _pat(hub, "MacLeod")
    run = hub.engine.start(jo, "workshop-appointment-request", record=pat, inputs={"reason": "my knee hurts when I run",
                                                                          "kind": "new-concern"})
    run = hub.engine.run(run["id"])
    ref = run["record"]
    assert ref.startswith("Visit/") and run["subject"] == pat and run["ctx"]["run"]["subject"] == pat
    visit = hub.records.read(*ref.split("/", 1))
    assert visit["status"] == "reading" and visit["subject"]["reference"] == pat  # an assistant reads the reason first
    assert visit["reasonCode"][0]["text"] == "my knee hurts when I run" and visit["requested_by"] == "jo"
    assert not visit.get("plannedStartDate")  # asked for: no time yet, and still a valid visit
    rt = hub.record_type("Visit")
    assert not schema.validate(rt, visit, members=hub._member_ids(), is_a=hub.is_a)
    # the run's one item points at the visit; the chart lists the visit
    (item,) = [i for i in _items(hub, run) if i["parent_id"] is None]
    assert item["id"] == run["item"] and item["step_id"] == "triage"  # the assistant reads the reason first
    listed = [i for i in hub.engine.queue(M(hub, "noor")) + hub.engine.inbox(M(hub, "noor"))
              if i["run_id"] == run["id"]]
    assert listed and all(i["record"] == ref for i in listed)  # the hand-off is about the visit
    page = App(hub, dev=False).page_record({"me": M(hub, "amara"), "query": {}, "path": "/records/" + pat},
                                           *pat.split("/", 1))
    assert ref.split("/", 1)[1] in page and "Being read" in page


def test_a_request_another_workflow_starts_makes_its_visit_with_no_one_named_as_asking(hub):
    """Intake accepting a new customer starts their first-visit request: a workflow, not a person, so the visit names
    no one as having asked for it (a workflow is not a member) and is still made."""
    pat = _pat(hub, "MacLeod")
    actor = {"id": "workflow:workshop-new-customer-intake@v1", "kind": "automation", "name": "New customer intake",
             "status": "active"}
    run = hub.engine.start(actor, "workshop-appointment-request", record=pat,
                           inputs={"reason": "First visit (new customer)", "urgency": "routine"}, via_automation=True)
    run = hub.engine.run(run["id"])
    assert run["record"].startswith("Visit/")
    visit = hub.records.read(*run["record"].split("/", 1))
    assert visit["status"] == "requested" and "requested_by" not in visit


def test_a_routine_request_from_a_slot_books_the_same_visit(hub):
    jo = M(hub, "jo")
    pat = _pat(hub, "MacLeod")
    run = hub.engine.start(jo, "workshop-appointment-request", record=pat, inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|liam"})
    run = hub.engine.run(run["id"])
    ref = run["record"]
    visit = hub.records.read(*ref.split("/", 1))
    assert visit["status"] == "planned" and visit["plannedStartDate"] == "2027-03-09T11:00"
    assert visit["participant"][0]["individual"]["reference"] == "Practitioner/liam"
    assert run["steps"]["book-chosen"]["state"] == "done" and run["steps"]["checked-in"]["state"] == "waiting"
    # one visit for the request: none made apart from it
    assert [v for v in hub.records.search("Visit", limit=None) if v.get("plannedStartDate") == "2027-03-09T11:00"] \
        == [visit]


def test_cancelling_the_request_cancels_the_visit(hub):
    jo = M(hub, "jo")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"),
                           inputs={"reason": "my knee hurts when I run", "kind": "new-concern"})
    ref = hub.engine.run(run["id"])["record"]
    assert _status(hub, ref) == "reading"
    hub.engine.cancel(jo, run["id"], "the customer called back: no longer needed")
    assert _status(hub, ref) == "cancelled" and hub.engine.run(run["id"])["status"] == "cancelled"


def test_a_request_handled_on_the_phone_is_completed_not_cancelled(hub):
    """The urgent branch: the assistant calls, advises and books nothing; the contact took place, so the request is
    completed (handled on the phone), not cancelled."""
    jo, noor = M(hub, "jo"), M(hub, "noor")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"),
                           inputs={"reason": "my knee hurts when I run", "urgency": "urgent"})
    ref = hub.engine.run(run["id"])["record"]
    assert _status(hub, ref) == "callback"
    hub.engine.complete(noor, item_for(hub, run, "assistant-call"), {"outcome": "customer-reached", "advice": "ice and rest"})
    run = hub.engine.run(run["id"])
    assert run["steps"]["customer-reached--to"]["state"] == "done" and _status(hub, ref) == "finished"
    assert run["steps"]["book-a-visit--to"]["state"] == "skipped" and run["status"] == "completed"


@pytest.mark.parametrize("action,want", [("reached-the-customer", "finished"), ("no-further-action", "cancelled")])
def test_a_technicians_call_that_reaches_the_customer_completes_the_request(hub, action, want):
    """Nobody reached by the assistant, the technician decides: reaching the customer themselves completes the request
    (it was handled on the phone); no further action cancels it."""
    jo, noor = M(hub, "jo"), M(hub, "noor")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"),
                           inputs={"reason": "my knee hurts when I run", "urgency": "urgent"})
    ref = hub.engine.run(run["id"])["record"]
    hub.engine.complete(noor, item_for(hub, run, "assistant-call"), {"outcome": "could-not-reach", "advice": "no answer"})
    assert _status(hub, ref) == "not-reached"
    hub.engine.complete(M(hub, "amara"), item_for(hub, run, "not-reached"), {"outcome": action, "notes": "called"})
    run = hub.engine.run(run["id"])
    assert _status(hub, ref) == want and run["status"] == "completed"


def test_the_assistant_books_an_urgent_request_on_the_same_visit(hub):
    jo, noor = M(hub, "jo"), M(hub, "noor")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"),
                           inputs={"reason": "my knee hurts when I run", "urgency": "urgent"})
    ref = hub.engine.run(run["id"])["record"]
    hub.engine.complete(noor, item_for(hub, run, "assistant-call"), {"outcome": "book-a-visit", "advice": "seen today"})
    item = item_for(hub, run, "assistant-book")
    slot = hub.engine.context(noor, item)["context"]
    free = next(v for k, v in slot.items() if "free" in k)
    choice = free[0]["value"] if isinstance(free[0], dict) else free[0]
    hub.engine.complete(noor, item, {"slot": choice})
    run = hub.engine.run(run["id"])
    assert _status(hub, ref) == "planned" and run["steps"]["propose"]["state"] == "skipped"


def test_the_same_request_twice_is_refused_but_a_new_concern_is_its_own_screened_visit(hub):
    """Only the same submission twice (a double press, two people taking one call) is refused, and the refusal
    names the open request. Any other request, above all an urgent one, makes its own visit and is screened."""
    from nova.hub import Duplicate
    jo, noor = M(hub, "jo"), M(hub, "noor")
    pat = _pat(hub, "MacLeod")
    first = hub.engine.start(jo, "workshop-appointment-request", record=pat, inputs={"reason": "my knee hurts when I run"})
    with pytest.raises(Duplicate) as exc:  # the same call taken twice: refused, pointing at the first
        hub.engine.start(noor, "workshop-appointment-request", record=pat, inputs={"reason": "my knee hurts when I run"})
    assert exc.value.run["id"] == first["id"]
    # a new complaint while the knee waits: its own visit, screened for red flags like any request
    chest = hub.engine.start(noor, "workshop-appointment-request", record=pat,
                             inputs={"reason": "heavy smoke or fire since this morning", "urgency": "urgent"})
    chest = hub.engine.run(chest["id"])
    assert chest["record"] != hub.engine.run(first["id"])["record"]
    assert chest["steps"]["screen"]["state"] == "done"
    assert _status(hub, chest["record"]) == "callback" and _status(hub, hub.engine.run(first["id"])["record"]) == \
        "reading"
    # the customer's page keeps both pieces of work, each with its own item
    runs = list(hub.db.runs.find({"workflow_id": "workshop-appointment-request", "subject": pat, "status": "running"}))
    assert {r["id"] for r in runs} >= {first["id"], chest["id"]}
    assert len({r["item"] for r in runs}) == len(runs)
    from nova.web.server import App
    app = App(hub, dev=False)
    assistant = M(hub, "noor")
    app._local.me = assistant
    panel = app.waiting_now(assistant, pat)
    assert panel.count('<td class="c-name"') >= 2  # two separate pieces of work on the page, not one
    assert "Urgent" in panel  # the urgent one is marked urgent there
    # once the first is closed, the same words again are a new request
    hub.engine.cancel(jo, first["id"], "asked twice")
    hub.engine.start(jo, "workshop-appointment-request", record=pat, inputs={"reason": "my knee hurts when I run"})
    # a visit booked straight on the calendar is never refused, and does not block a request
    hub.create_record(jo, "Visit", {
        "status": "planned", "subject": {"reference": pat}, "plannedStartDate": "2027-03-10T09:00",
        "plannedEndDate": "2027-03-10T09:15", "participant": [{"individual": {"reference": "Practitioner/liam"}}]})


def test_one_visit_walks_from_requested_to_completed_with_one_item(hub):
    """The whole life of one visit: asked for, booked, checked in on its own page, seen, ended, documented, signed,
    completed. One run, one item, one record; its status says where the work is at each step."""
    jo, amara = M(hub, "jo"), M(hub, "amara")
    pat = _pat(hub, "MacLeod")
    run = hub.engine.start(jo, "workshop-appointment-request", record=pat, inputs={"reason": "a form for work",
                                                                          "kind": "forms"})
    rid = run["id"]
    ref = hub.engine.run(rid)["record"]
    item_id = hub.engine.run(rid)["item"]
    assert _status(hub, ref) == "requested"  # routine paperwork: the scheduler proposes a slot
    propose = item_for(hub, run, "propose")
    assert hub.engine.item(propose)["id"] == item_id  # the same item, now at the scheduler's step
    run_all_local(hub, log=quiet)
    assert _status(hub, ref) == "planned" and hub.records.read(*ref.split("/", 1))["plannedStartDate"]
    # checking in on the visit's own page (its lifecycle transition) moves the workflow on: no button of its own
    from nova.web.server import App
    _at_the_visit(hub, ref, -180)
    page = App(hub, dev=False).page_record({"me": jo, "query": {}, "path": "/records/" + ref}, *ref.split("/", 1))
    assert "Check in from" in page  # not yet: it opens two hours before the visit
    _at_the_visit(hub, ref, -30)
    page = App(hub, dev=False).page_record({"me": jo, "query": {}, "path": "/records/" + ref}, *ref.split("/", 1))
    assert ">Check in</button>" in page
    hub.update_record(jo, ref, {"status": "arrived"})
    run = hub.engine.run(rid)
    assert run["steps"]["checked-in"]["state"] == "done" and run["steps"]["seen"]["state"] == "waiting"
    assert _status(hub, ref) == "arrived"
    hub.update_record(amara, ref, {"status": "in-progress"})
    run = hub.engine.run(rid)
    assert run["steps"]["seen"]["state"] == "done" and _status(hub, ref) == "in-progress"
    hub.engine.complete(amara, item_for(hub, run, "end"), {
        "transcript": TRANSCRIPT, "visit_type": "minor", "minutes": 10})
    run_all_local(hub, log=quiet)  # the scribe agent drafts the note
    item = item_for(hub, run, "edit")
    draft = hub.engine.context(amara, item)["draft"]
    fields = {k: draft.get(k) or "x" for k in ("subjective", "assessment", "plan")}
    hub.engine.complete(amara, item, {**fields, "fault_codes": ["V68"]})
    assert _status(hub, ref) == "signing"  # documented, not yet signed: the visit is not completed
    hub.engine.decide(amara, item_for(hub, run, "sign"), "sign", "")
    assert _status(hub, ref) == "finished"
    visit = hub.records.read(*ref.split("/", 1))
    assert visit["period"]["start"] and visit["fault"][0]["condition"][0]["concept"]["text"] == "fault code V68"
    notes = [c for c in hub.records.search("Composition", limit=None)
             if (c.get("encounter") or {}).get("reference") == ref]
    assert len(notes) == 1 and notes[0]["subject"]["reference"] == pat
    # one item for the whole life: the run's own, never another one per step
    tops = [i for i in _items(hub, run) if i["parent_id"] is None]
    assert [i["id"] for i in tops] == [item_id]
    assert len(hub.engine.runs(record=ref)) == 1
    transitions = [e["data"].get("to") for e in hub.db.events.find({"subject": ref, "action": "record.transitioned"},
                                                                   sort="seq")]
    assert transitions == ["planned", "arrived", "in-progress", "drafting", "editing", "signing", "finished"]


def test_a_no_show_applies_the_policy_and_closes_the_run(hub):
    jo = M(hub, "jo")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"), inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|amara"})
    ref = hub.engine.run(run["id"])["record"]
    _at_the_visit(hub, ref, 5)
    hub.update_record(jo, ref, {"status": "noshow"})
    run = hub.engine.run(run["id"])
    assert run["steps"]["no-show"]["state"] == "done" and run["steps"]["tell-missed"]["state"] == "done"
    assert run["steps"]["end"]["state"] == "skipped" and run["status"] == "completed"
    assert _status(hub, ref) == "noshow"


def test_a_visit_is_checked_in_from_two_hours_before_and_marked_a_no_show_only_once_its_time_has_come(hub):
    """The desk who opens tomorrow's visit by mistake can neither check it in nor mark it missed: Check in opens two
    hours before the time it is booked for, a no-show at that time; the page says when each opens, and the no-show's
    confirm says what follows (the message, the slot freed)."""
    from nova.hub import Invalid
    from nova.web.server import App
    jo = M(hub, "jo")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"), inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|amara"})
    ref = hub.engine.run(run["id"])["record"]
    page = lambda: App(hub, dev=False).page_record({"me": jo, "query": {}, "path": "/records/" + ref},
                                                   *ref.split("/", 1))
    _at_the_visit(hub, ref, -24 * 60)  # the day before
    for to in ("noshow", "arrived"):
        with pytest.raises(Invalid, match="opens at"):
            hub.update_record(jo, ref, {"status": to})
    side = page().split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert 'value="noshow"' not in side and 'value="arrived"' not in side
    assert "Check in from Tue 09 Mar 09:00" in side and "Mark no-show from Tue 09 Mar 11:00" in side
    _at_the_visit(hub, ref, -60)  # an hour before: checked in early, still not missed
    side = page().split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert 'value="arrived"' in side and 'value="noshow"' not in side and "Mark no-show from 11:00" in side
    _at_the_visit(hub, ref, 10)  # ten minutes late: either
    side = page().split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert re.search(r'data-confirm="The customer will be messaged[^"]*the 11:00 slot freed[^"]*">Mark no-show…', side)
    hub.update_record(jo, ref, {"status": "noshow"})
    assert _status(hub, ref) == "noshow"


@pytest.mark.parametrize("who,hours,late,told", [
    ("customer", 20, True, "tell-late-cancel"),      # the customer, under a day before: the policy, on the visit's run
    ("customer", 72, False, None),                   # the customer, with notice: nothing due, nothing sent
    (None, 5, True, "tell-late-cancel"),            # not said (the portal: the customer themselves): the customer's
    ("practice", 2, None, "tell-practice-cancelled"),  # the practice: no policy, the customer told to rebook
])
def test_cancelling_a_visit_asks_who_cancelled_and_works_out_the_notice(hub, who, hours, late, told):
    """Cancel the visit asks who cancelled and says how much notice that is; only the customer's late cancellation runs
    the missed-appointment policy, from the visit's own run. One the organization made tells the customer, with no fee."""
    from nova.web.server import App
    jo = M(hub, "jo")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"), inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|amara"})
    ref = hub.engine.run(run["id"])["record"]
    _at_the_visit(hub, ref, -hours * 60)
    page = App(hub, dev=False).page_record({"me": jo, "query": {}, "path": "/records/" + ref}, *ref.split("/", 1))
    assert "Cancel the visit…</a>" in page
    screen = App(hub, dev=False).page_move({"me": jo, "query": {"to": "cancelled"}, "path": f"/records/{ref}/move"},
                                           *ref.split("/", 1))
    assert 'name="cancelled_by"' in screen and "The customer" in screen and "The organization" in screen
    import html
    assert f"that is {hours} hours' notice" in html.unescape(screen) and "11:00 slot is freed" in screen
    hub.update_record(jo, ref, {"status": "cancelled", **({"cancelled_by": who} if who else {})})
    run_all_local(hub, log=quiet)
    run = hub.engine.run(run["id"])
    steps = {k: (v or {}).get("state") for k, v in run["steps"].items()}
    if late is None:
        assert steps["late-cancel"] == "skipped"
    else:
        assert steps["late-cancel"] == "done" and run["ctx"]["late-cancel"]["late"] is late
    for tell in ("tell-late-cancel", "tell-practice-cancelled"):
        assert (steps.get(tell) == "done") is (tell == told), (tell, steps.get(tell))


# ---------------------------------------------------------------------- visit: cancelled after check-in, missed count
def test_a_visit_cancelled_after_check_in_is_a_late_cancellation(hub):
    """The customer checked in and left before being seen: cancelled by the customer, it falls under the policy as a
    late cancellation (the run no longer ends with nothing applied); one the organization cancels tells the customer."""
    jo = M(hub, "jo")
    for who, late_tell in (("customer", "tell-late-cancel"), ("practice", "tell-practice-cancelled")):
        run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"), inputs={
            "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|amara"})
        ref = hub.engine.run(run["id"])["record"]
        _at_the_visit(hub, ref, -20)
        hub.update_record(jo, ref, {"status": "arrived"})
        _at_the_visit(hub, ref, 15)
        hub.update_record(jo, ref, {"status": "cancelled", "cancelled_by": who})
        run_all_local(hub, log=quiet)
        run = hub.engine.run(run["id"])
        steps = {k: (v or {}).get("state") for k, v in run["steps"].items()}
        assert steps[late_tell] == "done" and run["status"] == "completed", steps
        if who == "customer":
            assert run["ctx"]["late-cancel"]["late"] is True
            assert hub.records.read(*ref.split("/", 1))["cancelled_late"] is True
        else:
            assert steps["late-cancel"] == "skipped" and steps["tell-late-cancel"] == "skipped"


def test_the_policy_counts_the_customers_earlier_missed_appointments(hub):
    """missed_this_year is the customer's no-shows and late cancellations in the year before this visit, not always 0:
    the first missed one is a reminder, the next one is charged."""
    jo = M(hub, "jo")
    pat = _pat(hub, "MacLeod")

    def missed(slot, status, **more):
        run = hub.engine.start(jo, "workshop-appointment-request", record=pat, inputs={
            "reason": "a form for work", "kind": "forms", "slot": slot})
        ref = hub.engine.run(run["id"])["record"]
        _at_the_visit(hub, ref, 5 if status == "noshow" else -60)
        hub.update_record(jo, ref, {"status": status, **more})
        run_all_local(hub, log=quiet)
        return hub.engine.run(run["id"])

    first = missed("2027-03-02T11:00|amara", "noshow")
    assert first["ctx"]["missed-before"]["count"] == 0 and first["ctx"]["no-show"]["charge"] is False
    late = missed("2027-03-05T11:00|amara", "cancelled", cancelled_by="customer")
    assert late["ctx"]["missed-before"]["count"] == 1 and late["ctx"]["late-cancel"]["charge"] is True
    again = missed("2027-03-09T11:00|amara", "noshow")
    assert again["ctx"]["missed-before"]["count"] == 2 and again["ctx"]["no-show"]["amount"] == 50
    # another customer's missed visits are not this one's
    other = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "Rahimi"), inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-10T11:00|amara"})
    ref = hub.engine.run(other["id"])["record"]
    _at_the_visit(hub, ref, 5)
    hub.update_record(jo, ref, {"status": "noshow"})
    run_all_local(hub, log=quiet)
    assert hub.engine.run(other["id"])["ctx"]["missed-before"]["count"] == 0


# ------------------------------------------------- a visit a technician asked for, not held, goes back to a technician
def _follow_ups(hub, about):
    """The follow-ups (Task) about ``about``: the result, or the visit that was not held."""
    return [t for t in hub.records.search("Task", limit=None)
            if about in ((t.get("focus") or {}).get("reference"), (t.get("encounter") or {}).get("reference"))]


def _visit_asked_for_after_a_result(hub, by="liam"):
    """A low haemoglobin that ``by`` reviews with "Book a visit": the result closes, and the scheduling agent books
    the visit it asked for. Returns (the result, the visit's run)."""
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub, "MacLeod"), inputs={
        "test": "Haemoglobin", "value": "88", "unit": "g/L", "range": "120-160", "flag": "abnormal"})
    run_all_local(hub, log=quiet)
    hub.engine.decide(M(hub, by), item_for(hub, run, "review"), "book-visit", "needs an iron workup")
    run_all_local(hub, log=quiet)
    result = hub.engine.run(run["id"])["record"]
    assert hub.records.read(*result.split("/", 1))["review"] == "closed"
    (visit,) = [r for r in hub.engine.runs(limit=1000) if r["workflow_id"] == "workshop-appointment-request"
                and r["ctx"]["input"].get("because_of") == result]
    assert _status(hub, visit["record"]) == "planned" and not _follow_ups(hub, result)
    return result, hub.engine.run(visit["id"])


@pytest.mark.parametrize("status,who,how", [
    ("noshow", None, "the customer did not come"),
    ("cancelled", "customer", "the customer cancelled"),
    ("cancelled", "practice", "the organization cancelled"),   # no fee, and still an abnormal result nobody has seen to
])
def test_a_visit_a_technician_asked_for_that_is_not_held_goes_back_to_them(hub, status, who, how):
    """A technician reviews an abnormal result with "Book a visit": the result closes on the visit asked for. If that
    visit is missed, or cancelled by the customer or by the organization, the visit still closes, and a follow-up of its
    own, about the same result and naming the visit, goes to the technician who asked (by name, not to the
    technicians' group), who decides what happens now. Booked again, the new visit is asked for the same way."""
    result, vrun = _visit_asked_for_after_a_result(hub, by="liam")
    ref = vrun["record"]
    assert vrun["ctx"]["input"]["asked_by"] == "liam"  # the visit's request says who asked for it
    _at_the_visit(hub, ref, 5 if status == "noshow" else -60)
    hub.update_record(M(hub, "jo"), ref, {"status": status, **({"cancelled_by": who} if who else {})})
    run_all_local(hub, log=quiet)
    vrun = hub.engine.run(vrun["id"])
    assert vrun["status"] == "completed" and _status(hub, ref) == status  # the visit closes all the same
    assert vrun["steps"]["not-held-follow-up"]["state"] == "done"
    (call,) = _follow_ups(hub, result)
    assert call["encounter"]["reference"] == ref and call["businessStatus"]["text"] == "visit-missed"
    assert call["description"] == f"Visit not held ({how}): Follow-up on Haemoglobin result"
    assert call["requester"]["reference"] == "Practitioner/liam" and call["priority"] == "routine"
    assert hub.record_type("Task").state_label("visit-missed") == "Visit not held"
    (fu,) = hub.engine.runs(record=f"Task/{call['id']}", status="running")
    item = hub.engine.item(item_for(hub, fu, "visit-missed"))
    assert (item["assignee"], item["role"]) == ("liam", "workshop-technician") and item["due_at"]
    assert hub.engine.eligibility(M(hub, "amara"), item) == (False, "it is assigned to someone else")
    hub.engine.complete(M(hub, "liam"), item["id"], {"outcome": "book-again", "notes": "still needs the workup"})
    run_all_local(hub, log=quiet)
    assert hub.engine.run(fu["id"])["status"] == "completed"
    assert hub.records.read("Task", call["id"])["businessStatus"]["text"] == "done"
    (again,) = [r for r in hub.engine.runs(limit=1000) if r["workflow_id"] == "workshop-appointment-request"
                and r["id"] != vrun["id"] and r["ctx"]["input"].get("because_of") == result]
    assert again["ctx"]["input"]["asked_by"] == "liam"
    assert again["ctx"]["input"]["reason"] == "Follow-up on Haemoglobin result"  # what it was for, not "not held: ..."


@pytest.mark.parametrize("asked_by", [None, "jo"])
def test_a_visit_not_held_with_no_technician_named_goes_to_the_technicians_and_an_ordinary_one_to_nobody(hub, asked_by):
    """A visit booked because of a result whose request names no technician (or someone who is not a technician) still
    comes back when it is missed: to the technicians, for one of them to take. They may have the customer called, and
    choose the assistant. A visit nobody asked for in service (a form for work) starts no follow-up when it is missed."""
    pat = _pat(hub, "MacLeod")
    result = next(f"Reading/{o['id']}" for o in hub.records.search("Reading", limit=None)
                  if o["subject"]["reference"] == pat)
    jo, noor = M(hub, "jo"), M(hub, "noor")
    plain = hub.engine.start(jo, "workshop-appointment-request", record=pat, inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|amara"})
    asked = hub.engine.start(M(hub, "amara"), "workshop-appointment-request", record=pat, inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-10T11:00|amara", "because_of": result,
        **({"asked_by": asked_by} if asked_by else {})})
    for run in (plain, asked):
        ref = hub.engine.run(run["id"])["record"]
        _at_the_visit(hub, ref, 5)
        hub.update_record(jo, ref, {"status": "noshow"})
        run_all_local(hub, log=quiet)
    plain, asked = hub.engine.run(plain["id"]), hub.engine.run(asked["id"])
    assert plain["steps"]["not-held-follow-up"]["state"] == "skipped" and not _follow_ups(hub, plain["record"])
    (call,) = _follow_ups(hub, asked["record"])
    assert call["focus"]["reference"] == result
    (fu,) = hub.engine.runs(record=f"Task/{call['id']}", status="running")
    item = hub.engine.item(item_for(hub, fu, "visit-missed"))
    assert item["assignee"] is None and item["role"] == "workshop-technician" and item["due_at"]  # timed, and escalated if late
    assert hub.workflow("workshop-customer-follow-up")[0].step("visit-missed").escalate_to == "workshop-director"
    step = hub.workflow("workshop-customer-follow-up")[0].step("visit-missed")
    (need,) = hub.engine.assignments_needed(fu, step, "call-the-customer")  # the call is a named assistant's
    assert need["key"] == "workshop-customer-follow-up/call" and [m["id"] for m in need["people"]] == ["noor"]
    hub.engine.complete(M(hub, "amara"), item["id"], {"outcome": "call-the-customer", "notes": "please call"},
                        assign={"workshop-customer-follow-up/call": "noor"})
    run_all_local(hub, log=quiet)
    assert hub.records.read("Task", call["id"])["businessStatus"]["text"] == "to-call"
    assert hub.engine.item(item_for(hub, fu, "call"))["assignee"] == "noor"
    hub.engine.complete(noor, item_for(hub, fu, "call"), {"outcome": "customer-reached", "notes": "rebooked by phone"})
    run_all_local(hub, log=quiet)
    assert hub.engine.run(fu["id"])["status"] == "completed"


def test_an_urgent_visit_not_held_is_urgent_for_the_technician_who_asked(hub):
    """How soon the visit was wanted carries over: an urgent visit that is not held is the asking technician's urgent
    work, due within the hour; a visit wanted soon or routinely is ordinary work, due within a day."""
    pat = _pat(hub, "MacLeod")
    booked = hub.engine.start(M(hub, "jo"), "workshop-appointment-request", record=pat, inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|amara"})
    ref = hub.engine.run(booked["id"])["record"]
    how = hub.pack.actions["workshop.visit-not-held"]
    assert how(hub.engine, booked, None, {"visit": ref, "urgency": "urgent"}, None)["urgency"] == "urgent"
    assert how(hub.engine, booked, None, {"visit": ref, "urgency": "soon"}, None)["urgency"] == "routine"
    fu = hub.engine.start(M(hub, "amara"), "workshop-customer-follow-up", record=pat, inputs={
        "what": "Visit not held (the customer did not come): Follow-up on Voltage result", "urgency": "urgent",
        "visit": ref, "asked_by": "liam"})
    item = hub.engine.item(item_for(hub, fu, "visit-missed-now"))
    assert (item["assignee"], item["priority"]) == ("liam", "urgent")
    assert hub.workflow("workshop-customer-follow-up")[0].step("visit-missed-now").due == "1h"
    assert hub.workflow("workshop-customer-follow-up")[0].step("visit-missed").due == "1d"


def test_a_visit_a_technician_asked_for_whose_request_is_cancelled_goes_back_to_them(hub):
    """The visit's work cancelled before the visit was held (the workshop manager drops the booking's run): the visit
    is cancelled, and the technician who asked for it gets the follow-up, as for a missed visit."""
    result, vrun = _visit_asked_for_after_a_result(hub, by="liam")
    hub.engine.cancel(M(hub, "rana"), vrun["id"], "booked twice by mistake")
    assert _status(hub, vrun["record"]) == "cancelled" and hub.engine.run(vrun["id"])["status"] == "cancelled"
    (call,) = _follow_ups(hub, result)
    assert call["description"] == "Visit not held (its request was cancelled): Follow-up on Haemoglobin result"
    assert "booked twice by mistake" in call["note"][0]["text"]
    (fu,) = hub.engine.runs(record=f"Task/{call['id']}", status="running")
    assert hub.engine.item(item_for(hub, fu, "visit-missed"))["assignee"] == "liam"


def test_a_visit_booked_on_the_calendar_starts_its_workflow_booked(hub):
    jo = M(hub, "jo")
    pat = _pat(hub, "MacLeod")
    visit = hub.create_record(jo, "Visit", {
        "status": "planned", "subject": {"reference": pat}, "plannedStartDate": "2027-03-10T09:00",
        "plannedEndDate": "2027-03-10T09:15", "participant": [{"individual": {"reference": "Practitioner/liam"}}],
        "serviceType": [{"concept": {"text": "forms"}}]})
    ref = f"Visit/{visit['id']}"
    (run,) = hub.engine.runs(record=ref)
    assert run["workflow_id"] == "workshop-appointment-request" and run["subject"] == pat
    assert run["ctx"]["input"]["kind"] == "forms"  # the start form is what the record says
    assert run["steps"]["screen"]["state"] == "skipped" and run["steps"]["checked-in"]["state"] == "waiting"
    hub.update_record(jo, ref, {"status": "cancelled"})
    run = hub.engine.run(run["id"])
    assert run["status"] == "completed" and _status(hub, ref) == "cancelled"
    # a visit filed after the fact (finished) starts nothing
    imported = {"id": "import:test", "kind": "automation", "name": "History import", "status": "active"}
    done = hub.create_record(imported, "Visit", {
        "status": "finished", "subject": {"reference": pat}, "plannedStartDate": "2026-01-10T09:00"})
    assert not hub.engine.runs(record=f"Visit/{done['id']}")


def test_the_run_page_and_the_visit_show_the_one_item_and_where_it_is(hub):
    """The run page opens on its one item: its key, its title, the step it is at and whose it is, and the visit in
    its state. The visit's page shows its state and the hand-off (who holds the work); the board shows the visit."""
    from nova.web.server import App
    jo, amara, app = M(hub, "jo"), M(hub, "amara"), App(hub, dev=False)
    pat = _pat(hub, "MacLeod")
    run = hub.engine.start(jo, "workshop-appointment-request", record=pat, inputs={"reason": "a form for work",
                                                                          "kind": "forms"})
    run = hub.engine.run(run["id"])
    ref = run["record"]
    req = lambda path: {"me": amara, "query": {}, "path": path}
    app._local.me = amara  # who reads, as the server sets it per request
    from nova.web.server import Redirect
    with pytest.raises(Redirect) as went:  # the run's page is the record's: there its work is worked on
        app.page_run(req(f"/runs/{run['id']}"), run["id"])
    assert went.value.to == f"{app.record_href(ref)}?tab=work#work-{run['item']}"
    step = hub.workflow("workshop-appointment-request")[0].step(hub.engine.item(run["item"])["step_id"])
    visit = app.page_record(req(f"/records/{ref}"), *ref.split("/", 1))
    strip = visit.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert "Requested" in strip and f"<b>{step.title}</b>" in strip  # where it is now, in words, under the title in the strip
    assert "waiting for someone in" in strip or "with " in strip or "Waiting for" in strip  # who holds it
    assert 'href="/runs/' not in visit
    board = app.page_board(req("/board"))
    assert f'#work-{run["item"]}' in board


def _to_the_visit(hub, by):
    """A visit asked for, booked, checked in and started, its run at the technician's "end the visit"."""
    jo = M(hub, "jo")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"), inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|amara"})
    ref = hub.engine.run(run["id"])["record"]
    _at_the_visit(hub, ref, -10)
    hub.update_record(jo, ref, {"status": "arrived"})
    hub.update_record(by, ref, {"status": "in-progress"})
    return run, ref


def test_the_customer_stepping_out_is_a_side_move_named_as_an_action(hub):
    """A visit in progress offers the pause as a secondary button named for what happened, never as the main one;
    back from it, the visit is in progress again."""
    from nova.web.server import App
    amara = M(hub, "amara")
    run, ref = _to_the_visit(hub, amara)
    page = lambda: App(hub, dev=False).page_record({"me": amara, "query": {}, "path": "/records/" + ref},
                                                   *ref.split("/", 1))
    side = page().split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert re.search(r'<button class="secondary"[^>]*>Customer stepped out</button>', side)
    assert 'class="primary"' not in side
    hub.update_record(amara, ref, {"status": "onleave"})
    side = page().split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    # back from it, the visit's work waits again: the move asks who does it, so it opens its screen
    assert ">Customer is back…</a>" in side and 'class="primary"' not in side
    hub.update_record(amara, ref, {"status": "in-progress"})


def test_only_its_workflow_moves_the_visit_and_a_person_only_through_a_move_it_waits_on(hub):
    """A type that names its workflow lets that workflow alone move its state: a person's move goes through only when
    the open step waits on it (a wait's until, a step's moves), never another workflow's run, never a move the work
    has gone past. The record's move and the run's step are one transaction."""
    from nova.hub import Invalid
    amara = M(hub, "amara")
    run, ref = _to_the_visit(hub, amara)
    hub.update_record(amara, ref, {"status": "onleave"})  # the end step lists it: the technician steps out
    hub.update_record(amara, ref, {"status": "in-progress"})
    hub.engine.complete(amara, item_for(hub, run, "end"), {"transcript": TRANSCRIPT, "visit_type": "minor",
                                                           "minutes": 10})
    with pytest.raises(Invalid, match="does not move from note being drafted"):  # the visit has ended: being documented
        hub.update_record(amara, ref, {"status": "onleave"})
    # the page offers no move its workflow is not waiting for
    from nova.web.server import App
    app = App(hub, dev=False)
    app._local.me = amara
    page = app.page_record({"me": amara, "query": {}, "path": "/records/" + ref}, *ref.split("/", 1))
    assert 'name="to" value="onleave"' not in page
    # nor does another workflow's run, whoever runs it
    other = hub.engine.start(M(hub, "jo"), "workshop-appointment-request", record=_pat(hub, "MacLeod"),
                             inputs={"reason": "another thing"})
    with pytest.raises(Invalid, match="does not move from note being drafted"):
        hub.update_record(amara, ref, {"status": "onleave"}, run_id=other["id"])
    assert _status(hub, ref) == "drafting"


def test_a_move_its_workflow_waits_on_and_the_step_it_takes_are_one_transaction(hub, monkeypatch):
    jo = M(hub, "jo")
    run = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"), inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T11:00|amara"})
    ref = hub.engine.run(run["id"])["record"]
    _at_the_visit(hub, ref)
    real = hub.engine._advance

    def broken(run_id, cause):
        raise RuntimeError("the database went away")
    monkeypatch.setattr(hub.engine, "_advance", broken)
    with pytest.raises(RuntimeError):
        hub.update_record(jo, ref, {"status": "arrived"})
    # neither happened: the visit is still booked and the run still waits for the check-in
    assert _status(hub, ref) == "planned"
    assert hub.engine.run(run["id"])["steps"]["checked-in"]["state"] == "waiting"
    monkeypatch.setattr(hub.engine, "_advance", real)
    hub.update_record(jo, ref, {"status": "arrived"})
    assert _status(hub, ref) == "arrived" and hub.engine.run(run["id"])["steps"]["checked-in"]["state"] == "done"


def test_the_note_names_who_wrote_it_and_who_signed_it_with_what_the_signature_means(hub):
    """A note one technician wrote and another reviewed and signed: the writer is its author (and saw the customer),
    the signer its legal attester, with the reviewer's meaning, never the reviewer as author."""
    amara, liam = M(hub, "amara"), M(hub, "liam")
    run, ref = _to_the_visit(hub, amara)
    hub.engine.complete(amara, item_for(hub, run, "end"), {"transcript": TRANSCRIPT, "visit_type": "minor",
                                                           "minutes": 10})
    run_all_local(hub, log=quiet)
    item = item_for(hub, run, "edit")
    draft = hub.engine.context(amara, item)["draft"]
    fields = {k: draft.get(k) or "x" for k in ("subjective", "assessment", "plan")}
    hub.engine.complete(amara, item, {**fields, "fault_codes": ["V68"]})
    hub.engine.decide(liam, item_for(hub, run, "sign"), "sign", "")
    run_all_local(hub, log=quiet)
    (note,) = [c for c in hub.records.search("Composition", limit=None)
               if (c.get("encounter") or {}).get("reference") == ref]
    assert note["author"] == [{"reference": "Practitioner/amara"}]
    (att,) = note["attester"]
    assert att["party"]["reference"] == "Practitioner/liam"
    assert att["mode"]["coding"][0]["code"] == "legal" and att["mode"]["text"] == "I reviewed this note and it is accurate"
    visit = hub.records.read(*ref.split("/", 1))
    assert visit["participant"][0]["individual"]["reference"] == "Practitioner/amara"


def test_the_record_page_says_who_holds_it_what_is_next_and_when_it_is_due_even_when_a_step_stopped(hub, monkeypatch):
    from nova import engine
    from nova.web.server import App
    amara, jo = M(hub, "amara"), M(hub, "jo")
    run, ref = _to_the_visit(hub, amara)
    app = App(hub, dev=False)
    app._local.me = amara  # the service steps are the service team's to see
    pat = hub.engine.run(run["id"])["subject"]
    req = {"me": amara, "query": {"tab": "work"}, "path": f"/records/{ref}"}
    panel = app.work_rows(req, amara, ref, [hub.engine.run(run["id"])])  # its Work tab
    assert "End the visit" in panel and "is told" in panel  # who, and who hears when it is late
    assert "Due" in panel or "due within" in panel
    assert ">Next:<" in panel  # what comes after it
    now = app.waiting_now(amara, pat)  # and on the customer's page: the step, who has it, and when it is due
    assert "End the visit" in now and "Your turn" in now and "Due" in now
    # a step that stopped keeps saying who is fixing it, and why it stopped
    other = hub.engine.start(jo, "workshop-appointment-request", record=_pat(hub, "MacLeod"), inputs={
        "reason": "a form for work", "kind": "forms", "slot": "2027-03-09T14:00|amara"})
    vref = hub.engine.run(other["id"])["record"]

    def down(*a, **k):
        raise RuntimeError("the portal is down")
    monkeypatch.setitem(engine.CORE_ACTIONS, "message.send", down)
    _at_the_visit(hub, vref, 5)
    hub.update_record(jo, vref, {"status": "noshow"})
    assert hub.engine.run(other["id"])["steps"]["tell-missed"]["state"] == "failed"
    app._local.me = amara
    panel = app.waiting_now(amara, hub.engine.run(other["id"])["subject"])
    row = next(r for r in panel.split("<tr") if "Stopped" in r)
    assert "Being fixed by" in row and "the portal is down" in row
    assert "tell-missed" not in panel  # step titles, never step ids


def _to_the_note(hub, amara, **more):
    """A visit seen and ended, its draft note edited, waiting for the technician's signature."""
    run, ref = _to_the_visit(hub, amara)
    hub.engine.complete(amara, item_for(hub, run, "end"), {"transcript": TRANSCRIPT, "visit_type": "minor",
                                                           "minutes": 10})
    run_all_local(hub, log=quiet)
    item = item_for(hub, run, "edit")
    draft = hub.engine.context(amara, item)["draft"]
    fields = {k: draft.get(k) or "x" for k in ("subjective", "assessment", "plan")}
    hub.engine.complete(amara, item, {**fields, "fault_codes": ["V68"], **more})
    return run, ref


def test_the_front_desk_sees_where_a_visit_is_on_the_chart_but_not_the_service_step(hub):
    """On the customer's chart the front desk sees each visit's work with the visit's state, who holds it and when it
    is due, so they can answer "where is it"; the step itself (editing the service note) is a step they may not see:
    neither its title nor what it needs access to. The technician sees the step."""
    from nova.web.server import App
    amara, jo = M(hub, "amara"), M(hub, "jo")
    run, ref = _to_the_visit(hub, amara)
    hub.engine.complete(amara, item_for(hub, run, "end"), {"transcript": TRANSCRIPT, "visit_type": "minor",
                                                           "minutes": 10})
    run_all_local(hub, log=quiet)
    assert hub.engine.run(run["id"])["steps"]["edit"]["state"] == "active"
    pat = hub.engine.run(run["id"])["subject"]
    app = App(hub, dev=False)
    chart = app.page_record({"me": jo, "query": {}, "path": "/records/" + pat}, *pat.split("/", 1))
    rows = chart.split('id="waiting-now"', 1)[1].split("</section>", 1)[0].split("<tr")
    now = next(r for r in rows if hub.key_of(ref) in r)
    assert "A step you may not see" in now and "Edit the note" not in chart and "needs access to" not in chart
    assert "Technician" in now  # who holds it (the role, until someone takes it)
    assert "Due" in now or "Overdue" in now
    assert ">Note being edited<" in chart  # the visit's state, in its row of the customer's visits
    mine = app.page_record({"me": amara, "query": {}, "path": "/records/" + pat}, *pat.split("/", 1))
    assert "Edit the note" in mine


@pytest.mark.parametrize("then,ends", [("i-wrote-it-on-the-visit", "finished"), ("no-note-needed", "undocumented")])
def test_a_discarded_note_leaves_the_visit_completed_without_a_note_flagged_for_the_technician(hub, then, ends):
    """Discarding the draft never leaves the visit in progress, and never plain Completed: it is Completed: no note,
    and the technician has a task to write it (on their work, due); no note is filed from the draft, nothing is
    billed. Once they have written it, the visit is completed; one that needs none stays Completed: no note."""
    from nova.web.server import App
    amara = M(hub, "amara")
    run, ref = _to_the_note(hub, amara)
    hub.engine.decide(amara, item_for(hub, run, "sign"), "discard", "wrong customer's transcript")
    run_all_local(hub, log=quiet)
    run = hub.engine.run(run["id"])
    assert _status(hub, ref) == "undocumented" and run["status"] == "running"
    assert hub.record_type("Visit").state_label("undocumented") == "Completed: no note"
    assert run["steps"]["file-note"]["state"] == "skipped" and run["steps"]["bill"]["state"] == "skipped"
    assert not [k for k in hub.engine.children_of(ref) if k["ref"].startswith("ChargeItem/")]  # nothing billed
    assert not [c for c in hub.records.search("Composition", limit=None)
                if (c.get("encounter") or {}).get("reference") == ref]
    told = hub.db.items.find({"run_id": run["id"], "kind": "notice", "assignee": "amara"})
    assert any("has no note" in n["title"] for n in told)
    task = hub.engine.item(item_for(hub, run, "write-note"))
    assert task["assignee"] == "amara" and task.get("due_at")
    page = App(hub, dev=False).page_record({"me": amara, "query": {}, "path": "/records/" + ref}, *ref.split("/", 1))
    assert "Completed: no note" in page and "Write the note for this visit" in page
    hub.engine.complete(amara, task["id"], {"outcome": then, "why": "" if ends == "finished" else "another customer's"})
    run_all_local(hub, log=quiet)
    assert _status(hub, ref) == ends and hub.engine.run(run["id"])["status"] == "completed"


def test_referrals_written_in_the_note_are_records_of_their_own_walked_by_the_referral_workflow(hub):
    """Each referral the signed note asks for is a sub-record of the visit: a referral about the same customer,
    linked to the visit, with the referral workflow's own run (caused by the visit's run on the track). The visit
    does not wait for them; the visit's page lists them with their state and who holds them, each links back."""
    amara = M(hub, "amara")
    run, ref = _to_the_note(hub, amara, referrals="Cardiology\nDermatology")
    hub.engine.decide(amara, item_for(hub, run, "sign"), "sign", "")
    run_all_local(hub, log=quiet)
    run = hub.engine.run(run["id"])
    pat = run["subject"]
    kids = [k for k in hub.engine.children_of(ref) if k["ref"].startswith("ServiceRequest/")]  # its charge apart
    assert [k["ref"].split("/")[0] for k in kids] == ["ServiceRequest", "ServiceRequest"]
    for kid in kids:
        sr = hub.records.read(*kid["ref"].split("/", 1))
        assert sr["subject"]["reference"] == pat and sr["encounter"]["reference"] == ref
        assert sr["status"] == "draft" and sr["reasonCode"][0]["text"]
        assert sr["stage"] == "finalizing"  # its letter drafted, for the technician to finalize
        child = kid["run"]
        assert child["workflow_id"] == "workshop-referral" and child["record"] == kid["ref"] and child["subject"] == pat
        assert child["ctx"]["run"]["parent"] == run["id"]
        made = hub.db.events.find_one({"action": "record.child", "data.child": kid["ref"]})
        assert made["subject"] == ref and made["run_id"] == run["id"]
        root = hub.db.events.find_one({"seq": child["root_event"]})
        assert root["cause"] == made["seq"]  # the child's run is caused by the parent's step on the track
        assert hub.engine.parent_record(kid["ref"]) == ref
    assert {hub.records.read(*k["ref"].split("/", 1))["code"]["text"] for k in kids} == {"Cardiology", "Dermatology"}
    assert run["status"] == "completed" or run["steps"]["refer"]["state"] == "done"
    from nova.web.server import App
    app = App(hub, dev=False)
    page = app.page_record({"me": amara, "query": {}, "path": "/records/" + ref}, *ref.split("/", 1))
    # in the page's content, before its tabs: what was started from the visit, and where each one is
    started = page.index("Started from this visit")
    assert started < page.index('<nav class="tabs"') and f'/referrals/{kids[0]["ref"].split("/")[1]}"' in page[started:] and "Letter to finalize" in page
    from nova.visibility import Viewer
    viewer = Viewer(hub, amara)
    stuck, rank = app._child_work({**kids[0]["run"], "steps": {"draft": {"state": "failed"}}}, viewer)
    assert "Stuck: " in stuck and "failed" in stuck and rank[0] == 0  # stuck ones first
    assert app._child_work({**kids[0]["run"], "status": "completed"}, viewer)[0].endswith("Done</span>")
    assert "Stopped" in app._child_work({**kids[0]["run"], "status": "cancelled"}, viewer)[0]
    live, rank = app._child_work(kids[1]["run"], viewer)
    assert ("Due in" in live or "Overdue" in live) and rank[0] in (1, 2)
    back = app.page_record({"me": amara, "query": {}, "path": "/records/" + kids[0]["ref"]},
                           *kids[0]["ref"].split("/", 1))
    assert "Made for" in back and ref.split("/", 1)[1] in back
    chart = app.page_record({"me": amara, "query": {}, "path": "/records/" + pat}, *pat.split("/", 1))
    assert all(f'/referrals/{k["ref"].split("/")[1]}"' in chart for k in kids)  # referrals are parts of the customer


def test_parts_orders_and_meter_orders_written_in_the_note_are_sub_records_of_the_visit(hub):
    """The note starts parts orders and meter orders as well as referrals: each is a sub-record of the visit, about the
    same customer, linked to it. A parts order is written (draft) for the technician to issue on its own page (the
    note's signature never issues one) and starts no reorder; a reading ordered in the signed note is sent."""
    amara = M(hub, "amara")
    run, ref = _to_the_note(hub, amara, parts_orders="Drive belt 500 mm: one to fit now and two spare",
                            meter_orders="CBC\nHumidity")
    hub.engine.decide(amara, item_for(hub, run, "sign"), "sign", "")
    run_all_local(hub, log=quiet)
    run = hub.engine.run(run["id"])
    kids = hub.engine.children_of(ref)
    by_type = {}
    for k in kids:
        by_type.setdefault(k["ref"].split("/")[0], []).append(k)
    (rx,) = by_type["PartsOrder"]
    med = hub.records.read(*rx["ref"].split("/", 1))
    assert med["status"] == "draft" and med["intent"] == "order" and rx["run"] is None
    assert med["medicationCodeableConcept"]["text"].startswith("Drive belt")
    assert med["subject"]["reference"] == run["subject"] and med["encounter"]["reference"] == ref
    assert med["requester"]["reference"] == "Practitioner/amara"
    meters = [hub.records.read(*k["ref"].split("/", 1)) for k in by_type["ServiceRequest"]]
    assert sorted(x["code"]["text"] for x in meters) == ["CBC", "Humidity"]
    assert all(x["status"] == "active" and x["category"][0]["text"] == "reading-test" for x in meters)
    assert all(k["run"] is None for k in by_type["ServiceRequest"])  # a meter order is not walked as a referral
    assert hub.engine.parent_record(rx["ref"]) == ref


def test_a_visit_marked_entered_in_error_stops_its_run_on_the_track(hub):
    """Entered in error is open to whoever may write the visit, from any state, outside the workflow: its open run
    stops with it (its work cancelled), and the track says who stopped it and why."""
    jo = M(hub, "jo")
    run, ref = _to_the_visit(hub, M(hub, "amara"))
    hub.update_record(jo, ref, {"status": "entered-in-error"})
    after = hub.engine.run(run["id"])
    assert after["status"] == "cancelled" and _status(hub, ref) == "entered-in-error"
    assert not [i for i in _items(hub, after) if i["status"] in ("open", "claimed", "held", "waiting")]
    (stop,) = hub.db.events.find({"action": "run.stopped", "run_id": run["id"]})
    assert stop["actor"] == "jo" and "entered in error" in stop["data"]["reason"]
    moved = hub.db.events.find_one({"seq": stop["cause"]})
    assert moved["action"] == "record.transitioned" and moved["data"]["to"] == "entered-in-error"


# ------------------------------------------------------------------------------------ visit: part of its customer
def test_a_visit_is_part_of_its_customer(hub):
    """A visit is a part of its customer (``part_of = "subject"``): reached through their chart (Customer > Visits >
    Visit, the sidebar lit on the customers), listed once in the chart's Visits section, never moved to another
    customer, and with no Create of its own; its note, a part of the visit, is reached through both."""
    import re as _re
    from nova.hub import Invalid
    from nova.web.server import App
    amara = M(hub, "amara")
    run, ref = _to_the_note(hub, amara)
    hub.engine.decide(amara, item_for(hub, run, "sign"), "sign", "")
    run_all_local(hub, log=quiet)
    pat = hub.engine.run(run["id"])["subject"]
    app = App(hub, dev=False)
    req = lambda path: {"me": amara, "query": {}, "path": path}
    page = app.page_record(req("/records/" + ref), *ref.split("/", 1))
    crumbs = _re.findall(r">([^<>]+)</a>", page.split('class="crumbs"', 1)[1].split("</nav>", 1)[0])
    assert crumbs == ["Visits", hub.key_of(ref)] and f'<a class="rl-name" href="{app.record_href(pat)}">' in page   # whose it is: in the line
    side = page.split('<aside class="side"', 1)[1].split("</nav>", 1)[0]
    lit = _re.findall(r'<a class="nav on" href="([^"]+)"', side)
    assert lit == [f"/{hub.pack.subject['path']}"], lit
    chart = app.page_subject(req(app.record_href(pat)), "customers", pat.split("/", 1)[1])
    assert chart.count('id="part-Visit"') == 1 and 'id="link-Visit"' not in chart
    assert ref.split("/", 1)[1] in chart.split('id="part-Visit"', 1)[1]
    (note,) = [c for c in hub.records.search("Composition", limit=None)
               if (c.get("encounter") or {}).get("reference") == ref]
    npage = app.page_record(req(f"/records/Composition/{note['id']}"), "Composition", note["id"])
    ncrumbs = _re.findall(r">([^<>]+)</a>", npage.split('class="crumbs"', 1)[1].split("</nav>", 1)[0])
    assert ncrumbs == ["Visits", hub.key_of(ref), "Notes", hub.key_of(f"Composition/{note['id']}")]
    nside = npage.split('<aside class="side"', 1)[1].split("</nav>", 1)[0]
    assert _re.findall(r'<a class="nav on" href="([^"]+)"', nside) == [f"/{hub.pack.subject['path']}"]
    other = _pat(hub, "Rahimi")
    with pytest.raises(Invalid, match="stays part of"):
        hub.update_record(amara, ref, {"subject": {"reference": other}})
    listing = app.page_records(req("/records/Visit"), "Visit")
    assert '/records/Visit/new"' not in listing and "part of a customer" in listing
    home = app.page_record_types(req("/records"))
    assert 'href="/records/Visit"' not in home
