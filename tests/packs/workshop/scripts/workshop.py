"""The workshop's code: the deterministic parts of a repair organization's records, workflows and agents (a test-only
organization, never shipped: tests/packs/workshop).

* ``ACTIONS``: what automations can do here beyond the core (the time, a customer's details).
* ``GUARDS``: checks on an answer, keyed by skill, run on every answer (person or agent) before it is accepted.
* ``STANDINS``: plain-code answers for each skill, so the whole organization runs with no model at all (tests,
  and a baseline to compare a model against). They are deliberately simple; when they cannot answer, they escalate.
* ``summarize``: a one-line label for a record.
* ``UPGRADES``: what a new version does to the records an older one left (none now: no organization runs an older one).
"""

from __future__ import annotations

from pathlib import Path
import math
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from nova import clock

# how a visit's status reads in its one-line label (planned is the stored word for booked)
STATUS_WORDS = {"planned": "booked", "arrived": "checked in", "in-progress": "in progress", "onleave": "on leave", "noshow": "no-show",
                "entered-in-error": "entered in error", "reading": "being read", "callback": "to call back",
                "not-reached": "not reached", "drafting": "note being drafted", "editing": "note being edited",
                "signing": "note to sign"}
SETTING_WORDS = {"AMB": "in workshop", "VR": "virtual", "HH": "home visit"}   # the visit's class (v3-ActCode)
# the fee schedule, in exact dollars and cents (a claim's amount is a decimal kept to the cent)
FEES = {"minor-assessment": Decimal("35.00"), "complete-assessment": Decimal("65.00"), "consulting": Decimal("55.00"),
        "reorder-no-visit": Decimal("15.00")}
SEVERITY = {"normal": 0, "abnormal": 1, "critical": 2}
# A meter's flag as feeds really write it: HL7 codes (v2 table 0078, v3 ObservationInterpretation) or words, in any
# case. Whatever is not here is "unknown": never normal.
FLAG_CRITICAL = {"hh", "ll", "aa", "critical", "crit", "panic"}
FLAG_ABNORMAL = {"h", "l", "a", "hu", "lu", "<", ">", "high", "low", "abnormal", "abn"}
FLAG_NORMAL = {"n", "normal"}


def meter_band(*flags) -> str:
    """What a meter's flag says, however it was sent: ``critical``, ``abnormal``, ``normal`` or ``unknown``. Several
    (the flag's words and its codes) read as the worst of them. A flag that is missing, or one this does not know,
    is ``unknown``, and one unknown among them keeps it from being ``normal``: nothing is called normal on a guess."""
    bands = []
    for flag in flags:
        t = " ".join(str(flag if flag is not None else "").lower().split())
        if not t:
            continue
        if t in FLAG_CRITICAL or "critical" in t or "panic" in t:
            bands.append("critical")
        elif t in FLAG_ABNORMAL or "abnormal" in t:
            bands.append("abnormal")
        else:
            bands.append("normal" if t in FLAG_NORMAL else "unknown")
    for band in ("critical", "abnormal", "unknown"):
        if band in bands:
            return band
    return "normal" if bands else "unknown"


# --------------------------------------------------------------------------------------------------- summaries
def _name(rec: dict) -> str:
    for n in rec.get("name", []) or []:
        given = " ".join(n.get("given", []) or [])
        return f"{given} {n.get('family', '')}".strip()
    return rec.get("id", "")


def _text(cc) -> str:
    """The words of a CodeableConcept (or a list of them): its text, else its codings' display or code."""
    if isinstance(cc, list):
        return ", ".join(t for t in (_text(c) for c in cc) if t)
    if isinstance(cc, str):
        return cc
    if not isinstance(cc, dict):
        return ""
    if cc.get("text"):
        return str(cc["text"])
    if cc.get("display") or cc.get("code"):  # a bare Coding
        return str(cc.get("display") or cc.get("code"))
    return ", ".join(str(c.get("display") or c.get("code") or "") for c in cc.get("coding", []) or [] if c)


def _day(v) -> str:
    return str(v or "")[:10]


def _date_words(v, time: bool = True) -> str:
    """A date or date-time in words: Mon Nov 23, 09:00 (a booking), Nov 23, 2026 (a day); else as written."""
    from datetime import datetime as _dt
    v = str(v or "")
    try:
        d = _dt.fromisoformat(v[:16] if "T" in v else v[:10])
    except ValueError:
        return v[:16].replace("T", " ")
    if time and "T" in v:
        return f"{d:%a %b} {d.day}, {d:%H:%M}"
    return f"{d:%b} {d.day}, {d.year}"


def _quantity(q) -> str:
    q = q or {}
    return f"{q.get('value', '')} {q.get('unit', '')}".strip()


def _range(ob: dict) -> str:
    rr = (ob.get("referenceRange") or [{}])[0] or {}
    if rr.get("text"):
        return str(rr["text"])
    low, high = (rr.get("low") or {}).get("value"), (rr.get("high") or {}).get("value")
    if low is not None and high is not None:
        return f"{low}-{high}"
    if low is not None:
        return f">= {low}"
    if high is not None:
        return f"<= {high}"
    return ""


