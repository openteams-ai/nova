"""The online booking portal: what the people an organization serves see of it, from the internet (``docs/portal.md``).

This is the hub's side of it. The pages are a process of their own (``nova/web/portal_app.py``,
``nova portal serve``) that holds no database and no secret of the hub's: it renders, and forwards what a
person sends to the hub's ``/api/portal/`` (``web/portal_api.py``) with a token of the portal's service member
(scope ``portal``). Codes, sessions, counts, bookings and the track all stay here. The portal acts as that member
(``[portal] member``): it does only what that member's roles may do, so it writes contact details and starts the
workflows the organization lets it start, and never reads what the organization keeps from it. Everything here is the pack's
to say, in ``[portal]``, which is under the pack's change control (two policy owners) like the rest of its settings:

* ``kinds``: what a person may book. Each kind has a length (``minutes``), the roles whose calendars it books, how far
  ahead (``horizon_days``), whether it books straight away (``mode = "book"``) or goes in as a request (``"request"``),
  the workflow it starts, the questions it asks (that workflow's own inputs) and what it says back. A kind can be
  about one of the person's own records (``about``): they choose which, from those of its type about them where its
  condition holds, and the workflow is given that record.
* ``subject``: which of the organization's subjects signs in here (said when it has more than one).
* ``identity``: how a person proves who they are: the identifier (the core's ``Subject.identifier``) of the type
  whose records sign in (``type``: the subject's type, or a type under it, as individuals are under clients; its
  records and those of every type under it sign in, and a new registration is made as it), a one-time code sent to
  its contact (``Subject.contact``), and whatever else the organization asks that only they should know (``check``:
  fields of that type, a date of birth where one is kept; none where the code is enough).
* ``register``: the fields a new person gives, the values that keep their record from signing in or booking until
  the organization has taken them in (``pending``), and ``intake_workflow``, the workflow that takes them in.
* ``uploads``: what a signed-in person may send the organization (a PDF, a photo of a page). Each file becomes a record
  of the upload's type about them (``Portal.upload``), with the upload's fixed values and the day it was sent, and
  that type's own workflow takes it in as it does any record made: nothing sent lies unread.

Every booking starts a workflow (``Portal._book``): the portal never writes a booking itself. A cancellation is a
move of the booking to the kind's ``cancel_to`` state (``Portal._cancel``), made only where the booking's own workflow
is waiting on that move (``Hub.state_move_refusal``). The core names no pack, type or workflow here.

A record that is limited to some people (``nova/limits.py``), by its own limit or by one above it, is not there for the people who sign in
here: it is in no list, no form and no answer, and nobody chooses or cancels it. Who among the staff may open a person's own record says
nothing of the person, so neither a limit on that nor a private space it is in stops them from signing in. What they ask for is made as the
portal's member, so it is refused until that member may open their record too (``Portal._takes``). What is made of it starts with the limits
that hold for what they sent it about (``sent_about``). ``shows`` says who sees a record here.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from . import clock as nova_clock
from . import remarks
from . import expr, filetext, limits, schema, visibility
from .store import RUNS_NEWEST

KINDS_KEYS = {"label", "description", "mode", "workflow", "roles", "minutes", "horizon_days", "slot", "slot_input",
              "inputs", "questions", "booked", "booking_kind", "cancel_to",
              "cancel_before_hours", "max_slots", "done", "max_upcoming", "about"}
ABOUT_KEYS = {"type", "when", "input"}
TOLD = "records"            # in a form's answer as it is kept: the records it tells of, which no page is given
ABOUT_LIMIT = 50           # the person's records of the kind's type a choice is made from, newest first
TOP_KEYS = {"member", "subject", "title", "welcome", "privacy", "contact_line", "wording", "identity", "code", "register",
            "intake_workflow", "session_minutes", "kinds", "public_origin", "per_minute", "uploads",
            "checklists", "asks"}
# what anyone may send without signing in ([portal.asks.<id>]): a record of its type, filed as the portal's member
ASK_KEYS = {"label", "description", "type", "fields", "values", "today", "done"}
ASK_FIELD_KEYS = {"field", "label", "help", "required", "choices"}
ASK_TYPES = ("string", "text", "choice")   # what a person fills in on an ask: words, or one of the field's choices
ASK_LIMIT = 5              # asks sent from one address in the lockout window, as registrations are counted
ASK_TEXT = 4000            # characters of a text field asked; a line is 200
ASK_PLACEHOLDER = re.compile(r"\{\{\s*(ask\.[a-z_][a-z0-9_]*|today)\s*\}\}")
CHECKLIST_KEYS = {"label", "type", "when", "items", "intro", "done"}
UPLOAD_KEYS = {"label", "description", "type", "file", "values", "today", "max_files", "per_day", "accept",
               "notice"}
NOTICE_MAX = 1200          # characters of an upload's notice
# What an upload may take, each known by the file's own bytes; one that names none takes PDFs and photos.
ACCEPT = {"pdf": "a PDF", "picture": "a photo (JPEG, PNG or WebP)",
          "csv": "a CSV file", "ofx": "an OFX or QFX file"}
DEFAULT_ACCEPT = ["pdf", "picture"]
MAX_FILES = 5              # files sent at once, unless the upload's max_files says
PER_DAY = 20               # files one person may send of one upload in a day, unless its per_day says
UPLOAD_FILE = filetext.MAX_PICTURE  # bytes of one file sent: what the hub reads, and a model is shown, whole
QUESTION_KEYS = {"input", "label", "help", "choices"}
FREE_TEXT = ("string", "text")    # an input a person fills in their own words
MODES = ("book", "request")
SLOTS = ("required", "optional", "none")
ID = re.compile(r"[a-z][a-z0-9-]*")

CODE_MINUTES = 10          # how long a one-time code holds, unless [portal.code] minutes says
CODE_LENGTH = 6
CODE_ATTEMPTS = 5          # wrong codes against one sign-in before it is dead (the address and the person lock too)
SESSION_MINUTES = 30
CLIENT_LIMIT = 5           # failed attempts in the lockout window from one address
PERSON_LIMIT = 10          # ... on one identifier, from anywhere
REGISTER_LIMIT = 5         # registration requests from one address in the window
SENDS = ((15 * 60, 3), (24 * 3600, 10))  # codes sent to one record: 3 a quarter hour, 10 a day (more: none, same words)
PER_MINUTE = 60            # sign-ins and registrations begun, from everyone, in one minute ([portal] per_minute)
MAX_UPCOMING = 2           # a person's open bookings (or requests) of one kind, unless the kind's max_upcoming says
SUBMIT_HOURS = 24          # how long a form's answer is kept, so a second tap or a refresh lands on the same page

IDENTITY_KEYS = {"type", "check", "identifier_label", "inputmode", "digits", "identifier_help"}
CHECK_KEYS = {"field", "label", "help", "autocomplete"}
CHECK_TYPES = ("date", "string", "choice")   # what a person can be asked to type that the record must match
MAX_CHECKS = 3
# what a browser may fill a field from (the HTML autocomplete tokens a portal's fields use); "bday" also makes a date
# a date of birth: asked as day, month and year, from 1900 to today
AUTOCOMPLETE = ("off", "bday", "tel", "email", "name", "given-name", "family-name", "organization", "postal-code",
                "street-address")
REGISTER_FIELD_KEYS = {"field", "label", "help", "required", "autocomplete"}

WORDING = {  # what the pages say, unless [portal.wording] says otherwise
    "booking": "Booking",
    "sent": "If what you gave matches our records, we have sent a code to the contact details we have for you. "
            "It expires in {minutes} minutes.",
    "no_match": "That code is not right, or it has expired. Ask for a new one.",
    "duplicate": "You already have an open request with us. We will be in touch about it; you do not need to ask "
                 "again.",
    "clash": "Someone has just taken that time. Here are the times free now.",
    "requested": "We have your request. We will contact you about it.",
    "booked": "You are booked on {when} with {with}.",
    "registered": "Thank you. We have your details and will contact you.",
    "asked": "Thank you. We have your message, and someone at the organization will contact you.",
    "ask_here": "Write to us",              # over what anyone may send without signing in
    "cancelled": "Your booking on {when} is cancelled.",
    "working": "We are still taking your request. This page updates in a moment.",
    "too_many": "You already have as many of these booked or asked for as can be done online. Call the organization to "
                "book more.",
    "at_limit": "You already have {open} of these open, the most that can be made online. Call the organization to "
                "book more.",
    "busy": "Many people are using this just now. Try again in a minute.",
    "failed": "We could not book that time. The organization has been told and will contact you.",
    "closed": "Online booking is closed for now. Call the organization.",
    "visit_next": "Come to the organization a few minutes before your time.",
    "request_next": "Someone at the organization contacts you to arrange a time.",
    "no_cancel_soon": "Less than {hours} hours away: call the organization to cancel or change it.",
    "no_cancel": "This cannot be cancelled online: call the organization to cancel or change it.",
    "about": "Which one this is about",
    "choose_about": "Choose which one this is about.",
    "nothing_about": "Nothing of yours is waiting for this just now. If you expected something, call the organization.",
    "uploaded": "Thank you: the organization has what you sent. You do not need to send it again.",
    "upload_limit": "You have sent as many files today as can be sent online. Send the rest tomorrow, or call the "
                    "organization.",
    "choose_files": "Choose a file to send.",
    "notice_first": "Nothing was sent. Read what happens to what you send, and tick that you have.",
    "noticed": "I have read this.",
    "front": "Book online",                 # the first page's title
    "home": "Your bookings",                # the person's own page, and the way back to it
    "coming_up": "Coming up",
    "nothing_coming": "Nothing booked.",
    "choose": "Book",                       # over what may be asked for
    "nothing_needed": "Nothing more is needed just now.",  # a checklist with nothing left on it
    "book_button": "Book",                  # what a person presses to book (a kind booked straight away)
    "request_button": "Send my request",    # ...and to ask for one
    "sign_in": "Sign in to book",
    "sign_in_send": "Sign in to book or send documents",  # when there is something to send
}


class Clash(Exception):
    """The time chosen is no longer free; ``slots`` are the ones free now."""

    def __init__(self, slots: list[dict]):
        super().__init__("that time is no longer free")
        self.slots = slots


# ------------------------------------------------------------------------------------------ the pack's [portal]
def config(pack) -> dict:
    """The organization's ``[portal]``, with the kinds and uploads its modules add (a module adds them, never changes the
    rest)."""
    if pack is None or not pack.portal:  # a module adds to the organization's portal; it makes none of its own
        return {}
    cfg = dict(pack.portal or {})
    for table in ("kinds", "uploads", "asks"):
        got = cfg.get(table) or {}
        if not isinstance(got, dict):
            continue  # check_config says so
        got = dict(got)
        for m in pack.modules:
            for kid, k in ((m.portal or {}).get(table) or {}).items():
                got.setdefault(kid, k)
        if got:
            cfg[table] = got
    return cfg


def _type_doc(pack, tid: str) -> dict:
    """The source of the pack's type ``tid`` as a table, with the keys other modules add to it that it leaves unset
    (``[also]`` of their ``extends/types/<Type>.json``: ``abstract``, ``active``, ``workflow``...)."""
    for p in pack.all_parts():
        src = p.type_sources.get(tid)
        if src:
            try:
                doc = remarks.loads(src)
            except remarks.TextError:
                return {}
            for q in pack.all_parts():
                try:
                    also = remarks.loads(getattr(q, "extensions", {}).get(("type", tid)) or "").get("also") or {}
                except remarks.TextError:
                    continue
                doc = {**{k: v for k, v in also.items() if isinstance(k, str)}, **doc}
            return doc
    return {}


def _chain_docs(pack, tid: str) -> list[tuple[str, dict]]:
    """``tid``'s source and those of the pack's types above it (``extends``), its own first: a type has its parents'
    fields and their ``[base]``."""
    out: list[tuple[str, dict]] = []
    while tid and tid not in (t for t, _ in out):
        doc = _type_doc(pack, tid)
        if not doc:
            break
        out.append((tid, doc))
        tid = doc.get("extends")
    return out


def _scoped_doc(chain) -> bool:
    """Whether a type (its source and its parents') says ``[members]`` or ``[access]``: its records fall under a
    scope, which a person on the portal is no member of."""
    return any(doc.get("members") is not None or doc.get("access") is not None for _, doc in chain)


def _workflow(pack, wid: str):
    """The pack's workflow ``wid``, parsed; None when there is none; a list of problems when it does not parse."""
    from .workflows import DefinitionError, parse
    for p in pack.all_parts():
        src = p.workflow_sources.get(wid)
        if src:
            try:
                return parse(src)
            except DefinitionError as exc:
                return [str(x) for x in exc.args[0]] if exc.args and isinstance(exc.args[0], list) else [str(exc)]
    return None


def _fields_of(doc: dict) -> set[str]:
    return {f.get("name") for f in doc.get("field", []) or [] if isinstance(f, dict)}


def check_config(pack) -> list[str]:
    """Every problem with the pack's ``[portal]``, in words, each saying where: empty when it is right (or absent)."""
    cfg = config(pack)
    if not cfg:
        return []
    problems: list[str] = []
    for k in sorted(set(cfg) - TOP_KEYS):
        problems.append(f"{k}: not a portal setting (settings: {', '.join(sorted(TOP_KEYS))})")
    roles = pack.role_ids()
    members = {m.get("id"): m for p in pack.all_parts() for m in p.members}
    mid = cfg.get("member")
    portal_roles: set[str] = set()
    if not mid or mid not in members:
        problems.append(f"member: name the service member the portal acts as (one of the pack's members), not {mid!r}")
    else:
        if members[mid].get("kind") != "service":
            problems.append(f"member: {mid} is {schema.a_an(members[mid].get('kind') or 'person')}: the portal acts as a service")
        portal_roles = set(members[mid].get("roles") or [])
    for key in ("title", "welcome", "privacy", "contact_line"):
        if key in cfg and not isinstance(cfg[key], str):
            problems.append(f"{key}: words, in quotes")
    if not str(cfg.get("privacy") or "").strip():
        problems.append("privacy: say, in a line, what is done with what people give here (every page shows it)")
    wording = cfg.get("wording") or {}
    if not isinstance(wording, dict):
        problems.append("wording: a table of what the pages say")
    else:
        problems += [f"wording.{k}: not something the portal says (it says: {', '.join(sorted(WORDING))})"
                     for k in sorted(set(wording) - set(WORDING))]
    po = cfg.get("public_origin")
    if po is not None and not re.fullmatch(r"https://[a-z0-9.-]+(:\d+)?", str(po)):
        problems.append("public_origin: the address people reach the portal at, as https://host (no path)")
    try:
        if not 1 <= int(cfg.get("per_minute", PER_MINUTE)) <= 10000:
            problems.append("per_minute: between 1 and 10000")
    except (TypeError, ValueError):
        problems.append("per_minute: a whole number")
    try:
        session = int(cfg.get("session_minutes", SESSION_MINUTES))
        if not 5 <= session <= 120:
            problems.append("session_minutes: between 5 and 120")
    except (TypeError, ValueError):
        problems.append("session_minutes: a number of minutes")

    declared = [sd["type"] for sd in pack.subjects]
    subject = cfg.get("subject") or (declared[0] if len(declared) == 1 else None)
    if not declared:
        problems.append("subject: the portal signs in the people the organization's work is about, and this organization "
                        "names no [[subjects]]: it cannot have a portal yet")
        subject = None
    elif subject not in declared:
        problems.append("subject: which of the organization's subjects signs in here (" + ", ".join(declared) + ")"
                        + (f", not {cfg['subject']!r}" if cfg.get("subject") else ""))
        subject = None
    ident = cfg.get("identity") or {}
    if not isinstance(ident, dict):
        problems.append("identity: a table ([portal.identity])")
        ident = {}
    who = ident.get("type") or subject  # the type whose records sign in
    chain = _chain_docs(pack, who) if isinstance(who, str) and who else []
    if "type" in ident and (not chain or subject not in (t for t, _ in chain)):
        problems.append(f"identity.type: the type whose records sign in, {subject or 'the subject type'} "
                        f"or a type under it, not {ident['type']!r}")
        who, chain = subject, _chain_docs(pack, subject) if subject else []
    elif chain and chain[0][1].get("abstract") and cfg.get("register"):
        problems.append(f"identity.type: {who} is abstract, and a person who registers online is made as the type "
                        f"that signs in: name one of the types under it ([portal.identity] type)")
    sdoc = chain[0][1] if chain else {}
    sfields = set().union(*(_fields_of(d) for _, d in chain)) if chain else set()
    subject = who
    up = [t for t, _ in chain] or ([who] if who else [])  # the type that signs in and the pack's types above it
    if "born" in ident:
        problems.append("identity.born: written check = [{ field = \"<the field>\", autocomplete = \"bday\" }]: "
                        "what else a person gives to sign in is the organization's to say, and may be nothing")
    for key in sorted(set(ident) - IDENTITY_KEYS - {"born", "born_label", "born_help"}):
        problems.append(f"identity.{key}: not a setting ({', '.join(sorted(IDENTITY_KEYS))})")
    checks = ident.get("check", [])
    if not isinstance(checks, list) or not all(isinstance(c, dict) for c in checks) or len(checks) > MAX_CHECKS:
        problems.append(f"identity.check: a list of up to {MAX_CHECKS} fields of {subject or 'the subject type'} a "
                        "person gives with their identifier, each { field = ... }")
        checks = []
    for c in checks:
        name = c.get("field")
        problems += [f"identity.check {name}: {x} is not a setting of a check ({', '.join(sorted(CHECK_KEYS))})"
                     for x in sorted(set(c) - CHECK_KEYS)]
        fd = next((f for _, d in chain for f in d.get("field", []) or []   # its own fields, then those of the types above
                   if isinstance(f, dict) and f.get("name") == name), None)
        if subject and fd is None:
            problems.append(f"identity.check: {subject} has no field {name!r}")
        elif fd and ((fd.get("type") or "string") not in CHECK_TYPES or fd.get("list")):
            problems.append(f"identity.check {name}: a person types a date or a line of text; {name} is neither")
        if c.get("autocomplete", "off") not in AUTOCOMPLETE:
            problems.append(f"identity.check {name}: autocomplete is one of {', '.join(AUTOCOMPLETE)}")
    if len({c.get("field") for c in checks}) != len(checks):
        problems.append("identity.check: a field is asked once")
    if "digits" in ident and (not isinstance(ident["digits"], int) or isinstance(ident["digits"], bool)
                              or not 1 <= ident["digits"] <= 30):
        problems.append("identity.digits: how many digits the identifier has (1 to 30), checked on the sign-in form")
    if ident.get("inputmode") not in (None, "text", "numeric"):
        problems.append("identity.inputmode: text or numeric (the keyboard a phone shows for the identifier)")
    base = next((d["base"] for _, d in chain if isinstance(d.get("base"), dict)), {})  # set at the top of its chain
    for need in ("identifier", "contact"):
        if sdoc and not base.get(need):
            problems.append(f"identity: {subject} keeps no {need} for the core's Subject ([base] {need}): a person "
                            f"proves who they are by it")
    code = cfg.get("code") or {}
    if not isinstance(code, dict):
        problems.append("code: a table ([portal.code])")
        code = {}
    if not re.fullmatch(r"[a-z0-9_-]+", str(code.get("channel") or "")):
        problems.append("code.channel: the outbox channel a one-time code goes out on (sms, email)")
    for key, lo, hi in (("minutes", 2, 30), ("length", 6, 10)):
        if key in code:
            try:
                if not lo <= int(code[key]) <= hi:
                    problems.append(f"code.{key}: between {lo} and {hi}")
            except (TypeError, ValueError):
                problems.append(f"code.{key}: a number")

    def wf_problem(where: str, wid, record=None):
        wf = _workflow(pack, wid) if isinstance(wid, str) else None
        if wf is None:
            problems.append(f"{where}: there is no workflow {wid!r}")
            return None
        if isinstance(wf, list):
            problems.append(f"{where}: the workflow {wid} does not read: {'; '.join(wf)}")
            return None
        if portal_roles and not set(((pack.access or {}).get("workflows") or {}).get(wid, {}).get("start") or []) & portal_roles:
            problems.append(f"{where}: {mid} may not start {wid} (the workflow's Start list in the overlay's access names none "
                            f"of its groups)")
        if record and wf.record not in record and not wf.new_record:   # (with no subject named there is no type to hold it to: said above)
            # a workflow about another type is started on the person only when it makes its own record ([new_record]);
            # one about a type above theirs runs on them as on any of its kinds
            problems.append(f"{where}: {wid} is about {schema.a_an(wf.record)}, not {schema.a_an(record[0])}, and makes no record of its "
                            f"own ([new_record]) about one")
        return wf

    reg = cfg.get("register")
    if reg is not None:
        if not isinstance(reg, dict) or not isinstance(reg.get("fields"), list) or not reg.get("fields"):
            problems.append("register.fields: the fields of the subject type a new person gives")
        else:
            for f in reg["fields"]:
                if isinstance(f, dict):
                    problems += [f"register.fields: {x} is not a setting of a field "
                                 f"({', '.join(sorted(REGISTER_FIELD_KEYS))})" for x in sorted(set(f) - REGISTER_FIELD_KEYS)]
                    if "required" in f and not isinstance(f["required"], bool):
                        problems.append(f"register.fields: required is true or false, not {f['required']!r}")
                    if f.get("autocomplete", "off") not in AUTOCOMPLETE:
                        problems.append(f"register.fields: autocomplete is one of {', '.join(AUTOCOMPLETE)}")
                    f = f.get("field")
                if f not in sfields:
                    problems.append(f"register.fields: {subject} has no field {f!r}")
        pend = reg.get("pending") if isinstance(reg, dict) else None
        if not isinstance(pend, dict) or not pend:
            problems.append("register.pending: the field values a new registration gets so that it cannot sign in or "
                            "book until the organization has taken the person in (for example active = false)")
        else:
            problems += [f"register.pending: {subject} has no field {f!r}" for f in pend if f not in sfields]
    if cfg.get("intake_workflow"):
        wf_problem("intake_workflow", cfg["intake_workflow"], up)
        if reg is None:
            problems.append("register: say the fields a new person gives ([portal.register] fields), or leave out "
                            "intake_workflow")

    kinds = cfg.get("kinds")
    if not isinstance(kinds, dict) or not kinds:
        problems.append("kinds: at least one kind of booking ([portal.kinds.<id>])")
        kinds = {}
    slot_minutes = int((pack.calendar or {}).get("slot_minutes", 15) or 15)
    for kid, k in kinds.items():
        w = f"kinds.{kid}"
        if not ID.fullmatch(str(kid)):
            problems.append(f"{w}: an id is lower-case letters, digits and dashes")
        if not isinstance(k, dict):
            problems.append(f"{w}: a table")
            continue
        problems += [f"{w}.{x}: not a setting of a kind (settings: {', '.join(sorted(KINDS_KEYS))})"
                     for x in sorted(set(k) - KINDS_KEYS)]
        if not str(k.get("label") or "").strip():
            problems.append(f"{w}.label: what a person sees it as")
        mode = k.get("mode")
        if mode not in MODES:
            problems.append(f"{w}.mode: book (straight away) or request (it goes in as a request), not {mode!r}")
        slot = k.get("slot", "required" if mode == "book" else "optional")
        if slot not in SLOTS:
            problems.append(f"{w}.slot: one of {', '.join(SLOTS)}")
        if mode == "book" and slot != "required":
            problems.append(f"{w}.slot: a kind booked straight away needs a time (\"slot\": \"required\")")
        rl = k.get("roles")
        if slot != "none":
            if not isinstance(rl, list) or not rl:
                problems.append(f"{w}.roles: whose calendars it books (groups)")
            else:
                problems += [f"{w}.roles: there is no group {r!r}" for r in rl if r not in roles]
        for key, lo, hi in (("minutes", 5, 480), ("horizon_days", 1, 365), ("max_slots", 1, 200),
                            ("max_upcoming", 1, 20)):
            if key in k or (key in ("minutes", "horizon_days") and slot != "none"):
                try:
                    v = int(k.get(key))
                    if not lo <= v <= hi:
                        problems.append(f"{w}.{key}: between {lo} and {hi}")
                    elif key == "minutes" and v % slot_minutes:
                        problems.append(f"{w}.minutes: a multiple of the calendar's slot ({slot_minutes} minutes)")
                except (TypeError, ValueError):
                    problems.append(f"{w}.{key}: a whole number")
        wf = wf_problem(f"{w}.workflow", k.get("workflow"), up)
        if wf is not None:
            names = {i["name"]: i for i in wf.inputs}
            fixed = k.get("inputs") or {}
            if not isinstance(fixed, dict):
                problems.append(f"{w}.inputs: a table of input = value, given to the workflow as they are")
                fixed = {}
            qs = []
            for q in k.get("questions") or []:
                name = q if isinstance(q, str) else q.get("input") if isinstance(q, dict) else None
                if not name:
                    problems.append(f"{w}.questions: each is an input's name, or {{ input = ..., label = ... }}")
                    continue
                qs.append(name)
                if isinstance(q, dict):
                    problems += [f"{w}.questions.{name}.{x}: not a setting of a question (settings: "
                                 f"{', '.join(sorted(QUESTION_KEYS))})" for x in sorted(set(q) - QUESTION_KEYS)]
                    words = q.get("choices")
                    if words is not None:
                        have = [str(c) for c in (names.get(name) or {}).get("choices") or []]
                        if not isinstance(words, dict) or not have:
                            problems.append(f"{w}.questions.{name}.choices: the words a person sees for each of "
                                            f"{wf.id}'s choices ({{ choice = \"words\" }}), for a choice only")
                        else:
                            problems += [f"{w}.questions.{name}.choices: {wf.id} has no choice {c!r}"
                                         for c in sorted(set(words) - set(have))]
            given = {*fixed, *qs}
            ab = about_problems(w, k.get("about"), pack, up, names, given) if "about" in k else None
            problems += ab or []
            if ab == []:
                given.add(k["about"]["input"])
            if slot != "none":
                si = k.get("slot_input", "slot")
                given.add(si)
                if si not in names:
                    problems.append(f"{w}.slot_input: {wf.id} has no input {si!r} to give the time to")
            problems += [f"{w}: {wf.id} has no input {n!r}" for n in sorted({*fixed, *qs} - set(names))]
            missing = [n for n, i in names.items() if i.get("required") and i.get("default") is None and n not in given]
            if missing:
                problems.append(f"{w}: {wf.id} needs {', '.join(missing)}: ask it (questions) or give it (inputs)")
            if k.get("booked") and str(k["booked"]).split(".")[0] not in {s.id for s in wf.steps}:
                problems.append(f"{w}.booked: {wf.id} has no step {str(k['booked']).split('.')[0]!r}")
        if mode == "book" and not k.get("booked"):
            problems.append(f"{w}.booked: the step of {k.get('workflow')} that books it (its output says when)")
        if k.get("cancel_to"):
            # a move of the booking its workflow walks, to a state a person may move it to (the hub refuses it unless
            # that workflow is waiting on it then)
            wf = _workflow(pack, k.get("workflow") or "")
            about = getattr(wf, "record", None) if wf is not None and not isinstance(wf, list) else None
            life = (_type_doc(pack, about).get("lifecycle") or {}) if about else {}
            tos = {t.get("to") for t in life.get("transition") or [] if t.get("by") != "workflow"}
            if not about or not life:
                problems.append(f"{w}.cancel_to: {k.get('workflow')} walks no record with a lifecycle to cancel")
            elif k["cancel_to"] not in tos:
                problems.append(f"{w}.cancel_to: {schema.a_an(about)} is not moved to {k['cancel_to']!r} by a person")
            if not k.get("booking_kind"):
                problems.append(f"{w}.booking_kind: what its bookings are for (the Booking's kind), so the portal "
                                f"knows which may be cancelled")
            try:
                float(k.get("cancel_before_hours", 0))
            except (TypeError, ValueError):
                problems.append(f"{w}.cancel_before_hours: a number of hours")
    uploads = cfg.get("uploads")
    if uploads is not None and not isinstance(uploads, dict):
        problems.append("uploads: a table of what a person may send ([portal.uploads.<id>])")
        uploads = {}
    for uid, u in (uploads or {}).items():
        if not ID.fullmatch(str(uid)):
            problems.append(f"uploads.{uid}: an id is lower-case letters, digits and dashes")
        problems += upload_problems(f"uploads.{uid}", u, pack, up, portal_roles, mid)
    asks = cfg.get("asks")
    if asks is not None and not isinstance(asks, dict):
        problems.append("asks: a table of what anyone may send without signing in ([portal.asks.<id>])")
        asks = {}
    own = (pack.portal or {}).get("asks") or {}
    for aid, a in (asks or {}).items():
        if not ID.fullmatch(str(aid)):
            problems.append(f"asks.{aid}: an id is lower-case letters, digits and dashes")
        problems += ask_problems(f"asks.{aid}", a, pack, portal_roles if aid in own else set(), mid)
    lists = cfg.get("checklists")
    if lists is not None and not isinstance(lists, dict):
        problems.append("checklists: a table of what a person is shown still to send ([portal.checklists.<id>])")
        lists = {}
    for cid, c in (lists or {}).items():
        if not ID.fullmatch(str(cid)):
            problems.append(f"checklists.{cid}: an id is lower-case letters, digits and dashes")
        problems += checklist_problems(f"checklists.{cid}", c, pack, up)
    return problems


def checklist_problems(w: str, c, pack, up: list[str]) -> list[str]:
    """A checklist, ``[portal.checklists.<id>]``: what a person still has to send for one of their records, shown on
    their page. ``type``: a record type about the type that signs in; ``when``: which of their records of it have one
    (over ``record.`` and ``today``); ``items``: its list field of what is still needed (the hub keeps it as things
    come in); ``label``, and ``intro`` and ``done``: what it says above the list, and when nothing is left on it."""
    if not isinstance(c, dict):
        return [f"{w}: a table"]
    out = [f"{w}.{x}: not a setting of a checklist (settings: {', '.join(sorted(CHECKLIST_KEYS))})"
           for x in sorted(set(c) - CHECKLIST_KEYS)]
    if not str(c.get("label") or "").strip():
        out.append(f"{w}.label: what a person sees it as")
    tid = c.get("type")
    chain = _chain_docs(pack, tid) if isinstance(tid, str) else []
    if not chain:
        return out + [f"{w}.type: there is no record type {tid!r}"]
    if _scoped_doc(chain):
        return out + [f"{w}.type: {schema.a_an(tid)} falls under a scope ([members] or [access]): a person on the portal is no "
                      f"member of one, so a checklist is never about it"]
    fields = {f.get("name"): f for _, doc in reversed(chain) for f in doc.get("field") or [] if isinstance(f, dict)}
    if not any(f.get("type") == "reference" and f.get("rel") == "subject"
               and set(up) & set([f["target"]] if isinstance(f.get("target"), str) else f.get("target") or [])
               for f in fields.values()):
        out.append(f"{w}.type: {schema.a_an(tid)} is not about {schema.a_an(up[0] if up else 'person')} (no rel = \"subject\" reference "
                   f"to one): a person is shown only their own")
    if (fields.get(c.get("items")) or {}).get("type") != "list":
        out.append(f"{w}.items: the list field of {tid} that holds what is still needed, not {c.get('items')!r}")
    when = c.get("when")
    if when is not None:
        try:
            expr.check(str(when))
            out += [f"{w}.when: reads {x}; it reads the record (record.<field>) and today"
                    for x in expr.paths(str(when)) if x.split(".")[0] not in ("record", "today")]
        except expr.ExprError as exc:
            out.append(f"{w}.when: {exc}")
    return out


def upload_problems(w: str, u, pack, up: list[str], roles: set[str], mid) -> list[str]:
    """An upload, ``[portal.uploads.<id>]``: what each file a person sends becomes. ``type``: a record type about the
    type that signs in (a ``rel = "subject"`` reference to it or a type above it: ``up``), which names the workflow
    that takes in what is sent (its ``workflow``) and whose Create list the portal's member is on (``roles``,
    its roles); ``file``: its attachment field for one file; ``values``: the fields each record gets as they are;
    ``today``: its date fields set to the day it was sent; ``accept``: ``pdf``, ``picture`` or both; ``max_files``
    at once and ``per_day``, files a person may send of it in a day; ``notice``: what a person is told before they
    first send one (where what they send goes, who reads it), which they tick that they have read, once for each
    wording of it (``Portal.notices_due``)."""
    if not isinstance(u, dict):
        return [f"{w}: a table"]
    out = [f"{w}.{x}: not a setting of an upload (settings: {', '.join(sorted(UPLOAD_KEYS))})"
           for x in sorted(set(u) - UPLOAD_KEYS)]
    if not str(u.get("label") or "").strip():
        out.append(f"{w}.label: what a person sees it as")
    if "notice" in u and (not isinstance(u["notice"], str) or not u["notice"].strip()
                          or len(u["notice"]) > NOTICE_MAX):
        out.append(f"{w}.notice: what a person is told before they first send one, in at most {NOTICE_MAX} "
                   f"characters")
    for key, lo, hi, dflt in (("max_files", 1, 20, MAX_FILES), ("per_day", 1, 500, PER_DAY)):
        v = u.get(key, dflt)
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            out.append(f"{w}.{key}: a whole number between {lo} and {hi}")
    acc = u.get("accept", DEFAULT_ACCEPT)
    if not isinstance(acc, list) or not acc or set(map(str, acc)) - set(ACCEPT):
        out.append(f"{w}.accept: what it takes, one or more of {', '.join(ACCEPT)} (by the file's own bytes)")
    tid = u.get("type")
    chain = _chain_docs(pack, tid) if isinstance(tid, str) else []
    if not chain:
        out.append(f"{w}.type: there is no record type {tid!r}")
        return out
    if _scoped_doc(chain):
        out.append(f"{w}.type: {schema.a_an(tid)} falls under a scope ([members] or [access]): a person on the portal is no "
                   f"member of one, so an upload is never filed as one")
    fields = {f.get("name"): f for _, doc in reversed(chain) for f in doc.get("field") or [] if isinstance(f, dict)}
    if chain[0][1].get("abstract"):
        out.append(f"{w}.type: {tid} is abstract: name a type under it")

    def targets(f):
        return [f["target"]] if isinstance(f.get("target"), str) else list(f.get("target") or [])
    if not any(f.get("type") == "reference" and f.get("rel") == "subject" and set(up) & set(targets(f))
               for f in fields.values()):
        out.append(f"{w}.type: {schema.a_an(tid)} is not about {schema.a_an(up[0] if up else 'person')} (no rel = \"subject\" reference "
                   f"to one): what a person sends is filed as theirs")
    ff = fields.get(u.get("file"))
    if not ff or ff.get("type") != "attachment":
        out.append(f"{w}.file: the attachment field of {tid} that holds the file, not {u.get('file')!r}")
    elif ff.get("list") or "*" in str(ff.get("path") or "") or ff.get("by") == "workflow":
        out.append(f"{w}.file: {ff['name']} holds one file, written by whoever makes the record (each file sent is a "
                   f"record of its own)")
    vals = u.get("values", {})
    if not isinstance(vals, dict):
        out.append(f"{w}.values: a table of field = value that each record sent gets")
        vals = {}
    today = u.get("today", [])
    if not isinstance(today, list):
        out.append(f"{w}.today: a list of {tid}'s date fields set to the day it was sent")
        today = []
    for n, v in vals.items():
        f = fields.get(n)
        if not f:
            out.append(f"{w}.values: {tid} has no field {n!r}")
        elif n == u.get("file") or f.get("rel") == "subject" or n in today:
            out.append(f"{w}.values: {n} is the portal's to set (the file, who sent it, or the day)")
        elif f.get("choices") and v not in f["choices"]:
            out.append(f"{w}.values.{n}: {v!r} is not one of {tid}'s choices for {n}")
    out += [f"{w}.today: {tid} has no date field {n!r}" for n in today
            if (fields.get(n) or {}).get("type") != "date"]
    dc = next((d["scheme"] for _, d in chain if d.get("scheme")), None)
    if roles and dc not in pack.makes_of(roles):
        out.append(f"{w}.type: {mid} may not make a record of {dc} ({schema.a_an(tid)}'s scheme): what a person sends is made as "
                   f"the portal's member, so list one of its groups in the Create list of access.schemes.{dc}")
    owner = next((d["workflow"] for _, d in chain if isinstance(d.get("workflow"), dict)), None)
    wid = (owner or {}).get("id")
    if not wid:
        out.append(f"{w}.type: {tid} names no workflow (\"workflow\": {{ \"id\": ... }}) to take in what is sent: nothing a "
                   f"person sends may lie unread")
    elif _workflow(pack, wid) is None:
        out.append(f"{w}.type: {tid}'s workflow {wid!r} is not one of the pack's")
    return out


def ask_problems(w: str, a, pack, roles: set[str], mid) -> list[str]:
    """An ask, ``[portal.asks.<id>]``: what anyone may send the organization without signing in (an enquiry, a question),
    filed as a record of its ``type``, written as the portal's member, so its type's own workflow takes it in.
    ``fields``: the type's fields a person fills in, each a name or ``{field, label, help, required, choices}``
    (``choices``: the words a person sees for each of the field's choices they may pick, and only those): words or
    a choice, never one a workflow or a move writes, nor its state. ``values``: the fields each record gets, as they
    are or with ``{{ask.<field>}}`` (what they wrote) and ``{{today}}``; ``today``: its date fields set to the day it
    was sent; ``done``: what the page says once it is sent. ``roles``: the portal member's roles, for an ask the
    organization's own ``[portal]`` names (one of them is on the type's Create list); one a module adds is offered once the
    portal's member may make one (a role given to it)."""
    if not isinstance(a, dict):
        return [f"{w}: a table"]
    out = [f"{w}.{x}: not a setting of an ask (settings: {', '.join(sorted(ASK_KEYS))})"
           for x in sorted(set(a) - ASK_KEYS)]
    if not str(a.get("label") or "").strip():
        out.append(f"{w}.label: what a person sees it as")
    if "done" in a and (not isinstance(a["done"], str) or not a["done"].strip() or len(a["done"]) > NOTICE_MAX):
        out.append(f"{w}.done: what the page says once it is sent, in at most {NOTICE_MAX} characters")
    tid = a.get("type")
    chain = _chain_docs(pack, tid) if isinstance(tid, str) else []
    if not chain:
        return out + [f"{w}.type: there is no record type {tid!r}"]
    if chain[0][1].get("abstract"):
        out.append(f"{w}.type: {tid} is abstract: name a type under it")
    fields = {f.get("name"): f for _, doc in reversed(chain) for f in doc.get("field") or [] if isinstance(f, dict)}
    state = next(((d.get("lifecycle") or {}).get("field") for _, d in chain if d.get("lifecycle")), None)
    asked: list[str] = []
    raw = a.get("fields")
    if not isinstance(raw, list) or not raw:
        out.append(f"{w}.fields: the fields of {tid} a person fills in")
        raw = []
    for spec in raw:
        if isinstance(spec, str):
            spec = {"field": spec}
        if not isinstance(spec, dict):
            out.append(f"{w}.fields: each is a field's name, or {{ field = ..., label = ... }}")
            continue
        name = spec.get("field")
        out += [f"{w}.fields.{name}.{x}: not a setting of a field (settings: {', '.join(sorted(ASK_FIELD_KEYS))})"
                for x in sorted(set(spec) - ASK_FIELD_KEYS)]
        f = fields.get(name)
        if not f:
            out.append(f"{w}.fields: {tid} has no field {name!r}")
            continue
        asked.append(name)
        if (f.get("type") or "string") not in ASK_TYPES or f.get("list") or "*" in str(f.get("path") or ""):
            out.append(f"{w}.fields.{name}: a person fills in words or picks a choice here, and {name} is a "
                       f"{f.get('type')}{' list' if f.get('list') else ''}")
        if f.get("by") in ("workflow", "move") or name == state:
            out.append(f"{w}.fields.{name}: {name} is written by {f.get('by') or 'a move'}, not by whoever asks")
        if "required" in spec and not isinstance(spec["required"], bool):
            out.append(f"{w}.fields.{name}.required: true or false")
        words = spec.get("choices")
        if words is not None:
            have = [str(c) for c in f.get("choices") or []]
            if not isinstance(words, dict) or not words or not have:
                out.append(f"{w}.fields.{name}.choices: the words a person sees for each of {name}'s choices they "
                           f"may pick ({{ choice = \"words\" }}), for a choice only")
            else:
                out += [f"{w}.fields.{name}.choices: {tid} has no choice {c!r} for {name}"
                        for c in sorted(set(words) - set(have))]
    vals = a.get("values", {})
    if not isinstance(vals, dict):
        out.append(f"{w}.values: a table of field = value that each record sent gets")
        vals = {}
    today = a.get("today", [])
    if not isinstance(today, list):
        out.append(f"{w}.today: a list of {tid}'s date fields set to the day it was sent")
        today = []
    for n, v in vals.items():
        f = fields.get(n)
        if not f:
            out.append(f"{w}.values: {tid} has no field {n!r}")
            continue
        if n in asked or n in today:
            out.append(f"{w}.values: {n} is asked, or set to the day it was sent")
        if f.get("by") == "workflow" or n == state:
            out.append(f"{w}.values: {n} is written by its workflow, not by whoever asks")
        for ph in ASK_PLACEHOLDER.findall(str(v)) if isinstance(v, str) else []:
            if ph != "today" and ph.split(".", 1)[1] not in asked:
                out.append(f"{w}.values.{n}: {{{{{ph}}}}} names no field the ask asks")
        if isinstance(v, str) and re.search(r"\{\{", ASK_PLACEHOLDER.sub("", v)):
            out.append(f"{w}.values.{n}: only {{{{ask.<field>}}}} and {{{{today}}}} are filled in here")
        if f.get("choices") and not (isinstance(v, str) and ASK_PLACEHOLDER.search(v)) and v not in f["choices"]:
            out.append(f"{w}.values.{n}: {v!r} is not one of {tid}'s choices for {n}")
    out += [f"{w}.today: {tid} has no date field {n!r}" for n in today
            if (fields.get(n) or {}).get("type") != "date"]
    missing = [n for n, f in fields.items() if f.get("required") and n not in asked and n not in vals
               and n not in today and "*" not in str(f.get("path") or "")
               and not (isinstance(f.get("required"), str))]
    if missing:
        out.append(f"{w}: {schema.a_an(tid)} needs {', '.join(missing)}: ask it (fields) or give it (values)")
    dc = next((d["scheme"] for _, d in chain if d.get("scheme")), None)
    if roles and dc not in pack.makes_of(roles):
        out.append(f"{w}.type: {mid} may not make a record of {dc} ({schema.a_an(tid)}'s scheme): what a person sends is made as "
                   f"the portal's member, so list one of its groups in the Create list of access.schemes.{dc}")
    owner = next((d["workflow"] for _, d in chain if isinstance(d.get("workflow"), dict)), None)
    wid = (owner or {}).get("id")
    if not wid:
        out.append(f"{w}.type: {tid} names no workflow (\"workflow\": {{ \"id\": ... }}) to take in what is sent: nothing a "
                   f"person sends may lie unread")
    elif _workflow(pack, wid) is None:
        out.append(f"{w}.type: {tid}'s workflow {wid!r} is not one of the pack's")
    return out


def about_problems(w: str, ab, pack, up: list[str], names: dict, given: set) -> list[str]:
    """A kind's ``about = { type, when, input }``: a record type about the type that signs in (a ``rel = "subject"``
    reference to it or to a type above it; ``up`` is that type, then the pack's types above it), a condition over ``record.`` (and ``today``) that says which of a person's records of it the
    kind is for, and the workflow's reference input the chosen one goes to (not given otherwise)."""
    if not isinstance(ab, dict):
        return [f"{w}.about: a table {{ type = ..., when = ..., input = ... }}: which of the person's own records the "
                f"kind is about"]
    out = [f"{w}.about.{x}: not a setting (settings: {', '.join(sorted(ABOUT_KEYS))})"
           for x in sorted(set(ab) - ABOUT_KEYS)]
    subject = up[0] if up else None
    tid = ab.get("type")
    chain = _chain_docs(pack, tid) if isinstance(tid, str) else []
    if not chain:
        out.append(f"{w}.about.type: there is no record type {tid!r}")
    elif _scoped_doc(chain):
        out.append(f"{w}.about.type: {schema.a_an(tid)} falls under a scope ([members] or [access]): a person on the portal is "
                   f"no member of one, so a kind is never about it")
    elif not any(f.get("rel") == "subject" and set(up) & set([f["target"]] if isinstance(f.get("target"), str)
                                                              else f.get("target") or [])
                 for _, doc in chain for f in doc.get("field") or [] if isinstance(f, dict)):
        out.append(f"{w}.about.type: {schema.a_an(tid)} is not about {schema.a_an(subject)} (no rel = \"subject\" reference to one): a "
                   f"person chooses from their own")
    when = ab.get("when")
    if when is not None:
        try:
            expr.check(str(when))
            out += [f"{w}.about.when: reads {x}; it reads the record (record.<field>) and today"
                    for x in expr.paths(str(when)) if x.split(".")[0] not in ("record", "today")]
        except expr.ExprError as exc:
            out.append(f"{w}.about.when: {exc}")
    name = ab.get("input")
    i = names.get(name) if isinstance(name, str) else None
    if not i or i.get("type") != "reference":
        out.append(f"{w}.about.input: the reference input of the kind's workflow the chosen record goes to, not "
                   f"{name!r}")
    elif name in given:
        out.append(f"{w}.about.input: {name} is given by the kind already (inputs or questions); the person's choice "
                   f"gives it")
    elif isinstance(tid, str) and i.get("target") and not {t for t, _ in chain} & set(i["target"]):
        out.append(f"{w}.about.input: {name} takes {schema.a_an(' or '.join(i['target']))}, not {schema.a_an(tid)}")
    return out


# ------------------------------------------------------------------------------------------ helpers
FIGURE = re.compile(r"-?\d+(?:\.\d+)?")


def answer_problem(q: dict, value) -> str | None:
    """What is wrong with a person's answer to a figure or a date (``q`` as :meth:`Portal.questions` gives it), in
    the portal's words, or None. A figure may be written with a dollar sign, spaces and thousands commas; it is read
    by the workflow's own input (exact, at its places)."""
    raw = str(value if value is not None else "").strip()
    if not raw:
        return f"{q['label']}: answer it" if q["required"] else None
    if q["type"] in ("decimal", "number"):
        plain = raw.replace("$", "").replace(",", "").replace(" ", "")
        if not FIGURE.fullmatch(plain) or (q["type"] == "number" and "." in plain):
            return f"{q['label']}: write {'a whole number' if q['type'] == 'number' else 'a number'}, such as " \
                   f"{'3' if q['type'] == 'number' else '1250.00'}"
    elif q["type"] == "date":
        try:
            date.fromisoformat(raw)
        except ValueError:
            return f"{q['label']}: write the date as year-month-day, such as 2025-03-01"
    return None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _stamp(t: datetime) -> str:
    return t.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse(stamp: str) -> datetime:
    return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))


