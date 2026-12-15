"""Fairhaven Repair Workshop's test data: fictional customers and some work in progress, written for this organization's own
members (Jo at the front desk, Amara, the meter feed...) so every inbox has something in it. The workshop module's own code
(actions, guards, stand-ins, summaries, the signing text of a parts order) is the module's; this is one organization's."""

from __future__ import annotations

from datetime import datetime, timedelta

from . import dms

scripts = None  # the overlay's scripts, set by ``build`` (the code below names them as an overlay script does)


def _rx_signed(hub) -> str:
    """What a technician signs to issue a parts order written by hand: the workshop code's own text (scripts/workshop.py)."""
    return scripts.workshop.RX_SIGNED


# ----- test data
FAULT_CODES = "https://fairhaven.example/codes/fault"
SERVICE_STATUS = "http://terminology.hl7.org/CodeSystem/condition-service"
HAZARD_STATUS = "http://terminology.hl7.org/CodeSystem/allergyintolerance-service"
INTERPRETATION = "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation"


def _cc(code: str, system: str, text: str | None = None) -> dict:
    return {"coding": [{"system": system, "code": code}], "text": text or code}


def _customer_rec(given, family, born, gender, *, card=None, phone=None, street="", postal="", contact=None, gp=None):
    rec = {"name": [{"given": [given], "family": family}], "birthDate": born, "gender": gender,
           "address": [{"use": "home", "line": [street] if street else [], "city": "Halifax", "state": "NS",
                        "postalCode": postal, "country": "CA"}]}
    if card:
        rec["identifier"] = [{"system": "https://novascotia.ca/customer-card", "value": card}]
    if phone:
        rec["telecom"] = [{"system": "phone", "value": phone}]
    if contact:
        name, rel, tel = contact
        rec["contact"] = [{"relationship": [{"text": rel}], "name": {"text": name},
                           "telecom": [{"system": "phone", "value": tel}]}]
    if gp:
        rec["generalPractitioner"] = [{"reference": f"Practitioner/{gp}"}]
    return rec


def _order(subj, text, dosage, qty, unit, repeats, days, authored, gp="amara"):
    return {"status": "active", "intent": "order", "subject": subj, "authoredOn": authored,
            "medicationCodeableConcept": {"text": text},
            "dosageInstruction": [{"text": dosage}],
            "dispenseRequest": {"quantity": {"value": qty, "unit": unit}, "numberOfRepeatsAllowed": repeats,
                                "expectedSupplyDuration": {"value": days, "unit": "days"}},
            "requester": {"reference": f"Practitioner/{gp}"}}


def build(hub, overlay: str, *, demo_flag: bool = False):
    """The workshop organization installed (no demo), then document control's test data and fictional customers with some
    work in progress, so every inbox has something in it."""
    global scripts
    if demo_flag:  # only the tests of the demo's own behaviour (removed with it): the hub as ``install(demo=True)`` makes it
        hub.install(overlay, demo=True)
        return
    hub.install(overlay)
    scripts = hub.pack.scripts
    if any(m.id == "dms" for m in hub.pack.modules):
        dms.build(hub)
    work(hub)