def _flag(ob: dict) -> str:
    return _text(ob.get("interpretation"))


def _join(*parts) -> str:
    return "; ".join(p for p in parts if p)


_OWN_TYPES = frozenset(p.stem for p in (Path(__file__).parent / "types").glob("*.toml"))


def summarize(rec: dict) -> str:
    t = rec.get("resourceType")
    # a customer is named by its type's title (and the core's Subject)
    if t == "RelatedPerson":
        phone = next((x.get("value") for x in rec.get("telecom", []) or [] if x.get("value")), "")
        rel = _text(rec.get("relationship"))
        return f"{_name(rec) or 'Related person'}{f' ({rel})' if rel else ''}{f', {phone}' if phone else ''}"
    if t == "Coverage":
        payor = ", ".join(p.get("display") or p.get("reference", "") for p in rec.get("payor", []) or [])
        what = _text(rec.get("type")) or payor or "Coverage"
        return _join(what, rec.get("subscriberId") and f"ID {rec['subscriberId']}", rec.get("status"))
    if t == "Reading":
        what = _text(rec.get("code")) or "Result"
        # Every value the result carries is shown: a meter that sends "7.1 kPa" and the text "see comment: haemolysed"
        # must not have the text hidden behind the number.
        values = []
        for v in (_quantity(rec.get("valueQuantity")) if rec.get("valueQuantity") else "",
                  rec.get("valueString") or "", _text(rec.get("valueCodeableConcept"))):
            if v and str(v).strip() and str(v).strip() not in values:
                values.append(str(v).strip())
        value = values[0] if len(values) == 1 else " / ".join(values) + " (values differ: check the report)" if values else ""
        rng = _range(rec)
        out = f"{what} {value}".strip() + (f" (ref {rng})" if rng else "")
        flag = _flag(rec)
        if flag:
            out += f" {flag.upper() if flag.lower() in ('abnormal', 'critical', 'high', 'low') else flag}"
        if rec.get("status") and rec["status"] not in ("final",):
            out += f" [{rec['status']}]"
        return out
    if t == "Hazard":
        substance = _text(rec.get("code")) or "Unknown substance"
        kind = rec.get("type") or "hazard"
        reactions = []
        for r in rec.get("reaction", []) or []:
            m = _text(r.get("manifestation")) or "reaction"
            sev = r.get("severity")
            reactions.append(f"{m} ({sev})" if sev else m)
        status = _text(rec.get("currentStatus"))
        return _join(f"{substance} {kind}", reactions and "reaction: " + ", ".join(reactions),
                     rec.get("criticality") and f"criticality {rec['criticality']}",
                     status and status != "active" and status)
    if t == "Fault":
        status = _text(rec.get("currentStatus")) or "status not recorded"
        since = _day(rec.get("onsetDateTime")) or _day(rec.get("recordedDate"))
        return f"{_text(rec.get('code')) or 'Problem'} ({status}{f', since {since}' if since else ''})"
    if t == "PartsOrder":
        med = _text(rec.get("medicationCodeableConcept")) or "part"
        authored = _day(rec.get("authoredOn"))
        return f"{med} ({rec.get('status', '')}{f', ordered {authored}' if authored else ''})"
    if t == "InstalledPart":
        med = _text(rec.get("medicationCodeableConcept")) or "part"
        dose = _text((rec.get("dosage") or [{}])[0])
        return f"{med}{f', {dose}' if dose else ''} (taking: {rec.get('status', 'unknown')})"
    if t == "Visit":
        booked = str(rec.get("plannedStartDate") or "")
        when = _date_words((rec.get("period") or {}).get("start") or booked, time=False)
        if rec.get("status") in ("requested", "reading", "callback", "not-reached", "planned", "arrived", "triaged",
                                 "in-progress", "onleave", "drafting", "editing", "signing") and booked:
            when = _date_words(booked)  # a booking is known by its time: Mon Nov 23, 09:00
        reason = _text(rec.get("reasonCode"))  # service: a title (read by every reader) is made without it
        if not reason:  # what it is booked for (not service), when the reason is not there to read
            reason = str(((((rec.get("serviceType") or [{}])[0] or {}).get("concept") or {}).get("text")) or "")
            reason = reason.replace("-", " ").capitalize()
        code = (rec.get("class") or {}).get("code") if isinstance(rec.get("class"), dict) else None
        cls = SETTING_WORDS.get(code or "") or _text(rec.get("class"))
        kind = _text(rec.get("type"))
        status = rec.get("status") if rec.get("status") not in ("finished", None) else ""
        return _join(f"Visit {when}".strip(), reason, ", ".join(x for x in (kind, cls) if x),
                     status and STATUS_WORDS.get(status, status))
    if t == "Composition":
        when = _day(rec.get("date"))
        return f"{rec.get('title', 'Note')}{f' {when}' if when else ''} ({rec.get('status', '')})"
    if t == "ServiceRequest":
        return _text(rec.get("code")) or "Referral"
    if t == "InspectionReport":
        return _join(f"{_text(rec.get('code')) or 'Report'} {_day(rec.get('effectiveDateTime') or rec.get('issued'))}".strip(),
                     rec.get("conclusion"), rec.get("status"))
    if t == "Calibration":
        when = _day(rec.get("occurrenceDateTime"))
        return f"{_text(rec.get('vaccineCode')) or 'Calibration'}{f' on {when}' if when else ''} ({rec.get('status', '')})"
    if t == "Communication":
        text = " ".join(str(rec.get("body") or "").split())
        if len(text) > 80:
            text = text[:77] + "..."
        return _join(f"Message {_day(rec.get('at'))}".strip(), rec.get("subject"), text, rec.get("status"))
    if t == "ChargeItem":
        return f"{_text(rec.get('code')) or 'charge'} {(rec.get('priceOverride') or {}).get('value', '')}".strip()
    if t == "Claim":
        total = rec.get("total") or {}
        return _join(f"Claim {_day(rec.get('created'))}".strip(),
                     total and f"total {total.get('value', '')} {total.get('currency', '')}".strip(), rec.get("status"))
    if t == "QuestionnaireResponse":
        return f"Intake form {_day(rec.get('authored'))} ({rec.get('status', '')})".replace(" ()", "")
    # another module's types are its own to name (a module that answers every record would hide the ones after it)
    return (t or "record") if t in _OWN_TYPES else None