def norm_identifier(v) -> str:
    """An identifier as a person types it, as it is compared: letters and digits, upper case (spaces, dashes go)."""
    return "".join(ch for ch in str(v or "").upper() if ch.isalnum())


def norm_date(v) -> str | None:
    try:
        return date.fromisoformat(str(v or "").strip()[:10]).isoformat()
    except ValueError:
        return None


def client_key(client) -> str | None:
    """Where a request came from, as it is counted: an IPv6 address by its /64 (one household or one host's whole
    range: rotating within it gets past nothing), anything else as it is."""
    if not client:
        return None
    import ipaddress
    try:
        ip = ipaddress.ip_address(str(client).strip())
    except ValueError:
        return str(client)[:64]
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def clock(t: datetime) -> str:
    """A time as people say it: 9:00 a.m., 12:30 p.m."""
    h = t.hour % 12 or 12
    return f"{h}:{t:%M} {'a.m.' if t.hour < 12 else 'p.m.'}"


def day_words(t) -> str:
    """A day in words: Monday, November 23."""
    return f"{t:%A}, {t:%B} {t.day}"


def when_words(t: datetime) -> str:
    return f"{day_words(t)} at {clock(t)}"


# ------------------------------------------------------------------------------------------ the portal
@dataclass(frozen=True)
class Shown:
    """Who sees a record, or something kept in it, in the portal now (:func:`shows`).

    ``somebody``: whether anybody does. ``names``: those of them whom the asker may open, by name. ``others``: how many more do, whom the
    asker may not open: say that there are some, never who. ``sends``: whether somebody whose own record it is, or is kept in it, can book
    or send something there now. They sign in as before once it is limited, but what they ask for is refused until a group of the portal's
    member is on the limit too."""
    somebody: bool = False
    names: tuple[str, ...] = ()
    others: int = 0
    sends: bool = False