def work(hub):
    """The customers and the work in progress, on a hub that is installed."""
    jo, amara, portal, meter = (hub.member(m) for m in ("jo", "amara", "portal", "meter-feed"))
    rx_signed = _rx_signed(hub)
    now = hub.engine.now().replace(second=0, microsecond=0)  # the organization's wall time, as its calendar keeps it
    today = now.date()

    def ago(days):
        return (today - timedelta(days=days)).isoformat()

    # A customer who asked that her confidential care be kept from everyone but her own technician (a consent
    # directive, PIPEDA): the rest of the organization sees that something is withheld at her request, never what.
    rana, liam = hub.member("rana"), hub.member("liam")
    nadia = hub.create_record(jo, "Customer", _customer_rec(
        "Nadia", "Rahimi", "1979-05-08", "female", card="4444 222 111", phone="902-555-0166",
        street="88 Quinpool Road", postal="B3L 1A2", gp="liam"))
    nref = {"reference": f"Customer/{nadia['id']}"}
    hub.create_record(liam, "Fault", {
        "subject": nref, "currentStatus": _cc("active", SERVICE_STATUS),
        "verificationStatus": _cc("confirmed", "http://terminology.hl7.org/CodeSystem/condition-ver-status"),
        "category": [{"text": "problem-list-item"}], "code": _cc("311", FAULT_CODES, "Intermittent power loss"),
        "onsetDateTime": ago(400), "recordedDate": ago(400), "recorder": {"reference": "Practitioner/liam"}})
    rx = hub.create_record(liam, "PartsOrder", {**_order(nref, "Bearing set 50 mm", "1 piece per service",
                                                                30, "piece", 2, 30, ago(60)), "status": "draft"})
    hub.sign_record(liam, f"PartsOrder/{rx['id']}", rx_signed)
    hub.create_record(rana, "Consent", {
        "customer": nref, "status": "active", "received": ago(30),
        "request": "Only Liam should see my confidential care. Not the front desk, not other staff.",
        "withhold_classes": ["workshop-service"], "allow_members": [{"reference": "Practitioner/liam"}],
        "told": "Other staff, and the organization's agents, will see that information is withheld but not what it is. "
                "In an emergency a technician or assistant may open it; each time is reviewed by the privacy officer."})

    # An established customer with a history: an hazard, an active problem, active parts, results.
    ellen = hub.create_record(jo, "Customer", _customer_rec(
        "Ellen", "MacLeod", "1958-03-14", "female", card="1234 567 890", phone="902-555-0142",
        street="12 Inglis Street", postal="B3H 1K1", contact=("Fiona MacLeod", "Daughter", "902-555-0100"),
        gp="amara"))
    ref = f"Customer/{ellen['id']}"
    subj = {"reference": ref}
    # the history's history came from the organization's old system: imported as it was, in the states it had reached
    imported = {"id": "import:fairhaven", "kind": "automation", "name": "History import", "status": "active"}
    for order in (_order(subj, "Gasket kit 5 mm", "1 piece per service", 90, "piece", 3, 90, ago(170)),
                  _order(subj, "Seal kit 20 mm", "1 piece per service, fitted last", 90, "piece", 3,
                         90, ago(170))):
        rx = hub.create_record(amara, "PartsOrder", {**order, "status": "draft"})  # written, then signed
        hub.sign_record(amara, f"PartsOrder/{rx['id']}", rx_signed)  # issued by its orderer's signature
    hub.create_record(amara, "Hazard", {
        "customer": subj, "currentStatus": _cc("active", HAZARD_STATUS),
        "verificationStatus": _cc("confirmed", "http://terminology.hl7.org/CodeSystem/allergyintolerance-verification"),
        "type": "hazard", "category": ["part"], "criticality": "high", "code": {"text": "Solvent X"},
        "reaction": [{"manifestation": [{"text": "Skin rash"}], "severity": "moderate"}],
        "recordedDate": ago(3000), "recorder": {"reference": "Practitioner/amara"}})
    hub.create_record(amara, "Fault", {
        "subject": subj, "currentStatus": _cc("active", SERVICE_STATUS),
        "verificationStatus": _cc("confirmed", "http://terminology.hl7.org/CodeSystem/condition-ver-status"),
        "category": [{"text": "problem-list-item"}], "code": _cc("401", FAULT_CODES, "Worn drive belt"),
        "onsetDateTime": "2016-05-10", "recordedDate": "2016-05-10", "recorder": {"reference": "Practitioner/amara"}})
    hub.create_record(amara, "Calibration", {
        "status": "completed", "customer": subj, "vaccineCode": {"text": "Seasonal gauge calibration"},
        "occurrenceDateTime": ago(40), "primarySource": True, "performer": [{"actor": {"reference": "Practitioner/amara"}}]})
    hub.create_record(imported, "Reading", {  # from the old history: reviewed there long ago
        "status": "final", "review": "closed", "category": [{"text": "meter"}], "subject": subj,
        "code": {"text": "Humidity"},
        "effectiveDateTime": ago(200), "valueQuantity": {"value": 5.9, "unit": "%"},
        "referenceRange": [{"low": {"value": 4.0, "unit": "%"}, "high": {"value": 6.0, "unit": "%"}, "text": "4.0-6.0 %"}],
        "interpretation": [{**_cc("N", INTERPRETATION), "text": "normal"}]})
    hub.create_record(imported, "Visit", {
        "status": "finished", "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB",
                                        "display": "ambulatory"},
        "subject": subj, "plannedStartDate": ago(170) + "T10:00", "plannedEndDate": ago(170) + "T10:30",
        "period": {"start": ago(170) + "T10:00", "end": ago(170) + "T10:30"},
        "type": [{"text": "complete"}], "participant": [{"individual": {"reference": "Practitioner/amara"}}],
        "reasonCode": [_cc("401", FAULT_CODES, "401")], "length": {"value": 30, "unit": "min"}})

    # Ellen's supplier asks for a reorder; a reading arrives (abnormal, awaiting the technician's review).
    hub.engine.start(portal, "workshop-parts-reorder", record=ref,
                     inputs={"part": "Gasket kit 5 mm", "supplier": "Spring Garden Supplier, fax 902-555-0177"})
    obs = hub.create_record(meter, "Reading", {
        "status": "registered", "category": [{"text": "meter"}], "subject": subj, "code": {"text": "Humidity"},
        "effectiveDateTime": today.isoformat(), "valueQuantity": {"value": 6.6, "unit": "%"},
        "referenceRange": [{"low": {"value": 4.0, "unit": "%"}, "high": {"value": 6.0, "unit": "%"}, "text": "4.0-6.0 %"}],
        "interpretation": [{**_cc("H", INTERPRETATION), "text": "abnormal"}]})
    obs = hub.update_record(meter, f"Reading/{obs['id']}", {"status": "preliminary"})  # the meter's first report
    hub.engine.emit(meter, "meter.reading", record=ref,
                    data={"test": "Humidity", "value": "6.6", "unit": "%", "range": "4.0-6.0", "flag": "abnormal",
                          "observation": f"Reading/{obs['id']}"})

    # A new customer registers on the portal, with paperwork that is not quite complete (no emergency contact yet).
    omar = hub.create_record(portal, "Customer", _customer_rec("Omar", "Haddad", "1990-07-02", "male",
                                                             card="9876 543 210", phone="902-555-0199",
                                                             street="301 Robie Street", postal="B3L 3B9"))
    hub.create_record(portal, "QuestionnaireResponse", {  # his registration: filing it starts the intake
        "status": "completed", "subject": {"reference": f"Customer/{omar['id']}"}, "authored": today.isoformat(),
        "questionnaire": "registration", "registration": "received",
        "item": [{"linkId": "parts", "answer": [{"valueString": "none"}]},
                 {"linkId": "hazards", "answer": [{"valueString": "none"}]},
                 {"linkId": "current-technician", "answer": [{"valueString": "none"}]},
                 {"linkId": "urgent-concern", "answer": [{"valueString": "no"}]},
                 {"linkId": "privacy-consent", "answer": [{"valueBoolean": True}]}]})

    # A visit just ended with Amara.
    priya = hub.create_record(jo, "Customer", _customer_rec(
        "Priya", "Nair", "1984-11-20", "female", card="5555 123 456", phone="902-555-0123",
        street="45 Spring Garden Road", postal="B3J 1E7", contact=("Arjun Nair", "Spouse", "902-555-0124"),
        gp="amara"))
    # she was booked, checked in and seen, on the visit's own page; its workflow waited on each, and now the technician
    # ends the visit with the transcript, for the note to be drafted, edited and signed before the visit is completed
    visit = _book(hub, jo, priya, "amara", now - timedelta(minutes=15), "Noisy fan")
    for st in ("arrived", "in-progress"):
        hub.update_record(amara, f"Visit/{visit['id']}", {"status": st})
    run = hub.db.runs.find_one({"record": f"Visit/{visit['id']}", "status": "running"})
    end = hub.db.items.find_one({"run_id": run["id"], "step_id": "end", "status": {"$in": ["open", "claimed"]}})
    hub.engine.complete(amara, end["id"], {
        "visit_type": "minor", "minutes": 15,
        "start": (now - timedelta(minutes=15)).isoformat(timespec="minutes"),
        "end": now.isoformat(timespec="minutes"),
        "transcript": "\n".join([
            "Customer: Noisy fan for four days, no overheating, otherwise running fine.",
            "Customer: No rattle. A neighbour had the same fan replaced last week.",
            "Exam: Temp 37.1. Fan bearing mildly worn, no oil leak. No loose mounts.",
            "Assessment: Worn fan bearing.",
            "Plan: Clean, lubricate, keep running. No replacement parts.",
            "Follow-up: if not better in a week or if it overheats."])})

    # The calendar for the next working days: booked visits with both technicians, and one cancelled.
    hours = (hub.pack.calendar or {}).get("hours", {}) if hub.pack else {}
    days, day = [], today
    while len(days) < 3 and hours:
        day += timedelta(days=1)
        if day.strftime("%a").lower()[:3] in hours:
            days.append(day)
    if days:
        def at(d, hm):
            return datetime.combine(d, datetime.strptime(hm, "%H:%M").time())
        for d, hm, who, customer, reason, kind in (
                (0, "09:00", "amara", ellen, "Pressure gauge review", "follow-up"),
                (0, "09:30", "liam", omar, "New customer visit", "check-up"),
                (0, "10:30", "amara", priya, "Follow-up: noisy fan", "follow-up"),
                (0, "11:00", "liam", ellen, "Filter swap", "calibration"),
                (1, "09:15", "amara", omar, "Cracked casing", "new-concern"),
                (1, "14:00", "liam", priya, "Travel spares", "calibration"),
                (2, "10:00", "amara", ellen, "Parts review", "parts-reorder")):
            _book(hub, jo, customer, who, at(days[min(d, len(days) - 1)], hm), reason, kind=kind)
        # Amara squeezes Priya in over Ellen's visit: she called with a worsening rattle and overheating
        hub.create_record(amara, "Visit", {
            "status": "planned", "class": AMBULATORY, "subject": {"reference": f"Customer/{priya['id']}"},
            "plannedStartDate": at(days[0], "09:00").isoformat(timespec="minutes"),
            "plannedEndDate": at(days[0], "09:15").isoformat(timespec="minutes"),
            "participant": [{"individual": {"reference": "Practitioner/amara"}}],
            "serviceType": [{"concept": {"text": "new-concern"}}], "reasonCode": [{"text": "Rattle and overheating"}]},
            overbook="worse since the fan visit, overheating overnight: seen before the weekend")
        off = _book(hub, jo, omar, "amara", at(days[0], "11:30"), "Annual service", kind="check-up")
        hub.update_record(jo, f"Visit/{off['id']}", {"status": "cancelled", "extension": [
            {"url": CANCEL_REASON, "valueString": "the customer called to cancel"}]})


def _book(hub, member, customer, who, start, reason, minutes=15, kind=None):
    """The front desk books the time and what it is for; the reason is service, so the technician writes it on the
    visit."""
    visit = hub.create_record(member, "Visit", {
        "status": "planned", "class": AMBULATORY, "subject": {"reference": f"Customer/{customer['id']}"},
        **({"serviceType": [{"concept": {"text": kind}}]} if kind else {}),
        "plannedStartDate": start.isoformat(timespec="minutes"),
        "plannedEndDate": (start + timedelta(minutes=minutes)).isoformat(timespec="minutes"),
        "participant": [{"individual": {"reference": f"Practitioner/{who}"}}]})
    return hub.update_record(hub.member(who), f"Visit/{visit['id']}", {"reasonCode": [{"text": reason}]})


AMBULATORY = {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB", "display": "ambulatory"}
CANCEL_REASON = "https://fairhaven.example/ext/cancellation-reason"