# ------------------------------------------------------------------------------------------------------ subject
def _today(run: dict | None = None) -> date:
    """The organization's date: the run's own (the hub gives it in the run's context), else the clock's, in the zone the run
    names or the test organization's. Never the machine's date, which is another day for hours of every one."""
    run = run or {}
    if run.get("today"):
        return date.fromisoformat(run["today"])
    return clock.local(clock.real(), clock.zone(run.get("time_zone") or "America/Halifax")).date()


def age(born, today: date | None = None) -> int | None:
    """Age in whole years from a birthDate (YYYY-MM-DD); None when it is missing or partial."""
    try:
        b = date.fromisoformat(str(born)[:10])
    except (TypeError, ValueError):
        return None
    t = today or _today()
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


def _address(a: dict) -> str:
    if a.get("text"):
        return str(a["text"])
    region = " ".join(x for x in (a.get("state"), a.get("postalCode")) if x)
    return ", ".join(x for x in [*(a.get("line") or []), a.get("city"), region, a.get("country")] if x)


def _contact(c: dict) -> str:
    n = c.get("name") or {}
    who = n.get("text") or f"{' '.join(n.get('given', []) or [])} {n.get('family', '')}".strip() or "contact"
    rel = _text(c.get("relationship"))
    phone = ", ".join(t.get("value", "") for t in c.get("telecom", []) or [] if t.get("value"))
    return f"{who}{f' ({rel})' if rel else ''}{f', {phone}' if phone else ''}"


def facts(rec: dict, today: date | None = None) -> dict:
    """``today`` is the organization's date (the hub passes it), so an age turns over at the organization's midnight."""
    gp = ((rec.get("generalPractitioner") or [{}])[0].get("reference") or "").split("/")[-1]
    years = age(rec.get("birthDate"), today)
    return {"born": rec.get("birthDate"), "age": years, "gender": rec.get("gender"),
            "contact": ", ".join(t.get("value", "") for t in rec.get("telecom", []) or []),
            "address": "; ".join(_address(a) for a in rec.get("address", []) or []),
            "emergency contact": "; ".join(_contact(c) for c in rec.get("contact", []) or []) or "none recorded",
            "customer card": ", ".join(i.get("value", "") for i in rec.get("identifier", []) or []),
            "technician": gp and f"member:{gp}"}


# ------------------------------------------------------------------------------------------------------ actions
def _when(engine, params) -> dict:
    now = engine.now().replace(microsecond=0)
    out = {"now": now.isoformat(), "today": now.date().isoformat()}
    if params.get("valid_days") not in (None, ""):
        out["valid_until"] = (now.date() + timedelta(days=int(params["valid_days"]))).isoformat()
    if any(params.get(k) not in (None, "") for k in ("start", "end", "minutes")):
        minutes = int(params.get("minutes") or 15)
        end = datetime.fromisoformat(str(params["end"])) if params.get("end") else None
        start = datetime.fromisoformat(str(params["start"])) if params.get("start") else None
        if start is None:
            start = (end or now) - timedelta(minutes=minutes)
        if end is None:
            end = start + timedelta(minutes=minutes)
        out["start"], out["end"] = start.isoformat(timespec="minutes"), end.isoformat(timespec="minutes")
    return out


def act_clock_now(engine, run, step, params, actor):
    """The time, for dating records: ``now``, ``today``; with ``valid_days`` a ``valid_until`` date; with ``start``,
    ``end`` or ``minutes`` a visit period (``start``/``end``). Other params pass through (like context.set)."""
    return {**{k: v for k, v in params.items() if k not in ("start", "end", "minutes", "valid_days")},
            **_when(engine, params)}