def shows(hub, rec: dict | str, asker: dict | None = None) -> Shown:
    """Who sees ``rec`` (a record, or its ``Type/id``), or anything kept in it at any level, in the portal as things are now: what a limit on
    seeing it would take from them. Nobody, where there is no portal, or its settings have a problem. ``asker``: who is told, and so may
    be told names; None: no names."""
    try:
        portal = Portal(hub)
    except ValueError:
        return Shown()
    refs = limits.under(hub, rec if isinstance(rec, str) else f"{rec['resourceType']}/{rec['id']}")
    kin = set(hub.family(portal.subject_type))
    rows = hub.db.records.find({"_id": {"$in": sorted(refs)}}, fields=["subject"])
    own = {r["_id"] for r in rows if r["_id"].partition("/")[0] in kin}
    people = own | {r["subject"] for r in rows if (r.get("subject") or "").partition("/")[0] in kin}
    seen = [x for x in sorted(people) if portal.tells_of(x) & refs]
    open_ = [x for x in seen if asker is not None and hub.may(asker, "view", x) and not hub.kept_from(asker, x)]
    with hub.reading_as(asker):
        names = tuple(sorted(hub.short_title(hub.face_of(asker, hub.records.read(*x.split("/", 1))), seen=True) for x in open_))
    return Shown(bool(seen), names, len(seen) - len(open_), any(portal.signs_in(x) and not hub.kept_from(portal.member, x) for x in own))