def act_customer_details(engine, run, step, params, actor):
    """What a supplier or specialist needs to identify the customer: name, date of birth, customer card; and the
    authorizing technician's name. Also the time, as ``workshop.clock-now`` gives it."""
    hub = engine.hub
    ref = str(params.get("customer") or run["record"] or "")
    if not ref.startswith("Customer/"):
        raise ValueError(f"workshop.customer-details: {ref!r} is not a customer")
    p = hub.records.read(*ref.split("/", 1))
    if not p:
        raise ValueError(f"workshop.customer-details: there is no {ref}")
    card = next((i.get("value") for i in p.get("identifier", []) or []
                 if str(i.get("system", "")).endswith("customer-card")), None)
    out = {"name": _name(p), "birth_date": p.get("birthDate") or "not recorded",
           "customer_card": card or "not recorded", **_when(engine, params)}
    if params.get("technician"):
        try:
            out["technician_name"] = hub.member(str(params["technician"]))["name"]
        except Exception:  # noqa: BLE001 - the id is still on the parts order
            out["technician_name"] = str(params["technician"])
    return out


def act_notice_send(engine, run, step, params, actor):
    """A notice on the board, at once: to each person on duty holding ``role`` (each by name, so one acknowledging
    does not clear it for the others), or to the member ``to``. ``text`` is the notice's title, which a notice shows
    even where the record is withheld: it never carries service detail. ``outbox`` (a message id) ties the notice to
    a message, whose status the notice then shows; ``link`` (a record reference) is linked from it. The output says,
    in words, who was told and what became of the message."""
    hub = engine.hub
    text = str(params.get("text") or "").strip()[:200]
    if not text:
        raise ValueError("workshop.notice-send: no text")
    prio = "urgent" if params.get("priority") == "urgent" else "normal"
    page, link = str(params.get("outbox") or ""), str(params.get("link") or "")
    about = f"outbox:{page}" if page else None
    told: list[str] = []
    if params.get("role"):
        rid = str(params["role"])
        people = hub.active_holders(rid, persons_only=True)
        for m in people:
            engine.alert(run, step, text, assignee=m["id"], priority=prio, about=about)
            told.append(m["name"])
        if not people:  # nobody on duty holds it: the organization's escalation role, as for any late work
            engine.alert(run, step, text, role=rid, priority=prio, about=about)
    elif params.get("to"):
        m = hub.db.members.find_one({"_id": str(params["to"])}, fields=["status", "kind", "name"])
        if m and m["status"] == "active" and m["kind"] == "person":  # an agent or a feed reads no board
            iid = engine._notice(run, step, text, assignee=str(params["to"]), priority=prio, about=about)
            if link and not about:
                hub.db.items.set(iid, {"output": {"summary": text, "visit": link}})
            told.append(m["name"])
    out: dict = {"told": told}
    who = ", ".join(told) if told else "the people next in line (nobody on duty holds the role)"
    if page:
        try:
            r = hub._message(page)
        except Exception:  # noqa: BLE001 - a message that is gone: say it was queued, as the page step did
            r = None
        state = {"queued": "is waiting to be sent", "sending": "is being sent", "sent": "was sent",
                 "failed": "failed", "delivered": "was delivered by hand"}.get((r or {}).get("status"), "was queued")
        out["summary"] = f"Told {who} on the board at once; the page (message #{page}) {state}."
        out["page"] = f"message #{page}"
    else:
        out["summary"] = f"Told {who} on the board." if params.get("role") or told else "Nobody to tell on the board."
    return out


def act_visits_missed(engine, run, step, params, actor):
    """For the missed-appointment policy: how many appointments the visit's customer missed in the year before the time
    ``visit`` was booked for (no-shows, and their own cancellations marked late), this visit left out: ``count``."""
    hub = engine.hub
    ref = str(params.get("visit") or "")
    if not ref.startswith("Visit/"):
        raise ValueError(f"workshop.visits-missed: {ref!r} is not a visit")
    visit = hub.records.read(*ref.split("/", 1))
    if not visit:
        raise ValueError(f"workshop.visits-missed: there is no {ref}")
    subject = (visit.get("subject") or {}).get("reference")
    start = str(visit.get("plannedStartDate") or engine.now().isoformat(timespec="minutes"))[:16]
    try:
        since = (datetime.fromisoformat(start) - timedelta(days=365)).isoformat(timespec="minutes")
    except ValueError:
        raise ValueError(f"workshop.visits-missed: {ref} is booked for {start!r}, not a time") from None
    if not subject:
        return {"count": 0}
    earlier = hub.records.search("Visit", subject=subject, limit=None, field="plannedStartDate", since=since,
                                 until=start)
    count = sum(1 for v in earlier if f"Visit/{v.get('id')}" != ref and (
        v.get("status") == "noshow" or (v.get("status") == "cancelled" and v.get("cancelled_late") is True)))
    return {"count": count}


def act_visit_not_held(engine, run, step, params, actor):
    """How a booked visit ended without being held, in words, for the follow-up that goes back to the technician who
    asked for it: ``how`` (the customer did not come, the customer cancelled, the organization cancelled), ``words`` (a
    sentence with when it was booked for) and ``urgency`` as a follow-up takes it (urgent, else routine)."""
    ref = str(params.get("visit") or run.get("record") or "")
    if not ref.startswith("Visit/"):
        raise ValueError(f"workshop.visit-not-held: {ref!r} is not a visit")
    visit = engine.hub.records.read(*ref.split("/", 1))
    if not visit:
        raise ValueError(f"workshop.visit-not-held: there is no {ref}")
    if visit.get("status") == "noshow":
        how = "the customer did not come"
    elif visit.get("cancelled_by") == "practice":
        how = "the organization cancelled"
    else:
        how = "the customer cancelled"
    when = _date_words(visit.get("plannedStartDate"))
    return {"how": how, "urgency": "urgent" if params.get("urgency") == "urgent" else "routine",
            "words": f"The visit booked for {when} was not held: {how}." if when else
                     f"The visit was not held: {how}."}


def act_meter_flag(engine, run, step, params, actor):
    """What the meter's flag says about a result, read in code so that no result is refused, or passed as routine,
    over how its flag is written: ``band`` (critical, abnormal, normal or unknown: see ``meter_band``) and ``as_sent``.
    It reads ``flag`` (what the feed sent with the result) and, on the result the run walks, each interpretation's
    words and codes (a meter that files the result itself may give only a code: HH)."""
    said = [params.get("flag")]
    ref = str(run.get("record") or "")
    if ref.startswith("Reading/"):
        ob = engine.hub.records.read(*ref.split("/", 1)) or {}
        for cc in ob.get("interpretation") or []:
            if isinstance(cc, dict):
                said.append(cc.get("text"))
                for c in cc.get("coding") or []:
                    if isinstance(c, dict):
                        said += [c.get("code"), c.get("display")]
    said = list(dict.fromkeys(" ".join(str(s).split()) for s in said if s is not None and str(s).strip()))
    return {"band": meter_band(*said), "as_sent": ", ".join(said)}


ACTIONS = {"workshop.clock-now": act_clock_now,
           "workshop.reading-flag": act_meter_flag,
           "workshop.notice-send": act_notice_send,
           "workshop.customer-details": act_customer_details,
           "workshop.visit-not-held": act_visit_not_held,
           "workshop.visits-missed": act_visits_missed}
PROVIDERS: dict = {}


# ------------------------------------------------------------------------------------------------------- guards
def guard_visit_coding(values, ctxview):
    problems = []
    fee = FEES.get(values["fee_code"])
    units = Decimal(str(values["units"]))
    if fee is not None and Decimal(str(values["amount"])) != fee * units:  # exactly: amounts are kept to the cent
        problems.append(f"{values['fee_code']} x {values['units']} is {fee * units} on the fee schedule, "
                        f"not {values['amount']}")
    if values["fee_code"] != "consulting" and values["units"] != 1:
        problems.append("only consulting is billed in more than one unit")
    return problems


def _meter_said(context: dict) -> str:
    """What the meter's flag says, for the sort: as the review read it (``flag.band``), else read from the flag sent."""
    read = (context.get("flag") or {}).get("band") if isinstance(context.get("flag"), dict) else None
    return read or meter_band((context.get("input") or {}).get("flag"))


def guard_meter_triage(values, ctxview):
    meter = _meter_said(ctxview.get("context") or {})
    if meter in SEVERITY and SEVERITY[values["category"]] < SEVERITY[meter]:
        return [f"the meter flagged this result {meter}; it may be raised, never lowered to {values['category']}"]
    return []


SIGNING = re.compile(r"\b(electronically signed|signed by|e-signed)\b", re.I)


def guard_no_signature(values, ctxview):
    """Drafts are drafts: nothing in them may claim to be signed."""
    return [f"{k} claims a signature; drafts are signed by a technician, in the sign step"
            for k, v in values.items() if isinstance(v, str) and SIGNING.search(v)]


RX_CLOSED = ("active", "on-hold", "completed", "stopped", "cancelled", "entered-in-error")  # a request no longer worked


def _same_drug_reorders(recs, asked, own, today):
    """Other reorder work on the same part for this customer: a reorder request still open (a proposal its reorder
    has not ordered or closed, wherever it has got to), or an order issued today. Two requests a while apart (the supplier faxes, the customer asks on the portal an hour later)
    are both walked; the technician must know of the other before reordering again."""
    word = str(asked or "").strip().split()[0].lower() if str(asked or "").strip() else ""
    out = []
    for r in recs:
        ref = f"PartsOrder/{r.get('id')}"
        if r.get("resourceType") != "PartsOrder" or ref == own or not word or word not in _med_text(r).lower():
            continue
        if r.get("intent") == "proposal" and r.get("status") not in RX_CLOSED:
            out.append((ref, "open"))
        elif r.get("status") == "active" and str(r.get("authoredOn") or "")[:10] == today:
            out.append((ref, "issued today"))
    return out


def _same_drug_concerns(found):
    return [f"Another reorder request for this part is open: {ref}" if how == "open"
            else f"This part was already ordered today: {ref}" for ref, how in found]