def sent_about(hub, run: dict) -> list[str]:
    """The records that what a run makes was sent about, for one that somebody's form here started: their own, and the one the run is about.
    [] for any other run."""
    cfg = config(hub.pack) if hub.pack else {}
    if not cfg or run.get("started_by") != cfg.get("member"):
        return []
    return [ref for ref in dict.fromkeys((run.get("record"), run.get("subject"))) if ref and "/" in str(ref)]


class Portal:
    """The portal's work, as its service member, on the hub: identity, slots, bookings through workflows, the
    person's own view. ``web/portal_api.py`` puts it on the hub's ``/api/portal/``."""

    def __init__(self, hub, *, dev: bool = False):
        self.hub, self.dev = hub, dev
        problems = check_config(hub.pack)
        if problems:
            raise ValueError("[portal]: " + "; ".join(problems))
        self.cfg = config(hub.pack)
        if not self.cfg:
            raise ValueError("this organization has no [portal]: its pack says what people may book online")
        pend = (self.cfg.get("register") or {}).get("pending")
        if pend:
            rec = self._fill({}, pend)
            if schema.is_active(self._rt(), rec):
                raise ValueError(f"[portal] register.pending: a record with {pend} is still active as "
                                 f"{self.subject_type} says it: a new registration must not sign in before the "
                                 f"organization takes it in")
        for uid, u in self.uploads().items():  # as this hub has the type, not only as the pack wrote it
            rt = hub.record_type(u["type"])
            gone = [n for n in [u["file"], *(u.get("values") or {}), *(u.get("today") or [])]
                    if rt is not None and rt.field(n) is None]
            if rt is None or gone:
                raise ValueError(f"[portal] uploads.{uid}: this organization's {u['type']} has no "
                                 f"{', '.join(gone) or 'type'}")
            if not schema.starts_workflow(rt, self._sent(rt, u, None, None)):
                raise ValueError(f"[portal] uploads.{uid}: {schema.a_an(u['type'])} sent with {u.get('values') or {}} starts no "
                                 f"workflow (its type's workflow when does not hold of it): nothing would read it")

    # --- configuration
    @property
    def member(self) -> dict:
        return self.hub.member(self.cfg["member"])

    def say(self, key: str, **values) -> str:
        text = str((self.cfg.get("wording") or {}).get(key) or WORDING[key])
        for k, v in values.items():
            text = text.replace("{" + k + "}", str(v))
        return text

    def kinds(self) -> dict[str, dict]:
        return {kid: {"id": kid, **k} for kid, k in (self.cfg.get("kinds") or {}).items()}

    def uploads(self) -> dict[str, dict]:
        return {uid: {"id": uid, **u} for uid, u in (self.cfg.get("uploads") or {}).items()}

    def upload_kind(self, uid: str) -> dict:
        from .hub import NotFound
        u = self.uploads().get(uid)
        if not u:
            raise NotFound(f"there is nothing to send called {uid!r}")
        return u

    def asks(self) -> dict[str, dict]:
        """What anyone may send without signing in (``[portal.asks.<id>]``), as the portal's member may file it now:
        one a module adds waits until the organization gives the portal's member a role on its type's Create list."""
        out = {}
        for aid, a in (self.cfg.get("asks") or {}).items():
            rt = self.hub.record_type(a.get("type") or "")
            if rt is not None and self.hub.may_create(self.member, rt.id):
                out[aid] = {"id": aid, **a}
        return out

    def ask_kind(self, aid: str) -> dict:
        from .hub import NotFound
        a = self.asks().get(aid)
        if not a:
            raise NotFound(f"there is nothing to send called {aid!r}")
        return a

    def ask_fields(self, a: dict) -> list[dict]:
        """What an ask asks, in the portal's words: ``{name, label, help, required, type, choices}``, ``type`` text
        (several lines), string (one) or choice (``choices``: ``[value, words]``). Help is the ask's own or none:
        the type's help is written for staff (who files it, what the organization does with it), never for whoever
        fills in the form."""
        rt = self.hub.record_type(a["type"])
        out = []
        for spec in a.get("fields") or []:
            spec = {"field": spec} if isinstance(spec, str) else spec
            f = rt.field(spec["field"])
            if f is None:
                continue
            words = spec.get("choices") or {c: (f.get("labels") or {}).get(c, c) for c in f.get("choices") or []}
            out.append({"name": f["name"], "label": spec.get("label") or f.get("label") or f["name"],
                        "help": spec.get("help") or "",
                        "required": bool(spec.get("required") or f.get("required") is True),
                        "type": "choice" if words else "text" if f["type"] == "text" else "string",
                        "choices": [[str(c), str(w)] for c, w in words.items()]})
        return out

    def ask(self, aid: str, values: dict, client: str | None = None) -> dict:
        """What someone sent without signing in (an ask, ``[portal.asks.<id>]``): a record of the ask's type with
        what they wrote, the ask's values and the day, written as the portal's member, so its type's own workflow
        takes it in as it does any record made. Counted per address and against everyone's ceiling, as a
        registration is, so the form is not a way to fill the organization's files. ``{ask, record}``."""
        from .hub import Denied, Invalid
        a = self.ask_kind(aid)
        key = f"portal ask {client_key(client) or 'unknown'}"
        now = nova_clock.real()
        if self.hub._locked_until(key, now):
            raise Denied("Too many messages from here. Try again later, or call the organization.")
        self._ceiling()
        self.hub.db.surviving(lambda: self.hub._bump_failures(key, now, ASK_LIMIT))
        rt = self.hub.record_type(a["type"])
        given: dict = {}
        problems = []
        for f in self.ask_fields(a):
            v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(values.get(f["name"]) or "")).strip()
            v = v[:ASK_TEXT] if f["type"] == "text" else " ".join(v.split())[:200]
            if not v:
                if f["required"]:
                    problems.append(f"{f['label']}: required")
                continue
            if f["type"] == "choice" and v not in [c for c, _ in f["choices"]]:
                problems.append(f"{f['label']}: choose one")
                continue
            given[f["name"]] = v
        if problems:
            raise Invalid("the form has problems", problems)
        today = self.hub.engine.now().date().isoformat()

        def fill(v):
            if not isinstance(v, str):
                return v
            return ASK_PLACEHOLDER.sub(lambda m: today if m.group(1) == "today"
                                       else str(given.get(m.group(1).split(".", 1)[1]) or ""), v).strip()
        rec: dict = {}
        for name, v in [*given.items(), *((n, fill(v)) for n, v in (a.get("values") or {}).items()),
                        *((n, today) for n in a.get("today") or [])]:
            f = rt.field(name)
            if f is not None and v not in (None, ""):
                rec = schema.place(rec, f, v)
        with self.hub.db:
            made = self.hub.create_record(self.member, rt.id, rec)
        return {"ask": aid, "record": f"{rt.id}/{made['id']}"}

    def kind(self, kid: str) -> dict:
        from .hub import NotFound
        k = self.kinds().get(kid)
        if not k:
            raise NotFound(f"there is no kind {kid!r}")
        return k

    def slot_mode(self, k: dict) -> str:
        return k.get("slot", "required" if k.get("mode") == "book" else "optional")

    @property
    def subject_type(self) -> str:
        """The type whose records sign in (``[portal.identity] type``, else ``[portal] subject``, else the organization's
        subject type); those of every type under it sign in too."""
        return ((self.cfg.get("identity") or {}).get("type") or self.cfg.get("subject")
                or self.hub.pack.subject_type)  # "" when the organization names none (check_config refuses a portal then)

    def _rt(self):
        return self.hub.record_type(self.subject_type)

    def code_minutes(self) -> int:
        return int((self.cfg.get("code") or {}).get("minutes", CODE_MINUTES))

    def closed(self) -> str | None:
        """Why the portal is not open now, in words for the staff (the person is told ``closed``), or None. It is
        closed while the organization pack has a problem (a change on disk not yet reviewed, say), and while a workflow
        a kind starts is not an active definition of the hub's that still asks what the kind says (a
        workflow changed on the hub, not on disk: the pack's own copy was checked when it was loaded)."""
        from .hub import HubError
        if getattr(self.hub, "pack_problem", None):
            return f"the organization pack has a problem: {self.hub.pack_problem}"
        wids = [("intake_workflow", self.cfg.get("intake_workflow"))] if self.cfg.get("intake_workflow") else []
        for kid, k in self.kinds().items():
            wids.append((f"kinds.{kid}.workflow", k.get("workflow")))
        for uid, u in self.uploads().items():  # what is sent is taken in by its type's own workflow
            rt = self.hub.record_type(u["type"])
            wids.append((f"uploads.{uid}.type", ((rt.workflow or {}) if rt else {}).get("id") or u["type"]))
        for where, wid in wids:
            try:
                wf, _ = self.hub.workflow(wid)
            except HubError as exc:
                return f"{where}: {wid} is not an active workflow of this organization ({exc})"
            if where.startswith("kinds."):
                k = self.kinds()[where.split(".")[1]]
                qs = [q if isinstance(q, str) else q["input"] for q in k.get("questions") or []]
                problems = []
                missing = [n for n in qs if n not in {i["name"] for i in wf.inputs}]
                if missing:
                    problems.append(f"{where}: {wid} in force has no input {', '.join(missing)}")
                if problems:
                    return "; ".join(problems)
        return None

    def questions(self, k: dict) -> list[dict]:
        """The kind's questions, as the pack's ``[portal]`` words them: the workflow's input (its name, type, choices,
        whether it is required) with the portal's label and help only. The workflow's own help is written for staff
        and is never shown here. A choice is ``[(value, words)]``."""
        wf, _ = self.hub.workflow(k["workflow"])
        by = {i["name"]: i for i in wf.inputs}
        out = []
        for q in k.get("questions") or []:
            q = {"input": q} if isinstance(q, str) else q
            name = q["input"]
            if name not in by:
                continue
            i = by[name]
            words = q.get("choices") or {}
            out.append({"name": name, "label": q.get("label") or i.get("label") or name, "help": q.get("help") or "",
                        "type": i.get("type") or "string", "required": bool(i.get("required")),
                        "choices": [[str(c), str(words.get(c) or str(c).replace("-", " ").capitalize())]
                                    for c in i.get("choices") or []]})
        return out

    def register_fields(self) -> list[dict]:
        """The fields a new person gives: the subject type's, in the portal's words where ``[portal.register]``
        words them (``{field, label, help, required}``; ``required`` may only add to what the type requires)."""
        rt = self._rt()
        reg = self.cfg.get("register") or {}
        out = []
        for entry in reg.get("fields") or []:
            words = entry if isinstance(entry, dict) else {"field": entry}
            f = rt.field(words.get("field"))
            if not f:
                continue
            f = dict(f)
            for key in ("label", "help", "autocomplete"):
                if words.get(key):
                    f[key] = str(words[key])
            if words.get("required"):
                f["required"] = True
            out.append(f)
        return out

    def checks(self) -> list[dict]:
        """What a person gives with their identifier to sign in (``[portal.identity] check``): fields of the
        subject's record, in the portal's words. None, where the organization asks for the code alone."""
        rt = self._rt()
        out = []
        for c in (self.cfg.get("identity") or {}).get("check") or []:
            f = rt.field(c.get("field"))
            if f:
                out.append({"name": f["name"], "path": f["path"], "type": f["type"],
                            "label": str(c.get("label") or f.get("label") or f["name"]),
                            "help": str(c.get("help") or ""), "autocomplete": str(c.get("autocomplete") or "off")})
        return out

    def public(self) -> dict:
        """What the portal's pages show, and nothing more: words, kinds and the questions they ask, the fields a new
        person gives. The pages ask the hub for this; it holds no record and no secret."""
        rt = self._rt()
        ident = self.cfg.get("identity") or {}
        checks = self.checks()
        asked = {c["name"]: c for c in checks}
        id_name = ((rt.base_map.get("identifier") or {}).get("fields") or [""])[0]
        contact_name = ((rt.base_map.get("contact") or {}).get("fields") or [""])[0]
        id_f = rt.field(id_name)
        organization = (self.hub.pack.organization or {}) if self.hub.pack else {}
        kinds = []
        for k in self.kinds().values():
            kinds.append({"id": k["id"], "label": k["label"], "description": k.get("description") or "",
                          "mode": k["mode"], "slot": self.slot_mode(k), "questions": self.questions(k),
                          "about": bool(k.get("about")),
                          "cancel": bool(k.get("cancel_to")),
                          "cancel_before_hours": float(k.get("cancel_before_hours", 0))})
        fields = []
        reach = {"sms": "tel", "email": "email"}.get(str((self.cfg.get("code") or {}).get("channel")), "off")
        for f in self.register_fields():
            fields.append({"name": f["name"], "label": f.get("label") or f["name"], "type": f["type"],
                           "required": bool(f.get("required")), "help": f.get("help") or "",
                           "role": "identifier" if f["name"] == id_name else
                                   "contact" if f["name"] == contact_name else "",
                           # what the browser may fill it from: as the pack says; else as its sign-in check
                           # says; else, for the contact, what the code is sent by
                           "autocomplete": f.get("autocomplete") or (asked.get(f["name"]) or {}).get("autocomplete")
                                           or (reach if f["name"] == contact_name else "off")})
        return {"title": self.cfg.get("title") or organization.get("name") or "", "welcome": self.cfg.get("welcome") or "",
                "privacy": self.cfg.get("privacy") or "", "contact_line": self.cfg.get("contact_line") or "",
                "public_origin": self.cfg.get("public_origin") or "",
                "wording": {k: self.say(k) for k in WORDING}, "code_minutes": self.code_minutes(),
                "session_minutes": int(self.cfg.get("session_minutes", SESSION_MINUTES)),
                "identity": {"identifier_label": ident.get("identifier_label") or (id_f or {}).get("label")
                             or "Identifier",
                             "identifier_inputmode": ident.get("inputmode") or "text",
                             "digits": ident.get("digits"), "identifier_help": ident.get("identifier_help") or "",
                             "checks": [{k: c[k] for k in ("name", "label", "help", "type", "autocomplete")}
                                        for c in checks]},
                "register": bool(self.cfg.get("intake_workflow") and self.cfg.get("register")),
                "register_fields": fields, "kinds": kinds, "dev": self.dev,
                "uploads": [{"id": u["id"], "label": u["label"], "description": u.get("description") or "",
                             "max_files": int(u.get("max_files", MAX_FILES)),
                             "accept": [a for a in ACCEPT if a in (u.get("accept") or DEFAULT_ACCEPT)],
                             "max_bytes": UPLOAD_FILE} for u in self.uploads().values()],
                "asks": [{"id": a["id"], "label": a["label"], "description": a.get("description") or "",
                          "done": a.get("done") or "", "fields": self.ask_fields(a)} for a in self.asks().values()]}

    # --- counting: lockouts as the staff sign-in counts them (``credentials``), caps in fixed windows of our own
    def _keys(self, client: str | None, identifier: str | None) -> list[tuple[str, int]]:
        out = []
        ck = client_key(client)
        if ck:
            out.append((f"portal client {ck}", CLIENT_LIMIT))
        if identifier:  # the identifier typed, hashed: it locks whether or not anyone has it, so it says nothing
            out.append((f"portal id {_sha(norm_identifier(identifier))[:32]}", PERSON_LIMIT))
        return out

    def _check_locked(self, client, identifier, also=()) -> None:
        from .hub import Denied
        now = nova_clock.real()
        for key, _ in [*self._keys(client, identifier), *also]:
            if self.hub._locked_until(key, now):
                raise Denied("Too many attempts. Wait a quarter of an hour and try again, or call the organization.")

    def _bump(self, keys, what: str | None) -> None:
        now = nova_clock.real()

        def write():
            for key, limit in keys:
                self.hub._bump_failures(key, now, limit)
            if what:
                self.hub.track.append(self.member, "portal.signin_failed", "portal", data={"what": what})
        self.hub.db.surviving(write)

    def _hit(self, key: str, seconds: int) -> int:
        """One more in this window for ``key``, atomically: how many there have been in it, this one included. Never
        inside a transaction (a count stays counted)."""
        from .store import DuplicateKey
        now = nova_clock.real()
        bucket = int(now.timestamp() // seconds)
        _id = f"{key}|{seconds}|{bucket}"
        ends = _stamp(datetime.fromtimestamp((bucket + 1) * seconds, timezone.utc))
        for _ in range(3):
            try:
                row = self.hub.db.portal_counts.find_one_and_update(
                    {"_id": _id}, {"$inc": {"n": 1}, "$setOnInsert": {"key": key, "expires_at": ends}}, upsert=True)
                return int(row["n"])
            except DuplicateKey:  # two first hits at once: the other made the row, count on it
                continue
        return 10 ** 6

    def _ceiling(self) -> None:
        """Everyone's sign-ins and registrations begun in this minute: past ``per_minute``, nobody's (a flood spends
        no codes, no track and no records)."""
        from .hub import Denied
        if self._hit("portal minute", 60) > int(self.cfg.get("per_minute", PER_MINUTE)):
            raise Denied(self.say("busy"))

    # --- identity
    def _find(self, identifier: str, given: dict | None = None) -> str | None:
        """The one active record of the type that signs in (or a type under it) with this identifier that also holds
        everything the organization asks a person to give (``checks``), as ``Type/id`` of its own type. A registration
        still pending (``[portal.register] pending``) is not active, so it is not found."""
        rt = self._rt()
        want = norm_identifier(identifier)
        checks = self.checks()
        asked = {}
        for c in checks:
            v = str((given or {}).get(c["name"]) or "").strip()
            asked[c["name"]] = norm_date(v) if c["type"] == "date" else " ".join(v.lower().split())
        if not want or not all(asked.values()):
            return None
        # the narrowest search the store can make: a date kept at the top of the record, else the words a record is
        # found by (what else was given, then the identifier as typed and as the hub compares it)
        kin = self.hub.family(rt.id)
        dated = next((c for c in checks if c["type"] == "date" and schema.FIELD_PATH.fullmatch(c["path"])
                      and "." not in c["path"]), None)
        if dated:
            day = asked[dated["name"]]
            found = self.hub.records.search(kin, limit=None, field=dated["path"], since=day, until=day + "~")
        else:
            found = []
            for words in [*asked.values(), str(identifier).strip(), want]:
                found = self.hub.records.search(kin, limit=None, text=words)
                if found:
                    break
        hits = []
        for rec in found:
            seen = schema.project(rt, rec, self.hub.member_types())  # its [base] is the one at the top of its chain
            if norm_identifier(seen.get("identifier")) != want or not schema.is_active(rt, rec):
                continue
            held = {c["name"]: schema.first(rec, c["path"]) for c in checks}
            if all((norm_date(held[c["name"]]) if c["type"] == "date"
                    else " ".join(str(held[c["name"]] or "").lower().split())) == asked[c["name"]] for c in checks):
                hits.append(f"{rec.get('resourceType') or rt.id}/{rec['id']}")
        return hits[0] if len(hits) == 1 else None  # two records with one identifier: neither is signed into

    def begin_sign_in(self, identifier: str, given: dict | None = None, client: str | None = None) -> dict:
        """Step one: an identifier, and whatever else the organization asks with it (``given``: a check's field to
        what was typed). The answer is the same whether or not they match anyone, and whether or not a code went
        out: a sign-in to finish (``challenge``, for the browser to keep) and, only on a dev hub, the code itself.
        Every attempt counts against the identifier typed (matched or not, so the lock's timing tells nothing), and
        a record is sent at most ``SENDS`` codes."""
        self._check_locked(client, identifier)
        self._ceiling()
        self._bump(self._keys(None, identifier), None)  # every attempt on an identifier, right or wrong
        ref = self._find(identifier, given)
        raw = "ppc_" + secrets.token_urlsafe(24)
        cid = _sha(raw)
        length = int((self.cfg.get("code") or {}).get("length", CODE_LENGTH))
        code = "".join(secrets.choice("0123456789") for _ in range(length))
        now = nova_clock.real()
        contact = None
        if ref:
            contact = schema.project(self._rt(), self.hub.records.read(*ref.split("/", 1)),
                                     self.hub.member_types()).get("contact")
        withheld = None
        if ref and contact:
            for seconds, cap in SENDS:
                n = self._hit(f"portal sends {ref}", seconds)
                if n > cap:
                    withheld = (seconds, cap, n)
                    break
        outbox_id = None
        with self.hub.db:
            if ref and contact and not withheld:
                outbox_id = self._send_code(ref, code)
                self.hub.track.append(self.member, "portal.code_sent", ref, data={"message": outbox_id})
            elif withheld:
                seconds, cap, n = withheld
                if n == cap + 1:  # once a window: the sends asked for past the cap are one event, with its count
                    self.hub.track.append(self.member, "portal.code_withheld", ref,
                                          data={"window_minutes": seconds // 60, "cap": cap, "count": n})
            else:  # no one, or no one we can reach: counted as a failure from the address, and said no differently
                self._bump(self._keys(client, None), "no match" if not ref else "no contact on file")
            self.hub.db.portal_codes.insert({
                "_id": cid, "record": ref if outbox_id is not None else None, "code_hash": _sha(f"{cid}:{code}"),
                "identifier": _sha(norm_identifier(identifier))[:32], "outbox": outbox_id, "attempts": 0,
                "created_at": _stamp(now), "expires_at": _stamp(now + timedelta(minutes=self.code_minutes())),
                "used_at": None})
        return {"challenge": raw, "dev_code": code if self.dev and outbox_id is not None else None}

    def _send_code(self, ref: str, code: str) -> int:
        """The code, on the outbox to the person's contact: a connector of the organization's delivers it."""
        hub = self.hub
        channel = self.cfg["code"]["channel"]
        organization = (hub.pack.organization or {}) if hub.pack else {}
        cls = hub.message_class
        name = self.cfg.get("title") or organization.get("name") or "the organization"
        oid = hub.db.next_seq("outbox")
        hub.db.outbox.insert({"_id": oid, "id": oid, "at": _stamp(nova_clock.real()), "channel": channel,
                              "recipient": ref, "subject": "Your sign-in code",
                              "body": f"Your code to sign in to {name} is {code}. It expires in "
                                      f"{self.code_minutes()} minutes. If you did not ask for it, ignore this.",
                              "run_id": None, "sent_by": self.member["id"], "status": "queued", "classes": [cls],
                              "claimed_by": None, "claimed_at": None, "done_at": None, "done_by": None, "note": "",
                              "escalated": 0, "purpose": "sign-in"})
        return oid

    def _scrub(self, row: dict) -> None:
        """A code used or expired is taken out of the outbox: its words go, and a message not yet sent is withdrawn
        (a terminal status: no connector attached later sends it)."""
        if row.get("outbox") is None:
            return
        out = self.hub.db.outbox
        out.set(row["outbox"], {"body": "A sign-in code (removed: it was used or has expired)."})
        out.update({"_id": row["outbox"], "status": {"$in": ["queued", "failed"]}},
                   {"$set": {"status": "withdrawn", "done_at": _stamp(nova_clock.real()),
                             "done_by": self.cfg["member"], "note": "a sign-in code, used or expired"}})

    def sweep(self, limit: int = 500) -> dict:
        """Take out what has run its time: expired codes (and their outbox messages), sessions, counts and form
        answers. ``nova tick`` runs it, and every sign-in runs a little of it."""
        now = _stamp(nova_clock.real())
        db = self.hub.db
        n = 0
        for row in db.portal_codes.find({"expires_at": {"$lte": now}}, limit=limit):
            self._scrub(row)
            db.portal_codes.delete({"_id": row["_id"]})
            n += 1
        return {"codes": n,
                "sessions": db.portal_sessions.delete({"$or": [{"expires_at": {"$lte": now}}, {"revoked": 1}]}),
                "counts": db.portal_counts.delete({"expires_at": {"$lte": now}}),
                "answers": db.portal_submits.delete({"expires_at": {"$lte": now}})}

    def finish_sign_in(self, challenge: str, code: str, client: str | None = None) -> str:
        """Step two: the code. A session (for the browser's cookie), or Invalid, the same for every wrong answer.
        Each try spends one of the code's attempts first, in one atomic update guarded on what is left (so tries at
        once cannot all get through), and only then is the code compared; a right code is used by a conditional
        update, so it opens one session however many tries carry it."""
        from .hub import Invalid
        self.sweep(limit=50)
        cid = _sha(str(challenge or ""))
        row = self.hub.db.portal_codes.get(cid) if challenge else None
        person_key = [(f"portal id {row['identifier']}", PERSON_LIMIT)] if row else []
        self._check_locked(client, None, also=person_key)
        now = nova_clock.real()
        typed = "".join(ch for ch in str(code or "") if ch.isdigit())
        live = None
        if row is not None:
            live = self.hub.db.portal_codes.find_one_and_update(
                {"_id": cid, "used_at": None, "attempts": {"$lt": CODE_ATTEMPTS}, "expires_at": {"$gt": _stamp(now)}},
                {"$inc": {"attempts": 1}})
        good = (live is not None and live.get("record")
                and secrets.compare_digest(live["code_hash"], _sha(f"{cid}:{typed}")))
        if good:
            won = self.hub.db.portal_codes.update({"_id": cid, "used_at": None}, {"$set": {"used_at": _stamp(now)}})
            good = won == 1
        if not good:
            self._bump(self._keys(client, None) + person_key, "code")
            raise Invalid(self.say("no_match"))
        with self.hub.db:
            self._scrub(live)
            raw = "pps_" + secrets.token_urlsafe(32)
            minutes = int(self.cfg.get("session_minutes", SESSION_MINUTES))
            self.hub.db.portal_sessions.insert({"_id": _sha(raw), "record": live["record"], "created_at": _stamp(now),
                                                "expires_at": _stamp(now + timedelta(minutes=minutes)), "revoked": 0,
                                                "form": secrets.token_urlsafe(16)})
            self.hub.track.append(self.member, "portal.signed_in", live["record"])
        return raw

    def session(self, raw: str | None) -> dict | None:
        """The signed-in person's session ``{record, form}``, or None (as a record still pending is never signed in,
        nor is one that stopped being active since)."""
        if not raw or not str(raw).startswith("pps_"):
            return None
        row = self.hub.db.portal_sessions.get(_sha(raw))
        if not row or row.get("revoked") or _parse(row["expires_at"]) <= nova_clock.real():
            return None
        rtype, rid = row["record"].split("/", 1)
        rec = self.hub.records.read(rtype, rid)
        if not rec or not schema.is_active(self._rt(), rec) or self.hub.is_gone(rec):
            return None
        return row

    def signs_in(self, person: str) -> bool:
        """Whether the person whose record this is can sign in here now: it is active, and has what they are asked for and a contact the code
        goes to (:meth:`_find`, :meth:`begin_sign_in`)."""
        rec = self.hub.records.read(*person.split("/", 1))
        if not rec or not schema.is_active(self._rt(), rec) or self.hub.is_gone(rec):
            return False
        seen = schema.project(self._rt(), rec, self.hub.member_types())
        return all([norm_identifier(seen.get("identifier")), seen.get("contact"), *(schema.first(rec, c["path"]) for c in self.checks())])

    def _takes(self, person: str, what: str) -> None:
        """Refused, in words for them, where what this person sends could not be made: it is made as the portal's member, and their own record
        is one that this member may not open (it is limited, or in a private space). The track says why, for the organization."""
        from .hub import Denied
        try:
            self.hub.reached_record(self.member, person, what)
        except Denied:
            raise Denied("This cannot be done online. Call the organization.") from None

    def end_session(self, raw: str | None) -> None:
        if raw and str(raw).startswith("pps_"):
            self.hub.db.portal_sessions.set(_sha(raw), {"revoked": 1})

    # --- a form's answer, once: a second tap, a refresh, a resend all land on the same page
    def once(self, person: str | None, token: str, what: str, fn) -> str:
        """Run ``fn`` for this form (``token``, the form's own) at most once, and keep what it returned: the answer's
        id, for the page that shows it. A second submit of the same form, at once or later, gets the same id; if ``fn``
        fails the form may be sent again."""
        from .hub import Invalid
        from .store import DuplicateKey
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", str(token or "")):
            raise Invalid("This form has expired. Open the page again.")
        key = _sha(f"{person or '-'}|{token}")
        db = self.hub.db
        row = db.portal_submits.get(key)
        if row:
            return row["done"]
        now = nova_clock.real()
        done = secrets.token_urlsafe(12)
        try:
            db.portal_submits.insert({"_id": key, "done": done, "record": person, "what": what, "state": "working",
                                      "result": None, "created_at": _stamp(now),
                                      "expires_at": _stamp(now + timedelta(hours=SUBMIT_HOURS))})
        except DuplicateKey:  # the other tap got here first: its page
            return db.portal_submits.get(key)["done"]
        try:
            result = fn()
        except BaseException:
            db.portal_submits.delete({"_id": key})
            raise
        db.portal_submits.set(key, {"state": "done", "result": result})
        return done

    # --- what a person sends
    def _sent(self, rt, u: dict, person: str | None, att: dict | None) -> dict:
        """The record a file sent becomes: about the person, with the upload's values, the day, and the file."""
        rec: dict = {}
        sf = next((f for f in rt.fields if f["type"] == "reference" and f.get("rel") == "subject"
                   and "*" not in f["path"] and (person is None or person.split("/", 1)[0] in
                                                 self.hub.concrete(f["target"]))), None)
        if sf is not None and person:
            rec = schema.place(rec, sf, person)
        for name, value in (u.get("values") or {}).items():
            rec = schema.place(rec, rt.field(name), value)
        today = self.hub.engine.now().date().isoformat()
        for name in u.get("today") or []:
            rec = schema.place(rec, rt.field(name), today)
        if att is not None:
            rec = schema.place(rec, rt.field(u["file"]), att)
        return rec

    def sent_today(self, person: str, uid: str) -> int:
        """Files the person has sent of this upload in the last day (the forms' answers keep the count)."""
        since = _stamp(nova_clock.real() - timedelta(hours=24))
        rows = self.hub.db.portal_submits.find({"record": person, "what": "upload"}, limit=1000)
        return sum(int((r.get("result") or {}).get("count") or 0) for r in rows
                   if (r.get("result") or {}).get("upload") == uid and str(r.get("created_at") or "") >= since)

    @staticmethod
    def _notice_digest(text: str) -> str:
        import hashlib
        return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()

    def notices_due(self, person: str) -> dict[str, str]:
        """``{upload: notice}``: the notices this person is to read before they send one of these, as each is worded
        now: one they ticked (``portal.notice_read`` on the track, for that wording) is not asked again; one
        reworded is."""
        due = {}
        for uid, u in self.uploads().items():
            text = str(u.get("notice") or "").strip()
            if text and not self.hub.db.events.exists({"action": "portal.notice_read", "subject": person,
                                                       "data.upload": uid, "data.notice": self._notice_digest(text)}):
                due[uid] = text
        return due

    def upload(self, person: str, uid: str, files: list[tuple[str, bytes]], noticed: bool = False) -> dict:
        """What a person sends (an upload, ``[portal.uploads.<id>]``): each file a record of the upload's type about
        them, with its values and the day (``_sent``), written as the portal's member, so the type's own workflow
        takes each in as it does any record made. A file is what the upload accepts by its own first bytes (never
        its name, or what the browser called it), at most ``UPLOAD_FILE``; at most ``max_files`` at once and
        ``per_day`` a day. Every file is checked before any is kept: what is refused is said file by file, and then
        nothing is kept. Each starts with the limits of what it is about (``sent_about``): the person's own record, and those of theirs that are
        limited and ask for something still (:meth:`_limited_asks`). ``{upload, count, names}``: the person's own names for what was kept (not of
        what is limited from the start)."""
        from .hub import Invalid
        u = self.upload_kind(uid)
        rt = self.hub.record_type(u["type"])
        if person in limits.kept_under(self.hub, {"resourceType": rt.id, **self._sent(rt, u, person, None)}):
            self._takes(person, f"add {self.hub.records_words(rt.id)}")
        files = [(re.sub(r"[\x00-\x1f\x7f]", "", str(n or "")).strip()[:200], d) for n, d in files if d]
        if not files:
            raise Invalid(self.say("choose_files"))
        notice = self.notices_due(person).get(uid)
        if notice and not noticed:  # what is done with what they send is said before they first send it
            raise Invalid(self.say("notice_first"), [self.say("notice_first")])
        most = int(u.get("max_files", MAX_FILES))
        if len(files) > most:
            raise Invalid(f"Send at most {most} files at a time.")
        if self.sent_today(person, uid) + len(files) > int(u.get("per_day", PER_DAY)):
            raise Invalid(self.say("upload_limit"))
        accept = [a for a in ACCEPT if a in (u.get("accept") or DEFAULT_ACCEPT)]
        known = {"pdf": lambda d: filetext.PDF if d[:5] == b"%PDF-" else None, "picture": filetext.picture_type,
                 "ofx": filetext.ofx_type, "csv": filetext.csv_type}
        ext = {filetext.PDF: "pdf", filetext.CSV: "csv", filetext.OFX: "ofx"}
        problems, kept = [], []
        for i, (name, data) in enumerate(files, 1):
            label = name or f"File {i}"
            if len(data) > UPLOAD_FILE:
                problems.append(f"{label}: larger than {UPLOAD_FILE // (1024 * 1024)} MB. Send a smaller copy.")
                continue
            ctype = next((t for t in (known[a](data) for a in accept) if t), None)
            if not ctype:
                words = [ACCEPT[a] for a in accept]
                problems.append(f"{label}: not {', '.join(words[:-1]) + ' or ' if words[1:] else ''}{words[-1]}.")
                continue
            kept.append((name or f"file-{i}.{ext.get(ctype) or ctype.rsplit('/', 1)[1].replace('jpeg', 'jpg')}",
                         data, ctype))
        if problems:
            raise Invalid("; ".join(problems), problems)
        member = self.member
        if notice:
            self.hub.track.append(member, "portal.notice_read", person,
                                  data={"upload": uid, "notice": self._notice_digest(notice)})
        made, about = [], [person, *self._limited_asks(person)]
        for name, data, ctype in kept:
            att = self.hub.add_file(member, rt.id, data, name, ctype)
            made.append((name, f"{rt.id}/{self.hub.create_record(member, rt.id, self._sent(rt, u, person, att), sent_about=about)['id']}"))
        hidden = limits.limited(self.hub, [ref for _, ref in made])
        told = [(name, ref) for name, ref in made if ref not in hidden]
        return {"upload": uid, "count": len(kept), "names": [name for name, _ in told], TOLD: [ref for _, ref in told]}

    def answer(self, person: str | None, done: str) -> dict:
        """The answer a form got (``once``), for the person who sent it: ``{what, state, result}``. A record it tells of that was limited
        since is not in it: of files that one is left out, and where none is left, or for any other form, there is nothing to show."""
        from .hub import NotFound
        row = self.hub.db.portal_submits.find_one({"done": str(done or ""), "record": person}) if done else None
        result = dict(row["result"]) if row and row.get("result") else None
        told = (result or {}).pop(TOLD, None) or []
        hidden = limits.limited(self.hub, told)
        if not row or hidden and (row["what"] != "upload" or hidden.issuperset(told)):
            raise NotFound("There is nothing to show here. Start again.")
        if row["what"] == "upload" and told:
            names = [name for name, ref in zip(result["names"], told) if ref not in hidden]
            result.update(names=names, count=len(names))
        return {"what": row["what"], "state": row["state"], "result": result}

    # --- free time
    def _holders(self, k: dict) -> list[dict]:
        seen, out = set(), []
        for r in k.get("roles") or []:
            for m in self.hub.role(r)["holders"]:
                if m["id"] not in seen and m["kind"] == "person" and m["status"] == "active":
                    seen.add(m["id"])
                    out.append(m)
        return out

    def free_slots(self, kid: str, *, day: str | None = None, limit: int | None = None) -> list[dict]:
        """The times free for this kind: its length, with the members of its roles, between the organization's hours,
        from now to its horizon, or on ``day`` (``YYYY-MM-DD``) alone. Each is ``{value, label, day, date, time,
        with}``; ``value`` is ``YYYY-MM-DDTHH:MM|member``, as the core's ``booking.book`` takes it. ``max_slots`` caps
        what one day offers (a page lists one day at a time: ``free_days`` lists the days)."""
        k = self.kind(kid)
        if self.slot_mode(k) == "none":
            return []
        now = self.hub.engine.now().replace(second=0, microsecond=0)
        last = now.date() + timedelta(days=int(k.get("horizon_days", 14)))
        if day is not None:
            try:
                first = datetime.strptime(str(day)[:10], "%Y-%m-%d").date()
            except ValueError:
                return []
            if not now.date() <= first <= last:
                return []
            last = first
        else:
            first = now.date()
        per_day = limit or int(k.get("max_slots", 60))
        out = []
        for d, slots in self._free(k, first, last, now):
            out += slots[:per_day]
        return out

    def free_days(self, kid: str) -> list[dict]:
        """The working days in the kind's horizon that have a free time, first to last: ``{date, label, count}``."""
        k = self.kind(kid)
        if self.slot_mode(k) == "none":
            return []
        now = self.hub.engine.now().replace(second=0, microsecond=0)
        last = now.date() + timedelta(days=int(k.get("horizon_days", 14)))
        return [{"date": d.isoformat(), "label": slots[0]["day"], "count": len(slots)}
                for d, slots in self._free(k, now.date(), last, now) if slots]

    def _free(self, k: dict, first, last, now: datetime):
        """Each working day from ``first`` to ``last``, with its free times (every member of the kind's roles)."""
        from .engine import bookings
        cal = (self.hub.pack.calendar or {}) if self.hub.pack else {}
        hours = cal.get("hours") or {}
        step = int(k.get("minutes") or cal.get("slot_minutes", 15))
        size = int(cal.get("slot_minutes", 15))
        busy: dict[str, list[tuple[datetime, datetime]]] = {}
        for b in bookings(self.hub, since=first.isoformat(), until=(last + timedelta(days=1)).isoformat()):
            span = self.hub.booking_span(b, size)
            if span:
                for who in b["with"]:
                    busy.setdefault(who, []).append(span)
        people = self._holders(k)
        day = first
        while day <= last:
            key = day.strftime("%a").lower()[:3]
            if key in hours:
                out = []
                opens, closes = (datetime.combine(day, datetime.strptime(x, "%H:%M").time()) for x in hours[key])
                t = opens
                while t + timedelta(minutes=step) <= closes:
                    end = t + timedelta(minutes=step)
                    if t > now:
                        for m in people:
                            if not any(s < end and t < e for s, e in busy.get(m["id"], [])):
                                out.append({"value": f"{t:%Y-%m-%dT%H:%M}|{m['id']}", "day": day_words(t),
                                            "date": day.isoformat(), "time": clock(t), "with": m["name"],
                                            "label": f"{when_words(t)} with {m['name']}"})
                    t = end
                yield day, out
            day += timedelta(days=1)

    def slot_free(self, kid: str, value: str) -> bool:
        return any(s["value"] == value for s in self.free_slots(kid, day=str(value)[:10], limit=10000))

    # --- booking: always through the kind's workflow
    def _runs(self, person: str, k: dict) -> list[dict]:
        """The kind's workflow's runs still open about the person that the portal started, for this kind (its fixed
        inputs): each one booking or request the person made online."""
        fixed = {n: str(v) for n, v in (k.get("inputs") or {}).items()}
        out = []
        for r in self.hub.db.runs.find({"workflow_id": k["workflow"], "status": "running",
                                        "started_by": self.cfg["member"],
                                        "$or": [{"subject": person}, {"record": person}]},
                                       sort=RUNS_NEWEST, limit=200):
            given = (r.get("ctx") or {}).get("input") or {}
            if all(str(given.get(n)) == v for n, v in fixed.items()):
                out.append(r)
        return out

    def _requests(self, person: str, k: dict) -> list[dict]:
        """Those of the kind's open runs not booked yet: a time not held (its record holds none, or it has none)."""
        from .engine import bookings
        runs = self._runs(person, k)
        held = {f"{b['type']}/{b['record']['id']}" for b in bookings(self.hub, active_only=False)
                if b["subject"] == person} if runs else set()
        hidden = limits.limited(self.hub, [r.get("record") for r in runs])
        out = []
        for r in runs:
            ref = r.get("record") or ""
            if ref in held or ref in hidden or "/" not in ref or ref == person:
                continue
            rec = self.hub.records.read(*ref.split("/", 1))
            if rec and schema.is_active(self.hub.record_type(ref.split("/", 1)[0]), rec):
                out.append(r)
        return out

    def open_count(self, person: str, k: dict) -> int:
        """The person's open portal bookings of this kind: upcoming bookings of its booking kind, and requests of it
        still waiting for a time."""
        return (sum(1 for b in self.upcoming(person) if b.get("kind_id") == k["id"])
                + len(self._requests(person, k)))

    def book(self, person: str, kid: str, slot: str | None, answers: dict, about: str | None = None) -> dict:
        """Book (or ask for) this kind for the signed-in person. The time must be free now (else Clash, with the
        times that are); the person may have at most the kind's ``max_upcoming`` open; a kind about one of their
        records takes one of those it offers them now (``about``, checked again here, whatever the page sent); the
        kind's workflow is started (``_book``). What the person is told comes back: ``{run, kind, mode, when,
        with, failed, requested}``. The same request sent again a moment later (the workflow's
        ``one_open_per``) is not a second one: its answer is the first one's."""
        from .hub import Denied, Duplicate, Invalid
        k = self.kind(kid)
        self._takes(person, f"start work on this {schema.mid_sentence(self._rt().label)}")
        mode = self.slot_mode(k)
        slot = (slot or "").strip() or None
        full = self.open_count(person, k) >= self.limit(k)
        if full:
            slot = None  # nothing more is booked online
        if mode == "required" and not slot and not full:
            raise Invalid("choose a time", ["Choose one of the times shown."])
        qs = self.questions(k)
        problems = [f"{q['label']}: choose one" for q in qs
                    if q["required"] and q["choices"] and str(answers.get(q["name"]) or "") == ""]
        problems += [f"{q['label']}: choose one of the answers shown" for q in qs
                     if q["choices"] and answers.get(q["name"]) not in (None, "")
                     and str(answers[q["name"]]) not in {c for c, _ in q["choices"]}]
        problems += [f"{q['label']}: say a little about it" for q in qs if q["required"] and not q["choices"]
                     and q["type"] in FREE_TEXT and not str(answers.get(q["name"]) or "").strip()]
        problems += [p for q in qs if not q["choices"] and q["type"] not in FREE_TEXT
                     for p in [answer_problem(q, answers.get(q["name"]))] if p]
        about = (about or "").strip() or None
        if k.get("about") and not full:
            mine = [c["ref"] for c in self.about_choices(person, k)]
            if not mine:
                problems.append(self.say("nothing_about"))
            elif about not in mine:
                problems.append(self.say("choose_about"))
        else:
            about = None
        if problems:
            raise Invalid("the form has problems", problems)
        answers = {n: (str(v).replace("$", "").replace(",", "").replace(" ", "")
                       if q.get("type") in ("decimal", "number") and not q["choices"] else v)
                   for n, v in answers.items() for q in [next((x for x in qs if x["name"] == n), {"choices": []})]}
        if slot and (mode == "none" or not self.slot_free(kid, slot)):
            raise Clash(self.free_slots(kid, day=slot[:10]) if slot else [])
        if full:
            raise Denied(self.say("too_many"))
        try:
            run = self._book(k, person, slot, answers, about)
        except Duplicate as dup:  # the same thing sent again a moment ago: the page the first one got
            if (dup.run or {}).get("subject") not in (person, None) and (dup.run or {}).get("record") != person:
                raise
            run = dup.run
            slot = ((dup.run.get("ctx") or {}).get("input") or {}).get(k.get("slot_input", "slot")) or slot
        return self.outcome(k, run["id"], slot, person)

    def limit(self, k: dict) -> int:
        return int(k.get("max_upcoming", MAX_UPCOMING))

    def about_choices(self, person: str, k: dict) -> list[dict]:
        """The person's own records a kind can be about (its ``about``): of its type, about them, where its ``when``
        holds now, newest first. Each is named as the hub names it anywhere (its title, never from a field the
        organization keeps from the portal). Read for the portal, which shows a person only what is theirs."""
        ab = k.get("about") or {}
        rt = self.hub.record_type(ab.get("type") or "")
        if rt is None:
            return []
        today = self.hub.engine.now().date().isoformat()
        out = []
        for rec in self._theirs(person, rt):
            own = self.hub.record_type(rec.get("resourceType") or rt.id) or rt  # its when reads its own fields
            if ab.get("when") and not expr.holds(ab["when"], schema.check_context(own, rec, today)):
                continue
            out.append({"ref": f"{own.id}/{rec['id']}", "title": self._title(person, rec)})
        return out

    def _theirs(self, person: str, rt) -> list[dict]:
        """The person's own records of a type (or of one under it), newest first, that they may be told of: none that is limited."""
        return self.hub.without_gone(self.hub.records.search(self.hub.family(rt.id), subject=person, limit=ABOUT_LIMIT, reach=limits.NO_LIMIT))

    def _not_theirs(self, person: str):
        """``shut(ref)`` for :func:`visibility.told`: whether a record is one that the person can open nothing of here. What they are told of is
        about them; any other record, about somebody else or about nobody, is not named to them, and nor is one that is limited."""
        hub, known = self.hub, {}

        def shut(ref: str) -> bool:
            kind, _, rid = ref.partition("/")
            if ref not in known:
                rec = None if kind in hub.member_types() or hub.record_type_for_reading(kind) is None else hub.records.read(kind, rid)
                known[ref] = rec is not None and (hub.subject_of(rec) != person or bool(limits.limited(hub, [ref])))
            return known[ref]
        return shut

    def _title(self, person: str, rec: dict) -> str:
        """What a record of theirs is called here: as the hub names it, without the name of any other record in it that is not theirs."""
        return self.hub.title_for_the_record(visibility.told(self.hub, self.member, rec, shut=self._not_theirs(person)))

    def checklists(self, person: str) -> list[dict]:
        """What the person still has to send, per checklist and record of theirs it holds for now (its ``when``):
        ``{id, label, title, intro, items, done}``, ``items`` the record's list as the hub keeps it."""
        return [c for _, c in self._checklists(person)]

    def _limited_asks(self, person: str) -> list[str]:
        """The limited records of theirs that a checklist still asks for something for. Nothing here tells them of one, but they may have been asked
        before it was limited, or some other way, so what they send may be for it."""
        if not limits.in_use(self.hub):
            return []

        def limited(person, rt):
            mine = {f"{r['resourceType']}/{r['id']}": r for r in self.hub.without_gone(
                self.hub.records.search(self.hub.family(rt.id), subject=person, limit=None))}
            return [mine[ref] for ref in sorted(limits.limited(self.hub, mine))]
        return [ref for ref, c in self._checklists(person, limited) if c["items"]]

    def _checklists(self, person: str, theirs=None) -> list[tuple[str, dict]]:
        """:meth:`checklists`, each with the record it is of. ``theirs``: which of the person's records of a type to ask, those they are told of
        when not given."""
        today = self.hub.engine.now().date().isoformat()
        out = []
        for cid, c in (self.cfg.get("checklists") or {}).items():
            rt = self.hub.record_type(c.get("type") or "")
            if rt is None:
                continue
            for rec in (theirs or self._theirs)(person, rt):
                own = self.hub.record_type(rec.get("resourceType") or rt.id) or rt
                if c.get("when") and not expr.holds(c["when"], schema.check_context(own, rec, today)):
                    continue
                items = [str(x) for x in visibility.told(self.hub, self.member, rec.get(c.get("items")), shut=self._not_theirs(person)) or [] if str(x).strip()]
                out.append((f"{own.id}/{rec['id']}", {"id": cid, "label": c.get("label") or cid, "title": self._title(person, rec),
                                                      "intro": c.get("intro") or "", "items": items, "done": c.get("done") or ""}))
        return out

    def limits(self, person: str) -> dict[str, dict]:
        """Per kind, how many the person has open and the most they may (``max_upcoming``): told up front, on their
        page and on the form, before they write anything."""
        return {kid: {"open": self.open_count(person, k), "max": self.limit(k)} for kid, k in self.kinds().items()}

    def opens(self, now: datetime | None = None) -> datetime | None:
        """When the organization next opens (its calendar's ``hours``), its wall time; None while it is open now (or when
        it keeps no hours)."""
        hours = ((self.hub.pack.calendar or {}) if self.hub.pack else {}).get("hours") or {}
        if not hours:
            return None
        now = now or self.hub.engine.now()
        for d in range(0, 15):
            day = now.date() + timedelta(days=d)
            span = hours.get(day.strftime("%a").lower()[:3])
            if not span:
                continue
            opens, closes = (datetime.combine(day, datetime.strptime(x, "%H:%M").time()) for x in span)
            if d == 0 and opens <= now < closes:
                return None
            if opens > now:
                return opens
        return None

    def closed_words(self) -> str | None:
        """When the organization next opens, in words ('Monday, November 23 at 9:00 a.m.'), while it is closed now."""
        t = self.opens()
        return when_words(t) if t else None

    def outcome(self, k: dict, run_id: str, slot: str | None, person: str) -> dict:
        """What the person is told of the run their form started: whether it is booked (when, with whom), asked for (a person reads it first) or could not be done.
        Where its record is limited already, that it was asked for and no more."""
        run = self.hub.engine.run(run_id) or {}
        ctx = run.get("ctx") or {}
        out = {"run": run_id, "kind": k["label"], "mode": k["mode"], "when": None, "with": None, "failed": False, "requested": False,
               "closed": self.closed_words()}
        booked = str(k.get("booked") or "")
        done = (ctx.get(booked) or {}) if booked else {}
        told = [ref for ref in dict.fromkeys([run.get("record"), done.get("reference")]) if ref and ref != person]
        if limits.limited(self.hub, told):   # their own record is limited, and what is kept in it with it; or it is what they sent a moment before
            return {**out, "run": None, "requested": True}
        out[TOLD] = told
        state = ((run.get("steps") or {}).get(booked) or {}).get("state") if booked else None
        if done.get("when") and slot:
            t = datetime.strptime(slot.split("|", 1)[0], "%Y-%m-%dT%H:%M")
            out["when"], out["with"] = when_words(t), done.get("member_name")
        elif state == "failed":
            out["failed"] = True  # the workflow could not do it: its step failed, and the organization is told
        else:
            out["requested"] = True  # in as a request: a person reads it first (a flag, or not plainly routine)
        return out

    def _book(self, k: dict, person: str, slot: str | None, answers: dict, about: str | None = None) -> dict:
        """The one place the portal books: it starts the kind's workflow, as the portal's member, on the person, with
        the kind's own inputs, the answers to its questions, the record it is about and the time chosen. The
        workflow makes the visit (or whatever its record is) and books it, or hands it to a person, as it says."""
        inputs = dict(k.get("inputs") or {})
        if about:
            inputs[k["about"]["input"]] = about
        for q in self.questions(k):
            if answers.get(q["name"]) not in (None, ""):
                inputs[q["name"]] = answers[q["name"]]
        if slot:
            inputs[k.get("slot_input", "slot")] = slot
        # the person is answered from what the workflow found, in this same request: it runs here, never in the
        # queue (they are told now, not once a worker gets to it)
        with self.hub.engine.jobs_inline():
            return self.hub.engine.start(self.member, k["workflow"], record=person, inputs=inputs)

    # --- the person's own view
    def upcoming(self, person: str) -> list[dict]:
        """The person's bookings still to come: when, with whom, what kind (in the portal's words), and its state in
        its type's words. Never why: the reason and anything restricted stay with the organization."""
        from .engine import bookings
        now = self.hub.engine.now()
        by_kind = {k.get("booking_kind"): k for k in self.kinds().values() if k.get("booking_kind")}
        mine = {f"{b['type']}/{b['record']['id']}": b for b in bookings(self.hub, since=now.isoformat(timespec="minutes"))
                if b["subject"] == person and not b["cancelled"]}
        out, hidden = [], limits.limited(self.hub, mine)
        for ref, b in mine.items():
            rt = self.hub.record_type(b["type"])
            if ref in hidden or not schema.is_active(rt, b["record"]):
                continue
            k = by_kind.get(b["kind"])
            state = None
            lc = rt.lifecycle if rt else None
            if lc:
                st = schema.first(b["record"], lc["path"])
                state = rt.state_label(st) if st is not None else None
            try:
                start = datetime.fromisoformat(b["start"][:16])
            except ValueError:
                continue
            names = []
            for who in b["with"]:
                try:
                    names.append(self.hub.member(who)["name"])
                except Exception:  # noqa: BLE001 - someone since removed: no name
                    pass
            hours = float((k or {}).get("cancel_before_hours", 0))
            soon = start - now < timedelta(hours=hours)
            ok = bool(k and k.get("cancel_to") and not soon and self._may_move(rt, ref, b["record"], k["cancel_to"]))
            why = None if ok else self.say("no_cancel_soon", hours=f"{hours:g}") if k and k.get("cancel_to") and soon \
                else self.say("no_cancel")
            out.append({"ref": ref, "start": start.isoformat(timespec="minutes"),
                        "when": when_words(start), "with": names,
                        "kind": (k or {}).get("label") or self.say("booking"), "state": state, "can_cancel": ok,
                        "why_not": why, "next": self.say("visit_next"), "kind_id": (k or {}).get("id")})
        return sorted(out, key=lambda x: x["start"])

    def tells_of(self, person: str) -> set[str]:
        """The records that this person is told of here now, by a list, a form or the answer to one they sent; none for whoever cannot sign in.
        Nothing here says anything of their own record."""
        if not self.signs_in(person):
            return set()
        kinds = list(self.kinds().values())
        answers = self.hub.db.portal_submits.find({"record": person, "expires_at": {"$gt": _stamp(nova_clock.real())}}, fields=["result"])
        told = {ref for a in answers for ref in (a.get("result") or {}).get(TOLD) or []}
        return {*(told - limits.limited(self.hub, told)), *(ref for ref, _ in self._checklists(person)), *(b["ref"] for b in self.upcoming(person)),
                *(c["ref"] for k in kinds if k.get("about") for c in self.about_choices(person, k)),
                *(r["record"] for k in kinds for r in self._requests(person, k))}

    def _local_day(self, stamp) -> str:
        """A stored instant (UTC, ``...Z``) as the organization's day in words: a request sent at 9 p.m. is that day's,
        not tomorrow's."""
        from . import clock
        raw = str(stamp or "")
        try:
            t = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return raw[:10]
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return day_words(clock.local(t, self.hub.engine.zone()).date())

    def open_requests(self, person: str) -> list[dict]:
        """The person's requests still open that the portal sent: what (the kind's words) and since when."""
        out = []
        for k in self.kinds().values():
            for r in self._requests(person, k):
                out.append({"what": k["label"], "since": self._local_day(r.get("created_at")),
                            "next": self.say("request_next")})
        return out

    def _may_move(self, rt, ref: str, rec: dict, to: str) -> bool:
        """Whether a person's move of ``ref`` to ``to`` is one its lifecycle has and its workflow waits on now."""
        if not rt or not rt.lifecycle:
            return False
        rt = self.hub.type_for(rt, rec)  # the moves of the workflow this record follows
        t = rt.transition(schema.first(rec, rt.lifecycle["path"]), to)
        if t is None or t.get("by") == "workflow":
            return False
        moved = schema.put(dict(rec), rt.lifecycle["path"], to)
        return self.hub.state_move_refusal(rt, ref, t, moved, None) is None

    def cancel(self, person: str, booking: str) -> dict:
        """Cancel one of the person's own upcoming bookings, where its kind lets them (``_cancel``)."""
        from .hub import Denied, HubError
        mine = {b["ref"]: b for b in self.upcoming(person)}
        b = mine.get(booking)
        if not b or not b["can_cancel"]:
            raise Denied("That visit cannot be cancelled online. Call the organization.")
        try:
            self._cancel(self.kind(b["kind_id"]), booking)
        except HubError:
            raise Denied("That visit could not be cancelled online. Call the organization.") from None
        return b

    def _cancel(self, k: dict, booking: str) -> dict:
        """The one place the portal cancels: a move of the booking, as the portal's member, to the kind's
        ``cancel_to`` through its lifecycle. The hub makes it only as a move the booking's own workflow is waiting on
        (that workflow then goes on from it, in the same transaction); the portal never writes the booking else."""
        rtype, rid = booking.split("/", 1)
        rt = self.hub.record_type(rtype)
        rec = self.hub.records.read(rtype, rid)
        top = rt.lifecycle["path"].split(".", 1)[0]
        moved = schema.put(dict(rec), rt.lifecycle["path"], k["cancel_to"])
        return self.hub.update_record(self.member, booking, {top: moved[top]},
                                      comment="cancelled online by the person it is for")

    # --- someone new
    def _fill(self, rec: dict, values: dict) -> dict:
        rt = self._rt()
        for name, v in values.items():
            f = rt.field(name)
            if f is not None:
                rec = schema.set_in(rec, schema.locate(rec, f["path"], f.get("with")).split("."), v, f.get("with"))
        return rec

    def register(self, values: dict, client: str | None = None) -> dict | None:
        """A new person's details: a request to be taken in, never a person who can sign in. The record is made with
        ``[portal.register] pending`` (inactive as its type says), so it is not found at sign-in and books nothing
        until the intake workflow, about it, takes the person in. Counted per address and against everyone's
        ceiling, so the form is not a way to fill the organization's files. Returns the intake's run."""
        from .hub import Denied, Invalid
        wid = self.cfg.get("intake_workflow")
        if not wid or not self.cfg.get("register"):
            raise Denied("New registrations are not taken online here. Call the organization.")
        key = f"portal new {client_key(client) or 'unknown'}"
        now = nova_clock.real()
        if self.hub._locked_until(key, now):
            raise Denied("Too many requests from here. Try again later, or call the organization.")
        self._ceiling()
        self.hub.db.surviving(lambda: self.hub._bump_failures(key, now, REGISTER_LIMIT))
        rt = self._rt()
        given: dict = {}
        problems = []
        for f in self.register_fields():
            v = str(values.get(f["name"]) or "").strip()[:200]
            if not v:
                if f.get("required"):
                    problems.append(f"{f['label']}: required")
                continue
            if f["type"] == "date":
                v = norm_date(v)
                if v is None:
                    problems.append(f"{f['label']}: a date")
                    continue
            given[f["name"]] = v
        if problems:
            raise Invalid("the form has problems", problems)
        rec = self._fill(self._fill({}, given), dict((self.cfg.get("register") or {}).get("pending") or {}))
        with self.hub.db:
            made = self.hub.create_record(self.member, rt.id, rec)
            ref = f"{rt.id}/{made['id']}"
            with self.hub.engine.jobs_inline():
                return self.hub.engine.start(self.member, wid, record=ref)