def guard_reorder_prep(values, ctxview):
    """The order a reorder replaces must be this customer's active parts order, copied as written: the workflow marks
    it completed, so an answer may never point it at another record. Other reorder work on the same part (a request
    still open, an order issued today) must be named in the concerns, so the technician sees it before deciding."""
    recs = (ctxview.get("context") or {}).get("record:workshop-service") or []
    meds = {f"PartsOrder/{r.get('id')}": r for r in recs if r.get("resourceType") == "PartsOrder"}
    ref = str(values.get("current_order") or "")
    run = ctxview.get("run") or {}
    said = " ".join(str(c) for c in (values.get("concerns") or []))
    unsaid = [o for o, _ in _same_drug_reorders(recs, (ctxview.get("context") or {}).get("input.part"),
                                                run.get("record"), _today(run).isoformat())
              if o not in said]
    if unsaid:
        return [f"concerns must name the other reorder work on this part: {', '.join(unsaid)}"]
    if not values.get("found_in_history"):
        return [f"current_order is {ref}, but found_in_history is not true"] if ref else []
    if ref not in meds:
        return ["current_order must be one of this customer's parts orders, as PartsOrder/<id>"]
    order = meds[ref]
    problems = []
    if order.get("status") != "active":
        problems.append(f"{ref} is {order.get('status')}; only an active parts order is reordered")
    disp = order.get("dispenseRequest") or {}
    for key, have in (("quantity", (disp.get("quantity") or {}).get("value")),
                      ("repeats", disp.get("numberOfRepeatsAllowed"))):
        if have is not None and values.get(key) is not None and values[key] != have:
            problems.append(f"{key} is {values[key]}, but {ref} says {have}; copy the order as written")
    return problems


# what a technician signs to issue a parts order written by hand (PartsOrder.toml [[signature]])
RX_SIGNED = "I order this part as written"


GUARDS = {"workshop-visit-coding": guard_visit_coding, "workshop-reading-triage": guard_meter_triage, "workshop-reorder-prep": guard_reorder_prep,
          "workshop-visit-note-draft": guard_no_signature, "workshop-referral-letter": guard_no_signature}


# ----------------------------------------------------------------------------------------------------- stand-ins
def _recs(ctx, data_class, rtype=None):
    return [r for r in (ctx["context"].get(f"record:{data_class}") or []) if not rtype or r.get("resourceType") == rtype]


def _customer(ctx):
    return next(iter(_recs(ctx, "workshop-demographics", "Customer")), None)


def _answers(qr: dict) -> dict:
    out = {}
    for it in qr.get("item", []) or []:
        ans = (it.get("answer") or [{}])[0]
        out[it.get("linkId")] = next(iter(ans.values()), None) if ans else None
    return out


def standin_intake_review(ctx):
    p = _customer(ctx)
    if not p:
        return {"answer": {}, "escalate": True, "reason": "there is no registration to review"}
    forms = _recs(ctx, "workshop-intake", "QuestionnaireResponse")
    form = next((f for f in forms if f.get("item")), None)  # the one with answers (a registration may have none)
    a = _answers(form) if form else {}
    missing = []
    if not any(i.get("system", "").endswith("customer-card") for i in p.get("identifier", []) or []):
        missing.append("Nova Scotia customer card number")
    if not p.get("birthDate"):
        missing.append("date of birth")
    if not p.get("telecom"):
        missing.append("a phone number or email")
    if not p.get("contact"):
        missing.append("an emergency contact")
    if not form:
        missing.append("the intake form")
    else:
        for key, label in (("parts", "current parts (or 'none')"), ("hazards", "hazards (or 'none')")):
            if not a.get(key):
                missing.append(label)
        if a.get("privacy-consent") is not True:
            missing.append("consent to the privacy notice")
    flags, urgent = [], False
    concern = str(a.get("urgent-concern") or "").strip()
    if concern and concern.lower() not in ("no", "none"):
        urgent = True
        flags.append(f"Says they have an urgent problem: \"{concern}\"")
    if str(a.get("current-technician") or "").strip().lower() not in ("", "none", "no"):
        flags.append(f"Currently has a technician: \"{a['current-technician']}\"")
    who = _name(p)
    summary = (f"{who}'s paperwork is complete." if not missing else
               f"{who}'s paperwork is missing {len(missing)} item(s): {', '.join(missing)}.")
    if flags:
        summary += " " + " ".join(flags)
    return {"complete": not missing, "missing": missing, "flags": flags,
            "urgency": "urgent" if urgent else "routine", "summary": summary}


def standin_slot_proposal(ctx):
    slots = ctx["choices"].get("slot") or []
    if not slots:
        return {"answer": {}, "escalate": True, "reason": "the calendar has no free slot in the next few days"}
    prefs = str(ctx["context"].get("input.preferences") or "").lower()
    p = _customer(ctx) or {}
    gp = ((p.get("generalPractitioner") or [{}])[0].get("reference") or "").split("/")[-1]
    pick = None
    if ctx["context"].get("input.urgency") != "urgent":
        for s in slots:  # a technician named in the preferences, else the customer's own technician
            prov = s["value"].split("|")[1]
            surname = s["label"].rsplit(" ", 1)[-1].lower()
            if (prefs and surname in prefs) or (not prefs and gp and prov == gp):
                pick = s
                break
        for day in ("monday", "tuesday", "wednesday", "thursday", "friday"):
            if day in prefs:
                pick = next((s for s in slots if s["label"].lower().startswith(day[:3])
                             and (pick is None or s["value"].split("|")[1] == pick["value"].split("|")[1])), pick)
        if "afternoon" in prefs:
            pick = next((s for s in slots if int(s["value"][11:13]) >= 12
                         and (pick is None or s["value"][:10] == pick["value"][:10]
                              or s["value"].split("|")[1] == pick["value"].split("|")[1])), pick)
    pick = pick or slots[0]
    return {"slot": pick["value"], "why": f"{pick['label']}: " + ("earliest slot (urgent)"
                                                                if ctx["context"].get("input.urgency") == "urgent"
                                                                else "fits the request")}


SOAP = {"customer": "subjective", "exam": "objective", "assessment": "assessment", "plan": "plan",
        "follow-up": "follow_up"}


def standin_visit_note_draft(ctx):
    """Sorts a labelled transcript ("Customer: ...", "Exam: ...", "Plan: ...") into a SOAP note."""
    # the visit's transcript: given when the visit ended (end.transcript), a visit filed after the fact too
    transcript = str(next((v for k, v in ctx["context"].items() if k.endswith(".transcript") and v), ""))
    out = {"subjective": [], "objective": [], "assessment": [], "plan": [], "follow_up": []}
    for line in transcript.splitlines():
        label, _, text = line.partition(":")
        key = SOAP.get(label.strip().lower())
        if key and text.strip():
            out[key].append(text.strip())
    if not out["subjective"] or not out["plan"]:
        return {"answer": {}, "escalate": True,
                "reason": "the transcript has no customer account or no plan I can attribute to the technician"}
    return {k: ("\n".join(v) if k != "follow_up" else "; ".join(v)) for k, v in out.items()}


def standin_visit_coding(ctx):
    vt = ctx["context"].get("input.visit_type") or "minor"
    minutes = int(ctx["context"].get("input.minutes") or 15)
    if vt == "consulting":
        units = max(1, min(4, math.ceil(minutes / 20)))
        code = "consulting"
    else:
        units, code = 1, "complete-assessment" if vt == "complete" else "minor-assessment"
    return {"fee_code": code, "units": units, "amount": FEES[code] * units,
            "note": f"{vt} visit, {minutes} min, dx {', '.join(ctx['context'].get('input.fault_codes') or ctx['context'].get('edit.fault_codes') or [])}"}


def standin_claim_submit(ctx):
    code = (ctx["context"].get("code") or {})
    if not code.get("fee_code"):
        return {"answer": {}, "escalate": True, "reason": "the claim has no coding"}
    return {"outcome": "submit", "comment": f"{code['fee_code']} x {code.get('units')} = {code.get('amount')}, "
                                            "matches the visit record"}


def _med_text(r):
    return ((r.get("medicationCodeableConcept") or {}).get("text") or "")


def standin_reorder_prep(ctx):
    asked = str(ctx["context"].get("input.part") or "").strip()
    word = asked.split()[0].lower() if asked else ""
    meds = [r for r in _recs(ctx, "workshop-service", "PartsOrder")
            if word and word in _med_text(r).lower() and r.get("status") == "active"]
    meds.sort(key=lambda r: r.get("authoredOn", ""), reverse=True)
    visits = sorted((r.get("period", {}).get("start") or r.get("meta", {}).get("lastUpdated", ""))[:10]
                    for r in _recs(ctx, "workshop-visits", "Visit"))
    last_visit = visits[-1] if visits else None
    run = ctx.get("run") or {}
    concerns = _same_drug_concerns(_same_drug_reorders(_recs(ctx, "workshop-service"), asked, run.get("record"),
                                                       _today(run).isoformat()))
    for al in _recs(ctx, "workshop-service", "Hazard"):
        if word and word in _text(al.get("code")).lower():
            concerns.append(f"Hazard recorded: {summarize(al)}")
    for ob in _recs(ctx, "workshop-service", "Reading"):
        if _flag(ob).lower() in ("abnormal", "critical", "high", "low"):
            concerns.append(f"Recent {_flag(ob)} result: {summarize(ob)}")
    if not meds:
        return {"part": asked, "found_in_history": False, "last_visit": last_visit, "due_for_visit": True,
                "concerns": concerns + ["No active parts order for this part in the history: it cannot be "
                                        "reordered; a new parts order is needed"],
                "summary": f"{asked} is not on the history as an active parts order; the technician should decide."}
    m = meds[0]
    if len(meds) > 1:
        concerns.append(f"{len(meds)} active parts orders match \"{asked}\"; reordering the newest")
    last_rx = (m.get("authoredOn") or "")[:10] or None
    today = _today(ctx.get("run"))
    due = not last_visit or (today - date.fromisoformat(last_visit)).days > 365
    if asked.lower() != _med_text(m).lower():
        concerns.append(f"Requested \"{asked}\", history has \"{_med_text(m)}\"")
    disp = m.get("dispenseRequest") or {}
    qty = disp.get("quantity") or {}
    out = {"part": _med_text(m), "found_in_history": True, "current_order": f"PartsOrder/{m['id']}",
           "dosage": _text((m.get("dosageInstruction") or [{}])[0]) or None,
           "quantity": qty.get("value"), "unit": qty.get("unit"),
           "repeats": disp.get("numberOfRepeatsAllowed"),
           "days_supply": (disp.get("expectedSupplyDuration") or {}).get("value"),
           "last_ordered": last_rx, "last_visit": last_visit, "due_for_visit": due, "concerns": concerns,
           "summary": f"{_med_text(m)}, last ordered {last_rx or 'on an unknown date'}; last visit "
                      f"{last_visit or 'not on record'}" + ("; due for a visit." if due else ".")}
    if out["quantity"] is None or out["repeats"] is None:
        concerns.append("The current order has no quantity or repeats; the technician must set them")
    return {k: v for k, v in out.items() if v is not None}


def standin_meter_triage(ctx):
    inp = ctx["context"].get("input") or {}
    test = str(inp.get("test", "")).lower()
    prev = [ob for ob in _recs(ctx, "workshop-service", "Reading")
            if ((ob.get("code") or {}).get("text") or "").lower() == test
            and f"Reading/{ob['id']}" != inp.get("observation")]
    prev.sort(key=lambda o: o.get("effectiveDateTime", ""))
    previous = "; ".join(f"{(o.get('valueQuantity') or {}).get('value')} on {o.get('effectiveDateTime', '')[:10]}"
                         for o in prev) or "no earlier results"
    said = _meter_said(ctx["context"])  # a flag nobody can read is sorted as abnormal: a person looks at it
    return {"category": said if said in SEVERITY else "abnormal", "previous": previous,
            "rationale": f"Meter flag {inp.get('flag') or 'not given'} for {inp.get('test')} {inp.get('value')} {inp.get('unit') or ''}"
                         f" (range {inp.get('range') or 'not given'}). Earlier: {previous}."}


def standin_referral_letter(ctx):
    inp = ctx["context"].get("input") or {}
    p = _customer(ctx)
    if not p or not inp.get("reason"):
        return {"answer": {}, "escalate": True, "reason": "no customer or no reason for referral"}
    meds = [summarize(r) for r in _recs(ctx, "workshop-service", "PartsOrder") if r.get("status") == "active"]
    allergies = [summarize(r) for r in _recs(ctx, "workshop-service", "Hazard")]
    results = [r for r in _recs(ctx, "workshop-service", "Reading")]
    results.sort(key=lambda o: o.get("effectiveDateTime", ""), reverse=True)
    letter = "\n".join([
        f"Dear {inp.get('specialist') or 'colleague'},",
        "",
        f"I am referring {_name(p)} (born {p.get('birthDate', '?')}) to {inp['specialty']}"
        f"{' (urgent)' if inp.get('urgency') == 'urgent' else ''}.",
        "",
        f"Reason for referral: {inp['reason']}",
        f"Current parts: {', '.join(meds) or 'none recorded'}",
        f"Hazards: {', '.join(allergies) or 'none recorded'}",
        f"Recent results: {'; '.join(summarize(r) + ' (' + r.get('effectiveDateTime', '')[:10] + ')' for r in results[:3]) or 'none'}",
        "",
        "Thank you for seeing this customer.",
    ])
    return {"letter": letter, "attachments": [f"Reading/{r['id']}" for r in results[:3]]}


SERVICE_WORDS = ("noise", "sign", "reading", "part", "setting", "rattle", "overheat", "leak", "test", "parts order",
                  "side effect", "worse", "faulty")


def standin_customer_reply(ctx):
    """The workshop-customer-reply-draft prompt block: anything that sounds service goes to an assistant."""
    q = str(ctx["context"].get("block-input.question") or "").lower()
    if not q:
        return {"answer": {}, "escalate": True, "reason": "there is no question to answer"}
    if any(w in q for w in SERVICE_WORDS):
        return {"reply": "Thank you for your message. A member of our care team will be in touch with you shortly.",
                "needs_technician": True}
    return {"reply": "Thank you for your message. Our front desk is open Monday to Friday; you can book, change or "
                     "cancel an appointment through the portal or by calling us, and forms are at the front desk.",
            "needs_technician": False}


STANDINS = {
    "workshop-intake-review": standin_intake_review,
    "workshop-slot-proposal": standin_slot_proposal,
    "workshop-visit-note-draft": standin_visit_note_draft,
    "workshop-visit-coding": standin_visit_coding,
    "workshop-claim-submit": standin_claim_submit,
    "workshop-reorder-prep": standin_reorder_prep,
    "workshop-reading-triage": standin_meter_triage,
    "workshop-referral-letter": standin_referral_letter,
    "block:workshop-customer-reply-draft": standin_customer_reply,
}
