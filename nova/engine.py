"""The run engine: workflows in motion, the inbox, and the guards on who may do what.

Guards are deterministic code, no model. The ones that treat agents differently from people are all in
``Engine.eligibility``, so a reviewer can read in one place exactly what an agent may and may not do:

1. The agent is active and so is its sponsor (an agent whose sponsor left stops).
2. It holds the step's role (or is the step's named assignee).
3. The step admits agents: a task whose step allows them, never a gate (a decision is signed, so people only), never
   an item escalated to people.
4. (Gates are not offered to agents, so ``agent_criteria`` no longer lets one decide.)
5. The step's risk is within the agent's ``max_risk``. Low risk work goes ahead; medium risk work goes ahead and is
   reported to the agent's sponsor; high risk work is *held*: nothing happens until the sponsor approves it.
6. The step's skill is in the agent's profile: its job description. For a step that uses a prompt block, that is
   the block (or the skill it extends).

Rules that apply to everyone: separation of duties (``not_by``) and data-class read permission for the step's context.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import functools
import itertools
import json
import os
import re
import secrets
import socket
import threading
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from . import agent_writes, field_lines, flows, limited_values, through
from . import action_says as actionsays
from . import actions as actionsmod
from . import asks as asksmod
from . import acting
from . import blocks as blockmod
from . import clock
from . import drawing_agent
from . import ids as newid
from . import protocols
from . import provided
from . import expr
from . import frames
from . import gates
from . import holds
from . import person_paths
from . import hooks
from . import limits
from . import notices
from . import outbox
from . import permission_lines
from . import portal
from . import schema
from . import agent_screens
from . import screens as screensmod
from . import context_actions, shown as shownmod
from . import space_starts, specifications
from . import visibility
from . import sources as srcs
from . import scratch as pad
from . import web_access
from .visibility import kept_by_reach
from . import workflows as wfmod
from .states import ARRIVE, FAILED, TAKEN, state_of
from .db import utcnow
from .store import DESC, RUNS_NEWEST, RUNS_OLDEST, DuplicateKey, TooLong
from .backends import backend_for, _timeout as engine_timeout
from .fields import ONCE, FieldError, coerce, from_run, json_schema
from .fields import asked as field_asked
from .pack import taken
from . import decimals

RISK_ORDER = {"low": 0, "medium": 1, "high": 2}


# The run that holds the notice about an event no workflow took: not a workflow anyone wrote, so it is not under change
# control and starts nothing; ``Hub.workflow`` gives it this one step, already skipped, for the pages that show a run.
UNHANDLED_WORKFLOW = "event-not-taken"
UNHANDLED_SOURCE = wfmod.acts_only_source(
    UNHANDLED_WORKFLOW, "An event no workflow took",
    "An event arrived and no workflow listening for it started. The track has what it carried.",
    "look", "Look at the event")

def _as_reader(fn):
    """The engine's work for one member (what they are shown, what they answer): the titles it names of records are
    theirs to be told (``Hub.reading_as``), also when no web request is making it (an agent in this process, a
    guard). Inside a request for them it changes nothing."""
    @functools.wraps(fn)
    def read_as_member(self, member=None, *args, **kw):
        with self.hub.reading_as(member):
            return fn(self, member, *args, **kw)
    return read_as_member


def _new_id(prefix: str) -> str:
    return newid.new(prefix + "-")


# ---------------------------------------------------------------------------------------------- core actions
def act_message_send(engine, run, step, params, actor):
    # A message not sent says why in words, as a person reads it where the step's failure is told (a notice, the
    # record's history): never the action's own name (the track keeps which action it was).
    to = params.get("to") or ""
    if not to:
        raise ValueError("there is no one to send it to")
    hub = engine.hub
    purpose = params.get("purpose") or None
    why = hub.consent_problem(str(to), purpose)  # the CASL rule: a commercial message needs consent
    if why:
        raise ValueError(why)
    channel = params.get("channel", "message")
    # an outside party's record: its address, copied onto the message; none there, it is not sent
    to_address = hub.message_address(str(to), channel)
    files = hub.message_files(params.get("files"))
    classes = message_classes(hub, run, step) | {f["data_class"] for f in files if f.get("data_class")}
    if to_address:
        classes.add(to_address["class"])
    body = str(params.get("body", ""))
    gap = hub.restrictions.incomplete(run.get("record"), classes) if str(to) != run.get("record") else None
    if gap and gap not in body:  # a letter written from a file the client limited says it is incomplete
        body = f"{body.rstrip()}\n\n{gap}"
    subject = str(params.get("subject", ""))

    names = _records_read(engine, run, step, [to, subject, body])

    def put(recipient, subject, body, classes, files=(), fields=()):
        # ``fields``: the access classes of limited fields the words quote; kept from who may not read one here, never from what carries it
        oid = hub.db.next_seq("outbox")
        row = {"_id": oid, "id": oid, "at": utcnow(), "channel": channel,
               "recipient": str(recipient), "subject": subject,
               "body": body, "run_id": run["id"], "sent_by": actor["id"],
               "status": "queued", "classes": sorted(classes), "claimed_by": None,
               "claimed_at": None, "done_at": None, "done_by": None, "note": "", "escalated": 0,
               "purpose": purpose, "address": to_address["address"] if to_address else None, "names": names,
               "files": [{k: f[k] for k in ("blob", "name", "contentType", "size")} for f in files],
               **({"field_classes": sorted(fields)} if fields else {})}
        limited = hub.messages_limited([row], {run["id"]: run}).get(oid)   # (asked again when it is sent)
        hub.db.outbox.insert({**row, **(outbox.held(limited) if limited else {})})
        if limited:
            hub._outbox_event(actor, "outbox.held", row)
        return oid
    each_record = str(engine.each_now() or "")
    wf = hub.workflow_of(run)[0] if step else None
    limited = limited_values.quoted_in(engine, run, wf, step, ("subject", "body"), each_record)

    def told(m: dict | None, outside: bool = False):
        """The subject, the body, the classes and the limited fields' classes of the message as it goes to ``m``. Somebody
        ``outside`` can read no record and is written what the approved workflow says."""
        if not limited:
            return subject, body, classes, ()
        if outside or limited_values.withheld(hub, m, run, limited) is None:
            return subject, body, classes, {c for found in limited for c in field_lines.guards_of(hub, found)}
        ctx = engine.telling_ctx(run)
        said = [str(limited_values.words_for(engine, m, run, wf, step, k, v, ctx, each_record)) for k, v in (("subject", subject), ("body", body))]
        if gap and gap not in said[1]:
            said[1] = f"{said[1].rstrip()}\n\n{gap}"
        return said[0], said[1], classes, ()

    split = _split_for_directive(hub, run, str(to), names)
    if split is None and limited and str(to).startswith("role:"):   # those who may read it get it whole, the others its name
        holders = hub.active_holders(str(to)[5:], persons_only=True)
        if holders and len({told(m)[:2] for m in holders}) > 1:
            split = [(m, None) for m in holders]
    if split is None:
        if str(to).startswith("role:"):
            said = told(next(iter(hub.active_holders(str(to)[5:], persons_only=True)), None))
        else:
            reader = limited_values.member_at(hub, str(to), to_address["address"] if to_address else None)
            said = told(reader, outside=reader is None)
        out = {"message_id": put(to, said[0], said[1], said[2], files, said[3]), "to": to}
        return {**out, "address": to_address["address"]} if to_address else out
    # a message to a role about a file whose directive keeps it from some who hold the role: each holder gets their
    # own, and those it is kept from are told only that there is one, and to open it on the hub
    raw_subject = str((step.params or {}).get("subject", "")) if step else ""
    quoted = "{{" in raw_subject
    neutral_subject = subject if not quoted else "A message about a restricted file"
    neutral_scope = subject if not quoted else "A message about a record you may not open here"
    base = {hub.message_class}
    neutral_words = subject if not quoted else ""   # (else the record's title, as each may read it)
    if split and all(kept == "limit" for _, kept in split):
        raise ValueError("nobody it is for may open the record it is about" if len(split) > 1 else f"{split[0][0]['name']} may not open the record it is about")
    ids = []
    for m, kept in split:
        if kept == "limit":
            continue   # the record is not there for them: not a word that there is a message about it
        if kept == "words":
            ids.append(put(f"member:{m['id']}", neutral_words or hub.run_title(m, run), NEUTRAL_WORDS_BODY, base))
        elif kept:
            ids.append(put(f"member:{m['id']}", neutral_scope if kept == "reach" else neutral_subject,
                           NEUTRAL_SCOPE_BODY if kept == "reach" else NEUTRAL_BODY, base))
        else:
            each = told(m)
            ids.append(put(f"member:{m['id']}", each[0], each[1], each[2], files, each[3]))
    return {"message_id": ids[0] if ids else None, "message_ids": ids, "to": to}


NEUTRAL_BODY = ("A message for you about someone whose file is restricted at their request. It is not sent here: "
                "open it in Nova.")
UNOPENED = ("There are records here that you may not open: what you were given is incomplete; say so in anything you "
            "write from it")   # (a step's view, where records were left out of what it reads)
NEUTRAL_SCOPE_BODY = "A message for you about a record you may not open. It is not sent here: open it in Nova."
NEUTRAL_WORDS_BODY = "A message for you about a record in Nova. What it says is not sent here: open the record there."


def _records_read(engine, run, step, words) -> list[str]:
    """The records that the words of a message name, or were read from, besides those its run says by itself: the one its step went through
    (``for_each``), and those that the fields it quotes of that one and of the run's record refer to."""
    hub, each = engine.hub, engine.each_now()
    told, read = [words, each], {"record": run.get("record"), "each_record": each}
    for m in wfmod.TEMPLATE.finditer(json.dumps((step.params if step else None) or {}, default=decimals.jsonable)):
        head, _, rest = m.group(1).partition(".")
        ref = read.get(head)
        if isinstance(ref, str) and "/" in ref and (rec := hub.records.read(*ref.split("/", 1))) is not None:
            told.append(rec.get(rest.split(".")[0]) if rest else rec)
    return visibility.refs_named(hub, told, True)


def _split_for_directive(hub, run, to: str, read=()):
    """For a message to ``role:<id>`` about a file that some of the role's holders are kept from, by a subject's
    directive or because the record is out of their reach: [(holder, kept)], one per person on duty who holds it, ``kept`` being None,
    ``"directive"``, ``"reach"`` (its space does not let them read its type) or ``"limit"`` (a limit keeps them from the record, which for them is not
    there: they are sent nothing), or ``"words"`` (they may open it, and a limit keeps from them another record that the work names, which its
    words may quote, or one of ``read``: :func:`_records_read`). A message to one ``member:<id>`` is the same, for that one. None when nothing needs splitting."""
    if not to.startswith(("role:", "member:")) or not run.get("record"):
        return None
    subject = hub.restrictions.subject_of_ref(run["record"])
    directive = bool(subject and hub.restrictions.of_subject(subject))
    if not directive and not hub.anyone_kept_out():
        return None
    ref = run["record"]
    marks = []
    if to.startswith("member:"):  # one person, named: out of reach, it goes out as a neutral notice, as a holder's does
        from .hub import NotFound
        try:
            holders = [hub.member(to.split(":", 1)[1])]
        except NotFound:
            return None
    else:
        holders = hub.active_holders(to.split(":", 1)[1])
    for m in holders:
        reach = hub.reach(m)
        if kept_by_reach(hub, m, ref, reach):
            marks.append((m, "limit" if reach.kept_by(ref) == "limit" else "reach"))
        elif directive and hub.kept_from(m, ref, reaching=True):
            marks.append((m, "directive"))
        else:
            named = [*visibility.refs_named(hub, run.get("ctx"), True), *read] if reach.limited_somewhere() else ()
            marks.append((m, "words" if any(reach.kept_by(r) == "limit" for r in named) else None))
    if not any(k for _, k in marks):
        return None
    return marks


def message_classes(hub, run, step) -> set[str]:
    """The data classes a message's words come from, so the outbox shows it only to those who may read them. What a
    step was shown (``record:restricted`` in its context) and what it quotes (another step's output, or the run's
    input) both count, followed back through the steps quoted. Free text (the subject's own words, or what a person
    or agent wrote with nothing on record about what they were shown) is the pack's ``free_text_class``; fixed
    wording is its ``message_class``."""
    import re
    organization = (hub.pack.organization if hub.pack else {}) or {}
    base = hub.message_class                                     # the class of a message as such
    sensitive = organization.get("free_text_class") or base           # what free text may hold
    wf, _ = hub.workflow_of(run)
    steps = {s.id: s for s in wf.steps}
    free_input = any(i.get("type", "string") in ("text", "string") for i in wf.inputs)

    def quoted(st) -> set[str]:
        return set(re.findall(r"\{\{\s*([A-Za-z_][\w-]*)\.", json.dumps(st.params or {}, default=decimals.jsonable)))

    held = visibility.input_classes(hub, wf)
    out, seen, todo = {base} | visibility.given_classes(wf, step, held), set(), list(quoted(step))
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        if name == "input":
            if free_input:
                out.add(sensitive)
            continue
        src = steps.get(name)
        if src is None:
            continue
        shown = src.schemes
        out |= shown | visibility.given_classes(wf, src, held) | set(held.get(f"^{src.id}", ()))
        if src.kind in ("task", "gate") and not shown:
            out.add(sensitive)
        todo += [c.split(".", 1)[0] for c in src.context if not c.startswith("record:")]
        todo += list(quoted(src))
    return out


def _besides(besides) -> set:
    """``besides`` of an alert as a set: nobody, one member, or several."""
    if not besides:
        return set()
    return {besides} if isinstance(besides, str) else set(besides)


def _framed_values(value):
    """An answer of a step that fetched from the internet, as an agent is given it: every text in it marked as words from outside."""
    if isinstance(value, dict):
        return {k: _framed_values(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_framed_values(v) for v in value]
    return web_access.framed("what an action fetched from the web, or made of it", value) if isinstance(value, str) and value else value


def _framed_for(step, entry: str, value):
    """:func:`_framed_values` of the context entry ``entry`` as ``step`` is given it. Of the list it works through in parts
    (``in_parts.over``), the column its elements are keyed by stays as written where it is a name in the form a part an action
    shows has (``context_actions.REF``): it names the element's section, and is no more than such a part's ``ref``."""
    out = _framed_values(value)
    if not getattr(step, "in_parts", None) or (at := wfmod.parts_entry(step.in_parts["over"], [entry])) is None:
        return out
    was, now = (value, out) if at[1] is None else ((value or {}).get(at[1]), (out or {}).get(at[1])) if isinstance(value, dict) else (None, None)
    key = step.in_parts["key"]
    for before, after in zip(was, now) if isinstance(was, list) else ():
        if isinstance(before, dict) and isinstance(before.get(key), str) and context_actions.REF.fullmatch(before[key]):
            after[key] = before[key]
    return out


def _mark_fetched(engine, ref: str, by: str) -> None:
    """Mark the record as holding what an action fetched from the internet, or what was made of it: an agent is given its words framed."""
    from . import keep
    keep.mark_kept(engine.hub, ref, by=by, outside=True, fetched=True)


def act_record_create(engine, run, step, params, actor):
    rtype = params.get("type")
    data = params.get("data") or {}
    if not rtype:
        raise ValueError("record.create: no type")
    # the record an own action makes for its run to be about is walked by that run, not by one its type would start
    start = not (getattr(step, "action", None) and engine._organizations_own(run, step) and engine._makes(run, step) and engine.hub.is_a(rtype, engine.hub.workflow_of(run)[0].record))
    if isinstance(data, dict) and (rt := engine.hub.record_type(rtype)) is not None:
        data = schema.from_paths(rt, data)
    rec = engine.hub.create_record(actor, rtype, data, run_id=run["id"], origin=_origin(step), start_workflow=start,
                                   sent_about=portal.sent_about(engine.hub, run))
    ref = f"{rtype}/{rec['id']}"
    if params.get("attest"):  # filed under a signature given earlier in this run (a note signed as a draft)
        engine.hub.attest(actor, ref, run, str(params["attest"]))
    if engine._reads_outside(run, step):
        _mark_fetched(engine, ref, step.title)
    return {"id": rec["id"], "reference": ref}


def _origin(step) -> dict | None:
    """Where a spawn came from: the step that made it and the edge that step runs on (None on no edge)."""
    return {"step": step.id, "edge": getattr(step, "on_edge", None)} if step is not None else None


def _record_update_append(rec: dict, params: dict) -> dict:
    """record.update's ``append``: a table of list field = entry, each entry added to the end of that list on the
    record (what every pass of a record did, kept one entry per pass rather than written over). An entry whose text
    is all empty (nothing to keep) is left out."""
    add = params.get("append") or {}
    if not isinstance(add, dict):
        raise ValueError("record.update: append is a table of list field = entry")
    out = dict(params.get("set") or {})
    for path, entry in add.items():
        cur = out[path] if path in out else expr.lookup(rec, path)
        if cur is not None and not isinstance(cur, list):
            raise ValueError(f"record.update: {path} is not a list")
        empty = entry in (None, "", [], {}) or (isinstance(entry, dict) and not any(
            v not in (None, "", [], {}) for v in entry.values()))
        out[path] = list(cur or []) + ([] if empty else [entry])
    return {**params, "set": out} if add else params


def act_record_update(engine, run, step, params, actor):
    made = _record_update(engine, run, step, params, actor)
    if engine._reads_outside(run, step):
        _mark_fetched(engine, str(params.get("ref") if "ref" in step.params else run["record"]), step.title)
    return made


def _record_update(engine, run, step, params, actor):
    # a step that names its record must name one: an empty ref never falls back to the run's record
    ref = schema.record_named(params.get("ref") if "ref" in step.params else run["record"], "record.update")
    rtype, rid = ref.split("/", 1)
    rec = engine.hub.records.read(rtype, rid)
    if not rec:
        raise ValueError(f"record.update: there is no {ref}")
    if params.get("by_signature"):
        return _move_by_signature(engine, run, ref, rec, params)
    # increment: a list of fields, each up by one (a document's revision), or a table of field = amount (stock on hand
    # up by what was received, hours logged: 1.5); decrement: a table, down by the amount. The amount is checked to be
    # a number here, after its placeholder is filled: a move of "two boxes" fails the step rather than writing
    # nonsense. A decimal (a decimal field's value, or its exact text, "1.50") is added exactly, never as a float;
    # whole numbers and floats add as they always did.
    deltas: list[tuple[str, object, int]] = []
    inc = params.get("increment") or []
    if isinstance(inc, list) and all(isinstance(x, str) for x in inc):
        deltas += [(p, 1, 1) for p in inc]
    elif isinstance(inc, dict):
        deltas += [(p, v, 1) for p, v in inc.items()]
    else:
        raise ValueError("record.update: increment is a list of field names or a table of field = amount")
    dec = params.get("decrement") or {}
    if not isinstance(dec, dict):
        raise ValueError("record.update: decrement is a table of field = amount")
    deltas += [(p, v, -1) for p, v in dec.items()]
    for path, by, sign in deltas:
        if isinstance(by, bool) or not isinstance(by, (int, float, decimals.Decimal, str)):
            raise ValueError(f"record.update: the amount for {path} is not a number ({by!r})")
        cur = expr.lookup(rec, path)
        if isinstance(cur, bool) or (cur is not None and not isinstance(cur, (int, float, decimals.Decimal))):
            raise ValueError(f"record.update: {path} is not a number")
        if isinstance(by, (decimals.Decimal, str)) or isinstance(cur, decimals.Decimal):
            try:
                total = decimals.to_decimal(cur or 0) + sign * decimals.to_decimal(by)
            except ValueError:
                raise ValueError(f"record.update: the amount for {path} is not a number ({by!r})") from None
        else:
            total = (cur or 0) + sign * by
        params = {**params, "set": {**(params.get("set") or {}), path: total}}
    params = _record_update_append(rec, params)
    sets = params.get("set") or {}
    if sets and all(_blank(v) and _blank(expr.lookup(rec, p)) for p, v in sets.items()):
        # clearing what was never set (a reason it was sent back, on a record never sent back): no new version, and
        # the move that ran it does not list it (``record_activity``)
        return {"reference": ref, "unchanged": True}
    for path, value in sets.items():
        cur = rec
        parts = path.split(".")
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = value
    engine.hub.update_record(actor, ref, _as_given_back(engine, run, step, ref, rec), run_id=run["id"], tell=not params.get("_quiet"),
                             comment=params.get("_why"))
    return {"reference": ref}


def _tell_whoever_has(engine, run, step, params, actor):
    """An own action's notice: to whoever has the run's record, or, when they can no longer be told of it, whoever is told of late work
    (``Engine.alert``). It opens the record, and closes when the work on it is over. Given in pieces, each record in it is named for whoever reads it
    (``nova/notices.py``), and the words between them, which may say what the record says, are for whoever may open it and see the step."""
    ref, text = str(run["record"]), params["text"]
    if isinstance(text, list):
        said = [p[:200] if isinstance(p, str) else notices.key(p["key"]) if "key" in p else notices.named(p["title"]) for p in text]
        text = [notices.when(said, ["Something about ", notices.key(ref), "."], step=step.id, opens=[ref])]
    else:
        text = text.strip()[:200]
    has = engine._has_record(run)
    if params.get("fetched") and isinstance(text, str) and (engine.hub.db.members.get(has) or {}).get("kind") == "agent":
        text = web_access.framed(f"written by the action {params['fetched']}, which fetches from the web", text)
    engine.alert(run, step, text, assignee=has, about=ref, priority="urgent" if params.get("urgent") else None)


def _as_given_back(engine, run, step, ref: str, after: dict) -> dict:
    """The record as ``record.update`` is about to write it. Where a field is set to what somebody answered in a step that showed them this record
    (``{{revise.lines}}``), it is theirs as a save of their own is: what they were not shown of it stays (``visibility.put_back``)."""
    hub, whole = engine.hub, {p: m.group(1) for p, raw in (step.params.get("set") or {}).items()
                              if (m := re.fullmatch(r"\{\{\s*([A-Za-z_][\w-]*)\.[\w.-]+\s*\}\}", str(raw)))}
    if ref != run.get("record") or not whole:
        return after
    steps = {s.id: s for s in hub.workflow_of(run)[0].steps}
    for path, sid in whole.items():
        src, said = steps.get(sid), run["ctx"].get(sid)
        if src is not None and src.kind in ("task", "gate") and any(c.startswith("record:") for c in src.context) and isinstance(said, dict) \
                and (who := hub.db.members.get(said.get("by") or "")):
            before = hub.records.read(*ref.split("/", 1))
            after = visibility.put_back(hub, who, hub.type_for(hub.record_type(before["resourceType"]), before), before, after, only=path.partition(".")[0])
    return after


def act_record_assign(engine, run, step, params, actor):
    """Give a record to a person, as someone who may assign it does. Nobody to give it to fails the step, and says who is missing; with
    ``or_stay`` it stays with who has it then, and the track and the answer say ``why``."""
    ref = schema.record_named(params.get("ref") if "ref" in step.params else run["record"], "record.assign")
    to = params.get("to")
    to = str((to.get("reference") if isinstance(to, dict) else to) or "").split("/")[-1].removeprefix("member:")
    from .hub import Invalid
    try:
        if not to:
            why = engine.nobody_named(run, step.params.get("to"))
            raise ValueError(f"record.assign: there is nobody to give it to{': ' + why if why else ''}")
        given = engine.hub.assign_by_workflow(actor, ref, to, run_id=run["id"], cause=(engine._via or (None, None))[1])
    except (Invalid, ValueError) as exc:
        if params.get("or_stay") is not True:
            raise
        why = engine.hub.stays_with(actor, ref, str(exc), run_id=run["id"], cause=(engine._via or (None, None))[1])
        return {"reference": ref, "to": to, "unchanged": True, "why": why}
    return {"reference": ref, "to": to, **({} if given else {"unchanged": True})}


def _blank(v) -> bool:
    """No value: absent, null, empty text or an empty list."""
    return v is None or v == "" or v == []


def _move_by_signature(engine, run, ref: str, rec: dict, params: dict) -> dict:
    """record.update with ``by_signature = true``: the move is made by the person's signature that started this run (a
    workflow on ``record.signed:<Type>``), as that person, through a transition signed with that signature's meaning
    (``sign``); its stamps name them, and its checks hold as for any move. It only moves the record: its state field
    is all it sets. A run no signature started makes no such move, and a transition signed otherwise is refused."""
    hub = engine.hub
    rt = hub.record_type(ref.split("/", 1)[0])
    rt = hub.type_for(rt, rec) if rt else rt  # the moves of the workflow the record follows
    lc = (rt.lifecycle if rt else None) or {}
    sets = params.get("set") or {}
    if not lc or set(sets) - {lc["field"], lc["path"]} or len(sets) != 1 or any(
            params.get(k) for k in ("increment", "decrement", "append")):
        raise ValueError("record.update by_signature only moves the record: it sets its state field and nothing else")
    to = next(iter(sets.values()))
    root = hub.db.events.get(run.get("root_event")) or {}
    sig = hub.db.events.get(root["cause"]) if root.get("cause") is not None else None
    if not sig or sig.get("action") != "record.signed" or not sig.get("signature") \
            or sig.get("actor_kind") != "person" or not hub.db.members.get(sig["actor"]):
        raise ValueError("record.update by_signature: this run was not started by a person's signature")
    meaning = ((sig.get("data") or {}).get("signed") or {}).get("meaning")
    t = rt.transition(schema.first(rec, lc["path"]), to)
    if not t or t.get("sign") != meaning:
        raise ValueError(f"record.update by_signature: moving it to {to!r} is not a move signed {meaning!r}")
    hub.update_record(hub.member(sig["actor"]), ref, schema.put(dict(rec), lc["path"], to), run_id=run["id"],
                      cause=sig["_id"], _signature=sig["_id"])
    return {"reference": ref, "signature": sig["_id"]}


def act_workflow_start(engine, run, step, params, actor):
    """workflow.start: start ``workflow`` on the run's record (or ``record``) as a child of this run. ``optional``: when that
    workflow is not in force (an organization leaves it out of its modules: ``Pack.left_out``), nothing is started and the
    step says so, rather than failing. A record whose type says that a workflow of its own runs instead (``instead_of``) is
    given that one."""
    named, wid = schema.ref_text(params.get("record")), params["workflow"]
    if about := named or run["record"]:
        wid = engine.hub.runs_instead(engine.hub.record_type(about.split("/", 1)[0]), wid) or wid
    if params.get("optional") is True and engine.hub._active_workflow(wid) is None:
        return {"started": False, "summary": f"{wid} is not run in this organization: nothing was started."}
    child = engine.start(actor, wid, record=schema.record_named(named, "workflow.start", "record")
                         if named else run["record"],
                         inputs=params.get("input") or {}, via_automation=True, parent=run["id"],
                         origin=_origin(step), came_from=engine.inputs_came_from(run, step))
    return {"run_id": child["id"]}


def act_context_set(engine, run, step, params, actor):
    return dict(params)


def act_record_comment(engine, run, step, params, actor):
    """record.comment: a comment appended to the thread of the run's own record (``Live.comment``), written by the member
    the step names (``by``: a person's id, e.g. ``{{decide.by}}``, the one who made the move), so the thread reads as that
    person's and @names in it notify as they do for a comment typed by hand. It is marked as the workflow's (``run``):
    a note written with a move is part of the record of that decision, so nobody deletes it. ``body`` is the text; an
    empty one writes nothing. Each pass adds one more comment: earlier ones stay, in order."""
    ref = str(run.get("record") or "")
    if "/" not in ref:
        raise ValueError("record.comment: the run has no record to comment on")
    who = str(params.get("by") or "").removeprefix("member:")
    member = engine.hub.db.members.get(who) if who else None
    if member is None or member.get("kind") not in ("person", "agent"):
        raise ValueError("record.comment: by names the person who writes the comment")
    body = str(params.get("body") or "").strip()
    if not body:
        return {"commented": False}
    from .live import live_of
    made = live_of(engine.hub).comment(member, ref, body, run=str(run.get("id") or ""), outside=bool(params.get("outside")),
                                       fetched=bool(params.get("fetched")) or engine._reads_outside(run, step))
    return {"commented": True, "comment": made["id"]}


def _edit_mover(engine, run, step) -> dict | None:
    """The person whose move entered the state this edge leads to: whoever did the work the edge follows (as
    ``_move_record`` names them), else the one who started the run. None when no active person did."""
    hub = engine.hub
    names = [(run["steps"].get(s) or {}).get("by") for s in reversed(step.needs or [])]
    names.append(run.get("started_by"))
    for by in names:
        m = hub.db.members.get(by) if isinstance(by, str) else None
        if m and m.get("kind") == "person" and m.get("status") == "active":
            return m
    return None


def act_agent_edit(engine, run, step, params, actor):
    """agent_edit: the agent edits the run's record's file when the edge is taken, as tracked changes, for the person whose
    move entered the state. What edits files here (``EDITING``, ``nova/hooks.py``) says which file it is and makes the edit. Params:
    ``agent`` (a member id), ``instructions`` (what it is asked to change), ``field`` (the attachment field, when the record
    holds more than one office file).

    The move is never held up or undone by it: this only gives the agent the work (the same notice and row an @mention
    gives, ``Mentions.assign_step``) and returns; the agent reads the file, writes an edit plan, and Nova checks and makes
    it after the move, where every rule of the edit is asked of the mover then (an active person who may edit this
    draft; the document is a draft, not the revision in force; the agent is active and no web agent). What cannot be asked
    at all (nothing here edits files, no such agent, a web agent, no person's move, no unique file) never raises: it is
    written on the record as the workflow's own note and put on the track as refused, and the output says ``queued`` false and why.
    Returns ``{"queued": bool, "why": str, "mention": id}``."""
    from .hub import Denied, HubError
    from .mentions import mentions_of
    hub = engine.hub
    editing = hooks.editing(hub.pack)
    ref = str(run.get("record") or "")
    aid = str(params.get("agent") or "").removeprefix("member:")
    what = str(params.get("instructions") or "").strip()
    agent = hub.db.members.get(aid) if aid else None
    name = (agent or {}).get("name") or aid or "the agent"
    try:
        if not editing:
            raise Denied(hooks.not_edited(hub.pack))
        if "/" not in ref:
            raise Denied("the run has no record whose file could be edited")
        if agent is None:
            raise Denied(f"there is no member {aid!r}")
        if not what:
            raise Denied("there are no instructions to follow")
        mover = _edit_mover(engine, run, step)
        if mover is None:
            raise Denied("no active person's move entered this state, so there is no one the edit is for")
        rec = hub.records.read(*ref.split("/", 1))
        if rec is None:
            raise Denied(f"there is no {ref}")
        field = str(params.get("field") or "")
        row = {"field": field, "file": ""}
        fld, att = editing["file_of"](hub, row, rec, ref.split("/", 1)[0])
        cause = (engine._via or (None, None))[1]
        made = mentions_of(hub).assign_step(mover, ref, agent, what, step={"run": run["id"], "id": step.id,
                                                                       "workflow": run["workflow_id"]},
                                        field=fld, file=att.get("name") or "", cause=cause)
        return {"queued": True, "why": "", "mention": made["id"],
                "summary": f"asked {name} to edit the file for {mover['name']}"}
    except (HubError, ValueError) as exc:  # told, and the move goes on: an edit the agent cannot be asked for is no failure
        why = str(exc) or "it could not be asked"
    hub.track.append(actor, "coedit.refused", ref, run_id=run["id"],
                     data={"step": step.id, "agent": aid, "why": why[:300]})
    try:
        from .live import live_of
        live_of(hub).comment(actor, ref, f"{name} was not asked to change the document: {why}", run=run["id"])
    except (HubError, ValueError):
        pass  # the track has it
    return {"queued": False, "why": why, "mention": "", "summary": f"did not ask {name} to edit the file: {why}"}


def act_notice_send(engine, run, step, params, actor):
    """notice.send: a notice on the board of the members or the role it names, at once, from the workflow and not from a
    person (it hangs on the run, so the inbox shows the workflow it came from). ``to`` is ``member:<id>``, ``role:<id>``, a
    member's id, or a list of those; a role's notice goes to each person on duty holding it, each by name (one acknowledging
    does not clear it for the others), and to the organization's escalation role (else the policy owners) when nobody on duty
    who can see the run's record holds it. ``text`` is
    the notice's title (``priority``: ``urgent`` or ``normal``); whoever may not read an input the step is given (kept in a
    scheme of its own) reads which access it needs instead. ``link`` (a record reference) is what the notice opens;
    ``about`` (a record reference) closes it once that record is done. An agent reads no board and is left out. The output
    says, in words, whom it told."""
    hub = engine.hub
    text = str(params.get("text") or "").strip()[:200]
    if not text:
        raise ValueError("a notice needs its words")
    wanted = params.get("to")
    wanted = [wanted] if not isinstance(wanted, (list, tuple)) else list(wanted)
    wanted = [w for one in wanted for w in (one if isinstance(one, (list, tuple)) else [one])]  # a placeholder may be a list
    wanted = [str(w).strip() for w in wanted if str(w or "").strip()]
    if not wanted:
        raise ValueError("there is no one to tell")
    prio = "urgent" if params.get("priority") == "urgent" else "normal"
    link, about = schema.ref_text(params.get("link")), schema.ref_text(params.get("about"))
    record = run.get("record")
    wf = hub.workflow_of(run)[0] if step else None
    held = sorted(visibility.given_classes(wf, step, visibility.input_classes(hub, wf))) if wf else []
    needs = [notices.step(step.id), f": content needs access to: {', '.join(held)}"[:200]] if held else ""
    ids = []
    each_record = str(engine.each_now() or "")
    named = limited_values.quoted_in(engine, run, wf, step, ("text",), each_record)

    def text_for(m: dict | None) -> str:
        if not named:
            return text
        return str(limited_values.words_for(engine, m, run, wf, step, "text", text, engine.telling_ctx(run), each_record)).strip()[:200]

    def words(m: dict | None, said: str, otherwise="") -> dict:
        # an approved workflow may tell somebody what they can't open; what they could open as it was sent, they read while they can
        on = {"opens" if m and record and hub.may_know_of(m, record) else "fit": [record]} if "/" in str(record or "") else {}
        return notices.when(notices.when(said, otherwise, **on), needs if otherwise else "", **({"reads": held} if held else {}))

    def tell(mid: str, opens=None) -> None:
        m = hub.member(mid)
        said = text_for(m)
        ids.append(engine._notice(run, step, [words(m, said, f"Something about {notices.RECORD}")], assignee=mid, priority=prio, about=about or None,
                                  said={**({"visit": words(m, opens), "summary": words(m, said)} if opens else {}), **({"about": words(m, about)} if about and held else {})}))

    def reaches(m) -> bool:  # the inbox hides a notice about a record out of someone's reach: tell only who will see it
        return engine.may_be_given(m, record)
    told: dict[str, str] = {}  # member id -> name, once each
    waiting: list[str] = []
    unreached = False
    for to in wanted:
        if to.startswith("role:"):
            people = hub.active_holders(to[5:], persons_only=True)
            seen = [m for m in people if reaches(m)]
            unreached = unreached or len(seen) < len(people)
            for m in seen:
                told.setdefault(m["id"], m["name"])
            if not seen:  # nobody on duty who can see it holds it: the organization's escalation role, as for any late work
                waiting.append(to[5:])
            continue
        mid = to.removeprefix("member:")
        m = hub.db.members.find_one({"_id": mid}, fields=["status", "kind", "name"])
        if m is None:
            raise ValueError(f"there is no one called {mid} to tell")
        if m["status"] == "active" and m["kind"] == "person":
            if reaches(hub.member(mid)):
                told.setdefault(mid, m["name"])
            else:
                unreached = True
    for mid in told:
        tell(mid, link)
    escalated: dict[str, str] = {}
    if waiting or (unreached and not told):
        # the next in line who can see the record: the escalation role's holders, else each policy owner, by name;
        # with no one at all, the notice waits on the escalation role (``Engine.alert``)
        esc = hub.organization.get("escalation_role")
        holders = hub.active_holders(esc, persons_only=True) if esc else []
        next_up = [m for m in holders if reaches(m)] or [m for m in hub.policy_owners() if reaches(m)]
        for m in next_up:
            if m["id"] not in told and m["id"] not in escalated:
                escalated[m["id"]] = m["name"]
                tell(m["id"])
        if not next_up:
            ids += engine.alert(run, step, [words(None, text_for(None), f"Something about {notices.RECORD}")], role=esc, priority=prio, about=about or None)
    return {"told": list(told.values()), "notices": ids,
            "summary": (f"Told {', '.join(told.values())}" if told else
                        "Nobody on duty who can see the record is in the group: the next in line was told"
                        if waiting or unreached else "Nobody on duty to tell")}


def act_record_child(engine, run, step, params, actor):
    """record.child: a sub-record of this run's record (see ``Engine.make_child_record``)."""
    return engine.make_child_record(run, params, actor, step)


def _advance_reaches(engine, run, ref: str) -> bool:
    """Whether ``record.advance`` may name ``ref`` from this run: the run's own record, a record one of its reference
    fields names, one above it by its type's own tree field, at any level, or, for a run its record's change started, one the
    change took it out from under (``run.before``). Read as the automation (which reaches
    every record): it answers from the run's record alone, so it says nothing of whether an unrelated record exists."""
    hub = engine.hub
    mine = str(run.get("record") or "")
    if "/" not in mine:
        return False
    if ref == mine:
        return True
    rec = hub.records.read(*mine.split("/", 1))
    rt = hub.record_type(mine.split("/", 1)[0]) if rec else None
    if rec is None or rt is None:
        return False
    rt = hub.type_for(rt, rec)
    if ref in {to for _, to in schema.links(rt, rec)}:
        return True
    seen = {mine}
    while rec is not None and rt is not None and len(seen) <= 50:  # the way up, by the tree field of each record's type
        up = hub.parent_of(rt, rec)
        if not up or up in seen:
            break
        if up == ref:
            return True
        seen.add(up)
        rec = hub.records.read(*up.split("/", 1))
        rt = hub.record_type(up.split("/", 1)[0]) if rec else None
    # what the change that started this run took the record out from under (``run.before``, from the trigger): the one it
    # sat under, and what is above that, so a workflow may look after what it left
    held = ((run.get("ctx") or {}).get("run") or {}).get("before") or {}
    rtype = mine.split("/", 1)[0]
    rt0 = hub.record_type(rtype)
    old = schema.ref_of(schema.first(held, rt0.parent)) if rt0 and rt0.parent and held else None
    while old and "/" in old and old not in seen and len(seen) <= 50:
        if old == ref:
            return True
        seen.add(old)
        above = hub.records.read(*old.split("/", 1))
        art = hub.record_type(old.split("/", 1)[0]) if above else None
        old = hub.parent_of(art, above) if art and above else None
    return False


def act_record_advance(engine, run, step, params, actor):
    """record.advance: finish the open work of another record's own workflow by the edge that leads to ``to``, as
    that workflow's person would, with the edge's automations and checks, by this workflow (a record's status is its
    own workflow's to write, so another workflow cannot ``record.update`` it). Params: ``ref`` (``Type/id``), ``to``
    (a state of the record's workflow), ``answer`` (a table of field = value for the open work), ``assign`` (who does
    the work this move sets going, ``{"<workflow>/<step>": "<member>"}`` as a person's pick), ``say`` (why it moved,
    in words a person reads: the record's History says them on the move, as a person's comment on a move by hand).

    Which record: ``ref`` is the record this run is about, a record that one of that record's reference fields
    names, or one above it by its type's own tree field (at any level), or, for a run its record's change started, one that
    change took it out from under. Anything else is refused with ``Invalid`` in
    words that are the same whether the record is there or not (``_advance_reaches``).

    Returns ``{"advanced": bool, "why": str, "code": str | None}``. ``code`` is what a caller tests, never the words:
    None when it advanced; else ``"no-work"`` (the record has no open work), ``"already"`` (it is in that state),
    ``"final"`` (it is in a final state), ``"decision"`` (the open work is a decision a person signs),
    ``"draft-decision"`` (the work decides on what an agent wrote from outside words: a person does it),
    ``"no-edge"`` (no edge from the work leads to the state), ``"ambiguous"`` (more than one does), ``"signed"`` (the
    move is a signed one: a person makes it), ``"not-running"`` (the code that checks the answer, or a provider its
    view reads, is not running). Each is ``advanced`` false and not an error. A move the record's type refuses, or an
    answer that does not pass, raises: the calling step fails, in words. Checks about who completes (eligibility,
    ``persons_only``, ``not_by``, skills) are skipped: the workflow is doing it, but whoever held the work (its
    ``claimed_by``, else its ``assignee``) is kept on the step's history as ``holder``, and ``not_by`` counts
    them as having done it (``Engine._did``). A guard on the work's answer (its skill's or block's ``GUARDS``) is run
    on the workflow's answer, as a person's is, with ``by = {"id": <this run's automation actor>, "kind":
    "automation"}`` and the view the answerer is shown (``Engine._step_view``: the step, the data it reads, its
    fields) built for that actor without asking who may take the work; the actor is not limited by reach or data
    class, so the view is whole. Its problems raise ``Invalid``, so the calling step fails in the guard's words.
    A guard whose code is not running, or a provider the view reads that is missing, is ``advanced`` false with
    the reason: the answer is not taken unchecked. The work is taken by this run's automation actor, as its track
    and History say, whoever held it; the advanced item's events are caused by this run's step (else its root
    event), so the chain reads from the calling run to the move. Everything that can refuse (the answer, the
    move, the picks) is checked before anything goes on the track."""
    from .hub import Invalid
    hub = engine.hub
    ref = schema.ref_text(params.get("ref"))
    to = str(params.get("to") or "").strip()
    answer = params.get("answer") or {}
    assign = params.get("assign")
    say = str(params.get("say") or "").strip() or None
    if "/" not in ref or not to:
        raise ValueError(f"record.advance: say the record (\"ref\": \"Type/id\") and the state to move it to (to); "
                         f"ref is {ref!r}, to is {to!r}")
    if not isinstance(answer, dict):
        raise ValueError("record.advance: answer is a table of field = value")
    if assign is not None and not isinstance(assign, dict):
        raise ValueError("record.advance: assign is a table of \"<workflow>/<step>\" = member")

    def no(why: str, code: str) -> dict:
        return {"advanced": False, "why": why, "code": code}

    if not _advance_reaches(engine, run, ref):  # before anything is read of it: not related and not there read alike
        raise Invalid(f"this workflow may move only the record it is about, a record that one of its fields names, or "
                      f"one above it: {ref} is none of these, or is not there")
    rtype, rid = ref.split("/", 1)
    rt = hub.record_type(rtype)
    rec = hub.records.read(rtype, rid)
    if rt is None or rec is None:
        raise ValueError(f"record.advance: there is no {ref}")
    opened = hub.open_step(rt, ref)
    if not opened:
        return no("no open work", "no-work")
    wrun, wf, wstep, item = engine.run(opened[0]["id"]), opened[1], opened[2], engine.item(opened[3]["id"])
    if wrun["id"] == run["id"]:
        raise ValueError("record.advance: a run does not finish its own work")
    rt = hub.type_for(rt, rec)
    where = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
    if where == to:
        return no(f"already {schema.mid_sentence(rt.state_label(to))}", "already")
    if rt.is_final(where):
        return no(f"it is {schema.mid_sentence(rt.state_label(where))}, which is final", "final")
    if wstep.kind != "task":
        return no(f"'{wstep.title}' is a decision, signed by a person: a workflow does not take it", "decision")
    if web_access.decides_on_draft(wf, wstep, hub.web_roles(), hub.pack):
        return no(f"'{wstep.title}' decides on what an agent wrote from outside words: a person does it",
                  "draft-decision")
    edges = [e for e in (wf.shape or {}).get("edges", []) if wstep.at_state and e["from"] == wstep.at_state]
    live = engine._live_ctx(wrun)
    fit = [e for e in edges if (e["to"] == to or to in (e.get("lands") or []))
           and (not e.get("when") or engine._holds_quietly(e["when"], live))]
    if len(fit) > 1 and len([e for e in fit if e["to"] == to]) == 1:
        fit = [e for e in fit if e["to"] == to]
    if not fit:
        return no(f"no edge there: nothing in '{wstep.title}' leads to {schema.mid_sentence(rt.state_label(to))}", "no-edge")
    if len(fit) > 1:
        return no(f"more than one edge leads there ({', '.join(e['id'] for e in fit)})", "ambiguous")
    edge = fit[0]
    move = SimpleNamespace(state=edge["to"])  # what ``_signed_move`` and ``_refused_move`` read of a step
    signed = engine._signed_move(wrun, move)
    if signed:
        return no(f"moving the {signed[0]} to {signed[1]} is signed {signed[2]!r}: a person makes it", "signed")
    if (wstep.fields_from or "").startswith(context_actions.PREFIX):  # its form is each doer's own: never half of it
        raise Invalid(context_actions.no_automation(wstep.title))
    fields = engine.fields_for(wstep, wrun)
    unknown = sorted(set(answer) - {f["name"] for f in fields})
    if unknown:
        raise ValueError(f"record.advance: '{wstep.title}' has no field {', '.join(unknown)}")
    given = {**answer, **({"outcome": edge["id"]} if wstep.outcomes else {})}  # the way on, when the state has several
    try:
        values = coerce(fields, given, engine._choice_ctx(fields, {}, wrun))
    except FieldError as exc:
        raise Invalid("the answer has problems", exc.problems) from None
    picked = engine._pick_problems(fields, values)
    if picked:
        raise Invalid("the answer has problems", picked)
    if hub.pack:  # a guard on this work's answer is run on the workflow's answer, as it is run on a person's
        guard, owned = None, []  # owned: the definitions whose part's pack.py would hold it
        block = engine.block_of(wrun, wstep)
        if block:  # a block's own guard; the extended skill's guard only while its answer has that shape
            guard = hub.pack.guards.get(f"block:{block.id}")
            owned.append(("block", block.id))
            if not guard and not block.outputs and block.extends:
                guard = hub.pack.guards.get(block.extends)
                owned.append(("skill", block.extends))
        elif wstep.skill:
            guard = hub.pack.guards.get(wstep.skill)
            owned.append(("skill", wstep.skill))
        if not guard:  # fail closed: no guard loaded means no rule only while the code that would hold one runs
            why = next((w for w in (hub.code_not_running(k, d) for k, d in owned) if w), None)
            if why:
                return no(f"'{wstep.title}' cannot be checked now, so it is not taken: the code that checks it is "
                          f"not running ({why})", "not-running")
        else:
            from .hub import ProviderMissing
            try:  # what the answerer is shown, built for the automation actor without asking who may take the work;
                # for no reader in particular: a guard compares values, and a title is worded for whoever reads it
                view = engine._build_step_view(actor, item, wrun, wf, wstep)
            except ProviderMissing as exc:
                return no(f"'{wstep.title}' cannot be checked now, so it is not taken: {exc}", "not-running")
            problems = engine._to_refuse(actor, item, guard(values, {**view, "by": {"id": actor["id"], "kind": "automation"}},
                                                            **taken(guard, hub=hub)) or [])
            if problems:
                raise Invalid("the answer does not pass the step's checks", problems)
    checked = engine.skill_of(wrun, wstep)
    if checked is not None and checked.check:   # the same check on the workflow's own answer, whose words are said to nobody
        from .hub import ProviderMissing
        try:
            view = engine._build_step_view(actor, item, wrun, wf, wstep)
        except ProviderMissing as exc:
            return no(f"'{wstep.title}' cannot be checked now, so it is not taken: {exc}", "not-running")
        if refused := hub.answer_refusal(checked.check, by={"id": actor["id"], "kind": "automation"}, answer=values,
                                         inputs=view["context"], told=False):
            raise Invalid("the answer does not pass the step's checks", [refused])
    if edge["to"] == to:  # as a person's finish says it: the move would fail after the step
        refused = engine._refused_move(wrun, move, values, actor)
        if refused:
            raise Invalid(engine.cant(wstep, refused))
    engine._require_links(wrun, wstep)
    # the picks are built and checked before anything is on the track: one that is refused leaves nothing behind
    picking = engine._picking(item["id"], str(values.get("outcome") or ""), assign, False, actor)
    held = item.get("claimed_by") if item["status"] == "claimed" else None
    # who held the work stays on the step's history beside ``by`` (the workflow): ``not_by`` still binds them
    if held or item.get("assignee"):
        engine._hist_update(item["id"], wstep.id, holder=held or item.get("assignee"))
    cause = (run["steps"].get(step.id) or {}).get("cause") or run.get("root_event")  # from the calling run to the move
    hub.track.append(actor, "item.claimed", f"item:{item['id']}", run_id=wrun["id"], cause=cause or item["cause"],
                     data={"step": item["step_id"], "how": f"taken by {actor['id']}", **({"from": held} if held else {})})
    if say:
        engine._saying[wrun["id"]] = say
    before, engine._advanced_by = engine._advanced_by, (run["workflow_id"], ref)  # the move of ``ref`` is this workflow's
    try:
        with picking:
            engine._finish(actor, item, wrun, wstep, values, action="item.completed", cause=cause)
    finally:
        engine._saying.pop(wrun["id"], None)
        engine._advanced_by = before
    now = schema.first(hub.records.read(rtype, rid) or {}, rt.lifecycle["path"]) if rt.lifecycle else None
    words = f"finished '{wstep.title}' by {edge['label'].lower()}"
    if now == to:
        return {"advanced": True, "why": f"{words}: it is {schema.mid_sentence(rt.state_label(to))}", "code": None}
    return {"advanced": True, "code": None,
            "why": f"{words}: it is {schema.mid_sentence(rt.state_label(now))}, not yet {schema.mid_sentence(rt.state_label(to))}"}


def act_screen_show(engine, run, step, params, actor):
    """screen.show: someone is asked to fill in a screen of the record (``nova/shown.py``)."""
    return shownmod.show(engine, run, step, params, actor)


CORE_ACTIONS = {
    "message.send": act_message_send,
    "record.advance": act_record_advance,
    "record.assign": act_record_assign,
    "record.create": act_record_create,
    "record.child": act_record_child,
    "record.comment": act_record_comment,
    "record.update": act_record_update,
    "notice.send": act_notice_send,
    "screen.show": act_screen_show,
    "agent_edit": act_agent_edit,
    "workflow.start": act_workflow_start,
    "context.set": act_context_set,
}


def core_actions(pack) -> set[str]:
    """The core actions a step may name in this organization: ``agent_edit`` only where something edits files (``EDITING``)."""
    return set(CORE_ACTIONS) - (set() if hooks.editing(pack) else {"agent_edit"})


def _p(name, label, type="string", required=False, help="", **more):
    return {"name": name, "label": label, "type": type, "required": required, "help": help, **more}


# What each core action's params are: field specs (``nova/fields.py``, plus the parameter-only types ``object``, ``ref``,
# ``json`` and ``record``) that the workflow editor shows as a form and ``Pack.check_workflow`` checks a step against. A value that
# holds ``{{...}}`` is filled in when the step runs, so it passes whatever its type. Tested to name every key of
# ``CORE_ACTIONS``: an action added there is declared here.
CORE_ACTION_PARAMS = {
    "message.send": [
        _p("to", "To", required=True, help="the member or outside party's record it is sent to"),
        _p("purpose", "Purpose", help="what the message is for; a commercial one is not sent (CASL)"),
        _p("channel", "Channel", help="how it is sent (message when not given)"),
        _p("files", "Files", "json", help="the files sent with it"),
        _p("subject", "Subject"),
        _p("body", "Body", "json", help="the words: text, or a list of lines"),
    ],
    "record.advance": [
        _p("ref", "Record", "record", True, "the record to move: this run's record, one it names, or one above it", of="*", exact=True),
        _p("to", "Move to", "string", True, "the state of the record's lifecycle it is moved to", states_of="ref"),
        _p("answer", "Answer", "object", help="what the open work is answered with, field = value"),
        _p("assign", "Assign", "object", help="who does the work the move sets going, \"<workflow>/<step>\" = member"),
        _p("say", "Why", "text", help="why it moved, in words a person reads"),
    ],
    "record.assign": [
        _p("to", "Give it to", "member", True, "the person who has the record from now on, e.g. {{record.reporter.manager}}"),
        _p("ref", "Record", "record", help="this run's record when not given", of="*", exact=True),
        _p("or_stay", "Leave it when they can't have it", "boolean",
           help="on: when it can't be given to them (they left, or can't open it) it stays with who has it, and the workflow goes on"),
    ],
    "record.create": [
        _p("type", "Record type", required=True),
        _p("data", "Fields", "object", help="what the new record holds, field = value"),
        _p("attest", "Signature", help="the step whose signature in this run the record is filed under"),
    ],
    "record.child": [
        _p("type", "Record type", required=True, help="the type of the sub-record made"),
        _p("data", "Fields", "object", help="what the sub-record holds, field = value"),
        _p("link", "Link field", help="the field of the new record that names this run's record (when it has more than one)"),
        _p("input", "Start form", "object", help="the answers its own workflow starts with"),
    ],
    "record.comment": [
        _p("by", "Written by", "member", True, "the member who writes it, normally {{<step>.by}}"),
        _p("body", "Comment", "text", help="the words; nothing is written when it is empty"),
    ],
    "record.update": [
        _p("ref", "Record", "record", help="this run's record when not given", of="*", exact=True),
        _p("set", "Set", "object", help="field = value"),
        _p("increment", "Increase", "json", help="a list of fields each up by one, or a table of field = amount"),
        _p("decrement", "Decrease", "object", help="field = amount"),
        _p("append", "Add to a list", "object", help="a list field = the entry added at its end"),
        _p("by_signature", "By signature", "json", help="the move is made as a signed one, by whoever signed it"),
    ],
    "notice.send": [
        _p("to", "Who is told", "json", True, "member:<id>, role:<id>, a member's id, or a list of them"),
        _p("text", "What it says", "text", True, "the notice's title"),
        _p("link", "Opens", "record", help="the record it opens", of="*", exact=True),
        _p("about", "About", "record", help="the record whose completion closes the notice", of="*", exact=True),
        _p("priority", "Priority", "choice", choices=["normal", "urgent"]),
    ],
    "screen.show": [
        _p("screen", "Screen", required=True, help="the name the record has the screen under"),
        _p("to", "Who fills it in", "member", help="when whoever set it off isn't there: a person, else whoever has the record. An agent named "
                                                    "here fills it in whoever is there"),
        _p("skill", "The agent's skill", help="the skill it works by, when an agent fills it in"),
        _p("ref", "Record", "record", help="this run's record when not given", of="*", exact=True),
        _p("say", "What it is for", "text", help="said above the screen"),
    ],
    "agent_edit": [
        _p("agent", "Agent", "member", True, "the agent that edits the file"),
        _p("instructions", "Instructions", "text", True, "what it is asked to change in the file"),
        _p("field", "File field", help="the record's attachment field, when it holds more than one office file"),
    ],
    "workflow.start": [
        _p("workflow", "Workflow", required=True, help="the workflow's id"),
        _p("record", "Record", "record", help="the record it is about; this run's when not given", of="*", exact=True),
        _p("input", "Start form", "object", help="the answers it starts with"),
        _p("optional", "Only if in force", "boolean",
           help="nothing is started, and it is no failure, when the organization does not run it"),
    ],
    "context.set": [],
    "booking.book": [
        _p("slot", "Slot", required=True, help="YYYY-MM-DDTHH:MM|<member id>, as the free slots offer them"),
        _p("type", "Booking type"),
        _p("ref", "Booking", "record", help="a booking already made, which is given the time", of="Booking", exact=True),
        _p("subject", "About", "record", of="*", exact=True),
        _p("reason", "Reason", "text"),
        _p("kind", "Kind"),
        _p("priority", "Priority"),
        _p("defaults", "Other fields", "object"),
    ],
}
# actions that keep any name they are given as a param (``context.set`` holds what it is handed): no unknown-name check
CORE_ACTION_OPEN = {"context.set"}
# what each core action writes, and the keys of what it answers ({{<step>.<key>}}): read by a chat (``mcp_shapes.of_action``). A
# module's action says the first in its docstring, and the second in the dicts it returns. Tested to name every core action.
CORE_ACTION_DOES = {
    "message.send": ("Sends a message and keeps a record of it.", ["message_id", "message_ids", "to"]),
    "record.advance": ("Takes an edge of another record's own workflow, so that record moves.", ["advanced", "why", "code"]),
    "record.assign": ("Writes who has the record.", ["reference", "to"]),
    "record.create": ("Makes a new record of a type, with the fields given.", ["id", "reference"]),
    "record.child": ("Makes a record kept under this run's record.", ["id", "reference"]),
    "record.comment": ("Adds a comment to the run's record.", ["commented", "comment"]),
    "record.update": ("Writes fields of a record.", ["reference"]),
    "notice.send": ("Puts a notice in the inbox of the people or groups named.", ["told", "notices"]),
    "screen.show": ("Asks someone to fill in a screen of the record.", []),
    "agent_edit": ("An agent edits the record's file as tracked changes.", ["queued", "why"]),
    "workflow.start": ("Starts a workflow on a record, as a child of this run.", ["run_id"]),
    "context.set": ("Writes no record: keeps the values given, each answered under its name.", []),
    "booking.book": ("Books a slot with a member.", ["reference", "when", "member", "member_name"]),
}
# the words that name each core action in an editor
CORE_ACTION_WORDS = {
    "message.send": "Send a message",
    "record.advance": "Move another record along its workflow",
    "record.assign": "Give the record to someone",
    "record.create": "Create a record",
    "record.child": "Create a sub-record",
    "record.comment": "Comment on the record",
    "record.update": "Update a record",
    "notice.send": "Send a notice",
    "screen.show": "Show a screen",
    "agent_edit": "Have an agent edit the record's file",
    "workflow.start": "Start a workflow",
    "context.set": "Keep a value for later steps",
    "booking.book": "Book a slot",
}


# ---------------------------------------------------------------------------------------------- core providers
def bookings(hub, *, active_only: bool = True, since: str | None = None, until: str | None = None,
             member: dict | None = None) -> list[dict]:
    """The organization calendar: every record of a type that extends the core's ``Booking``, read through it (``start``,
    ``end``, ``reason``, ``subject``, ``with`` members, ``cancelled``), as ``{record, type, ...those}``. Nothing here
    knows how a pack keeps them. ``active_only`` leaves out cancelled ones. ``member``: each as that member may read it
    (a reason of a class they may not read is not there)."""
    out = []
    for rtype in hub.of_base("Booking"):
        rt = hub.record_type(rtype)
        held = (rt.base_map.get("start") or {}).get("fields") or [] if rt else []
        start_path = rt.field(held[0])["path"] if len(held) == 1 else None
        ranged = bool((since or until) and start_path and "*" not in start_path and schema.FIELD_PATH.fullmatch(start_path))
        for rec in hub.without_gone(hub.records.search(rtype, limit=None, field=start_path if ranged else None,
                                                       since=since if ranged else None, until=until if ranged else None)):
            raw = schema.project(rt, rec, hub.member_types())
            if member is not None:
                rec = hub.redact(member, rec)
            seen = schema.project(rt, rec, hub.member_types())
            hidden = bool((visibility.withheld(rec) or {}).get("whole"))
            # the time is held whoever may read what it is for: when and with whom come from the booking itself, so a
            # visit a directive withholds still holds its slot (shown as Busy), never shows as free time; whose visit
            # it is, and why, stay withheld (never on the client's own list of what is coming)
            seen.update({k: raw.get(k) for k in ("start", "end", "with", "cancelled")})
            if hidden:
                seen.update(subject=None, reason="", kind="", priority="", overbooked="")
            start = str(seen.get("start") or "")
            if not start:  # asked for, not yet booked: it holds no time
                continue
            if not ranged and ((since and start < since) or (until and start >= until)):
                continue
            if active_only and seen.get("cancelled"):
                continue
            out.append({"record": rec, "type": rtype, "start": start, "end": str(seen.get("end") or ""),
                        "reason": seen.get("reason") or "", "subject": seen.get("subject"),
                        "with": list(seen.get("with") or []), "cancelled": bool(seen.get("cancelled")),
                        "kind": seen.get("kind") or "", "priority": seen.get("priority") or "",
                        "overbooked": seen.get("overbooked") or "", "withheld": hidden})
    return out


def act_booking_book(engine, run, step, params, actor):
    """Book a slot ``YYYY-MM-DDTHH:MM|<member id>`` (as ``free-slots`` offers them) for the run's subject, unless
    someone took it in the meantime. Written through the core's ``Booking`` fields into the organization's booking type
    (``type`` names one when it has several). ``ref``: the booking record already made (asked for, with no time yet),
    which is given the time; ``"{{run.record}}"`` when the run is about it."""
    hub = engine.hub
    slot = str(params.get("slot") or "")
    if "|" not in slot:
        raise ValueError(f"booking.book: {slot!r} is not a slot")
    when, member = slot.split("|", 1)
    start = datetime.strptime(when, "%Y-%m-%dT%H:%M")
    kinds = hub.of_base("Booking")
    rtype = str(params.get("type") or (kinds[0] if len(kinds) == 1 else ""))
    if rtype not in kinds:
        raise ValueError(f"booking.book: say which booking type ({', '.join(kinds) or 'the organization keeps none'})")
    minutes = int((hub.pack.calendar or {}).get("slot_minutes", 15)) if hub.pack else 15
    ref = schema.ref_text(params.get("ref"))
    own = str(run.get("record") or "")
    if not ref and run.get("subject") not in (None, "", own) and own.split("/", 1)[0] in kinds:
        ref = own  # a run about its own booking (asked for, not yet booked) books that one, not another
    existing = None
    if ref:
        if "/" not in ref or ref.split("/", 1)[0] not in kinds:
            raise ValueError(f"booking.book: {ref!r} is not a booking")
        rtype = ref.split("/", 1)[0]
        existing = hub.records.read(*ref.split("/", 1))
        if existing is None:
            raise ValueError(f"booking.book: there is no {ref}")
    for b in bookings(hub, since=when, until=when + "~"):
        if b["start"][:16] == when and member in b["with"] and f"{b['type']}/{b['record']['id']}" != ref:
            raise ValueError(f"the slot {when} with {member} was taken in the meantime; propose another")
    who = hub.member(member)
    if existing is not None:
        rt = hub.record_type(rtype)
        had = schema.project(rt, existing, hub.member_types())
        subject = params.get("subject")
        if subject and str(had.get("subject") or "") != str(subject):
            raise ValueError(f"booking.book: {ref} is about someone else")
        given = {k: str(params[k]) for k in ("reason", "kind", "priority") if params.get(k) and k in rt.base_map}
        rec = schema.compose(rt, {"start": start.isoformat(timespec="minutes"),
                                  "end": (start + timedelta(minutes=minutes)).isoformat(timespec="minutes"),
                                  "with": [member], **given},
                             hub.ref_to_member, {**existing, **dict(params.get("defaults") or {})})
        hub.update_record(actor, ref, rec, run_id=run["id"])
        return {"reference": ref, "when": start.strftime("%A %B %d at %H:%M"), "member": member,
                "member_name": who["name"]}
    rec = schema.compose(hub.record_type(rtype), {
        "start": start.isoformat(timespec="minutes"),
        "end": (start + timedelta(minutes=minutes)).isoformat(timespec="minutes"),
        "reason": str(params.get("reason") or ""), "subject": params.get("subject") or run["record"],
        "with": [member],
        **{k: str(params[k]) for k in ("kind", "priority") if params.get(k) and k in hub.record_type(rtype).base_map}},
        hub.ref_to_member, dict(params.get("defaults") or {}))
    made = hub.create_record(actor, rtype, rec, run_id=run["id"], origin=_origin(step), sent_about=portal.sent_about(hub, run))
    return {"reference": f"{rtype}/{made['id']}", "when": start.strftime("%A %B %d at %H:%M"),
            "member": member, "member_name": who["name"]}


CORE_ACTIONS["booking.book"] = act_booking_book


def prov_free_slots(engine, run, step, member):
    """Free appointment slots in the organization calendar, for the next ``lookahead_days`` working days.

    ``max_slots`` caps each provider's free slots on each day, never the whole list: every working day in the window
    and every provider is offered, so a client who asked for a later day or a named person can have it (a cap on
    the whole list offered only the first morning). Each option also says its day and whom it is with (``day``,
    ``day_label``, ``time``, ``with``, ``with_name``), so a page can let the scheduler pick a day and a provider
    first. Earliest first; at one time, providers in the role's order."""
    hub = engine.hub
    cal = hub.pack.calendar if hub.pack else {}
    minutes = int(cal.get("slot_minutes", 15))
    stride = minutes * int(cal.get("slot_stride", 4))
    cap = int(cal.get("max_slots", 24))
    hours = cal.get("hours", {})
    role = cal.get("provider_role")
    providers = [m for m in (hub.role(role)["holders"] if role else []) if m["kind"] == "person" and m["status"] == "active"]
    busy = set()
    now = engine.now()
    for b in bookings(hub, since=now.date().isoformat()):
        for who in b["with"]:
            busy.add((who, b["start"][:16]))
    out = []
    day = now.date()
    days_seen = 0
    while days_seen < int(cal.get("lookahead_days", 5)):
        day += timedelta(days=1)
        key = day.strftime("%a").lower()[:3]
        if key not in hours:
            continue
        days_seen += 1
        start_s, end_s = hours[key]
        first = datetime.combine(day, datetime.strptime(start_s, "%H:%M").time())
        end = datetime.combine(day, datetime.strptime(end_s, "%H:%M").time())
        day_label = day.strftime("%a %b %d")
        for order, prov in enumerate(providers):
            t, n = first, 0
            while t + timedelta(minutes=minutes) <= end and n < cap:
                stamp = t.strftime("%Y-%m-%dT%H:%M")
                if (prov["id"], stamp) not in busy:
                    out.append({"value": f"{stamp}|{prov['id']}",
                                "label": f"{day_label} {t.strftime('%H:%M')} with {prov['name']}",
                                "day": day.isoformat(), "day_label": day_label, "time": t.strftime("%H:%M"),
                                "with": prov["id"], "with_name": prov["name"], "_order": order})
                    n += 1
                t += timedelta(minutes=stride)
    out.sort(key=lambda o: (o["value"][:16], o.pop("_order")))
    return out


def prov_members(engine, run, step, member):
    return [{"value": m["id"], "label": f"{m['name']} ({m['kind']})"} for m in engine.hub.members() if m["status"] == "active"]


def prov_groups(engine, run, step, member):
    """The organization's groups, each by its name (the value is the group's id). A request makes the list once: every record write asks
    for its type."""
    hub = engine.hub

    def read():
        gone = hub.undefined_role_ids()
        return [{"value": g["id"], "label": g["name"], "about": g.get("description") or ""} for g in hub._group_rows() if g["id"] not in gone]
    return hub._row_once(("groups provided",), read)


def prov_kept_types(engine, run, step, member):
    """The types of record a space may hold, each by its label, with its summary. Kept with the definitions, as the types are (``kept_in_spaces``)."""
    hub = engine.hub

    def work():
        types = hub.record_types()
        return [{"value": t, "label": label, "about": types[t].summary} for t, label in hub.kept_in_spaces().items()]
    return hub._worked_out(("kept types provided",), work)


def prov_screen_types(engine, run, step, member):
    """The types of record a screen specification may name (``Hub.screen_types``)."""
    hub = engine.hub

    def work():
        types = hub.record_types()
        return [{"value": t, "label": label, "about": types[t].summary if t in types else "What stands beside the page of any record."}
                for t, label in hub.screen_types().items()]
    return hub._worked_out(("screen types provided",), work)


def prov_kept_workflows(engine, run, step, member):
    """The workflows a record in a space may follow, each by its title and the type it is about."""
    return engine.hub.kept_workflows()


def prov_kept_screen_names(engine, run, step, member):
    """What a screen is shown for: the three actions, then each other name a type that a space holds has one under."""
    return engine.hub.kept_screen_names()


def prov_kept_screens(engine, run, step, member):
    """The shared screens in force, each by its title."""
    return engine.hub.kept_screens()


CORE_PROVIDERS = {"free-slots": prov_free_slots, "members": prov_members, "groups": prov_groups, "kept-types": prov_kept_types,
                  "kept-workflows": prov_kept_workflows, "kept-screens": prov_kept_screens, "kept-screen-names": prov_kept_screen_names,
                  "screen-types": prov_screen_types}

# what each of them shows, in a few words, for whoever chooses it for a piece of work (core 1.313)
CORE_PROVIDER_WORDS = {"free-slots": "the free times in the calendar", "members": "the people and agents", "groups": "the groups",
                       "kept-types": "the types a space may hold", "kept-workflows": "the workflows a record in a space may follow",
                       "kept-screens": "the shared screens in force", "kept-screen-names": "what a screen is shown for",
                       "screen-types": "the types a screen specification may name"}


# urgent work first, then what is due soonest, then the oldest
def _queue_key(item: dict):
    """The order work is shown in: urgent first, then by due time (none last), then oldest first."""
    return (0 if item.get("priority") == "urgent" else 1, item.get("due_at") is None, item.get("due_at") or "",
            item.get("created_at") or "", item.get("n") or 0)


def handed_at(item: dict) -> str | None:
    """When this piece of work came to whoever does it: when the run's one item moved on to the step it is at
    (``step_started_at``), else when the item was made (a child item, a notice). What a row of work says it was
    Created, never when its run started: one item walks a run's steps, so its own ``created_at`` is that."""
    return item.get("step_started_at") or item.get("created_at")


def _same_value(a, b) -> bool:
    """Two values a start form gave for the same thing, the same as sent: equal numbers ("6.6" and 6.6), or the same
    words but for spacing and a trailing unit ("4.0-6.0" and "4.0-6.0 %")."""
    try:
        return float(str(a).strip()) == float(str(b).strip())
    except ValueError:
        pass
    x, y = sorted(("".join(str(v).split()).lower() for v in (a, b)), key=len)  # x the shorter
    return x == y or (bool(x) and y.startswith(x) and not y[len(x)].isalnum() and not y[len(x)] in ".-")


def _plain(doc: dict | None) -> dict | None:
    """A document as the hub hands it out: its fields, without the store's ``_id``."""
    return {k: v for k, v in doc.items() if k != "_id"} if doc is not None else None


_REF = re.compile(r"[A-Z][A-Za-z0-9_]*/[A-Za-z0-9_.-]+")


def _refs_in(value, out: set) -> set:
    """Every record reference in this value (a string, or a key), as ``Type/id``."""
    if isinstance(value, str):
        if _REF.fullmatch(value):
            out.add(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            _refs_in(k, out)
            _refs_in(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _refs_in(v, out)
    return out


def refs_in(value) -> set[str]:
    """Every record reference in a value (a run's input, say), as ``Type/id``."""
    return _refs_in(value, set())


def run_refs(run: dict) -> list[str]:
    """The records a run is about: its own, and every one its input and steps carry (the visit a note documents,
    the result a review is of). A run shows on each of their pages."""
    out = _refs_in(run.get("ctx"), set())
    if run.get("record"):
        out.add(run["record"])
    return sorted(out)


# runs with a step waiting: a step's state is ``steps.<step id>.state``
_WAITING = {"$expr": {"$in": ["waiting", {"$map": {"input": {"$objectToArray": {"$ifNull": ["$steps", {}]}},
                                                    "as": "s", "in": "$$s.v.state"}}]}}


OPEN_WORK = ("open", "claimed", "held")
ANSWERS = ("item.completed", "gate.decided")   # the events of an answer given on work


def _waits(run: dict) -> dict:
    """What a run's waits depend on, kept on the run so a write rechecks only the runs it can wake: ``waits_on`` is
    its record (a wait's ``until`` is pure, and sees only the run's own record, its context and the time), or "*"
    for a wait over a list (``for_each`` reads other records) or a run with no record; None when nothing waits.
    ``resting``: every step still open is a wait no one is asked to watch (no role, no time it ends): a document in
    force, an item in stock. Nothing is to be done about it, so it is not open work on the record's page, on the
    board or in the metrics."""
    st = [v for v in (run.get("steps") or {}).values() if isinstance(v, dict)]
    waiting = [v for v in st if v.get("state") == "waiting"]
    if not waiting or run.get("status") != "running":
        return {"waits_on": None, "resting": False}
    on = "*" if any(v.get("each") for v in waiting) or not run.get("record") else run["record"]
    rests = all(v.get("rests") for v in waiting) \
        and not any(v.get("state") in ("active", "failed", *JOB_STATES) for v in st)
    return {"waits_on": on, "resting": rests}


JOB_STATES = ("queued", "running")  # a block automation waiting for a worker, and one a worker is running
JOB_MARGIN = 60    # seconds past twice an engine's own time limit before a job still "running" is taken as cut short
JOB_ATTEMPTS = 2   # how often a python job cut short is put back in the queue by itself (an engine's: never)


def _jobs(run: dict) -> list | None:
    """The steps of a run that are jobs in the queue or under way (``runs.jobs``, so a worker finds them by index);
    None when there are none, or the run no longer runs."""
    if run.get("status") != "running":
        return None
    return [sid for sid, v in (run.get("steps") or {}).items()
            if isinstance(v, dict) and v.get("state") in JOB_STATES] or None


def _item_doc(hub, **fields) -> dict:
    """A new work item with every field it has: what is not given takes its default."""
    doc = {"id": None, "n": hub.db.next_seq("items"), "run_id": None, "step_id": "", "kind": None, "title": "",
           "role": None, "assignee": None, "persons_only": 0, "status": "open", "claimed_by": None, "output": None,
           "note": "", "cause": None, "created_at": utcnow(), "updated_at": utcnow(), "due_at": None, "escalated": 0,
           "priority": "normal", "escalate_next": None, "asked_again": None,
           # one item per run walks its workflow: the step it is at now, what it did so far, and the child items of
           # people working in parallel (or once per person of a step's for_each)
           "step_title": "", "history": [], "parent_id": None, "children": [], "wave": [], "step_started_at": None, "marked": None,
           "waiting": "", "waiting_steps": []}
    doc.update(fields)
    doc["_id"] = doc["id"]
    return doc


def _run_doc(**fields) -> dict:
    """A new run with every field it has: what is not given takes its default."""
    # ``n``: the run's number in the order they were made (a time is only to the second), for a stable order
    doc = {"id": None, "n": None, "workflow_id": None, "version": None, "title": "", "record": None, "subject": None,
           "status": "running", "ctx": {}, "steps": {}, "started_by": None, "root_event": None, "item": None,
           "waits_on": None, "resting": False, "jobs": None, "picks": None, "at": None, "came": None, "laps": None,
           "deadline_at": None, "deadline_missed_at": None, "space": None, "of": None, "created_at": utcnow(), "updated_at": utcnow()}
    doc.update(fields)
    doc["_id"] = doc["id"]
    doc["refs"] = run_refs(doc)
    return doc


def home_run(hub, wid: str, *, started_by: str, cause, title: str = "", record: str | None = None,
             ctx: dict | None = None) -> str:
    """The run one of the hub's own notices hangs on (an event no workflow took, an emergency access, something
    about a member's account, a change waiting for approval, a mention): of the hub's own workflow ``wid``
    (version 0), ended as it is made, its steps passed over. ``title``: what it is, where the workflow's own does not say it; whom or what
    it is about is not in it (``Hub.run_title`` adds that for whoever reads it). Returns its id."""
    wf, _ = hub.workflow(wid, 0)
    run_id = _new_id("run")
    hub.db.runs.insert(_run_doc(id=run_id, n=hub.db.next_seq("runs"), workflow_id=wid, version=0, title=title or wf.title, record=record,
                                status="completed", ctx=ctx or {}, steps={s.id: {"state": "skipped"} for s in wf.steps},
                                started_by=started_by, root_event=cause))
    return run_id


def notice_workflows() -> list[str]:
    """The hub's own workflows whose runs (``home_run``) each hold one person's notice of a record: they follow it, it was given to them,
    they were named in it, or they asked for a picture there. It is theirs, and no work about the record."""
    from .drawing_agent import WORKFLOW as PICTURE_WORKFLOW
    from .following import FOLLOW_WORKFLOW
    from .given import GIVEN_WORKFLOW
    from .mentions import MENTION_WORKFLOW
    return [FOLLOW_WORKFLOW, GIVEN_WORKFLOW, MENTION_WORKFLOW, PICTURE_WORKFLOW]


def _own_words(item: dict, step, data: dict) -> dict:
    """What the step's own words are, for the addresses that may be read: all it is given to read. Of the list a step works through
    in parts (``in_parts``), only the element it is on, as the hub was told when that one started (:meth:`parts`): the
    addresses another element's text names are not this one's, and before the first start the list gives none."""
    if not getattr(step, "in_parts", None):
        return data
    at, whole = wfmod.parts_entry(step.in_parts["over"], list(data)), wfmod.parts_list(data, step.in_parts)
    if at is None or whole is None:
        return data
    seen = item.get("parts_seen") if isinstance(item.get("parts_seen"), dict) else {}
    here = seen.get("step") == item.get("step_id") and seen.get("since") == item.get("step_started_at")
    n = int(seen.get("index") or 0) if here else 0
    one = whole[n - 1:n] if n >= 1 else []
    return {**data, at[0]: one if at[1] is None else {**data[at[0]], at[1]: one}}


PAGES_KEPT = 16  # step visits whose fetched pages an engine holds in memory (``Engine._pages_of``), the latest
_PAGES_LOCK = threading.Lock()


# the most sub-tasks one piece of work is done in, in one stay in its state (``subtasks``): a list that never empties is stopped
MAX_SUBTASKS = 200


def _subtasks_done(run: dict, task: str) -> int:
    """How many sub-tasks of the work are done in the stay it is in: the run's rounds at the end that are their answers."""
    n = 0
    for lap in reversed(run.get("laps") or []):
        if not lap.get("answer"):
            break
        n += lap["answer"] == task
    return n


ELSEWHERE = "that another permission specification holds for than the one it works on"

class Engine:
    ZONE_FOR = 2  # seconds ``zone`` goes on with the time zone it read before it reads the setting again

    def __init__(self, hub):
        self.hub = hub
        self._now = None
        self._zone = None  # (until, the organization's ZoneInfo): ``zone`` reads the setting at most every ``ZONE_FOR`` seconds
        self._advancing: set = set()  # runs advancing now (a record change inside one does not re-enter it)
        # (the workflow, the record) whose ``record.advance`` is finishing the open work of that record: that record's own
        # events (event.by_workflow) are the asking workflow's; what else changes while it runs is made by whoever made it
        self._advanced_by: tuple[str, str] | None = None
        # (the member, the record) whose work the workflow's move of that record follows: ``event.by`` and ``event.by_kind``
        # of that record's event name them (a person's move by the work they did), ``event.by_workflow`` the workflow
        self._doing: tuple[dict, str] | None = None
        self._retrying: tuple[str, str, dict] | None = None  # (run, step, {field path: value}): a retry's values, for the move
        self._settling: dict = {}  # run id -> what waits for it to finish advancing (``after_advancing``)
        # the people chosen, in the transition that is being made, for the work it sets going: "<workflow>/<step>" ->
        # member id (``assignments_needed``); read by ``_route`` for work that names no one itself
        self._picks: dict = {}
        self._picks_checked = True
        # (run id, event) while that run's automation acts: the event that set it going, kept on the versions it writes
        self._via: tuple | None = None
        self._answer: dict = {}  # a move by hand that does the open step: that step's own answers, beside the move's
        self._answer_ref: str | None = None  # the record they were given for: no other record's step takes them
        self._told: list | None = None  # who would be told of work now, kept for one notice of many (``telling_once``)
        # the words ``record.advance`` gives the move it makes, by the run whose work it finishes: the move's History
        # line says them (taken by the first move that run makes, while the advance is under way)
        self._saying: dict = {}
        self._local = threading.local()  # per thread: whether blocks run here and now (``jobs_inline``)
        self.job_delay = 0.0  # seconds a worker waits before each job (``serve --dev --job-delay``: to watch one run)

    # ------------------------------------------------------------------ who is there while an act is carried out
    @contextlib.contextmanager
    def someone_there(self, member: dict | None, moving: list | None = None):
        """While what a person did on a page of theirs is carried out, here and now: a screen an automation shows because of it may
        open for them at once (``nova/shown.py``). Gives the pieces of work so shown; the first of them is the one that opens.
        ``moving``: gets ``(run, task)`` for each task they finished whose record moves once the way's automations have run."""
        before, now = getattr(self._local, "there", None), {"id": (member or {}).get("id"), "opens": [],
                                                             "moving": moving if moving is not None else []}
        self._local.there = now
        try:
            yield now["opens"]
        finally:
            self._local.there = before

    def there(self) -> str | None:
        """The id of the person who is there (``someone_there``), if any."""
        return (getattr(self._local, "there", None) or {}).get("id")

    def opens_for_them(self, item_id: str) -> None:
        self._local.there["opens"].append(item_id)

    def set_off_by(self, run: dict, step) -> str | None:
        """The id of the person whose act this automation follows, if a person's."""
        return (_edit_mover(self, run, step) or {}).get("id")

    def zone(self):
        """The organization's time zone (``[organization] timezone``, as its policy owners last set it). Raises
        ``clock.ZoneError`` for a name the tz database does not know, or when this machine has no tz data."""
        import time
        got = self._zone
        if got and got[0] > time.monotonic():
            return got[1]
        tz = self.zone_in_force()
        self._zone = (time.monotonic() + self.ZONE_FOR, tz)  # a page shows many times: read the setting once, not per time
        return tz

    def zone_in_force(self):
        hub = self.hub
        return clock.zone(hub.organization.get("timezone") or ((hub.pack.organization or {}).get("timezone") if hub.pack else None))

    def zone_changed(self) -> None:
        self._zone = None

    def now(self) -> datetime:
        """The organization's wall time now, without an offset: what its calendar shows, the date its notes carry and
        the ``today`` its rules compare with (``clock``). Never the server's clock, which is often UTC."""
        tz = self.zone()
        return clock.local(self._now, tz) if self._now else clock.now(tz)

    def instant(self) -> datetime:
        """Now as an aware UTC instant: the tick's own time while a tick runs (``tick(now)``), else the clock's.
        Timers and deadlines count from and to instants, so a clock change never moves them."""
        return getattr(self, "_tick_at", None) or clock.utc(self.now(), self.zone())

    def utc(self, t: datetime) -> str:
        """A time as the track writes it (UTC, ISO, Z). A naive time is the organization's wall time."""
        return clock.stamp(t, self.zone())

    # ------------------------------------------------------------------ runs
    def run(self, run_id: str) -> dict:
        row = self.hub.db.runs.get(run_id)
        if not row:
            from .hub import NotFound
            raise NotFound(f"there is no run {run_id}")
        return _plain(row)

    def runs(self, *, record: str | None = None, mentions: str | None = None, status: str | None = None,
             limit: int = 100, member: dict | None = None, work: bool = False) -> list[dict]:
        """``record``: runs about that record. ``mentions``: runs about it or that carry it in their inputs or data
        (a result review is about the client, and its input is the result). ``work``: only the runs that are
        work, none that holds one person's notice (``notice_workflows``): for whoever looks for a record's own work among its
        latest runs, or counts them. ``member``: leave out the runs that member
        may not see (``visibility.may_see_run``: about a record out of their reach under scopes, or a notice told to
        others; the one place a list of runs is limited so; the newest ``limit`` of what they may see are returned).
        Without it nothing is left out: the hub's own automation asks of all of them."""
        flt: dict = {}
        if record:
            flt["record"] = record
        if status:
            flt["status"] = status
        if work:
            flt["workflow_id"] = {"$nin": notice_workflows()}
        order, viewer = RUNS_NEWEST, visibility.Viewer(self.hub, member) if member and mentions else None
        if mentions:  # about it, or carrying it anywhere in its data: a run keeps the records it carries in ``refs``
            flt["refs"] = mentions
        if member is None:
            return [_plain(r) for r in self.hub.db.runs.find(flt, sort=order, limit=limit)]
        reach = visibility.KeptMemo(self.hub.reach(member))  # each record asked of once
        out: list[dict] = []
        chunk, skip = max(limit, 100), 0
        while len(out) < limit:  # a page at a time, so what is left out does not shorten the answer
            rows = self.hub.db.runs.find(flt, sort=order, limit=chunk, skip=skip)
            for r in rows:
                if not visibility.may_see_run(self.hub, member, r, reach):
                    continue
                if viewer and mentions not in (r.get("record"), r.get("subject")) and \
                        mentions in refs_in((r.get("ctx") or {}).get("input")) and mentions not in refs_in(viewer.input_told(_plain(r))[0]):
                    continue  # it names the record in an input that is not theirs to read
                out.append(_plain(r))
                if len(out) >= limit:
                    break
            if len(rows) < chunk:
                break
            skip += chunk
        return out

    def _save(self, run: dict) -> None:
        # the people chosen, in the transition being made, for this run's work: kept on the run until that work
        # starts (after an agent's step, a wait), each used once (``_route``)
        mine = {k: v for k, v in self._picks.items() if k.startswith(f"{run['workflow_id']}/")}
        if mine:
            run["picks"] = {**(run.get("picks") or {}), **mine}
        self.hub.db.runs.set(run["id"], {"ctx": run["ctx"], "steps": run["steps"], "status": run["status"],
                                         "refs": run_refs(run), **_waits(run), "jobs": _jobs(run),
                                         "updated_at": utcnow(),
                                         **({"picks": run["picks"]} if mine else {})})

    def automation_actor(self, run: dict) -> dict:
        return {"id": f"workflow:{run['workflow_id']}@v{run['version']}", "kind": "automation", "name": run["title"],
                "status": "active"}

    def _check_references(self, wf, record: str | None, values: dict, actor: dict | None = None) -> list[str]:
        """A record named on the start form exists, is of a type the input takes, and (for a workflow about a
        record, unless ``of_record = false``) is about that same record: a lab review never files another
        client's result, a note never lands on another client's visit. Checked before anything runs, so a
        wrong reference never stops a signed decision halfway. For ``actor`` (None: automation, which reaches all) a
        record out of their reach is answered as one that is not there: the form says nothing of which ids exist."""
        hub, bad = self.hub, []
        reach = hub.reach(actor) if actor else None
        about = None
        if record:
            rec = hub.records.read(*record.split("/", 1))
            about = hub.subject_of(rec) if rec else None
        for f in wf.inputs:
            val = values.get(f["name"])
            if f["type"] != "reference" or not val:
                continue
            val = values[f["name"]] = hub.own_ref(val)
            rtype, rid = val.split("/", 1)
            targets = f.get("target")
            if targets:
                allowed = hub.concrete([targets] if isinstance(targets, str) else targets)
                if rtype not in allowed:
                    bad.append(f"{f['label']}: {val} is not {schema.a_an(' or '.join(allowed))}")
                    continue
            rec = hub.records.read(rtype, rid) if hub.record_type(rtype) else None
            if not rec or (reach and reach.keeps_from(rec)):
                bad.append(f"{f['label']}: there is no {val}")
                continue
            if record and f.get("of_record", True) and hub.subject_of(rec) != about:
                bad.append(f"{f['label']}: {val} is about someone else, not this {record.split('/')[0].lower()}")
            elif record and f.get("same") and (why := self._not_same(f, record, val, rec)):
                bad.append(why)
            elif f.get("active") and not schema.is_active(hub.record_type(rtype), rec):
                bad.append(f"{f['label']}: {val} is no longer active (it is over or cancelled)")
        return bad

    def _not_same(self, f: dict, record: str, val: str, rec: dict) -> str | None:
        """Why the record ``val`` (read as ``rec``) an input with ``same`` names is not of the scope of the record the
        run is about, in words: the two share the value of the field ``same`` names (a parcel's crate is one at its
        own site), or it is refused. None when they do."""
        hub = self.hub
        mine_t, there_t = hub.record_type(record.split("/", 1)[0]), hub.record_type(val.split("/", 1)[0])
        mine_f = mine_t.field(f["same"]) if mine_t else None
        their_f = there_t.field(f["same"]) if there_t else None
        here = hub.records.read(*record.split("/", 1))
        if mine_f is None or their_f is None or here is None:
            return None  # a workflow that does not fit its types is the definition's problem (check at load)

        def value(r, fld):
            v = schema.first(r, fld["path"])
            return schema.ref_of(v) if fld["type"] == "reference" else v
        mine, theirs = value(here, mine_f), value(rec, their_f)
        if mine in (None, "") or theirs in (None, "") or mine != theirs:
            named = [t for t in ([f.get("target")] if isinstance(f.get("target"), str) else f.get("target") or [])
                     if hub.record_type(t)]
            scope = mine_f["label"].lower()
            one = schema.mid_sentence((hub.record_type(named[0]) if len(named) == 1 else there_t).label)  # as the input names it
            if mine in (None, ""):
                return f"{f['label']}: this {schema.mid_sentence(mine_t.label)} has no {scope}, so it has no {one} to choose"
            return (f"{f['label']}: {hub.title(rec)} is not of the same {scope} as this {schema.mid_sentence(mine_t.label)}: "
                    f"choose {schema.with_article(one)} of its own {scope}")
        return None

    def start(self, actor: dict, wid: str, *, record: str | None = None, inputs: dict | None = None,
              cause: int | None = None, via_automation: bool = False, parent: str | None = None,
              allow_duplicate: bool = False, on_create: bool = False, previous: str | None = None,
              origin: dict | None = None, at_state: str | None = None, before: dict | None = None,
              carry: dict | None = None, began: str | None = None, along: str | None = None, space: str | None = None,
              came_from: dict | None = None) -> dict:
        """``came_from``: the limited fields behind each input another run gave (``limited_values``).
        ``space``: the space a run of a workflow that starts in each space that uses it (``trigger.in_spaces``) is set in, until it has
        its record; refused where that space does not use it, and by hand where the starter may not make its record there.
        ``began``: whose work it is that this run goes on with (a record that comes from another workflow): who is kept off a step
        for having started it (``not_by``) is them, not ``actor``, who only moved the record.
        ``carry``: with ``at_state``, what the steps of that state already gave in the run this one takes over from,
        ``{step id: (the step's state, its output)}``: those steps are done here, and not asked again.
        ``before``: for a run a change to its record started (``Engine.on_record``), what the change altered, as it was
        (``run.before.<field>``, only the fields that changed and are short).
        With no ``record``, a workflow whose start ``makes`` one begins with none: its first automation makes it (:meth:`_take_made`).
        ``at_state``: the run takes the record up where it is, in that state of its workflow, with the work there
        (a record handed over from another workflow: ``Hub._hand_over``), not from the start edge.
        ``allow_duplicate``: the starter confirmed starting another run although one with the same
        ``trigger.one_open_per`` value is open (only where the trigger has ``allow_duplicate = true``).

        A workflow about a record type with ``[new_record]`` may be started on what such a record is about (its
        subject): the run makes the record, as its first act, and is about it from then on. ``on_create``: started
        because its record was just made (the type names this workflow); the start form is what the record says
        (each ``[new_record]`` field that is one input gives it back), and nothing on it is required. ``previous``: the
        run of the same workflow that walked the record's last pass (its ``not_by`` still counts: see ``_did``).
        ``origin``: for a run a step of ``parent`` started, ``{step, edge}`` (the move that set it going)."""
        from .hub import Denied, Invalid
        hub = self.hub
        wf, row = hub.workflow(wid)
        if not via_automation:
            if actor.get("status") != "active":
                raise Denied("an inactive member cannot start work")
            hub.require(actor, "starter", f"workflow:{wid}", f"start {wf.title}")
        if hub.ruled_by_setup(record):   # whoever or whatever asks: by hand, by an event, by the clock
            raise Invalid(f"{wf.title} does not run on a definition: how the organization works changes only by a proposal that a second "
                          f"policy owner approves")
        subject, make = None, None
        if record and wf.makes and not via_automation:
            raise Invalid(f"{wf.title} makes {schema.a_an(hub._label_of(wf.record))} as it starts; it is not started on one there is")
        space = self._start_space(actor, wf, record, space, via_automation)
        if wf.record and (record or not wf.makes):
            if record and "/" in record and not hub.is_a(record.split("/")[0], wf.record) and wf.new_record:
                # started on what the record will be about (a person): the run makes its record, then works it
                make = self._new_record_field(wf, record.split("/")[0])
                if make is None:
                    raise Invalid(f"{schema.a_an(wf.record)} is not about {schema.a_an(record.split('/')[0])}; say which one")
                subject, record = record, None
                own = self._own_record_input(wf, inputs or {}, subject)
                if own:  # the start form names one already made (the result the lab filed): the run walks that one
                    record, make = own, None
                    walking = [r for r in self.runs(record=own, status="running") if r["workflow_id"] == wid]
                    if walking:  # the same submission again (the lab sending its result twice): the run walking it
                        self._same_submission(wf, walking[0], inputs or {})
                        return walking[0]
            elif not record or not hub.is_a(record.split("/")[0], wf.record):
                raise Invalid(f"{wf.title} is about {schema.a_an(wf.record)}; say which one")
            at = record or subject
            if not via_automation and (new := hub.runs_instead(hub.record_type(at.split("/")[0]), wid)):
                raise Invalid(f"{wf.title} is not for {schema.a_an(hub._label_of(at.split('/')[0]))}: "
                              f"{hub.workflow(new)[0].title} runs in its place")
            # a run is started only on a record the starter reaches (as ``read_record`` refuses it), and one that is
            # not there is refused the same where it falls under a scope: the call says nothing of which ids exist
            got = hub.records.read(*at.split("/", 1)) if via_automation \
                else hub.reached_record(actor, at, f"start work on this {hub._label_of(at.split('/')[0])}")
            if not got or not via_automation and acting.is_model(actor) and not acting.may_see_ref(hub, actor, at):
                raise Invalid(f"there is no {at}")
            hub.refuse_deleted(got, "worked on")
            if record:
                subject = hub.subject_of(got)
        given = dict(inputs or {})
        if record and wf.new_record:
            rt_rec = hub.record_type(wf.record)
            for name, tmpl in wf.new_record.items():
                m = re.fullmatch(r"\{\{\s*input\.([A-Za-z0-9_-]+)\s*\}\}", str(tmpl))
                f = rt_rec.field(name) if rt_rec else None
                if m and f and given.get(m.group(1)) in (None, ""):
                    val = schema.first(got, f["path"])
                    if val not in (None, ""):
                        given[m.group(1)] = schema.ref_of(val) if f["type"] == "reference" else val
        specs = self.start_inputs(wf, (got if via_automation else hub.redact(actor, got)) if wf.record and record
                                  else None)  # read as the starter may read it
        try:
            values = coerce([{**f, "required": False} for f in specs] if on_create else specs, given)
        except FieldError as exc:
            raise Invalid("the start form has problems", exc.problems) from None
        bad = self._check_references(wf, record or subject, values, None if via_automation else actor)
        if bad:
            raise Invalid("the start form has problems", bad)
        if not via_automation and make is None and (why := self.held_refusal(record, actor)):
            raise Invalid(why)  # its package keeps it as it was: said before the workflow's own words on it
        if wf.start_guard:  # the workflow's own words on why it cannot start: said before anything is written
            self._start_guard(wf, actor, record, subject, values)
        if wf.start_check and (why := hub.start_refusal(wf, actor, record, subject, values)):
            raise Invalid(why)
        run_id = _new_id("run")
        # who the run is about is shown per viewer (Hub.run_title): a title stored with a name in it would reach
        # everyone who can list runs, whether or not they may read the record
        title = wf.title
        pins = {}
        for s in wf.steps:  # a run keeps the block versions that were approved when it started
            if s.block and s.block not in pins:
                try:
                    pins[s.block] = hub.block(s.block)[1]["version"]
                except Exception:  # noqa: BLE001 - reported when the step runs
                    pass
        action_pins = {}
        for s in wfmod.acting(wf):  # and the versions of the actions that are records
            if s.action in (hub.pack.actions if hub.pack else {}):
                # the organization's version of it, where one stands in (``nova/replaced.py``): the row, so that one that cannot be
                # read fails the step, and never runs the module's code in its place
                if ours := hub.db.action_versions.find_one({"action_id": s.action, "status": "active"}):
                    action_pins[s.action] = ours["version"]
            elif s.action not in action_pins and hub.action_is_written(s.action):
                try:
                    action_pins[s.action] = hub.action(actionsmod.id_of(s.action))[1]["version"]
                except Exception:  # noqa: BLE001 - reported when the step runs
                    pass
        action_pins.update(provided.pins(hub, wf))   # and of the organization's versions of the providers its steps name
        skills = {}
        for s in wf.steps:  # and the skill versions, so a skill changed mid-run does not change what agents were told
            b = None
            if s.block:
                try:
                    b = hub.block(s.block, pins.get(s.block))[0]
                except Exception:  # noqa: BLE001
                    b = None
            name = (b.extends if b else None) or s.skill
            if name and name not in skills:
                v = hub.skill_version(name)
                if v is not None:
                    skills[name] = v
        # the record's own type: one under the workflow's has its lifecycle, at the same path
        lc_type = hub.record_type((record or "").split("/")[0] or wf.record) if wf.record else None
        start_state = schema.first(got, lc_type.lifecycle["path"]) if record and lc_type and lc_type.lifecycle else \
            None
        ctx = {"run": {"id": run_id, "record": record, "subject": subject, "started_by": began or actor["id"],
                       "started_by_kind": (hub.db.members.get(str(began or actor["id"])) or {}).get("kind") or "automation",
                       "start_state": start_state, **({"previous": previous} if previous else {}),
                       "workflow": wid, "parent": parent, **({"origin": origin} if origin else {}),
                       **({"before": before} if before else {}), **({"space": space} if space else {}), "blocks": pins, "actions": action_pins, "skills": skills, "now": utcnow(),
                       "today": self.now().date().isoformat(), **({"carried": {"input": came_from}} if came_from else {})},
               "input": values}
        with hub.db:  # checked in the transaction that starts it: two people pressing at once start one
            self._refuse_second_owner_run(wf, record)
            if not via_automation and make is None:
                self._refuse_start_over(wf, record)
                if why := self.where_refusal(wf, record):  # not for this record at all, before "already open for it"
                    raise Invalid(why)
            self._refuse_duplicate(wf, record, values, by_hand=not via_automation and cause is None,
                                   confirmed=allow_duplicate, subject=subject, space=space)
            if make is not None:  # the record is made in the same step: refused, nothing is left behind
                record = self._make_record(wf, row, run_id, make, subject, ctx, cause)
                ctx["run"]["record"] = record
                lc = lc_type.lifecycle if lc_type else None
                ctx["run"]["start_state"] = schema.first(hub.records.read(*record.split("/", 1)), lc["path"]) \
                    if lc else None
            hub.db.runs.insert(_run_doc(id=run_id, n=hub.db.next_seq("runs"), workflow_id=wid, version=row["version"],
                                        title=title,
                                        record=record, subject=subject, ctx=ctx, started_by=began or actor["id"],
                                        **({"space": space, "of": wf.record} if space else {}),
                                        steps={s.id: {"state": "skipped" if record and s.id == wf.makes else "pending"} for s in wf.steps}))
            seq = hub.track.append(actor, "run.started", record or "", run_id=run_id, cause=cause,
                                   data={"workflow": wid, "version": row["version"], "title": title, "input": values,
                                         "parent": parent, **({"origin": origin} if origin else {})})
            hub.db.runs.set(run_id, {"root_event": seq, "item": self._run_item(run_id, wf, title, seq)})
            if getattr(wf, "deadline", None):  # [deadline] within: when the run is to be done by
                hub.db.runs.set(run_id, {"deadline_at": self._deadline_at(wf), "deadline_missed_at": None})
            if at_state:
                self._take_up_at(run_id, wf, at_state, actor, carry, along)
            self.advance(run_id, seq)
        return self.run(run_id)

    def _start_space(self, actor: dict, wf, record: str | None, space: str | None, via_automation: bool) -> str | None:
        """The space a start is set in: of a workflow that starts in each space that uses it and is given no record, the one that is named;
        else none. By hand it is one the starter may make its record in; whichever way it is one that uses the workflow."""
        from .hub import Invalid
        if not wf.in_spaces or record:
            if space:
                raise Invalid(f"{wf.title} is not started in a space")
            return None
        if not space:
            raise Invalid(f"{wf.title} makes its record in a space: say which, or start it from that space's page")
        # (one refusal, whatever holds: it says nothing of a space the starter may not open)
        if not space_starts.used_by(self.hub, wf, space) or not via_automation and not space_starts.may_start_in(self.hub, actor, wf, space):
            raise Invalid(f"{wf.title} is not started there: pick a space that uses it and that you may make "
                          f"{schema.a_an(schema.mid_sentence(self.hub._label_of(wf.record)))} in")
        return space

    def guard_refusal(self, wf, actor: dict, record: str | None) -> str | None:
        """Why a record's page does not offer ``wf`` to ``actor``, or None: a workflow that says ``trigger.offer_by_guard``
        is offered only where its start guard lets this person start it on that record (what the guard refuses, the page
        does not offer)."""
        if not (wf.offer_by_guard and wf.start_guard):
            return None
        from .hub import Invalid
        try:
            self._start_guard(wf, actor, record, None, {})
        except Invalid as refused:
            return str(refused)
        return None

    def start_notes(self, wf, actor: dict, record: str | None = None) -> list[dict]:
        """What the start's form says before it is sent (``trigger.start_note``), as ``[{"words", "links": [(address, words)]}]``. It refuses
        nothing: the start itself is checked by ``start_guard`` and ``start_check``. A guard that is not loaded, or goes wrong, says
        nothing."""
        noted = self.hub.start_check_note(wf, actor, record) if wf.start_note_check else None
        first = [{"words": noted, "links": []}] if noted else []
        guard = self.hub.pack.guards.get(wf.start_note) if self.hub.pack and wf.start_note else None
        if guard is None:
            return first
        ctx = {"run": {"record": record, "subject": None, "started_by": actor.get("id"), "workflow": wf.id},
               "input": {}, "by": {"id": actor.get("id"), "kind": actor.get("kind")}}
        try:
            said = guard({}, ctx, **taken(guard, hub=self.hub)) or []
        except Exception:  # noqa: BLE001 - a note never keeps anybody from the form
            return first
        rows = [x if isinstance(x, dict) else {"words": str(x)} for x in said]
        return first + [{"words": str(x.get("words") or ""), "links": [(str(a), str(w)) for a, w in x.get("links") or ()
                                                              if str(a).startswith("/") and not str(a).startswith("//")]} for x in rows]

    def _start_guard(self, wf, actor: dict, record: str | None, subject: str | None, values: dict) -> None:
        """``trigger.start_guard``: the guard (a pack's or a module's ``GUARDS``) is given the start's inputs and
        ``{run: {record, subject, started_by, workflow}, input, by}`` (and ``hub``, if it takes it); the problems it
        gives (a list of words, as every guard's) refuse the start in its words (``Invalid``; one it raises itself
        refuses it as well). A guard that is not loaded refuses every start: what it
        would have refused is not let through while its code is not running."""
        from .hub import Invalid
        hub = self.hub
        guard = hub.pack.guards.get(wf.start_guard) if hub.pack else None
        if guard is None:
            why = hub.code_not_running("workflow", wf.id) or "the check it needs is not loaded"
            raise Invalid(f"{wf.title} cannot be started now: the code that checks a start is not running ({why})")
        ctx = {"run": {"record": record, "subject": subject, "started_by": actor.get("id"), "workflow": wf.id},
               "input": dict(values), "by": {"id": actor.get("id"), "kind": actor.get("kind")}}
        problems = [str(p) for p in guard(dict(values), ctx, **taken(guard, hub=hub)) or []]
        if problems:
            raise Invalid(problems[0] if len(problems) == 1 else "; ".join(problems), problems)

    def take_hand(self, member: dict, wid: str, ref: str, t: dict, cause) -> None:
        """A record was moved by hand along an edge of its workflow: the work open on it is closed, saying so, and where the edge has
        automations, or the state it leads to has work, a run takes the edge and goes on from there."""
        hub = self.hub
        for r in hub.db.runs.find({"workflow_id": wid, "record": ref, "status": "running"}, fields=["id"]):
            self.stop(member, r["id"], f"moved by hand: {t['label']}", cause)
        wf = hub.workflow(wid)[0]
        e = next((x for x in (wf.shape or {}).get("edges") or [] if x["id"] == t["edge"] and x.get("hand")), None)
        if e is None or not (e["steps"] or any(s.at_state == e["to"] for s in wf.steps)):
            return
        last = hub.db.runs.find_one({"workflow_id": wid, "record": ref}, sort=RUNS_NEWEST, fields=["id"])
        starter = member if member.get("kind") in ("person", "agent", "service") else \
            {"id": f"type:{ref.split('/', 1)[0]}", "kind": "automation", "name": wf.title, "status": "active"}
        self.start(starter, wid, record=ref, cause=cause, via_automation=True, on_create=True,
                   previous=last["id"] if last else None, at_state=e["to"], along=e["id"])

    def _take_up_at(self, run_id: str, wf, state: str, actor: dict, carry: dict | None = None, along: str | None = None) -> None:
        """Start a run in ``state``: the record is there already, so what leads into it (the start edge, the edges
        that land there, the work of the states before it) is not run, and one move into the state is counted as
        made so its work is set going. What lies ahead (the work of the states it can reach, and the edges out of
        them) is the run's as in any other."""
        shape = wf.shape or {}
        edges = {e["id"]: e for e in [shape.get("start") or {}, *(shape.get("edges") or [])] if e.get("id")}
        reach, todo = {state}, [state]  # the states a record in ``state`` can still come to
        while todo:
            here = todo.pop()
            for e in edges.values():
                if e.get("from") == here:
                    for to in e.get("lands") or []:
                        if to not in reach:
                            reach.add(to)
                            todo.append(to)
        run = self.run(run_id)
        mine = {s.id for s in wf.steps if along and s.on_edge == along and not s.at_state}   # the edge taken by hand: its own steps
        for s in wf.steps:
            if s.id not in mine and state_of(wf, s) not in reach:   # the start edge's own steps too
                run["steps"][s.id] = {"state": "skipped"}
        into = [a for s in wf.steps if s.at_state == state for a in s.after if a not in s.follows]
        if along:   # what leads in is this edge: its steps run, and the other ways in are not taken
            taken, arrive = TAKEN.format(edge=along), ARRIVE.format(edge=along)
            run["steps"][taken] = {"state": "done", "by": actor["id"], "moved": True}   # the record was moved: nothing more to move
            run["ctx"][taken] = {"by": actor["id"], "outcome": along}
            gates.mark_asked(run, gates.way_out(wf, along))   # asked of whoever moved it, as they did
            for sid in dict.fromkeys(x for x in into if x != arrive):
                run["steps"][sid] = {"state": "skipped"}
            into = []
        for i, sid in enumerate(dict.fromkeys(into)):
            run["steps"][sid] = {"state": "done", "by": actor["id"], "moved": True} if i == 0 else {"state": "skipped"}
        for sid, (st, out) in (carry or {}).items():  # work of this state the run taken over from had done: not again
            if run["steps"].get(sid, {}).get("state") != "skipped":
                run["steps"][sid] = dict(st)
                if out is not None:
                    run["ctx"][sid] = out
        ref = str(run.get("record") or "")
        rec = self.hub.records.read(*ref.split("/", 1)) if "/" in ref else None
        rt = self.hub.type_at(self.hub.record_type(ref.split("/", 1)[0]), ref) if rec else None
        if rt is not None and (not rt.lifecycle or schema.first(rec, rt.lifecycle["path"]) != state):
            run["at"] = state  # a stop inside a status: the run keeps where it took the record up
            self.hub.db.runs.set(run["id"], {"at": state})
        self._save(run)

    def _own_record_input(self, wf, inputs: dict, subject: str) -> str | None:
        """A record of the workflow's own type that the start form names, about ``subject``: started on the subject
        with it, the run walks that record rather than making another. One about someone else is refused."""
        from .hub import Invalid
        for f in wf.inputs:
            ref = self._ref_of(inputs.get(f["name"]))
            if f["type"] != "reference" or not isinstance(ref, str) or not self.hub.is_a(ref.split("/", 1)[0],
                                                                                          wf.record):
                continue
            rec = self.hub.records.read(*ref.split("/", 1))
            if rec is not None and self.hub.subject_of(rec) == subject:
                return ref
        return None  # none, or one that is missing or about someone else: the start form's checks refuse it

    def _same_submission(self, wf, run: dict, inputs: dict) -> None:
        """Started again on the record a run already walks: the same submission again is that run; one that says
        something else (another value for the same result) is refused out loud, never folded into the open run."""
        from .hub import Invalid
        had = (run.get("ctx") or {}).get("input") or {}
        differ = [f.get("label") or f["name"] for f in wf.inputs
                  if f["type"] != "reference" and inputs.get(f["name"]) not in (None, "")
                  and had.get(f["name"]) not in (None, "") and not _same_value(inputs[f["name"]], had[f["name"]])]
        if differ:
            raise Invalid(f"{run['record']} is already being worked ({run['id']}) with another "
                          f"{', '.join(differ).lower()}: change that record, or start this on a new one")

    def start_on(self, wf) -> list[str]:
        """The record types a person starts ``wf`` on: its record's type, or, for a workflow that makes its record
        (``[new_record]``), what such a record is about (its subject reference's targets); each with the types under
        it that records are made as, less those that have a workflow of their own in its place (``instead_of``). None: about
        nothing, or it makes its record as it starts (``start.makes``)."""
        return [t for t in self._started_on(wf) if not self.hub.runs_instead(self.hub.record_type(t), wf.id)]

    def _started_on(self, wf) -> list[str]:
        if not wf.record or wf.makes:
            return []
        if wf.new_record:
            rt = self.hub.record_type(wf.record)
            f = next((f for f in (rt.fields if rt else []) if f["type"] == "reference" and f.get("rel") == "subject"
                      and "*" not in f["path"]), None)
            if f:
                return list(self.hub.concrete(f["target"]))
        return self.hub.concrete([wf.record])

    def _new_record_field(self, wf, subject_type: str) -> dict | None:
        """The field of the workflow's record type that says what a new one is about, for a ``subject_type``."""
        rt = self.hub.record_type(wf.record)
        if rt is None:
            return None
        return next((f for f in rt.fields if f["type"] == "reference" and f.get("rel") == "subject"
                     and "*" not in f["path"] and (subject_type in self.hub.concrete(f["target"]))), None)

    def _refuse_second_owner_run(self, wf, record: str | None) -> None:
        """A record whose type names this workflow is walked by one run of it at a time: its state is that run's
        position, which two runs would each claim."""
        from .hub import Invalid
        if not record or "/" not in record:
            return
        rt = self.hub.record_type(record.split("/", 1)[0])
        rt = self.hub.type_at(rt, record) if rt is not None else None  # with the workflow it follows
        if rt is None or (rt.workflow or {}).get("id") != wf.id:
            return
        if self.hub.db.runs.find_one({"workflow_id": wf.id, "record": record, "status": "running"}, fields=["id"]):
            raise Invalid(f"{wf.title} is already under way about this {schema.mid_sentence(rt.label)}: its own workflow walks it "
                          f"once at a time")

    def start_over_refusal(self, wf, record: str | None) -> str | None:
        """Why a member may not start ``wf`` about ``record``, when the record's type names it as its own workflow
        and the record is in a locked state, or None. Starting it puts the record in the workflow's first state,
        whatever state it was in: for a locked record (a return that was filed, a document made obsolete) that
        would open to changes what its lock keeps as it was reviewed, by no move its lifecycle has. So it is refused
        unless the type says its workflow walks the record where it is (its ``workflow.when``: a document in force
        that is revised). What the hub starts itself (a record made, sent back, picked up) asks the type the same
        thing before it starts, and is not asked again here. Nor is the workflow the type names now started on a record
        that goes on with the one it was made with: its state is that one's to move."""
        if not record or "/" not in record:
            return None
        rt = self.hub.record_type(record.split("/", 1)[0])
        rt = self.hub.type_at(rt, record) if rt is not None else None  # with the workflow it follows
        follows = (rt.workflow or {}).get("id") if rt is not None else None
        if follows and follows != wf.id and rt.workflow.get("default") == wf.id and not schema.scope_of(rt):
            now = self.hub._active_workflow(follows)
            return (f"this {schema.mid_sentence(rt.label)} follows {now.title if now else follows}, the workflow it was made with: "
                    f"{wf.title} is not started on it")
        if follows != wf.id or not rt.lifecycle:
            return None
        rec = self.hub.records.read(*record.split("/", 1))
        state = schema.first(rec, rt.lifecycle["path"]) if rec else None
        if schema.sealed(rt, state):
            return (f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(state))} is final: no work is started on "
                    f"it, and {wf.title} would change it")
        if state not in rt.lifecycle.get("locked", []) or schema.starts_workflow(rt, rec) == wf.id:
            return None
        return (f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(state))} is not started again: it is kept as "
                f"it is, and {wf.title} would take it back to its first step")

    def _refuse_start_over(self, wf, record: str | None) -> None:
        from .hub import Invalid
        why = self.start_over_refusal(wf, record)
        if why:
            raise Invalid(why)

    def where_context(self, rec: dict) -> dict:
        """What ``trigger.where`` reads: the ``record``; its ``scope`` (the record its type's key is made from, as
        stored; empty when its type has none or it names none); and ``run.today``, the organization's date."""
        rt = self.hub.record_type(rec.get("resourceType") or "")
        scope = {}
        if rt is not None and rt.key_from:
            found = self.hub.owner_scope(rec, None, rt) if rt.owner and rt.key_from["field"] == rt.owner["field"] else None
            if found:   # keyed from its owner: the nearest owner with a code of its own (a child's root, not its direct owner)
                scope = found[1]
            else:
                ref = self.hub.resolve_ref(schema.ref_of(schema.first(rec, rt.key_from["path"])))
                scope = (self.hub.records.read(*ref.split("/", 1)) if ref else None) or {}
        return {"record": person_paths.People(self.hub).reading(rec, rt), "scope": scope, "run": {"today": self.now().date().isoformat()}}

    def held_refusal(self, record: str | None, member: dict | None = None) -> str | None:
        """Why no work is started by hand about ``record``, or None: the package it is below freezes it (one withdrawn)
        while its own state would let it change (a draft), so any work on it would change what the package keeps as it
        was. A record its own lifecycle locks (one released) is only read by work started on it, which goes on (a
        released template filled into a new document); a record whose states are no piece of work (a folder,
        ``RecordType.unstaged``) too. ``member``: whom the words are for (``Hub.package_told``)."""
        hub = self.hub
        if not record or "/" not in record:
            return None
        if hub.deleted_mark(hub.records.read(*record.split("/", 1))):
            return "It was deleted: no work is started on it unless it is restored first"
        if not hub.package_types():
            return None
        rt = hub.record_type_for_reading(record.split("/", 1)[0])
        rec = hub.records.read(*record.split("/", 1)) if rt is not None else None
        rt = hub.type_for(rt, rec) if rec is not None else None
        if rt is None or not rt.stages or rt.unstaged or schema.first(rec, rt.lifecycle["path"]) in rt.lifecycle.get("locked", []):
            return None
        pkg = hub.package_of(rec, rt)
        if pkg is None or pkg.hold != "frozen":
            return None
        if not hub.package_told(pkg, member):
            return f"{hub.short_title(rec)} is kept as it is by {hub.IN_A_PACKAGE}: no work is started on it"
        return (f"{hub.short_title(rec)} is kept as it was when {hub._package_name(pkg, member)} was "
                f"{schema.mid_sentence(pkg.rt.state_label(pkg.state))}: no work is started on it")

    def where_refusal(self, wf, record: str | None) -> str | None:
        """Why ``wf`` is not started by hand about ``record``, or None. A workflow its schedule starts for each
        record of ``trigger.for_each`` where ``trigger.where`` holds is for those records alone: started by hand on
        one of that type, the condition holds for it now (``run.today`` the organization's date), as the schedule would
        ask, or it is not offered there and not started. A workflow with no schedule may say ``trigger.where`` too:
        it is then started by hand only on a record of its own type where that holds (work for a record that is not
        yet final, say)."""
        if not (wf.where and record and "/" in record):
            return None
        rtype, rid = record.split("/", 1)
        scope = wf.for_each or wf.record
        rec = self.hub.records.read(rtype, rid) if scope and self.hub.is_a(rtype, scope) else None
        if rec is None or expr.holds(wf.where, self.where_context(rec)):
            return None
        rt = self.hub.record_type(rtype)
        if wf.where_says and not wf.for_each:
            return wf.where_says[:1].upper() + wf.where_says[1:].rstrip(".") + "."
        if not wf.for_each:
            return f"{wf.title} is not for this {schema.mid_sentence(rt.label)} as it is now"
        return (f"{wf.title} is not for this {schema.mid_sentence(rt.label)} as it is now: it is for the {schema.mid_sentence(rt.plural)} its "
                f"schedule picks, and this one is not one of them")

    def _re_enter(self, run: dict, cause) -> None:
        """A lifecycle that loops back to one of the record's statuses (a document revised after it was approved, a
        request sent back, an action found not effective) is walked one pass per run, so such a run never loops: a
        run that ends with its record moved since it started and back where its type's workflow starts (or in a state
        with work of its own, never in an end: ``_walked_again``) hands the
        record on to a new run of it, of the version in force now, which walks the next pass: from where the workflow
        starts, or, for a record the run itself sent back to a state with work of its own, from that state
        (``_pass_enters_at``), even when it is also the status the start edge's stop is inside. A loop back to a stop
        inside a status (a send-back to a review the record's status has no value for) is no such end: the run goes
        round itself (``_go_round``), and its own move starts nothing new. A run that never moved its record ends for good,
        whatever its version (it cannot start itself over and over): its record is picked up when it is next
        written (``Hub._pick_up``). The new run's ``run.previous`` is this one, so who did what before still
        counts."""
        hub = self.hub
        ref = str(run.get("record") or "")
        if "/" not in ref:
            return
        try:
            rt = hub.record_type(ref.split("/", 1)[0])
            rec = hub.records.read(*ref.split("/", 1))
            if rt is None or rec is None or not self._walked_again(run, rt, rec) \
                    or hub.db.runs.find_one({"workflow_id": run["workflow_id"], "record": ref, "status": "running"}):
                return  # work still open walks it
            with hub.db:
                self.start({"id": f"type:{rt.id}", "kind": "automation", "name": rt.label, "status": "active"},
                           run["workflow_id"], record=ref, inputs=dict((run.get("ctx") or {}).get("input") or {}),
                           cause=cause, via_automation=True, on_create=True, previous=run["id"],
                           at_state=self._pass_enters_at(run, rt, rec))
        except Exception as exc:  # noqa: BLE001 - the run that ended stays ended; the hand-on is noted
            hub.track.append(self.automation_actor(run), "trigger.failed", ref, run_id=run["id"], cause=cause,
                             data={"workflow": run["workflow_id"], "error": f"walking the next pass: {exc}"})

    def takes_up_in(self, wf, rt) -> tuple[set[str], set[str]] | None:
        """The states of ``rt`` that a run of ``wf`` takes a record up in, as ``(starts, work)``: the ones its start edge
        leads to (the state it goes to, and the status that stop is inside, when the record's status field has no value
        for it), and the ones with work of their own in the workflow. A record anywhere else is one the workflow does not
        walk: a state it ends in, or one it never mentions. None for a workflow not written as states, or a type with no
        state field: it has no such states to ask."""
        from .states import status_inside
        shape = wf.shape or {}
        if not rt.lifecycle or not shape.get("states"):
            return None
        start = (shape.get("start") or {}).get("to")
        starts = {x for x in (start, status_inside(shape, start, rt.states(), rt.lifecycle.get("initial")) if start else None)
                  if x}
        return starts, {s.at_state for s in wf.steps if s.at_state}

    def _pass_enters_at(self, run: dict, rt, rec: dict) -> str | None:
        """The state the next pass takes its record up in, when that is not where the workflow starts: a record sent
        back to one of its states with work of its own (a request returned to its manager's review, a document sent
        back to review after it was released, an automation's ``on_fail`` naming the state it was moving from) is walked
        on from that state with its work, so the person picked for it holds it, not sent back to the start edge's
        state. The pass that ends where the workflow starts is walked from its start edge as ever. None for a record
        back at the start, or in a state with no work of its own.

        A state with work of its own that is also a status the start edge's stop is inside (a draft the start edge's
        steps fill before a person finishes it) is where the workflow starts, too, so a record there is walked from
        its start edge: unless the run ended the pass itself, by its own move back along a loop edge into that state
        (``_goes_round``: a send-back, a return), which the run's steps tell (a step done, ``moved``, on such an
        edge, landing on the record's state now). That is a pass handed back to the work of the state, with the
        note that came with the move, and not a record that begins again; so the next pass takes it up there, and the
        start edge's steps (what fills the draft) are not run again. The start edge's own state, and a record the
        run did not move there (put back by hand, or by another run), start at the start edge."""
        wf, _ = self.hub.workflow(run["workflow_id"])  # the version the new run is of: the one in force
        takes = self.takes_up_in(wf, rt)
        if takes is None:
            return None
        state = schema.first(rec, rt.lifecycle["path"])
        if not state or state not in takes[1]:
            return None
        if state not in takes[0]:
            return state
        start = (wf.shape.get("start") or {}).get("to")
        steps = run.get("steps") or {}
        looped = any(s.state == state and (steps.get(s.id) or {}).get("state") == "done"
                     and (steps.get(s.id) or {}).get("moved") is True and self._goes_round(wf, s) for s in wf.steps)
        return state if looped and state != start else None

    def _walked_again(self, run: dict, rt, rec: dict) -> bool:
        """Whether the record a run of its type's own workflow ended on is walked on by another run of it
        (``_re_enter``): it moved during the run and is back in a state the workflow takes it up in (``takes_up_in``:
        where its start edge leads, or a state with work of its own). A record the run ended in a state with no work
        (an end its type does not list as final) is where it stays."""
        hub = self.hub
        wid = run["workflow_id"]
        rt = hub.type_for(rt, rec)  # the workflow the record follows now
        if schema.starts_workflow(rt, rec) != wid or hub.record_workflow(rt) != wid:
            return False
        takes = self.takes_up_in(hub.workflow(wid)[0], rt)
        if takes is not None and schema.first(rec, rt.lifecycle["path"]) not in takes[0] | takes[1]:
            return False
        return bool(hub.db.events.find_one({"action": "record.transitioned", "subject": run.get("record"),
                                            "seq": {"$gt": run.get("root_event") or 0}}, fields=["seq"]))

    def _yet_to_begin(self, rt, rec: dict, ref: str) -> bool:
        """Whether the record's own workflow has still to walk it for the first time (``rt``: with the workflow it follows). What else
        listens for a new record hears of it before its own workflow starts, and may end at once: that leaves no record behind."""
        wid = schema.starts_workflow(rt, rec)
        return wid is not None and self.hub.record_workflow(rt) == wid \
            and not self.hub.db.runs.find_one({"workflow_id": wid, "record": ref}, fields=["id"])

    @staticmethod
    def _goes_round(wf, step) -> bool:
        """Whether the move ``step`` makes goes back round a loop of its workflow (``states._loops``: the edge's
        ``ends_pass``)."""
        if not step.state or not step.on_edge:
            return False
        shape = wf.shape or {}
        edge = next((e for e in [shape.get("start") or {}, *(shape.get("edges") or [])]
                     if e.get("id") == step.on_edge), None)
        return bool(edge) and step.state in (edge.get("ends_pass") or [])

    def _go_round(self, run: dict, wf, cause) -> bool:
        """A run that moved its record back round a loop of its own to a stop inside an earlier status (a document
        sent back from approval to its review, an automation's ``on_fail`` back to the decision it follows)
        goes back round itself: the work of that stop, of every state the record can come to from there, and of the
        edges out of them is set to be done again (pending), and the run goes on from the stop as it went on from it
        the first time. However many loops the workflow has, only the work of the stop starts now (``came``). The work of a later state
        starts once the record arrives there again: a way in it took before it went back is not one it takes now (``spent``).
        Nothing before the stop runs again (the start edge's automations, the work of the states before
        it), and no new run is started: the move was the run's own, along its own edge. That is the distinction with a
        loop back to one of the record's statuses, which ends the pass (``_re_enter``): there the record's own status
        says it starts again, and a new run walks it, so such a run never loops. Back from a stop inside a status to that status is no
        such change, so the run goes round to it as to a stop (``within``, on the move's step). Work still open there (another
        person's task beside, a wait) goes on as it is. The run keeps each time round (``run.laps``: the event it
        ended at, the stop, its steps as they were and the output of each step set going again), so its history tells
        each. True when it went round."""
        at, ref = run.get("at"), str(run.get("record") or "")
        if "/" not in ref:
            return False
        back = next((s for s in wf.steps if (s.state == at if at is not None else run["steps"][s.id].get("within")) and run["steps"][s.id]["state"] == "done"
                     and run["steps"][s.id].get("moved") is True and self._goes_round(wf, s)), None)
        hub = self.hub
        rt = hub.type_at(hub.record_type(ref.split("/", 1)[0]), ref) if back is not None else None
        if rt is None or (at is not None and rt.lifecycle and at in rt.states()):
            return False  # no move back round, or one back to another status: that ends the pass (``_re_enter``)
        to = back.state
        shape = wf.shape or {}
        edges = {e["id"]: e for e in [shape.get("start") or {}, *(shape.get("edges") or [])] if e.get("id")}
        reach, todo = {to}, [to]  # the states a record at the stop can come to again
        while todo:
            here = todo.pop()
            for e in edges.values():
                if e.get("from") == here:
                    for x in e.get("lands") or []:
                        if x not in reach:
                            reach.add(x)
                            todo.append(x)
        again = [s for s in wf.steps if state_of(wf, s) in reach]
        # the moves that led into the stop before stay as they were made (its history tells them); its work starts because the
        # record is there now (``came``), whichever way it came
        into = {a for s in wf.steps if s.at_state == to for a in s.after if a not in s.follows}
        head = hub.track.head()
        lap = {"seq": head["seq"] if head else 0, "at": utcnow(), "to": to, "steps": copy.deepcopy(run["steps"]),
               "ctx": {}, "reset": []}
        for s in again:
            if s.id in into or not _finished(run["steps"][s.id]):
                continue  # pending already, or still open: it goes on as it is
            lap["reset"].append(s.id)
            if s.id in run["ctx"]:
                lap["ctx"][s.id] = copy.deepcopy(run["ctx"][s.id])  # kept in ctx: the answer before, until it is answered again
            run["steps"][s.id] = {"state": "pending"}
        for s in again:
            st = run["steps"][s.id]
            if s.at_state and st["state"] == "pending":
                st.pop("spent", None), st.pop("came", None)
                if s.at_state == to:
                    st["came"] = True
                elif spent := [a for a in s.after if run["steps"][a]["state"] == "done"]:
                    st["spent"] = spent
        run["laps"] = [*(run.get("laps") or []), lap]
        hub.db.runs.set(run["id"], {"laps": run["laps"]})
        if run.get("picks"):  # a pick held from an earlier pass is not this one's: whoever sent it back chooses again
            again_keys = {f"{run['workflow_id']}/{s.id}" for s in again}
            run["picks"] = {k: v for k, v in run["picks"].items() if k not in again_keys}
            hub.db.runs.set(run["id"], {"picks": run["picks"]})
        self._save(run)  # the picks the move that sent it back made are kept (``_picks``), for the work it sets going
        return True

    def _with_left(self, run_id: str, wf, step, output: dict) -> dict:
        """``output``, with what is left of the work whose sub-task this step keeps (``save``)."""
        listed = wf.step(step.answers) if step.answers and wf.step(step.answers).subtasks else None
        return {**output, "left": self._left(self.run(run_id), listed)} if listed else output

    def _left(self, run: dict, step) -> list[str]:
        """What is left of work done as sub-tasks (``subtasks``), as its provider lists it now: the title of each, in the order they are
        done. One provider's answer for everyone, so it is read for no one in particular."""
        name = step.subtasks.split(":", 1)[1]
        fn = CORE_PROVIDERS.get(name) or (self.hub.pack.providers.get(name) if self.hub.pack else None)
        if fn is None:
            raise ValueError(f"there is no provider {name!r}, which lists what is left of {step.title!r}")
        got = fn(self, run, step, None)
        if not isinstance(got, list) or not all(isinstance(x, str) and x.strip() for x in got):
            raise ValueError(f"{name}, which lists what is left of {step.title!r}, gave no list of titles")
        return [" ".join(x.split())[:200] for x in got]

    def subtasks(self, run: dict, step) -> list[dict]:
        """The sub-tasks of a piece of work in the stay its record is in, in order: ``{"title", "state", "by", "item", "error"}``. ``state``
        is ``planned`` (listed, or open and not taken yet), ``in-progress`` (someone has it, or its answer is being saved), ``done``
        (saved) or ``failed`` (its answer could not be saved: ``error`` says why; a policy owner tries it again). Empty when nothing was
        left to do, and for work that has none."""
        st = (run.get("steps") or {}).get(step.id) or {}
        if not step.subtasks or not (st.get("about") or st.get("over")):
            return []
        out = [{"title": o["title"], "state": "done", "by": o.get("by"), "item": o.get("item"), "error": None} for o in st.get("over") or []]
        if st.get("about"):
            saves = next((s.id for s in self.hub.workflow_of(run)[0].steps if s.answers == step.id), None)
            saved = (run["steps"].get(saves) or {})
            item = self.hub.db.items.get(st["item"]) if st.get("item") else None
            taken = bool(item and (item.get("claimed_by") or item["status"] == "held"
                                   or any(h.get("taken_at") for h in item.get("history") or [])))
            state = ("failed" if saved.get("state") == "failed" else "done" if saved.get("state") == "done"
                     else "in-progress" if st.get("state") == "done" or taken else "planned")
            out.append({"title": st["about"], "state": state, "by": st.get("by") or (item or {}).get("claimed_by"), "item": st.get("item"),
                        "error": saved.get("error") if state == "failed" else None})
        return out + [{"title": t, "state": "planned", "by": None, "item": None, "error": None} for t in st.get("planned") or []]

    def _next_subtask(self, run: dict, wf) -> bool:
        """The answer to a sub-task was saved and something is left of the work: the next one is opened, a visit of its own with its
        own conversation and budgets, in the same state. No edge is taken and the record does not move, so nothing else of the run is
        touched: other work of the state goes on as it is. The run keeps each sub-task done as it keeps a time round (``run.laps``), so
        its history tells each. A person who does the work keeps it. True when one was opened."""
        save = next((s for s in wf.steps if s.answers and run["steps"][s.id]["state"] == "done"
                     and (run["ctx"].get(s.id) or {}).get("left")), None)
        if save is None:
            return False
        task, head = wf.step(save.answers), self.hub.track.head()
        given, again = run["ctx"].get(task.id) or {}, [task.id, save.id]
        was = run["steps"][task.id]
        over = [*(was.get("over") or []), {"title": was.get("about") or task.title, "item": was.get("item"), "by": was.get("by")}]
        then = {**copy.deepcopy(run["steps"]), task.id: {k: v for k, v in was.items() if k not in ("over", "planned")}}   # the lists stay on the run once
        laps = [*(run.get("laps") or []), {
            "seq": head["seq"] if head else 0, "at": utcnow(), "to": task.at_state, "answer": task.id, "reset": again,
            "steps": then, "ctx": {sid: copy.deepcopy(run["ctx"][sid]) for sid in again if sid in run["ctx"]}}]
        self.hub.db.runs.set(run["id"], {"laps": laps})
        # ``came``: the record is in the state, whichever way it came there, so its work goes on
        run["steps"][task.id], run["steps"][save.id] = {"state": "pending", "over": over, "came": True}, {"state": "pending"}
        if given.get("by_kind") == "person" and not task.assign_to:
            run["picks"] = {**(run.get("picks") or {}), f"{run['workflow_id']}/{task.id}": given["by"]}
            self.hub.db.runs.set(run["id"], {"picks": run["picks"]})
        self._save(run)
        return True

    def stop(self, actor: dict, run_id: str, why: str, cause: int | None) -> None:
        """Stop a record's own run because its record was moved out of its hands (entered in error, cancelled): its
        open items are cancelled and ``run.stopped`` goes on the track, caused by the move. Nothing is abandoned: the
        move already says where the record is."""
        run = self.run(run_id)
        if run["status"] != "running":
            return
        run["status"] = "cancelled"
        self._save(run)
        self.hub.db.items.update({"run_id": run_id, "status": {"$in": ["open", "claimed", "held", "waiting"]}},
                                 {"$set": {"status": "cancelled", "updated_at": utcnow()}}, many=True)
        self.hub.track.append(actor, "run.stopped", run["record"] or "", run_id=run_id, cause=cause,
                              data={"reason": why})
        self.close_overdue_notices(actor, cause, run_id=run_id)

    def follow_let_through(self, actor: dict, run_id: str, new_state: str, cause: int | None,
                           companion: bool = False) -> bool:
        """The run's record was moved to ``new_state`` by a person or another run, through a state its open step
        lists in ``moves``. A task (with nothing it must ask) whose own ``state`` is where the record went is done
        by that move, by whoever made it: an author who sends a revision for review on its page has done the step
        that asked them to. A task or decision whose ``when`` no longer holds of the record as it is now is
        withdrawn (``step.withdrawn``): a purchaser's order for an item a person cleared or discontinued is nobody's
        work, and the steps after it go on as if it were not needed. ``companion``: the run is not the record's own
        (one the clock started about it, which never moves it): its states are its own stops, not the record's, so
        no move does its work; only what no longer holds is withdrawn (a review of a document made obsolete). True when
        it changed a step."""
        hub = self.hub
        run = self.run(run_id)
        if run["status"] != "running":
            return False
        wf, _ = hub.workflow_of(run)
        live = self._live_ctx(run)
        changed = []
        for s in wf.steps:
            st = run["steps"].get(s.id) or {}
            if st.get("state") != "active" or s.kind not in ("task", "gate") or s.for_each:
                continue
            if not companion and s.kind == "task" and s.state == new_state:
                how, done = "moved", {"state": "done", "item": st.get("item"), "by": actor["id"], "moved": True}
                said = self._moved_answer(s, run, live, actor)  # what the move's dialog asked of the step, checked
                run["ctx"][s.id] = {**said, "by": actor["id"], "by_kind": actor.get("kind"),
                                    "by_name": actor.get("name") or actor["id"], "moved_to": new_state}
            elif s.when and not expr.holds(s.when, live):
                how, done = "withdrawn", {"state": "skipped", "item": st.get("item"), "withdrawn": True}
                run["ctx"][s.id] = {"withdrawn": True, "moved_to": new_state, "moved_by": actor["id"]}
            else:
                continue
            run["steps"][s.id] = done
            changed.append((s, how, st.get("item")))
        if not changed:
            return False
        self._save(run)
        for s, how, item_id in changed:
            if item_id:
                walks = item_id == run.get("item")
                hub.db.items.set(item_id, {"status": "waiting" if walks else ("done" if how == "moved" else "cancelled"),
                                           "claimed_by": actor["id"] if how == "moved" else None,
                                           "updated_at": utcnow()})
                self._hist_update(item_id, s.id, done_at=utcnow(), by=actor["id"] if how == "moved" else None,
                                  outcome="done" if how == "moved" else "withdrawn")
            hub.track.append(actor, "step.done" if how == "moved" else "step.withdrawn", f"step:{s.id}",
                             run_id=run_id, cause=cause, data={"step": s.id, "moved_to": new_state,
                                                               **({"when": s.when} if how == "withdrawn" else {})})
        self.close_hand_notices(actor, cause, run_id=run_id)  # the work it gave is done, or no longer needed
        return True

    def _moved_answer(self, step, run: dict, live: dict, actor: dict) -> dict:
        """What the move by hand's dialog answered of the task the move does, checked as ``complete`` checks an answer:
        each of the step's own fields by its type, its choices, and what it requires, and a person picked in it by whom
        it may name (``_pick_problems``). Only the step's own fields are taken, never ``outcome``. Refused in words
        (Invalid) before the move is made when a required field is empty or a value is not one the field takes."""
        from .hub import Invalid
        fields = [f for f in self.fields_for(step, run, actor) if f["name"] != "outcome"]
        names = {f["name"] for f in fields}
        given = {k: v for k, v in self.answer_for(run).items() if k in names}
        try:
            values = coerce(fields, given, self._choice_ctx(fields, live, run))
        except FieldError as exc:
            raise Invalid(f"{step.title}: " + "; ".join(exc.problems), exc.problems) from None
        picked = self._pick_problems(fields, values)
        if picked:
            raise Invalid(f"{step.title}: " + "; ".join(picked), picked)
        return {k: v for k, v in values.items() if v not in (None, "", [], {})}

    def _make_record(self, wf, row, run_id: str, subject_field: dict, subject: str, ctx: dict, cause) -> str:
        """The record a run started on its subject makes: the workflow's ``[new_record]`` fields (placeholders over
        ``run`` and ``input``), about the subject. Written by the workflow (its own run), never started again by it."""
        hub = self.hub
        rt = hub.record_type(wf.record)
        if why := agent_writes.kept_apart(hub, {"data": dict(wf.new_record)}, {}, wf.record,
                                          lambda words: limited_values.of(self, {"ctx": ctx, "record": None}, wf, words)):
            from .hub import Invalid
            raise Invalid(why)
        values = self._render(dict(wf.new_record), {"run": ctx["run"], "input": ctx["input"]})
        rec = self._by_field_names(rt, [(subject_field["name"], subject), *values.items()], "new_record")
        actor = self.automation_actor({"workflow_id": wf.id, "version": row["version"], "title": wf.title})
        given = specifications.workflow_of(hub, rt, {"resourceType": rt.id, **rec})
        if given not in (None, wf.id) and wf.id in hub.own_workflows(rt):   # it would walk a record that follows another
            from .hub import Invalid
            what = schema.a_an(schema.mid_sentence(rt.label))
            raise Invalid(f"{what[:1].upper()}{what[1:]} there follows {hub.workflow(given)[0].title}, not {wf.title}: start that one instead")
        made = hub.create_record(actor, wf.record, rec, cause=cause, run_id=run_id, start_workflow=False,
                                 sent_about=portal.sent_about(hub, {"started_by": ctx["run"]["started_by"], "subject": subject}))
        return f"{wf.record}/{made['id']}"

    def _by_field_names(self, rt, pairs, what: str) -> dict:
        """A record of ``rt`` from (field name, value) pairs, each written where its field keeps it. An empty value is
        left out; so is a member that is not one (a run, not a person) and a number given words ("<0.1")."""
        rec: dict = {}
        for name, val in pairs:
            if val in (None, "", [], {}):
                continue
            f = rt.field(name)
            if f is None:
                raise ValueError(f"{what}: {rt.label} has no field {name!r}")
            if f["type"] == "member" and isinstance(val, str) and not self.hub.db.members.get(val):
                continue  # started by another workflow, not a person: no one to name (its cause says which run)
            if f["type"] == "reference" and isinstance(val, str):
                val = {"reference": val}
            if f["type"] == "number" and isinstance(val, str):  # a placeholder fills in words: "6.6" is 6.6
                try:
                    val = float(val)
                    val = int(val) if val.is_integer() else val
                except ValueError:
                    continue  # not a number: left out, never a step refused (other fields keep the words)
            if f["type"] == "decimal" and not isinstance(val, bool):  # "1,234.5" or 12.345: exact, at its places
                try:
                    val = decimals.to_decimal(val, f["scale"])
                except ValueError:
                    continue
            rec = schema.place(rec, f, val)
        return rec

    # ------------------------------------------------------------------ sub-records: a record's step makes another
    def make_child_record(self, run: dict, params: dict, actor: dict, step=None) -> dict:
        """``record.child``: a step makes a record of another type (``type``; ``data`` by its field names) about the
        same subject as the run's record and linked to it (its parent: the new record's one reference to the
        parent's type, or the field ``link`` names). The new type's own workflow starts on it in the same
        transaction, as a run whose parent is this run and whose cause is the record made, with ``input`` as its
        start form; it walks its own lifecycle. A step that should wait for it waits on its reference (a wait with
        ``for_each`` and ``until = "each_closed"``); one that should not, does not."""
        hub = self.hub
        rtype = params.get("type")
        rt = hub.record_type(rtype) if rtype else None
        if rt is None:
            raise ValueError(f"record.child: there is no record type {rtype!r}")
        parent = str(run.get("record") or "")
        subject = str(run.get("subject") or "") or parent
        if "/" not in parent:
            raise ValueError("record.child: the run has no record to be the parent")
        sub_f = self._subject_field(rt, subject.split("/", 1)[0])
        link_f = self._parent_field(rt, parent.split("/", 1)[0], params.get("link"))
        if sub_f is None or link_f is None:
            raise ValueError(f"record.child: {schema.a_an(schema.mid_sentence(rt.label))} has no field for "
                             f"{'its subject' if sub_f is None else 'the record it comes from'}")
        data = params.get("data") or {}
        if not isinstance(data, dict):
            raise ValueError("record.child: data is a table of field = value")
        named = {f["path"]: f["name"] for f in rt.fields if "*" not in f["path"]}   # a field may be named by its path, as the
        data = {k if rt.field(k) else named.get(k, k): v                            # editor does (a whole list before a part of it)
                for k, v in sorted(data.items(), key=lambda kv: kv[0].count("."))}
        pairs = [(sub_f["name"], subject), (link_f["name"], parent)]
        rec = self._by_field_names(rt, pairs + [(k, v) for k, v in data.items()
                                                if k not in (sub_f["name"], link_f["name"])], "record.child")
        made = hub.create_record(actor, rt.id, rec, run_id=run["id"], start_workflow=False, sent_about=portal.sent_about(hub, run))
        ref = f"{rt.id}/{made['id']}"
        ev = hub.db.events.find_one({"action": "record.created", "subject": ref}, sort="seq")
        # the parent's own history says what was made from it (with or without a workflow of its own)
        seq = hub.track.append(actor, "record.child", parent, run_id=run["id"], cause=ev["seq"] if ev else None,
                               data={"child": ref, "type": rt.id})
        child = self._start_child_run(rt, ref, run, params.get("input") or {}, seq, origin=_origin(step),
                                      came_from=self.inputs_came_from(run, step))
        return {"id": made["id"], "reference": ref, **({"run_id": child["id"]} if child else {})}

    def _start_child_run(self, rt, ref: str, parent_run: dict, inputs: dict, cause,
                         origin: dict | None = None, came_from: dict | None = None) -> dict | None:
        """The sub-record's own workflow (its type's), started on it as a child run of ``parent_run``."""
        rec = self.hub.records.read(*ref.split("/", 1))
        rt = self.hub.type_for(rt, rec)  # with the workflow it follows
        wid = schema.starts_workflow(rt, rec) if rec else None
        if not wid:
            return None
        starter = {"id": f"type:{rt.id}", "kind": "automation", "name": rt.label, "status": "active"}
        return self.start(starter, wid, record=ref, inputs=inputs, cause=cause, via_automation=True,
                          on_create=True, parent=parent_run["id"], origin=origin, came_from=came_from)

    def _subject_field(self, rt, subject_type: str) -> dict | None:
        return next((f for f in rt.fields if f["type"] == "reference" and f.get("rel") == "subject"
                     and "*" not in f["path"] and subject_type in self.hub.concrete(f["target"])), None)

    def _parent_field(self, rt, parent_type: str, name: str | None) -> dict | None:
        """The field of ``rt`` that links a sub-record to its parent: the one named, else its one reference to the
        parent's type (not its subject)."""
        if name:
            f = rt.field(name)
            return f if f and f["type"] == "reference" else None
        found = [f for f in rt.fields if f["type"] == "reference" and f.get("rel") != "subject"
                 and parent_type in self.hub.concrete(f["target"])]
        return found[0] if len(found) == 1 else None

    def children_of(self, ref: str) -> list[dict]:
        """The sub-records made for a record (``record.child``), oldest first, as ``{ref, run}``: each with the run
        of its own workflow walking it (None for a type with no workflow), read from the parent's history."""
        out = []
        for ev in self.hub.db.events.find({"action": "record.child", "subject": {"$in": self.hub.refs_of(ref)}}, sort="seq"):
            child = str((ev.get("data") or {}).get("child") or "")
            if "/" not in child:
                continue
            run = self.hub.db.runs.find_one({"record": child, "ctx.run.parent": ev.get("run_id")}) \
                if ev.get("run_id") else None
            out.append({"ref": child, "run": run})
        return out

    def parent_record(self, ref: str) -> str | None:
        """The record a sub-record was made for (``record.child``), or None."""
        ev = self.hub.db.events.find_one({"action": "record.child", "data.child": ref}, sort="seq")
        return ev["subject"] if ev else None

    def parent_of(self, run: dict) -> str | None:
        """The record a sub-record's run was made for: the record of its parent run, when that is not its subject."""
        pid = ((run.get("ctx") or {}).get("run") or {}).get("parent")
        prow = self.hub.db.runs.get(pid) if pid else None
        ref = str((prow or {}).get("record") or "")
        return ref if "/" in ref and ref not in (run.get("record"), run.get("subject")) else None

    def started_by(self, run: dict) -> dict | None:
        """The record whose move started this run, and that move's edge label: ``{ref, label}`` from the run's
        ``parent`` and ``origin``. A run started before origins were kept (or by a step on no edge) has the record
        only (``label`` None). None for a run no other record's work started."""
        rc = (run.get("ctx") or {}).get("run") or {}
        pid = rc.get("parent")
        prow = self.hub.db.runs.get(pid) if pid else None
        ref = str((prow or {}).get("record") or "")
        if "/" not in ref or ref == run.get("record"):
            return None
        label = None
        edge = (rc.get("origin") or {}).get("edge")
        if edge:
            try:
                shape = self.hub.workflow_of(prow)[0].shape
            except Exception:  # noqa: BLE001 - a workflow that cannot be read names no edge
                shape = {}
            label = next((e.get("label") for e in [shape.get("start"), *(shape.get("edges") or [])]
                          if e and e.get("id") == edge), None)
        return {"ref": ref, "label": label}

    def _move_record(self, run: dict, step, actor: dict, cause) -> bool:
        """``state`` on a step: the run's record moves to that lifecycle state as the step is done, through the
        record's own transitions (their rules, events and audit), by the workflow. True when it went back round a loop from a stop
        inside the status the record has to that status: no status changes, so the run goes round itself (``_go_round``: ``within``)."""
        hub = self.hub
        ref = run.get("record") or ""
        along = self._ask_edge(run, hub.workflow_of(run)[0], step)   # refused: it raises, in words
        rt = hub.type_at(hub.record_type(ref.split("/", 1)[0]), ref) if "/" in ref else None  # as the record has it
        if rt is not None and step.on_edge and (not rt.lifecycle or step.state not in rt.states()):
            # written as states and edges, a stop the record's state field has no value for (or a record with no
            # state field): the run keeps where it is, and the record stays as it is; but back round a loop to a stop
            # inside an earlier status (``_go_round``), the record goes back to that status (out of review, a draft
            # again) by this move, so the move is the edge's in the record's own history too
            # ``came``: where it was before (the stop it left, else the record's status), as its strip says it came from
            came = run.get("at")
            if came is None and rt.lifecycle:
                was = hub.records.read(*ref.split("/", 1))
                came = schema.first(was, rt.lifecycle["path"]) if was is not None else None
            found = agent_writes.mark_of(hub.records.read(*ref.split("/", 1)))
            if found and rt.is_marked(step.state, "in_force"):
                raise ValueError("it was written by an agent and nobody has read it yet: only a person puts it into force")
            run["at"], run["came"] = step.state, came
            hub.db.runs.set(run["id"], {"at": step.state, "came": came})
            wf = hub.workflow_of(run)[0]
            if rt.lifecycle and self._goes_round(wf, step):
                from .states import status_inside
                rec = hub.records.read(*ref.split("/", 1))
                to = status_inside(wf.shape or {}, step.state, rt.states(), rt.lifecycle.get("initial"))
                if rec is not None and to and schema.first(rec, rt.lifecycle["path"]) != to:
                    by = next((run["steps"][s]["by"] for s in reversed(step.needs or [])
                               if (run["steps"].get(s) or {}).get("by")), None)  # who decided to send it back
                    doer = hub.db.members.get(by) if isinstance(by, str) else None
                    before, self._doing = self._doing, ((doer, ref) if doer else None)
                    try:
                        hub.update_record(actor, ref, schema.put(rec, rt.lifecycle["path"], to), cause=cause,
                                          run_id=run["id"], _along=along)
                    finally:
                        self._doing = before
            return False
        if rt is None or not rt.lifecycle:
            raise ValueError(f"state: the run's record ({ref or 'none'}) has no lifecycle to move through")
        rec = hub.records.read(*ref.split("/", 1))
        if rec is None:
            raise ValueError(f"state: there is no {ref}")
        now = schema.first(rec, rt.lifecycle["path"])
        task, asked = self._asked_for(run, step)
        # (what an agent that read outside words asked for is looked at below: the record waits for a person)
        if asked and (asked.get("sha") or not self._outside_work_behind(run, step)):
            self._make_asked_move(run, task, asked, ref, rec, cause, along)
            now = step.state
        if now != step.state and self._outside_work_behind(run, step):
            # what an agent wrote from outside words is a draft until a person decides on it: its work moves the record
            # nowhere and copies none of its answer into it (``asks``), whatever the workflow says. The run goes on to
            # where the person decides, as for a stop the record has no value for; their own step moves the record
            run["at"], run["came"] = step.state, run.get("at") or now
            hub.db.runs.set(run["id"], {"at": step.state, "came": run["came"]})
            hub.track.append(actor, "step.not_moved", f"step:{step.id}", run_id=run["id"], cause=cause,
                             data={"step": step.id, "state": step.state, "record": ref, "was": now,
                                   "why": "an agent that reads outside words did the work: the record waits for a person"})
            return False
        if now != step.state:
            moved = schema.put(rec, rt.lifecycle["path"], step.state)
            t = rt.transition(now, step.state)
            # a person's step with a state is that move: what its form answered goes in as the fields the move asks
            answered = step if step.kind == "task" else self._held_task(run, step)
            got = run["ctx"].get(answered.id) if answered and isinstance(run["ctx"].get(answered.id), dict) else {}
            names = {f["name"] for f in self.fields_for(answered, run, actor)} if got else set()
            for n in self._own_asks(t):
                f = rt.field(n)
                if f and n in names and got.get(n) not in (None, ""):
                    moved = schema.put(moved, f["path"], got[n])
            if self._retrying and self._retrying[:2] == (run["id"], step.id):
                for path, v in self._retrying[2].items():  # what a policy owner typed at a retry: in the move's own write
                    moved = schema.put(moved, path, v)
            by = (run["steps"].get(step.id) or {}).get("by")  # whoever did the step made the move: its stamp names them
            if step.kind == "automation" and step.on_edge:  # an edge's own move: whoever did the work it follows
                by = next((run["steps"][s]["by"] for s in reversed(step.needs or [])
                           if (run["steps"].get(s) or {}).get("by")), by)
            mover = hub.db.members.get(by) if isinstance(by, str) and t and t.get("stamp") else None
            doer = hub.db.members.get(by) if isinstance(by, str) else None  # the one whose work this move follows
            before, self._doing = self._doing, ((doer, ref) if doer else None)
            try:
                hub.update_record(actor, ref, moved, cause=cause, run_id=run["id"], _mover=mover, _along=along,
                                  comment=self._saying.pop(run["id"], None))
            finally:
                self._doing = before
        within = now == step.state and run.get("at") is not None and self._goes_round(hub.workflow_of(run)[0], step)
        if step.on_edge and run.get("at") is not None:
            # the record is where the step puts it, a state of its own: the run keeps no stop of its own any more. ``at``
            # says where the run is only while the record's state field does not (a stop only the run keeps), so it is
            # cleared here, or it keeps saying the stop the run left
            run["at"] = run["came"] = None
            hub.db.runs.set(run["id"], {"at": None, "came": None})
        return within

    def _held_task(self, run: dict, step):
        """The task whose move ``step`` makes along a way once the way's automations have run (``Step.held``), else None."""
        from .states import ARRIVE
        if step.kind != "automation" or not step.on_edge or step.id != ARRIVE.format(edge=step.on_edge):
            return None
        wf = self.hub.workflow_of(run)[0]
        return next((s for s in map(wf.step, step.needs or []) if s.held), None)

    def _asked_for(self, run: dict, step):
        """``(task, the move asked for)`` when ``step`` is the move along a way whose task was done by asking for it (by hand,
        signed or not) before the way's automations ran (``Hub._hold_move``), else ``(None, None)``."""
        task = self._held_task(run, step)
        asked = task and (run["steps"].get(task.id) or {}).get("held_move")
        return (task.id, asked) if asked else (None, None)

    def _as_asked_now(self, asked: dict, ref: str, rec: dict) -> dict:
        """``rec`` with what the mover's dialog gave: what the move would write."""
        for path, value in asked["write"]:
            rec = schema.put(rec, path, value)
        return rec

    def _others_wrote(self, run_id: str, asked: dict, ref: str) -> list[dict]:
        """The versions written since the move was asked for by anything but its own run, the first first."""
        rtype, _, rid = ref.partition("/")
        found = self.hub.db.record_versions.find({"type": rtype, "id": rid, "version": {"$gte": asked["version"]}})
        return sorted((v for v in found if v.get("run_id") != run_id), key=lambda v: v["version"])

    def _says_what_was_asked(self, run_id: str, asked: dict, ref: str, rec: dict) -> bool:
        """Whether the record, moved now, is still what the move was asked for. Signed: it says what was signed, all a
        signature covers (``Hub._record_digest``: not its state, its notes, its rank or ``meta``), whoever changed what,
        apart from what the signer's own dialog wrote. Else: nobody but the run has written it since."""
        hub = self.hub
        if not asked.get("sha"):
            return not self._others_wrote(run_id, asked, ref)
        rt = hub.type_for(hub.record_type(ref.split("/", 1)[0]), rec)
        t = rt.transition(schema.first(rec, rt.lifecycle["path"]), dict(asked["write"])[rt.lifecycle["path"]])
        if t is None:
            return False
        after = {k: v for k, v in self._as_asked_now(asked, ref, rec).items() if v is not None}
        then = hub.stamped(rt, t, after, hub.member(asked["by"]), datetime.fromisoformat(asked["at"]))
        return hub._record_digest(then) == asked["sha"]

    def _ask_again(self, run: dict, wf, step) -> bool:
        """Before a move asked for is made: when the record is not what it was asked for (``_says_what_was_asked``), the move
        is not made and the task is open again, saying who changed it. What the way's automations did stays done. True then."""
        task, asked = self._asked_for(run, step)
        ref = run.get("record") or ""
        rec = self.hub.records.read(*ref.split("/", 1)) if asked else None
        if rec is None or self._says_what_was_asked(run["id"], asked, ref, rec):
            return False
        hub, signed = self.hub, bool(asked.get("sha"))
        rtype, _, rid = ref.partition("/")
        last = hub.db.record_versions.find_one({"type": rtype, "id": rid}, sort=[("version", DESC)]) if signed \
            else self._others_wrote(run["id"], asked, ref)[0]
        if signed and last.get("run_id") == run["id"] and asked.get("changed_by"):
            who = asked["changed_by"]
        else:
            who = (hub.db.members.get(last["actor"]) or {}).get("name") or "Other work"
        name = hub.member(asked["by"])["name"]
        words = f"{who} changed the record after {name} signed it: read it again and sign" if signed \
            else f"{who} changed the record after {name} asked for this move: read it again and move it"
        for sid in self._after_it(wf, task):   # what its answer passed over is asked again of the next one
            if run["steps"][sid]["state"] == "skipped":
                run["steps"][sid] = {"state": "pending"}
        run["steps"][task] = {"state": "pending", "again": words}
        run["ctx"].pop(task, None)
        self._save(run)
        seq = hub.track.append(self.automation_actor(run), "step.sign_again" if signed else "step.move_again", f"step:{task}",
                               run_id=run["id"], data={"step": task, "record": ref, "why": words})
        self.alert(run, wf.step(task), notices.when(words, opens=[ref]), assignee=asked["by"], cause=seq, priority="urgent")
        return True

    MAX_REFUSED_AGENT = 3   # times one agent's answer is refused and given back to it, before the step is left to fail

    @staticmethod
    def _after_it(wf, sid: str) -> list[str]:
        """The steps that wait for the step ``sid``, directly or by way of another, in the workflow's order."""
        after, more = {sid}, True
        while more:
            found = {s.id for s in wf.steps if s.id not in after and after & set(s.needs or ())}
            after, more = after | found, bool(found)
        return [s.id for s in wf.steps if s.id in after and s.id != sid]

    def _answered_for(self, run: dict, wf, step) -> str | None:
        """The one step of a person's or an agent's work whose answer set going the way ``step`` is on; None when there is none,
        or more than one, or it was done in parts."""
        found, seen, todo = set(), set(), list(step.needs or [])
        while todo:
            if (sid := todo.pop()) in seen:
                continue
            seen.add(sid)
            s = wf.step(sid)
            if s.on_edge == step.on_edge and not s.at_state:
                todo += s.needs or []
            elif s.kind in ("task", "gate") and (run["steps"].get(sid) or {}).get("state") == "done":
                found.add(sid)
        sid = found.pop() if len(found) == 1 else None
        return sid if sid and not (wf.step(sid).for_each or wf.step(sid).subtasks) and (run["ctx"].get(sid) or {}).get("by") else None

    def _open_again(self, run: dict, wf, step, exc, cause) -> int | None:
        """An automation on a way out refused (``actions.Refusal``). Where the record has not moved and nothing on the way has been
        written, sent or started for this answer, the work that was answered is open again for whoever answered it: their answer is
        kept for its form, a signature given for it counts no longer, and the way's automations run again after the next answer.
        Returns the event's number, or None where it is to fail as any automation does."""
        if not step.on_edge or step.at_state or not run.get("record") or gates.way_out(wf, step.on_edge) is None \
                or self.left_for(run, wf, step.on_edge) or (run["steps"].get(step.id) or {}).get("later"):
            return None
        task = self._answered_for(run, wf, step)
        way = [s.id for s in wf.steps if s.on_edge == step.on_edge and not s.at_state]
        if task is None or any((run["steps"].get(sid) or {}).get("wrote") for sid in way):
            return None
        hub, answer, was = self.hub, run["ctx"][task], run["steps"][task]
        who = hub.db.members.get(answer["by"]) or {}
        refusals = was.get("refusals", 0) + 1
        if who.get("kind") != "person" and refusals > self.MAX_REFUSED_AGENT:   # an agent is not asked without end
            return None
        signatures = [n for n in (answer.get("signature"), (was.get("held_move") or {}).get("seq")) if n]
        for sid in self._after_it(wf, task):
            if sid in way or run["steps"][sid]["state"] == "skipped":
                run["steps"][sid] = {"state": "pending"}
                run["ctx"].pop(sid, None)
        words, details = str(exc), exc.details
        run["steps"][task] = {"state": "pending", "again": words, "from": step.id, "version": details.get("action_version"),
                              "refusals": refusals, "back_to": answer["by"],
                              "kept": {k: v for k, v in answer.items() if k not in (
                                  "by", "by_kind", "by_name", "event", "approved_by", "signature", "meaning", "outside")}}
        run["ctx"].pop(task)
        self._save(run)
        actor = self.automation_actor(run)
        self._hist_note(run, step, outcome="refused", by=actor["id"])
        seq = hub.track.append(actor, "step.refused", f"step:{step.id}", run_id=run["id"], cause=cause,
                               data={"step": step.id, "action": step.action, "error": words, "reopened": task,
                                     "record": run["record"], **({"signatures": signatures} if signatures else {}),
                                     **{k: v for k, v in details.items() if k in ("action_version", "code_sha256", "log")}})
        if exc.outside:
            _mark_fetched(self, run["record"], step.title)
        said = words
        if who.get("kind") == "agent" and exc.outside:
            said = web_access.framed(f"written by the automation {step.title}, which reads outside words", words)
        self.alert(run, step, notices.when(said, step=step.id, opens=[run["record"]]), assignee=answer["by"], cause=seq,
                   about=run["record"], priority="urgent")
        return seq

    def _make_asked_move(self, run: dict, task: str, asked: dict, ref: str, rec: dict, cause, along) -> None:
        """The move a person asked for, made as that person once the way's automations have run: what their dialog gave, the
        state, their comment and, where it is signed, their signature."""
        hub = self.hub
        mover = hub.member(asked["by"])
        before, self._doing = self._doing, (mover, ref)
        try:
            hub.update_record(mover, ref, self._as_asked_now(asked, ref, rec), cause=cause, run_id=run["id"],
                              comment=asked.get("comment"), _moved=True, _signature=asked["seq"],
                              _asked_at_a_page=bool(asked.get("page")), _stamp_at=datetime.fromisoformat(asked["at"]), _along=along)
        finally:
            self._doing = before
        run["steps"][task]["moved_in"] = hub.record_version(ref)  # the move's own write: not the mover's revision
        self._save(run)

    def _outside_work_behind(self, run: dict, step) -> bool:
        """Whether the move this step makes follows work an agent did from outside words (``_outside_marked``): the step
        itself, or, for the step that moves the record along an edge, any step it waits for."""
        hub = self.hub
        wf = hub.workflow_of(run)[0]
        ids = [step.id, *((step.needs or []) if step.on_edge and step.kind == "automation" else [])]
        for sid in ids:
            by = (run["steps"].get(sid) or {}).get("by")
            member = hub.db.members.get(by) if isinstance(by, str) else None
            if member and any(s.id == sid for s in wf.steps) and self._outside_kind(member, wf.step(sid)):
                return True
        return False

    def _outside_kind(self, member: dict, step) -> str | None:
        """``"web"`` or ``"words"`` when ``member`` (an agent) doing ``step`` reads outside words, else None."""
        hub = self.hub
        if member.get("kind") != "agent":
            return None
        kind = web_access.outside_kind(step, hub.web_roles(), web_access.outside_of(hub.pack))
        if kind == "web" and not (hub.is_web_agent(member) or step.internet):
            return None
        # "web" only when the step itself gave the agent the web (it names ``internet``): a web agent's standing grant
        # reaches no page on a step that names none, so such a step's draft is of words from outside, not of the web
        return "words" if kind == "web" and not step.internet else kind

    def _signed_move(self, run: dict, step) -> tuple[str, str, str] | None:
        """(record label, state label, meaning) when the move a step with ``state`` makes from where its record is
        now is a signed transition: only a person moving the record signs it, never the workflow finishing the step."""
        ref = run.get("record") or ""
        if not step.state or "/" not in ref or (run["steps"].get(getattr(step, "id", None)) or {}).get("held_move"):   # (a way asked about has no id)
            return None
        rt = self.hub.record_type(ref.split("/", 1)[0])
        rec = self.hub.records.read(*ref.split("/", 1)) if rt is not None and rt.lifecycle else None
        if rec is None:
            return None
        rt = self.hub.type_for(rt, rec)
        t = rt.transition(schema.first(rec, rt.lifecycle["path"]), step.state)
        return (rt.label, schema.mid_sentence(rt.state_label(step.state)), t["sign"]) if t and t.get("sign") else None

    @staticmethod
    def cant(step, refused: str) -> str:
        """What cannot be done and why, as a step's refusal says it: ``Can't send it on: <why>.`` (the step's title
        in lower case, a first word of capitals such as SOP kept; the full stop added when ``refused`` has none).
        The answer's dialog and the record page's list of what may not be done there both say it. A refusal that is
        a whole sentence of its own (``schema.Sentence``, from a check that names code) stands alone, as it is."""
        if isinstance(refused, schema.Sentence):
            return str(refused)
        first, _, rest = step.title.partition(" ")  # "Send it on" -> "send it on"; "SOP review" stays
        lead = first if len(first) > 1 and first.isupper() else first[:1].lower() + first[1:]
        return f"Can't {lead} {rest}".rstrip() + f": {refused}" + ("" if refused[-1:] in ".!?" else ".")

    def _refused_move(self, run: dict, step, values: dict, member: dict | None = None) -> str | None:
        """Why the move a step with ``state`` makes as it is done would be refused, for the record as it would be
        with what the answer gives the fields the move asks for: a value those fields' rules refuse (a bound, a
        choice: an agent's skill may not state the record's), a field the move requires left empty (``requires``),
        or the move's checks (``[[lifecycle.transition.check]]``); None when it would not. The step is then not
        finished: the move would fail after it. Said bare, as what is wrong (``fill in Hours``, a check's message):
        the caller leads it with what cannot be done (``Can't <step>: ...``).

        A person's work in a state with several ways out makes the move of the edge its outcome chose
        (``_edge_move``), after that edge's own automations, which write what is not known here: the answer's fields
        are not the move's (the edge moves the record, not the form), a field they write is not asked of the record
        yet, and a rule that reads one is left to the edge, unless the value they will write is known now (it is
        made of what the answer gives): then the move is checked with it, so a move that would fail for it is
        refused here, before the edge's first automation runs. An edge that may send the record elsewhere, or move it
        itself, is not decided here: its move is refused, if at all, when it is made."""
        ref = run.get("record") or ""
        written, known = None, {}  # an edge's move: the record's paths its automations write first, and those whose value is known
        # (a held task's move is an edge's too: made after that edge's automations)
        if (getattr(step, "held", False) or not step.state and getattr(step, "outcomes", None)) and "/" in ref:
            edge = self._edge_move(run, step, values, member)
            if edge is None:
                return None
            step, written, known = edge
        if not step.state or "/" not in ref:
            return None
        rt = self.hub.record_type(ref.split("/", 1)[0])
        rec = self.hub.records.read(*ref.split("/", 1)) if rt is not None and rt.lifecycle else None
        if rec is None or step.state not in rt.states():
            return None
        rt = self.hub.type_for(rt, rec)
        rec = self._with_screen(rt, rec, values)
        now = schema.first(rec, rt.lifecycle["path"])
        t = rt.transition(now, step.state) if now != step.state else None
        if not t:
            return None
        moved, given = schema.put(dict(rec), rt.lifecycle["path"], step.state), []
        if written is not None:
            # what an edge's automations write is left to the edge, unless the value is known now (it comes from what
            # the person gave): then the move is checked with it, so one that would be refused for it is refused here,
            # before the first automation runs, not after the edge has done half its work
            unknown = lambda n: self._writes_field(rt, n, written) and not self._known_field(rt, n, known)  # noqa: E731
            for path, value in known.items():
                moved = schema.put(moved, path, value)
            t = {**t, "asks": [], "screens": None,
                 "requires": [n for n in t.get("requires") or [] if not unknown(n)],
                 "check": [c for c in t.get("check") or [] if not any(
                     p.split(".")[0] == "record" and unknown(p.partition(".")[2].split(".")[0])
                     for src in (c.get("must"), c.get("when")) if src for p in expr.paths(src))]}
        for n in self._own_asks(t):
            f = rt.field(n)
            if f and values.get(n) not in (None, ""):
                moved = schema.put(moved, f["path"], values[n])
                given.append(n)
        bad = schema.field_problems(rt, schema.exact(rt, moved), given, members=self.hub._member_ids(),
                                    is_a=self.hub.is_a)
        if bad:
            return "; ".join(bad)
        empty = self.hub.move_requires_refusal(rt, t, moved, bare=True)
        if empty or not t.get("check"):
            return empty
        moved = self.hub.stamped(rt, t, moved, member or {})  # as the move would stamp it, made by whoever does it
        return self.hub.move_check_refusal(rt, ref, t, schema.exact(rt, moved), bare=True, member=member)

    def into_force_by(self, run: dict, step, values: dict) -> tuple | None:
        """``(the type, the state)`` in force that finishing this work would put its record into: by the state the step moves it to, or the
        way its answer chose (with one way out, that one). None: none, or it is in force already."""
        ref = run.get("record") or ""
        rt = self.hub.record_type(ref.split("/", 1)[0]) if "/" in ref else None
        rec = self.hub.records.read(*ref.split("/", 1)) if rt is not None and rt.lifecycle else None
        if rec is None:
            return None
        rt = self.hub.type_for(rt, rec)
        now = schema.first(rec, rt.lifecycle["path"])
        wf = self.hub.workflow_of(run)[0]
        targets = [step.state] if step.state else []
        for e in (wf.shape or {}).get("edges", []):
            if e.get("from") == step.at_state and values.get("outcome") in (None, e.get("id")):
                targets += [*(e.get("lands") or [e.get("to")]), *(s.state for s in wf.steps if s.on_edge == e["id"])]
        return next(((rt, to) for to in targets if to and rt.is_marked(to, "in_force") and not rt.is_marked(now, "in_force")), None)

    def _into_force(self, run: dict, step, values: dict) -> str | None:
        """Why finishing a task would put its record into force (``mcp.puts_in_force``), in words, or None: by the
        state the step moves it to, or the edge its outcome chose and that edge's automations."""
        from .mcp import puts_in_force
        ref = run.get("record") or ""
        rt = self.hub.record_type(ref.split("/", 1)[0]) if "/" in ref else None
        rec = self.hub.records.read(*ref.split("/", 1)) if rt is not None and rt.lifecycle else None
        if rec is None:
            return None
        rt = self.hub.type_for(rt, rec)
        now = schema.first(rec, rt.lifecycle["path"])
        targets = [step.state] if step.state else []
        wf = self.hub.workflow_of(run)[0]
        for e in (wf.shape or {}).get("edges", []):
            if e.get("from") == step.at_state and e.get("id") == values.get("outcome"):
                targets += [e.get("to"), *(s.state for s in wf.steps if s.on_edge == e["id"])]
        for to in targets:
            if to and to != now and to in rt.states() \
                    and puts_in_force(rt, rt.transition(now, to) or {"to": to, "label": ""}):
                return "it would put the record into force: a person does that, in Nova"
        return None

    def _edge_move(self, run: dict, step, values: dict, member: dict | None = None):
        """For a person's work in a state with several ways out, the move the way its answer chose makes: ``(a step
        standing for the edge's move, the record paths the edge's automations write before it)``, as ``_refused_move``
        reads a step; None when that cannot be told before the move is made: no such edge, or an edge whose
        automations may send the record elsewhere (a diversion, ``on_fail``) or move it themselves. Of the others,
        ``record.update`` of the run's own record writes the fields it names, the sending of a message and
        ``context.set`` write none, and any other action may write any (``*``). The third of the result is what is known
        of the values written: the record's path to the value, for each ``set`` of a ``record.update`` of the run's own
        record whose words read only the answer and the run (not what an earlier automation of the edge will make);
        the same path written again by another ``record.update`` takes it back. An action of another kind is taken
        not to write a field a ``set`` names."""
        try:
            wf = self.hub.workflow_of(run)[0]
        except Exception:  # noqa: BLE001 - a workflow that cannot be read tells nothing
            return None
        edge = next((e for e in (wf.shape or {}).get("edges", [])
                     if e["from"] == step.at_state and e["id"] == (values.get("outcome") or step.on_edge) and e.get("to")), None)
        if edge is None:
            return None
        written: set = set()
        known: dict = {}
        mine = {s.id for s in wf.steps if s.on_edge == edge["id"] and not s.at_state}  # what its automations make is not there yet
        answer = {**values, "by": (member or {}).get("id"), "by_kind": (member or {}).get("kind"),
                  "by_name": (member or {}).get("name") or (member or {}).get("id")}
        ctx = {**self._live_ctx(run), step.id: answer}
        for s in wf.steps:
            if s.on_edge != edge["id"] or s.at_state or s.id == ARRIVE.format(edge=edge["id"]):
                continue
            if s.state or s.params.get("by_signature"):  # sends the record elsewhere, or moves it itself
                return None
            if s.action in ("message.send", "context.set", "record.comment", "notice.send", "record.assign"):
                continue
            ref = re.sub(r"\s+", "", str(s.params.get("ref") or "{{run.record}}"))
            if s.action != "record.update" or ref != "{{run.record}}" or s.skill:
                written.add("*")  # it may write any of the record's fields (one a record.update wrote by name is taken as written)
                known.clear()  # and it may write over what an earlier one said: nothing is known after it
                continue
            earlier = bool(written)  # what an earlier automation of the edge may have written before this one reads it
            for key in ("set", "append", "increment", "decrement"):
                names = {str(p) for p in (s.params.get(key) or [])}  # a table's names, or a list of them
                written |= names
                for p in names:
                    known.pop(p, None)  # written again another way: not what an earlier one said
            sets = s.params.get("set") if isinstance(s.params.get("set"), dict) else {}
            if not sets or (s.when and not self._holds_quietly(s.when, ctx)):
                continue  # it may not run, or writes nothing known
            for p, v in sets.items():
                reads = {m.group(1).split(".")[0] for m in wfmod.TEMPLATE.finditer(json.dumps(v, default=str))}
                if reads & (mine - {step.id}):
                    continue  # made by an earlier automation of the edge: not known before it runs
                if earlier and "record" in reads:
                    continue  # the record as an earlier automation of the edge leaves it is not the record as it is now
                try:
                    known[str(p)] = self._render(v, ctx)
                except Exception:  # noqa: BLE001 - what cannot be worked out now is left to the edge
                    pass
        return SimpleNamespace(state=edge["to"]), written, known

    @staticmethod
    def _known_field(rt, name: str, known: dict) -> bool:
        """Whether the value an edge's automations write into the field ``name`` is known before they run
        (``_edge_move``): written at the field's own path, and nowhere around it."""
        f = rt.field(name)
        return bool(f) and f["path"] in known

    @staticmethod
    def _writes_field(rt, name: str, written: set) -> bool:
        """Whether the paths a move's automations write (``_edge_move``) include the field ``name`` of the type
        (its path, or one inside or around it)."""
        f = rt.field(name)
        path = f["path"] if f else name
        return any(w == "*" or path == w or path.startswith(w + ".") or w.startswith(path + ".") or w == name
                   for w in written)

    def _moves_due(self, run: dict, wf, cause) -> bool:
        """Move the record for each step with a ``state`` that people or a wait finished (an automation moves it as it
        runs). A move the record's lifecycle refuses is told to the organization's escalation role."""
        due = [s for s in wf.steps if s.state and not s.held and run["steps"][s.id]["state"] == "done"
               and not run["steps"][s.id].get("moved")]
        for step in due:
            actor = self.automation_actor(run)
            try:
                with self.hub.db:
                    within = self._move_record(run, step, actor, cause)
                run["steps"][step.id].update(moved=True, **({"within": True} if within else {}))
            except Exception as exc:  # noqa: BLE001
                run["steps"][step.id]["moved"] = "failed"
                seq = self.hub.track.append(actor, "step.failed", f"step:{step.id}", run_id=run["id"], cause=cause,
                                            data={"step": step.id, "state": step.state, "error": str(exc)})
                why = "; ".join(getattr(exc, "problems", None) or [str(exc)])  # what was wrong, not only that it was
                self.alert(run, step, [notices.step(step.id), f": the record did not move to {step.state!r}", self._why_told(run, f": {why}", step)],
                           role=self.hub.organization.get("escalation_role"), cause=seq, priority="urgent")
            self._save(run)
        return bool(due)

    def advance(self, run_id: str, cause: int | None) -> None:
        """Activate every step whose predecessors have finished; run automations; complete the run when done."""
        if run_id in self._advancing:
            return
        self._advancing.add(run_id)
        settled = False
        try:
            self._advance(run_id, cause)
            settled = True
        finally:
            self._advancing.discard(run_id)
            waiting = self._settling.pop(run_id, [])
        for later in waiting if settled else []:  # what waited for this run to settle (nothing, after a failure)
            try:  # each on its own: one that fails is noted and told, and neither stops the rest nor this run's move
                with self.hub.db:
                    later()
            except Exception as exc:  # noqa: BLE001
                self._deferred_failed(run_id, exc)

    def _deferred_failed(self, run_id: str, exc: Exception) -> None:
        """What waited for a run to settle (``after_advancing``) failed: it is on the track (``trigger.failed``, as a
        trigger that cannot start is) and told to the organization's escalation role; the run it waited for is settled."""
        hub = self.hub
        try:
            run = self.run(run_id)
            why = "; ".join(getattr(exc, "problems", None) or [str(exc)])
            seq = hub.track.append(self.automation_actor(run), "trigger.failed", run.get("record") or f"run:{run_id}",
                                   run_id=run_id, data={"workflow": run["workflow_id"],
                                                        "error": f"what waited for it to settle: {why}"})
            self.alert({"id": run_id}, None, [f"Something that waited for '{run['title']}' to settle did not happen", self._why_told(run, f": {why}")], role=hub.organization.get("escalation_role"), cause=seq, priority="urgent")
        except Exception:  # noqa: BLE001 - noting the failure never fails the move that settled
            pass

    def after_advancing(self, ref: str, later) -> bool:
        """Make ``later()`` (no arguments) once the run of the record's own workflow (the one that moves it) that is
        advancing now has settled, and say True; say False, having done nothing, when none is. A record's own run moves it before it sets going the work of the
        state it moves it to, so what a change of the record starts (an event workflow) finds that work not there yet:
        this is how it acts on the work after it is."""
        hub = self.hub
        rt = hub.record_type(ref.split("/", 1)[0]) if "/" in ref else None
        owner = (hub.type_at(rt, ref).workflow or {}).get("id") if rt is not None else None  # the record's own workflow
        mine = [r["id"] for r in hub.db.runs.find({"record": ref, "status": "running", "workflow_id": owner},
                                                  fields=["id"]) if r["id"] in self._advancing] if owner else []
        if not mine:
            return False
        self._settling.setdefault(mine[0], []).append(later)
        return True

    def _why_told(self, run: dict, words: str, step=None) -> dict:
        """What went wrong, as a piece of a notice (``nova/notices.py``) for whoever may see the step and open the run's record and each record
        that is named in its input and in what its steps made: an error quotes what it was working on."""
        said = [(step.params if step is not None and space_starts.unmade(run) else None)]   # (what it was to make it from, too)
        refs = [r for r in (run.get("record") or run.get("space"), *visibility.refs_named(self.hub, said, True), *visibility.refs_named(self.hub, [run.get("ctx"), run.get("input")], True)) if "/" in str(r or "")]
        return notices.when(words, opens=list(dict.fromkeys(refs)), **({"step": step.id} if step else {}))

    def _why_failed(self, run: dict, exc: Exception, wf, step) -> dict:
        """``": <what went wrong>"`` for a notice of a failed step, to whom it may be told (``_why_told``); the run's page says it to who may
        read it. The error of an own action (``step`` of ``wf``) that was given a value kept in a scheme other
        than the record's, or of any step given an input kept so, may quote that value, so the notice says where the reason
        is instead."""
        why = f": the reason is on {self._shown_on(run)}"
        if not visibility.given_classes(wf, step, visibility.input_classes(self.hub, wf)):
            version = ((run.get("steps") or {}).get(step.id) or {}).get("action_version")
            given = visibility.own_action_classes(self.hub, run, wf, step, version) if self._is_own(run, step) else ()
            if given is not None and len(given) <= 1:  # the record's own scheme is always one of them
                why = f": {exc}".rstrip(". ")
        return self._why_told(run, why, step)

    @staticmethod
    def _shown_on(run: dict) -> str:
        """The page a run's failed step is shown on, in words."""
        return "the record's page" if "/" in str(run.get("record") or "") else "the work's page"

    def stands_at(self, run: dict) -> str | None:
        """The state the record of ``run`` is in: the stop the run keeps, else what the record's state field says."""
        hub, ref = self.hub, run.get("record") or ""
        if run.get("at") is not None or "/" not in ref:
            return run.get("at")
        rec = hub.records.read(*ref.split("/", 1))
        rt = hub.type_at(hub.record_type(ref.split("/", 1)[0]), ref) if rec is not None else None
        return schema.first(rec, rt.lifecycle["path"]) if rt is not None and rt.lifecycle else None

    def left_for(self, run: dict, wf, edge_id: str) -> str | None:
        """The title of the state the record is in, when it is no longer where the way out ``edge_id`` starts (a version
        that moves the record first: ``states.moved_first``); None while it has not moved."""
        edge = next((x for x in (wf.shape or {}).get("edges") or [] if x["id"] == edge_id), None)
        now = self.stands_at(run)
        if edge is None or now is None or now == edge["from"] or edge["from"] is None and now != edge["to"]:
            return None
        return next((s.get("label") for s in wf.shape.get("states") or [] if s["id"] == now), None) or schema.state_words(now)

    def _failed(self, run: dict, step, exc: Exception, seq: int) -> None:
        """Tell the organization's escalation role that a step failed, and each person who decided something in this
        run (the approver who signed "call the client", "file this note") that what they decided has not all
        happened: which step waits for a fix, and which steps go on without it."""
        hub = self.hub
        wf, _ = hub.workflow_of(run)
        fb = next((s for s in wf.steps if s.id == FAILED.format(step=step.id) and s.on_edge), None)
        rest, late = "", []
        if fb is not None:  # on_fail: the record goes on without it, so it is not waited on and not retried
            where = next((x.get("label") for x in (wf.shape or {}).get("states", []) if x.get("id") == fb.state),
                         None) or fb.state
            rest = f". The record goes to “{where}” instead; the step is not tried again."
        else:
            waits = self._waiting_on(wf, step.id)
            late = [s for s in wf.steps if s.id in waits]   # as the workflow lists them
            rest = ". Other steps go on."
        about = "/" in str(run.get("record") or "")
        moved = []
        if step.on_edge and fb is None and about:  # an edge's automation: what of the move, as the record says
            if left := self.left_for(run, wf, step.on_edge):
                moved = [notices.when(f" The record is in “{left}”.", opens=[run["record"]])]
            else:
                rest += " The record did not move."
        text = [notices.step(step.id), " failed", self._why_failed(run, exc, wf, step),
                *([". Waiting on it: ", notices.steps(s.id for s in late)] if late else []), rest, *moved]
        fix = "" if fb is not None else f" Fix the cause, then try it again from {self._shown_on(run)}, where it shows as {'Stuck' if about else 'Stopped'}."
        self.alert(run, step, [*text, fix], role=hub.organization.get("escalation_role"), cause=seq, priority="urgent")
        told = set()
        for sid, out in reversed(list((run.get("ctx") or {}).items())):  # the latest of theirs: what they decided last
            if isinstance(out, dict) and out.get("by_kind") == "person" and out.get("by") not in told:
                prior = wf.step(sid) if sid in {s.id for s in wf.steps} else None
                if prior is not None and prior.kind in ("gate", "task"):
                    told.add(out["by"])
                    self.alert(run, step, ["After your \"", notices.step(prior.id), "\": ", *text,
                                           "" if fb is not None else " A policy owner has been told and can try it again."],
                               assignee=out["by"], cause=seq, priority="urgent")

    def _fail_over(self, run: dict, wf, step, actor: dict, cause) -> None:
        """An edge's automation written with ``on_fail`` (states.py) failed: its record goes where that says and the
        run goes on from there. What waited on it on its edge (the move along it, the automations after it) is
        skipped; the failure stays recorded and told, and the step is not retried (the record went on without it):
        the run counts it as finished, so it completes once the rest is done."""
        fid = FAILED.format(step=step.id)
        fb = next((s for s in wf.steps if s.id == fid and s.on_edge), None)
        if fb is None or run["steps"].get(fid, {}).get("state") != "pending":
            return
        hub = self.hub
        for sid in sorted(self._waiting_on(wf, step.id) - {fid}):
            s = wf.step(sid)
            if s.on_edge == fb.on_edge and run["steps"][sid]["state"] == "pending":  # its edge's, or the one a script on an answer leaves by
                run["steps"][sid] = {"state": "skipped"}
                hub.track.append(actor, "step.skipped", f"step:{sid}", run_id=run["id"], cause=cause,
                                 data={"step": sid, "failed": step.id})
        run["steps"][step.id]["failed_over"] = True
        self._save(run)
        try:
            with hub.db:
                within = self._move_record(run, fb, actor, cause)
        except Exception as exc:  # noqa: BLE001 - the move refused: the failure already asks a person
            run = self.run(run["id"])
            run["steps"][fid] = {"state": "failed", "error": str(exc)}
            self._save(run)
            return
        run = self.run(run["id"])
        # sent back round a loop to a stop inside a status (the state it was moving from), the run goes round itself
        # once this is done (``_go_round``, from ``_advance``), and its work there is open again
        run["steps"][fid] = {"state": "done", "by": actor["id"], "moved": True, **({"within": True} if within else {})}
        self._save(run)
        self._hist_note(run, fb, outcome="done", by=actor["id"])
        hub.track.append(actor, "action.ran", f"step:{fid}", run_id=run["id"], cause=cause,
                         data={"step": fid, "action": None, "params": {}, "output": {}, "failed": step.id})

    def _ended_unmade(self, run: dict, wf, step, actor: dict, exc: Exception, cause: int) -> None:
        """A run that was set in a space could not make its record: it ends as failed, and those who manage the space are told why."""
        self.stop(actor, run["id"], f"it could not make its {schema.mid_sentence(self.hub._label_of(wf.record))}", cause)
        self.hub.db.runs.set(run["id"], {"failed": True})
        self.tell_space(run, wf.title, step, self._why_failed(run, exc, wf, step), cause)

    def tell_space(self, run: dict, title: str, step, why: dict, cause: int) -> None:
        """One notice to each person who manages the space of a run (who may edit it) and may see the run: that ``title`` did not start
        there, and why. Where that is nobody, whoever covers is told."""
        hub = self.hub
        rec = hub.records.read(*run["space"].split("/", 1))
        text = [f"{title} could not start in {hub.title(rec)}", why]
        sees = self._sees(run)
        managers = [m["_id"] for m in hub.db.members.find({"status": "active", "kind": "person"}, sort=[("_id", 1)], fields=["status", "kind"])
                    if hub.may(hub.member(m["_id"]), "edit", run["space"]) and sees(m["_id"])]
        for mid in managers:
            self._notice(run, step, text, assignee=mid, cause=cause, priority="urgent")
        if not managers:
            self.alert(run, step, text, role=hub.organization.get("escalation_role"), cause=cause, priority="urgent")

    @staticmethod
    def _waiting_on(wf, failed: str) -> set[str]:
        """Every step that waits, directly or through others, on the failed one."""
        out, grew = set(), True
        while grew:
            grew = False
            for s in wf.steps:
                if s.id not in out and any(a == failed or a in out for a in s.after):
                    out.add(s.id)
                    grew = True
        return out

    def _step_done(self, run_id: str, step, actor: dict, output: dict, params: dict, extra: dict, cause,
                   more: dict | None = None) -> int:
        """An automation did what it does: its output is the run's, the step is done (``more``: a job's times), and
        the track says so. Returns the event's number: what it caused follows from it."""
        run = self.run(run_id)  # the action may have changed the run (e.g. started a child)
        run["ctx"][step.id] = output
        came_from = self._local.__dict__.get("carried", {}).pop((run["id"], step.id), None) or limited_values.of_output(self, run, step, extra)
        if came_from:
            run["ctx"].setdefault("run", {}).setdefault("carried", {})[step.id] = came_from
        elif (kept := (run["ctx"].get("run") or {}).get("carried")) is not None:
            kept.pop(step.id, None)
        if (given := extra.pop("read_for", None)) is not None:   # (kept with the run, never on the track: it names records)
            held = run["ctx"].setdefault("run", {}).setdefault("read_for", {})
            held[step.id] = {ref: sorted({*held.get(step.id, {}).get(ref, ()), *names}) for ref, names in {**held.get(step.id, {}), **given}.items()}
        if (read := extra.pop("read_by", None)) is not None:
            held = run["ctx"].setdefault("run", {}).setdefault("read_by", {})
            held[step.id] = {ref: sorted({*held.get(step.id, {}).get(ref, ()), *names}) for ref, names in {**held.get(step.id, {}), **read}.items()}
        if extra.get("outside") and step.id not in (said := run["ctx"].setdefault("run", {}).setdefault("outside", [])):
            said.append(step.id)   # (``_reads_outside``, ``_build_step_view``)
        harmless = not step.action or (self._is_own(run, step) and "later" not in extra and not any((extra.get("writes") or {}).values())
                                       and not ((a := self.hub.written_action(step.action)) and a.fetches))
        run["steps"][step.id] = {"state": "done", "by": actor["id"], **({"moved": True} if step.state else {}),
                                 **({} if harmless else {"wrote": True}), **(more or {})}
        for st in run["steps"].values():   # a signed move waits: the first automation to change what was signed is named
            if (signed := st.get("held_move")) and signed.get("sha") and not signed.get("changed_by") and st.get("state") == "done":
                ref = run.get("record") or ""
                rtype, _, rid = ref.partition("/")
                last = self.hub.db.record_versions.find_one({"type": rtype, "id": rid}, sort=[("version", DESC)])
                rec = self.hub.records.read(rtype, rid)   # its own write, not one somebody else made meanwhile
                if rec is not None and last and last.get("run_id") == run_id and last["version"] >= signed["version"] \
                        and not step.state and not self._says_what_was_asked(run_id, signed, ref, rec):
                    signed["changed_by"] = f"“{step.title}”"
        self._save(run)
        self._hist_note(run, step, outcome="done", by=actor["id"])
        return self.hub.track.append(actor, "action.ran", f"step:{step.id}", run_id=run_id, cause=cause,
                                     data={"step": step.id, "action": step.action, "params": params,
                                           "output": output, **extra})

    def _take_made(self, run: dict, wf, step, output: dict) -> None:
        """The run's first automation answered with the record it made (``reference``): the run is about it from now on. When it made
        none, there is nothing to work on, and every other step is passed over, so the run ends there."""
        hub = self.hub
        said = output.get("reference") if output.get("made", True) else None
        ref = (schema.ref_of(said) or str(said)) if said else None
        now = self.run(run["id"])
        if not ref:
            for s in wf.steps:
                if s.id != step.id and now["steps"][s.id]["state"] == "pending":
                    now["steps"][s.id]["state"] = "skipped"
            self._save(now)
            return
        rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
        if rec is None or not hub.is_a(ref.split("/", 1)[0], wf.record):
            raise ValueError(f"it answered with {ref}, which is not {schema.a_an(hub._label_of(wf.record))} there is")
        if now.get("space") and space_starts.space_of(hub, rec) != now["space"]:
            raise ValueError(f"the {schema.mid_sentence(hub._label_of(wf.record))} it made is not in the space this work was started in: "
                             f"nothing was kept of it")
        self._refuse_second_owner_run(wf, ref)
        lc, subject = hub.record_type(ref.split("/", 1)[0]).lifecycle, hub.subject_of(rec)
        now["ctx"]["run"].update(record=ref, subject=subject, start_state=schema.first(rec, lc["path"]) if lc else None)
        hub.db.runs.set(run["id"], {"record": ref, "subject": subject})
        self._save({**now, "record": ref, "subject": subject})

    def _given_live(self, run: dict, wf, step) -> dict:
        """What an automation's parameters are filled from: the run's, and for the unread action what the agent kept and was shown."""
        return agent_writes.with_kept(self, run, wf, step, self._live_ctx(run))

    def _not_said(self, wf, step, exc: Exception) -> Exception:
        """A failure of an action that was given what an agent kept or was shown may say any of it: only Nova's own words are kept."""
        if not agent_writes.kept_of(wf, step) or isinstance(exc, actionsmod.KeptApart) or str(exc) == agent_writes.NOT_SAID:
            return exc
        return (actionsmod.Refusal if isinstance(exc, actionsmod.Refusal) else ValueError)(agent_writes.NOT_SAID)

    def _step_failed(self, run: dict, wf, step, actor: dict, exc: Exception, cause, more: dict | None = None, *,
                     over: bool = True) -> int:
        """An automation failed: the step stops with what went wrong (``more``: a job's times, that it was cut
        short), the organization is told, and its record goes where ``on_fail`` says if it says (not ``over``: the way out
        was not taken, so nothing on it failed). Returns the event's number."""
        exc = self._not_said(wf, step, exc)
        if isinstance(exc, actionsmod.Refusal) and (seq := self._open_again(run, wf, step, exc, cause)) is not None:
            return seq
        problems = getattr(exc, "problems", None)
        if problems and problems != [str(exc)]:
            exc = ValueError(f"{exc}: {'; '.join(problems)}")
        more = {**{k: v for k, v in (getattr(exc, "details", None) or {}).items() if v not in (None, "")}, **(more or {})}
        run["steps"][step.id] = {"state": "failed", "error": str(exc), **more}
        self._save(run)
        self._hist_note(run, step, outcome="failed", by=actor["id"])
        seq = self.hub.track.append(actor, "step.failed", f"step:{step.id}", run_id=run["id"], cause=cause,
                                    data={"step": step.id, "action": step.action, "error": str(exc),
                                          **({"block": step.block} if step.block else {}),
                                          **{k: v for k, v in more.items() if k in (
                                              "attempt", "interrupted", "action_version", "code_sha256", "log",
                                              "traceback")}})
        if space_starts.unmade(run) and step.id == wf.makes:   # no record: there is nothing to go on with
            self._ended_unmade(run, wf, step, actor, exc, seq)
            return seq
        self._failed(run, step, exc, seq)
        if over:
            self._fail_over(run, wf, step, actor, seq)
        return seq

    # ------------------------------------------------------------------ jobs: blocks run outside the request
    # A block (python in the sandbox, or an engine: a webhook, Kestra) can take seconds, a minute. Run where it
    # became ready, it would hold the request that made it ready, its transaction and every other request with it.
    # So where a worker is running (``Hub.jobs_async``: ``nova serve``), a block automation is queued
    # (``queued``), a worker takes it (``running``), calls its engine with no transaction open, and writes what came
    # back (``done`` or ``failed``) before the run goes on. Each of the three is its own transaction, so the page
    # can show a job in the queue, under way and done. Without a worker (a command, a test) a block runs where it
    # became ready, as every other automation always does.
    @contextlib.contextmanager
    def jobs_inline(self):
        """Blocks run here and now in this thread, whatever the hub says: for a caller that answers from what a
        block found in the same request (the portal tells a person what the screen of their message advised)."""
        self._local.inline = getattr(self._local, "inline", 0) + 1
        try:
            yield
        finally:
            self._local.inline -= 1

    def _in_background(self, run: dict, step) -> bool:
        return (bool(step.block) or bool(step.through) or self._is_own(run, step)) and bool(getattr(self.hub, "jobs_async", False)) \
            and not getattr(self._local, "inline", 0)

    def _queue_job(self, run: dict, wf, step, actor: dict, cause) -> None:
        hub = self.hub
        st = run["steps"][step.id]
        try:
            own = step.through or (step if self._is_own(run, step) else None)
            block = self._own_block(run, own) if own else self.block_of(run, step)
            engine = actionsmod.OwnEngine.name if own else backend_for(block).name
        except Exception as exc:  # no such block, no engine for it: it fails where it stands
            self._step_failed(run, wf, step, actor, exc, cause)
            return
        attempt = int(st.get("attempt") or 0) + 1
        seq = hub.track.append(actor, "step.queued", f"step:{step.id}", run_id=run["id"], cause=cause,
                               data={"step": step.id, "block": block.id, "engine": engine, "attempt": attempt,
                                     "block_version": (run["ctx"]["run"].get("blocks") or {}).get(block.id)})
        run["steps"][step.id] = {"state": "queued", "queued_at": utcnow(), "engine": engine, "attempt": attempt,
                                 "cause": seq, **{k: st[k] for k in ("later",) if k in st}, **acting.mark()}
        self._save(run)
        hub.wake_jobs()

    def jobs(self, lane: str | None = None) -> list[tuple[str, str]]:
        """The jobs in the queue, oldest first, as ``(run id, step id)``. ``lane``: only those of that engine
        ("local": python in the sandbox, quick and never waiting behind a slow engine)."""
        found = []
        for run in self.hub.db.runs.find({"status": "running", "jobs": {"$ne": None}}, fields=["id", "steps"]):
            for sid, st in (run.get("steps") or {}).items():
                if isinstance(st, dict) and st.get("state") == "queued" and lane in (None, st.get("engine")):
                    found.append((str(st.get("queued_at") or ""), run["id"], sid))
        return [(rid, sid) for _, rid, sid in sorted(found)]

    def job_start(self, run_id: str, step_id: str) -> dict | None:
        """Take a job from the queue: check what it is given, mark it running, and say so on the track, in one
        transaction. Returns what ``job_call`` needs, or None when it is no longer in the queue (another worker took
        it, its work was stopped) or could not start (its inputs have problems: the step failed)."""
        hub = self.hub

        def take():
            run = self.run(run_id)
            st = (run.get("steps") or {}).get(step_id) or {}
            if run["status"] != "running" or st.get("state") != "queued":
                return None
            wf, _ = hub.workflow_of(run)
            step = wf.step(step_id)
            actor = self.automation_actor(run)
            prepared = None
            try:
                if step.through:   # (the first half of a write of what an action works out: ``nova/through.py``)
                    prepared = through.prepare(self, run, wf, step, self._given_live(run, wf, step), st.get("cause"))
                    block, engine, inputs, meta = prepared.block, actionsmod.OwnEngine, prepared.inputs, prepared.meta
                    params, prepared.again = step.params, bool(st.get("again"))
                else:
                    params = self._render(step.params, self._given_live(run, wf, step))
                    block, engine, inputs, meta = self._block_call(run, step, params, st.get("cause"))
            except Exception as exc:
                with acting.caused_by(st.get("model")):
                    seq = self._step_failed(run, wf, step, actor, exc, st.get("cause"),
                                            {k: st[k] for k in ("queued_at", "engine", "attempt") if k in st})
                    self.advance(run_id, seq)
                return None
            token = secrets.token_hex(8)
            run["steps"][step_id] = {**st, "state": "running", "started_at": utcnow(), "job": token,
                                     "worker": f"{socket.gethostname()}:{os.getpid()}"}
            self._save(run)
            seq = hub.track.append(actor, "step.started", f"step:{step_id}", run_id=run_id, cause=st.get("cause"),
                                   data={"step": step_id, "block": block.id, "engine": engine.name,
                                         "attempt": st.get("attempt"),
                                         "params": agent_writes.as_written(wf, step, params, meta.get("params", inputs)),
                                         "block_version": meta.get("version")})
            if run.get("item"):
                self._place(run_id, seq)  # its item says what it waits on
            return {"run": run_id, "step": step_id, "token": token, "block": block, "engine": engine,
                    "inputs": inputs, "meta": meta, "params": params, "cause": seq, "prepared": prepared}
        return hub.db.atomic(take)

    def job_call(self, job: dict) -> tuple[dict | None, Exception | None, int]:
        """Run the job on its engine. No transaction is open and no lock is held: this is the part that takes time.
        Returns what came back, or what went wrong, and how long it took in milliseconds."""
        if self.job_delay:
            time.sleep(self.job_delay)
        began = time.monotonic()
        try:
            res = through.call(job["prepared"], job["engine"]) if job.get("prepared") else \
                job["engine"].run(job["block"], job["inputs"], job["meta"])
            exc = None
        except Exception as e:  # noqa: BLE001 - whatever went wrong on the engine is the step's failure
            res, exc = None, e
        return res, exc, int((time.monotonic() - began) * 1000)

    def job_finish(self, job: dict, res: dict | None, exc: Exception | None, ms: int) -> None:
        """Write what the engine answered, in one transaction: its outputs are checked, the record moves if the step
        moves it, the step is done or failed, and the run goes on. An answer that comes after its work was stopped,
        or after the step was failed as cut short and run again, changes nothing: the track says it came."""
        hub = self.hub
        run_id, sid = job["run"], job["step"]

        def write():
            st = (self.run(run_id).get("steps") or {}).get(sid) or {}
            with acting.caused_by(st.get("model")):  # what follows the job follows whoever set it going
                finish()

        def finish():
            run = self.run(run_id)
            st = (run.get("steps") or {}).get(sid) or {}
            wf, _ = hub.workflow_of(run)
            step = wf.step(sid)
            actor = self.automation_actor(run)
            block = job["block"]
            said = str(self._not_said(wf, step, exc)) if exc else ""
            late = {"step": sid, "block": block.id, "engine": job["engine"].name,
                    "outcome": "failed" if exc else "done", **({"error": said} if exc else {}),
                    **({"engine_ref": res["ref"]} if isinstance(res, dict) and res.get("ref") else {})}
            if st.get("state") != "running" or st.get("job") != job["token"]:
                hub.track.append(actor, "step.late", f"step:{sid}", run_id=run_id, cause=job["cause"],
                                 data={**late, "why": "superseded"})
                return
            times = {**{k: st[k] for k in ("queued_at", "started_at", "engine", "attempt") if k in st},
                     "done_at": utcnow(), "ms": ms}
            if run["status"] != "running":  # its work was stopped while it ran: nothing follows from its answer
                run["steps"][sid] = {"state": "failed" if exc else "done", "late": True, **times,
                                     **({"error": said} if exc else {"by": actor["id"]})}
                self._save(run)
                hub.track.append(actor, "step.late", f"step:{sid}", run_id=run_id, cause=job["cause"],
                                 data={**late, "why": "cancelled"})
                return
            failed, output, extra = exc, {}, {}
            if failed is None and (p := job.get("prepared")) and through.moved(self, run, step, p) and not p.again:
                seq = hub.track.append(actor, "step.requeued", f"step:{sid}", run_id=run_id, cause=job["cause"],
                                       data={"step": sid, "attempt": int(st.get("attempt") or 1) + 1,
                                             "why": "what it was given changed while it was worked out"})
                run["steps"][sid] = {"state": "queued", "queued_at": utcnow(), "engine": job["engine"].name, "again": True,
                                     "attempt": int(st.get("attempt") or 1) + 1, "cause": seq, **{k: st[k] for k in ("model",) if k in st}}
                self._save(run)
                hub.wake_jobs()
                return
            if failed is None:
                try:
                    with hub.db:  # a savepoint: outputs that do not fit, or a move refused, leave nothing behind
                        if p := job.get("prepared"):
                            if through.moved(self, run, step, p):
                                raise actionsmod.KeptApart(through.MOVED)
                            output, extra = through.write(self, run, wf, step, self._given_live(run, wf, step), p, res, actor, job["cause"])
                            output = self._with_left(run_id, wf, step, output)
                        else:
                            output, extra = self._block_result(run, block, job["engine"], res or {}, step=step, actor=actor,
                                                               cause=job["cause"])
                        if step.id == wf.makes and "later" not in extra:
                            self._take_made(run, wf, step, output)
                            run = self.run(run_id)
                        if step.state and "later" not in extra and self._move_record(run, step, actor, job["cause"]):
                            times = {**(times or {}), "within": True}
                except Exception as e:  # noqa: BLE001
                    failed = e
            if failed is not None:
                seq = self._step_failed(run, wf, step, actor, failed, job["cause"], times)
            elif "later" in extra:
                self._go_later(run_id, step, actor, extra, job["cause"])
                return
            else:
                seq = self._step_done(run_id, step, actor, output, agent_writes.as_written(wf, step, job["params"], job["params"]), {**extra, "ms": ms,
                                                                                   "attempt": st.get("attempt")},
                                      job["cause"], times)
            self.advance(run_id, seq)
        try:
            hub.db.atomic(write)
        except TooLong as exc:   # nothing of the answer was kept: said as a refusal of it is, in a transaction of its own
            hub.db.atomic(self._job_too_long, job, str(exc), ms)

    def _job_too_long(self, job: dict, words: str, ms: int) -> None:
        """What a job answered could not be written in the time one transaction is given: the step is refused with these words, as if the
        action had answered ``refuse`` (``_open_again``), and where it cannot be, it fails with them."""
        hub = self.hub
        run_id, sid = job["run"], job["step"]
        run = self.run(run_id)
        st = (run.get("steps") or {}).get(sid) or {}
        if run["status"] != "running" or st.get("state") != "running" or st.get("job") != job["token"]:
            return
        wf, _ = hub.workflow_of(run)
        refusal = actionsmod.Refusal(words, {"action_version": getattr(job["block"], "version", None),
                                             "code_sha256": getattr(job["block"], "code_sha256", None)})
        times = {**{k: st[k] for k in ("queued_at", "started_at", "engine", "attempt") if k in st}, "done_at": utcnow(), "ms": ms}
        with acting.caused_by(st.get("model")):
            self.advance(run_id, self._step_failed(run, wf, wf.step(sid), self.automation_actor(run), refusal, job["cause"], times))

    def run_jobs(self, lane: str | None = None, limit: int | None = None) -> int:
        """Run what is in the queue (of ``lane``), one job after another, until it is empty: a worker's round, and
        what a test or ``nova tick`` calls. Returns how many jobs it ran."""
        n = 0
        while limit is None or n < limit:
            job = None
            for run_id, sid in self.jobs(lane):
                job = self.job_start(run_id, sid)
                if job:
                    break
            if not job:
                return n
            self.job_finish(job, *self.job_call(job))
            n += 1
        return n

    def recover_jobs(self, startup: bool = False) -> int:
        """Jobs left "running" by a worker that is gone: one whose worker was a process on this machine that no
        longer lives (``startup``), or that has run past twice its engine's time limit. A job on an engine fails,
        saying it was cut short: whether it finished there is not known, and it is never run again by itself (a
        person checks the engine, then retries the step). Python in the sandbox does nothing outside itself, so it
        goes back in the queue, ``JOB_ATTEMPTS`` times at most. Returns how many it found."""
        hub = self.hub
        host, limit, found = socket.gethostname(), 2 * engine_timeout() + JOB_MARGIN, 0
        now = clock.real()
        for row in hub.db.runs.find({"status": "running", "jobs": {"$ne": None}}, fields=["id", "steps"]):
            for sid, st in (row.get("steps") or {}).items():
                if not isinstance(st, dict) or st.get("state") != "running":
                    continue
                w_host, _, w_pid = str(st.get("worker") or "").rpartition(":")
                gone = startup and w_host == host and w_pid.isdigit() and int(w_pid) != os.getpid() \
                    and not _alive(int(w_pid))
                try:
                    late = (now - _parse(st["started_at"])).total_seconds() > limit
                except (KeyError, TypeError, ValueError):
                    late = True
                if gone or late:
                    found += 1
                    hub.db.atomic(self._cut_short, row["id"], sid, st.get("job"))
        return found

    def rewait_work(self) -> int:
        """Open work that waits under a group which cannot do it, while another on the ways out can, waits under that one
        (``Hub.waits_under``): the server does this as it starts. Returns how many moved."""
        hub, moved = self.hub, 0
        for row in hub.db.items.find({"status": {"$in": ["open", "claimed"]}, "kind": {"$in": ["task", "gate"]}, "role": {"$ne": None}},
                                     sort="n"):
            try:
                _, wf, step = self.step_of(row)
            except Exception:  # noqa: BLE001 - work whose step cannot be read stays as it is
                continue
            role, has = step.role, row["role"]
            if role == has or has not in hub.work_takers(step):   # (or it was passed up to a group that is none of them)
                continue
            agents = bool(row["persons_only"]) and role and hub.role_agents_only(role)   # (handed to people: not back to agents)
            if not agents and (hub.role_agents_only(has) or hub.role_people_only(has) or hub._ways_out_for(wf, step) is not None):
                hub.db.items.set(row["id"], {"role": role, "updated_at": utcnow()})
                moved += 1
        return moved

    def _cut_short(self, run_id: str, sid: str, token) -> None:
        hub = self.hub
        run = self.run(run_id)
        st = (run.get("steps") or {}).get(sid) or {}
        if run["status"] != "running" or st.get("state") != "running" or st.get("job") != token:
            return
        wf, _ = hub.workflow_of(run)
        step = wf.step(sid)
        actor = self.automation_actor(run)
        attempt = int(st.get("attempt") or 1)
        if st.get("engine") == "local" and attempt < JOB_ATTEMPTS:
            seq = hub.track.append(actor, "step.requeued", f"step:{sid}", run_id=run_id, cause=st.get("cause"),
                                   data={"step": sid, "attempt": attempt + 1,
                                         "why": "the worker running it stopped before it finished"})
            run["steps"][sid] = {"state": "queued", "queued_at": utcnow(), "engine": "local",
                                 "attempt": attempt + 1, "cause": seq,
                                 **{k: st[k] for k in ("later", "model") if k in st}}
            self._save(run)
            hub.wake_jobs()
            return
        why = ("it was cut short and did not finish" if st.get("engine") == "local" else
               "it was cut short: whether it finished on its engine is not known. Check there, then try it again")
        with acting.caused_by(st.get("model")):
            seq = self._step_failed(run, wf, step, actor, RuntimeError(why), st.get("cause"),
                                    {**{k: st[k] for k in ("queued_at", "started_at", "engine", "attempt") if k in st},
                                     "interrupted": True})
            self.advance(run_id, seq)

    def _advance(self, run_id: str, cause: int | None) -> None:
        hub = self.hub
        progressed = True
        while progressed:
            progressed = False
            run = self.run(run_id)
            if run["status"] != "running":
                return
            wf, _ = hub.workflow_of(run)
            if self._moves_due(run, wf, cause):
                run = self.run(run_id)
                if run["status"] != "running":
                    return
            if self._go_round(run, wf, cause):  # moved back round a loop to a stop of its own: its work there again
                run = self.run(run_id)
            if self._next_subtask(run, wf):  # a sub-task is saved and something is left: the next one, in the same state
                run = self.run(run_id)
            for step in wf.steps:
                st = run["steps"][step.id]
                if st["state"] == "waiting" and st.get("later"):   # an action that goes on (``goes_on``): its time has come
                    if self.instant() < _parse(st["wake_at"]):
                        continue
                    run["steps"][step.id] = {"state": "pending", **{k: st[k] for k in ("later", "came", "spent", "model") if k in st}}
                    self._save(run)
                    progressed = True
                    break
                if st["state"] == "waiting":
                    if self._wait_over(run, step, cause):
                        progressed = True
                        break
                    continue
                if st["state"] != "pending":
                    continue
                came, spent = st.get("came"), st.get("spent") or ()   # the record went back to this state, or past it (``_go_round``)
                if not all(run["steps"][a]["state"] in ("done", "skipped") for a in (step.follows if came else step.after)):
                    continue
                progressed = True
                anchors = step.after if step.needs is None else step.needs
                if anchors and not came and all(run["steps"][a]["state"] == "skipped" or a in spent for a in anchors):
                    holds = False  # a step after only skipped steps is skipped too (on an edge: after its work)
                else:
                    holds = expr.holds(step.when, self._live_ctx(run))
                if not holds:
                    st.update(state="skipped")
                    self._save(run)
                    hub.track.append(self.automation_actor(run), "step.skipped", f"step:{step.id}", run_id=run_id,
                                     cause=cause, data={"step": step.id, "when": step.when})
                    break
                if not step.at_state and (e := gates.way_out(wf, step.on_edge)) and self._asked_on(run, e):   # before anything on it is done
                    try:
                        self._ask_edge(run, wf, step)
                    except Exception as exc:  # noqa: BLE001 - refused, or not to be asked: the record stays where it is
                        if self._answering(run_id) in (step.needs or ()):
                            raise   # nothing of the answer that took it is kept
                        self._step_failed(run, wf, step, self.automation_actor(run), exc, cause, over=False)
                        break
                if step.kind == "wait":
                    st.update(state="waiting", **({"each": True} if step.for_each else {}), **acting.mark())
                    self._save(run)
                    self._hist_note(run, step, done=False)
                    hub.track.append(self.automation_actor(run), "step.waiting", f"step:{step.id}", run_id=run_id,
                                     cause=cause, data={"step": step.id, "until": step.until,
                                                        **({"for_each": step.for_each} if step.for_each else {}),
                                                        **_timing(step)})
                    if not self._wait_over(run, step, cause):
                        if not step.for_each and not getattr(step, "timeout", None) \
                                and not run["steps"][step.id].get("wake_at") \
                                and run["steps"][step.id].get("state") == "waiting":
                            run["steps"][step.id]["rests"] = True  # no one watches it, and no time ends it
                            self._save(run)
                    break
                if step.kind == "automation" and self._ask_again(run, wf, step):
                    break
                if step.kind == "automation":
                    actor = self.automation_actor(run)
                    later = st.get("later") or {}
                    mine = later.get("cause", cause)   # a later go is set going by whoever set the first going
                    if self._in_background(run, step):  # a block: a worker runs it, outside this request
                        with acting.caused_by(later.get("model")):
                            self._queue_job(run, wf, step, actor, mine)
                        break
                    live = self._given_live(run, wf, step)
                    params = self._render(step.params, live) if not step.for_each and not step.through else {}
                    extra: dict = {}
                    try:
                        with hub.db, acting.caused_by(later.get("model")):  # a savepoint: an automation that fails halfway leaves nothing behind
                            if step.block:
                                output, extra = self._run_block(run, step, params)
                            elif self._is_own(run, step):
                                output, extra = self._run_block(run, step, params, actor=actor, cause=mine)
                                if step.id == wf.makes and "later" not in extra:
                                    self._take_made(run, wf, step, output)
                            elif step.through:   # (what is recorded of it: the placeholders, never what they stood for)
                                params = step.params   # (no worker: both halves here, one after the other)
                                p = through.prepare(self, run, wf, step, live, mine)
                                output, extra = through.write(self, run, wf, step, live, p, through.call(p, actionsmod.OwnEngine), actor, mine)
                                output = self._with_left(run_id, wf, step, output)
                            elif not step.action:  # a step that only moves the record, or chooses the way on
                                output = {"edge": next((e for e, c in step.route if expr.holds(c, live)), None)} \
                                    if step.route else {}
                            else:
                                fn = CORE_ACTIONS.get(step.action) or (hub.pack.actions.get(step.action)
                                                                       if hub.pack else None)
                                if fn is None:
                                    raise ValueError(f"there is no action {step.action!r}")
                                listed = wf.step(step.answers) if step.answers and wf.step(step.answers).subtasks else None
                                if listed and _subtasks_done(run, listed.id) >= MAX_SUBTASKS:
                                    raise ValueError(f"{listed.title!r} has had {MAX_SUBTASKS} sub-tasks and its list still "
                                                     f"names more: the script that lists what is left needs a look")
                                if step.for_each:
                                    output, params = self._for_each(run, step, fn, actor, live, cause)
                                else:
                                    output = self._act(fn, run, step, params, actor, cause)
                                if step.id == wf.makes:
                                    self._take_made(run, wf, step, output)
                                if listed:  # kept or not at one with what is left: a list that cannot be read keeps nothing
                                    output = {**output, "left": self._left(self.run(run_id), listed)}
                            within = bool(step.state) and "later" not in extra and self._move_record(run, step, actor, mine)
                    except Exception as exc:  # an automation that fails stops the run and asks a person
                        exc = self._not_said(wf, step, exc)
                        if step.refuses and self._answering(run_id) in (step.needs or ()):   # or refuses the answer being given: nothing of it is kept
                            from .hub import Invalid
                            raise Invalid(str(exc), [p for p in getattr(exc, "problems", None) or [] if p != str(exc)]) from exc
                        self._step_failed(run, wf, step, actor, exc, mine)
                        progressed = True  # steps that do not wait on this one go on: an urgent call is not held
                        break
                    if "later" in extra:
                        self._go_later(run_id, step, actor, extra, mine)
                        break
                    cause = self._step_done(run_id, step, actor, output, agent_writes.as_written(wf, step, params, params), extra, mine,
                                            {"within": True} if within else None)
                else:
                    seq = hub.track.append(self.automation_actor(run), "step.activated", f"step:{step.id}",
                                           run_id=run_id, cause=cause,
                                           data={"step": step.id, "kind": step.kind, "role": step.role})
                    if step.for_each:  # once per person: a child item each
                        people = self._people_of(run, step)
                        if not people:
                            run["ctx"][step.id] = {"each": [], "by": None}
                            st.update(state="done", by=self.automation_actor(run)["id"])
                            self._save(run)
                            hub.track.append(self.automation_actor(run), "step.done", f"step:{step.id}",
                                             run_id=run_id, cause=seq, data={"step": step.id, "each": []})
                            break
                        st.update(state="active", people=people, cause=seq)
                    elif step.subtasks:  # one after the other: a child item for the first that is left
                        try:
                            left = self._left(run, step)
                        except Exception as exc:  # noqa: BLE001 - as an automation that fails: told, and tried again by a policy owner
                            self._step_failed(run, wf, step, self.automation_actor(run), exc, seq)
                            break
                        if not left:
                            run["ctx"][step.id] = {"by": None}
                            st.update(state="done", by=self.automation_actor(run)["id"])
                            self._save(run)
                            hub.track.append(self.automation_actor(run), "step.done", f"step:{step.id}",
                                             run_id=run_id, cause=seq, data={"step": step.id, "left": []})
                            break
                        st.update(state="active", cause=seq, about=left[0], planned=left[1:])
                    else:  # placed on the run's item, or a child of it, once every step ready now is known
                        st.update(state="active", cause=seq)
                    self._save(run)
                break
        run = self.run(run_id)
        if run["status"] == "running" and all(_finished(s) for s in run["steps"].values()):
            run["status"] = "completed"
            self._save(run)
            seq = hub.track.append(self.automation_actor(run), "run.completed", run["record"] or "", run_id=run_id,
                                   cause=cause)
            self._abandon(run, seq, stranded_only=True)
            self._late_finish(run, cause)
            self._re_enter(run, seq)
        if run["status"] == "running":
            self._place(run_id, cause)
        elif run["status"] == "completed" and run.get("item"):
            # done: the item shows the last step a person did (or the run's last wait), and who did it
            row = self.hub.db.items.get(run["item"]) or {}
            hist = [h for h in row.get("history") or [] if h.get("item") == run["item"]]
            last = next((h for h in reversed(hist) if h.get("kind") in ("task", "gate")), None) or \
                next((h for h in reversed(hist) if h.get("kind") == "wait"), None)
            fields = {"status": "done", "waiting": "", "waiting_steps": [], "updated_at": utcnow()}
            if last:
                fields.update(step_id=last["step"], step_title=last["title"], kind=last["kind"],
                              claimed_by=last.get("by") if last["kind"] != "wait" else None)
            self.hub.db.items.update({"_id": run["item"], "status": {"$in": ["waiting", "open"]}}, {"$set": fields})

    def _wait_over(self, run, step, cause) -> bool:
        """Finish a waiting step if what it waits for now holds (for every item of its for_each). A wait that cannot
        be checked fails the step and asks a person, like a failed automation; it never fails the change that
        prompted the check."""
        try:
            with self.hub.db:
                return self._check_wait(run, step, cause)
        except Exception as exc:  # noqa: BLE001
            run = self.run(run["id"])
            wf, _ = self.hub.workflow_of(run)
            run["steps"][step.id] = {"state": "failed", "error": str(exc)}
            self._save(run)
            self._hist_close(run, step.id, outcome="failed")
            seq = self.hub.track.append(self.automation_actor(run), "step.failed", f"step:{step.id}",
                                        run_id=run["id"], cause=cause, data={"step": step.id, "until": step.until,
                                                                             "error": str(exc)})
            self.alert(run, step, [notices.step(step.id), " failed", self._why_failed(run, exc, wf, step)],
                       role=self.hub.organization.get("escalation_role"),
                       cause=seq, priority="urgent")
            return False

    def _check_wait(self, run, step, cause) -> bool:
        live = self._live_ctx(run)
        timer = self._wait_timer(run, step, live)
        if timer is not None:
            if self.instant() < _parse(timer):
                return False
            return self._end_wait(run, step, cause, {"waited_for": [], "woke_at": timer}, "step.done")
        waited = None
        if step.for_each:
            items = self._each_of(step, live) or []
            if not isinstance(items, list):
                items = [items]
            waited = []
            for item in items:
                each = self._ref_of(item)
                each_record = None
                if isinstance(each, str) and "/" in each:
                    each_record = self.hub.records.read(*each.split("/", 1))
                if not expr.holds(step.until, {**live, "each": each, "each_record": each_record or {},
                                               "each_closed": self._closed(each, each_record)}):
                    return self._timed_out(run, step, cause)
                waited.append(each)
        elif not expr.holds(step.until, live):
            return self._timed_out(run, step, cause)
        # when it ended, on the organization's clock (as record times are written): a later step can say how long
        # before a booked time something happened (a cancellation's notice)
        out = {"waited_for": waited or [], "ended_at": self.now().isoformat(timespec="seconds")}
        if getattr(step, "timeout", None):
            out["timed_out"] = False
        return self._end_wait(run, step, cause, out, "step.done")

    def _closed(self, ref, rec) -> bool:
        """Whether a record waited for is done with: the work on it is finished (``Hub.finished``), or it is not there."""
        if not isinstance(ref, str) or "/" not in ref:
            return False
        return not rec or bool(self.hub.finished([rec]))

    def _end_wait(self, run, step, cause, output: dict, action: str) -> bool:
        run["ctx"][step.id] = output
        run["steps"][step.id] = {"state": "done", "by": self.automation_actor(run)["id"]}
        self._save(run)
        self._hist_close(run, step.id, outcome="timed out" if output.get("timed_out") else "done",
                         by=self.automation_actor(run)["id"],
                         **({"timed_out": bool(output["timed_out"])} if "timed_out" in output else {}))
        self.hub.db.items.update({"run_id": run["id"], "step_id": step.id, "kind": "notice", "status": "open"},
                                 {"$set": {"status": "done", "updated_at": utcnow()}}, many=True)  # no longer waiting
        self.hub.track.append(self.automation_actor(run), action, f"step:{step.id}", run_id=run["id"],
                              cause=cause, data={"step": step.id, "until": step.until, **_timing(step), **output})
        return True

    def _timed_out(self, run, step, cause) -> bool:
        """A wait on ``until`` whose ``timeout`` has passed ends anyway, as timed out: later steps branch on
        ``<step>.timed_out``."""
        if not getattr(step, "timeout", None):
            return False
        st = run["steps"][step.id]
        if not st.get("timeout_at"):
            st["timeout_at"] = clock.stamp(self.instant() + timedelta(seconds=wfmod.duration_seconds(step.timeout)),
                                           self.zone())
            self._save(run)
        if self.instant() < _parse(st["timeout_at"]):
            return False
        return self._end_wait(run, step, cause, {"waited_for": [], "timed_out": True}, "step.timed_out")

    def _wait_timer(self, run, step, live) -> str | None:
        """When a wait on time (``for`` or ``at``) ends, as a track time; worked out once, when the wait starts, and
        kept on the step (``wake_at``). None for a wait on ``until``."""
        if not (getattr(step, "wait_for", None) or getattr(step, "at", None)):
            return None
        st = run["steps"][step.id]
        if st.get("wake_at"):
            return st["wake_at"]
        tz = self.zone()
        if step.wait_for:
            when = self.instant() + timedelta(seconds=wfmod.duration_seconds(step.wait_for))
        else:
            m = wfmod.AT.fullmatch(step.at)
            value = self._render(m.group(1), live)
            when = _moment(value, tz)
            if when is None:
                raise ValueError(f"it waits until {m.group(1).strip()}, which is {value!r}: not a date or a time")
            if m.group(2):
                secs = wfmod.duration_seconds(m.group(3))
                when += timedelta(seconds=secs if m.group(2) == "+" else -secs)
        st["wake_at"] = clock.stamp(when, tz)
        self._save(run)
        return st["wake_at"]

    # ------------------------------------------------------------------ run deadlines (service levels)
    def _deadline_at(self, wf) -> str:
        return clock.stamp(self.instant() + timedelta(seconds=wfmod.duration_seconds(wf.deadline)), self.zone())

    def _late_finish(self, run: dict, cause) -> None:
        """A run that finished after its deadline before a tick noticed still counts as late."""
        row = self.hub.db.runs.get(run["id"]) or {}
        if row.get("deadline_at") and not row.get("deadline_missed_at") \
                and self.instant() >= _parse(row["deadline_at"]):
            self.hub.db.runs.set(run["id"], {"deadline_missed_at": clock.stamp(self.instant(), self.zone())})
            self.hub.track.append(self.automation_actor(run), "run.deadline_missed", run.get("record") or "",
                                  run_id=run["id"], cause=cause,
                                  data={"deadline_at": row["deadline_at"], "finished": True})

    def _missed_deadlines(self, now_utc: datetime) -> list[str]:
        """Runs still open past their deadline: flagged once, on the track and with a notice to the deadline's
        role (else the organization's escalation role), and marked ``deadline_missed_at``."""
        hub, tz = self.hub, self.zone()
        out = []
        for row in hub.db.runs.find({"status": "running", "deadline_at": {"$ne": None, "$lte": clock.stamp(now_utc, tz)},
                                     "deadline_missed_at": None}, sort=[("deadline_at", 1), ("n", 1)]):
            run = _plain(row)
            try:
                wf, _ = hub.workflow_of(run)
            except Exception:  # noqa: BLE001
                wf = None
            with hub.db:
                hub.db.runs.set(run["id"], {"deadline_missed_at": clock.stamp(now_utc, tz)})
                seq = hub.track.append(self.automation_actor(run), "run.deadline_missed", run.get("record") or "",
                                       run_id=run["id"], cause=run.get("root_event"),
                                       data={"deadline_at": run["deadline_at"]})
                text = [f"Not done in time: {run['title']}, started {clock.shown(run['created_at'], tz)}, was to be "
                        f"done by {clock.shown(run['deadline_at'], tz)}"]
                self.alert(run, None, text, role=getattr(wf, "deadline_escalate_to", None), cause=seq)
            out.append(run["id"])
        return out

    def recheck_waits(self, cause: int | None, ref: str | None = None) -> None:
        """Something changed: let every run that is waiting see whether what it waits for now holds. ``ref``: the
        record that changed; only the runs whose waits can see it are rechecked (``waits_on``: that record, or "*");
        the tick rechecks every waiting run (time, and changes made outside)."""
        q = {"status": "running", **_WAITING}
        if ref:
            q["waits_on"] = {"$in": [ref, "*"]}
        rows = self.hub.db.runs.find(q, fields=["id", "record"], sort=RUNS_OLDEST)  # oldest first, the same each run
        for r in rows:
            if r["id"] in self._advancing:
                continue  # that run is advancing now and checks its waits itself
            try:
                with self.hub.db:  # a savepoint: one run that cannot go on never fails the write that woke it
                    model = None
                    if not ref:  # the clock, not a person's change, ends these: a wait a model set going stays its own
                        steps = self.run(r["id"]).get("steps") or {}
                        model = next((s["model"] for s in steps.values()
                                      if s.get("state") == "waiting" and s.get("model")), None)
                    # nor is a record a model changed, with no person's write since, put into force by a wait ending
                    # (a person's write to it has taken the stamp off by now; anything else that woke this has not)
                    with acting.caused_by(model or self.hub.records.changed_by_model(r.get("record"))):
                        self.advance(r["id"], cause)
            except Exception as exc:  # noqa: BLE001
                self.hub.track.append({"id": "engine", "kind": "automation"}, "run.stuck", r["id"], cause=cause,
                                      data={"error": str(exc)})

    def outcome_follows(self, run: dict, step, outcome: str, *, ahead: bool = False) -> list:
        """What deciding ``step`` with ``outcome`` sets going: the steps whose condition reads a decision and would
        hold were it made, read as its move goes through (``_as_made``; each step that copies the decision,
        ``{{<step>.outcome}}``, given it too), less an update that would change nothing (``_changes_nothing``), which
        the record's page does not tell once it runs either. A task with no outcomes (one way on) sets going what its
        state's one edge carries, once it is the last of that state's work to finish; its answer, not typed yet, is
        read as ``_as_made`` reads the outputs it makes. What a decision's or a task's dialog says follows it; the run
        itself is not touched. ``ahead``: as the state's other work were done (what the first task of a state with
        several pieces of work asks its holder about, ``assignments_needed``)."""
        wf = self.hub.workflow_of(run)[0]
        done = []
        if not step.outcomes:
            st = run["steps"].get(step.id) or {}
            if step.for_each and st.get("each") and not ahead and self.hub.db.items.count(
                    {"_id": {"$in": st["each"]}, "status": {"$ne": "done"}}) > 1:
                return []  # done once per person: the others' answers are still to come
            given, done = {}, [step.id]
            cands = [s for s in wf.steps if s.on_edge and step.id in (s.needs or [])
                     and (ahead or all(_finished(run["steps"].get(n) or {"state": ""}) for n in s.needs if n != step.id))]
        else:
            tag = "{{" + step.id + ".outcome"
            given = {step.id: {"outcome": outcome}}
            for s in wf.steps:  # a step that gathers decisions ("reviewed": {{review.outcome}}{{review-flagged.outcome}})
                if s.kind == "automation" and tag in json.dumps(s.params, default=str):
                    given[s.id] = {"outcome": outcome}
            cands = [s for s in wf.steps if s.id not in given and s.when and ".outcome" in s.when
                     and self._reads_outcome_of(s.when, given)]
        live = self._as_made(cands, {**self._live_ctx(run), **given}, done)
        out = []
        for s in cands:
            try:
                if self._holds_quietly(s.when, live) and not self._changes_nothing(run, s, live):
                    out.append(s)
            except Exception:  # noqa: BLE001 - over what is not there yet: it does not follow (yet)
                continue
        # written as states and edges: where the record lands, then the work waiting for it there
        ref = str(run.get("record") or "")
        rt = self.hub.record_type(ref.split("/", 1)[0]) if "/" in ref else None
        for s in [s for s in out if s.on_edge and s.state]:
            landed = live  # the work waiting there is read with the record as the move leaves it (a draft's task asks for a draft)
            if rt is not None and rt.lifecycle and s.state in rt.states() and isinstance(live.get("record"), dict):
                landed = {**live, "record": schema.put(dict(live["record"]), rt.lifecycle["path"], s.state)}
            out += [w for w in wf.steps if w.at_state == s.state and w.kind != "automation" and w not in out
                    and (not w.when or self._holds_quietly(w.when, landed))]
        return out

    @staticmethod
    def _reads_outcome_of(when: str, ids) -> bool:
        """Whether the condition ``when`` reads the outcome of one of the steps ``ids`` (``manage.outcome``): by the
        path it reads, never by the letters of the step's id appearing anywhere in the text (a step ``manage`` is not
        read by ``review.outcome == 'to-approval'``)."""
        try:
            return any(p.split(".", 1)[0] in ids and ".outcome" in p for p in expr.paths(when))
        except Exception:  # noqa: BLE001 - a condition that does not parse reads nothing
            return False

    def follows_said(self, run: dict, step, outcome: str) -> list:
        """``outcome_follows`` as a dialog says it to the person deciding. A workflow that is work about a record, not
        the record's own (a draft of stories, a triage), has stops of its own that are not the record's states: "Move
        to Done" there would read as the record being done, when only the work is. The move into such a stop is left
        out; what the move sets going otherwise is told as it is."""
        follows = self.outcome_follows(run, step, outcome)
        rec = str(run.get("record") or "")
        rt = self.hub.record_type(rec.split("/", 1)[0]) if "/" in rec else None
        if rt is None or not rt.lifecycle or run["workflow_id"] in self.hub.own_workflows(rt):
            return follows
        states = set(rt.states())
        return [s for s in follows if not (s.on_edge and s.state and s.id == ARRIVE.format(edge=s.on_edge)
                                           and s.state not in states)]

    def _changes_nothing(self, run: dict, s, live: dict) -> bool:
        """``s`` is a ``record.update`` that only clears what its record, as it is now, does not hold (a review never
        sent back, approved: why it was sent back is cleared): every value it sets is written empty in the workflow
        (not a placeholder, which may fill), it adds, counts and signs nothing, and moves the record nowhere. Run, it
        changes nothing (``act_record_update``), so a decision dialog does not say it follows."""
        p = s.params or {}
        sets = p.get("set") or {}
        if s.kind != "automation" or s.action != "record.update" or s.for_each or s.state or not sets \
                or any(p.get(k) for k in ("increment", "decrement", "append", "by_signature")) \
                or not all(_blank(v) for v in sets.values()):
            return False
        ref = str(self._render(p["ref"], live) or "") if "ref" in p else str(run.get("record") or "")
        rec = self.hub.records.read(*ref.split("/", 1)) if "/" in ref else None
        return bool(rec) and all(_blank(expr.lookup(rec, k)) for k in sets)

    def _as_made(self, steps: list, ctx: dict, done=()) -> dict:
        """``ctx`` as the decision's move goes through, for ``outcome_follows``. Of ``steps`` (what it sets going, in
        order), each whose condition holds runs and makes its output, and the others make nothing; what is in an
        output is not known yet, so each part of one that a condition reads (``x.ok``) is taken as there (true) or
        not, whichever way the fewest steps divert the record from where its edge goes (a step with its own ``to``),
        trying first the ways with the most there. A step that runs only when an earlier one failed (``not x.ok``)
        is then not said to follow, and one that runs only when it did is. ``done``: steps whose answer is being
        given (a task with one way on), read the same way. What else they read (the record, the run's earlier work)
        is read as it is."""
        ids = {s.id for s in steps} | set(done)
        parts = []
        for s in steps:
            try:
                got = expr.paths(s.when)
            except Exception:  # noqa: BLE001 - a condition that does not parse holds for nothing anyway
                continue
            for p in got:
                if "." in p and p.split(".", 1)[0] in ids and "*" not in p and p not in parts:
                    parts.append(p)
        diverts = [s for s in steps if s.on_edge and s.state and s.id != ARRIVE.format(edge=s.on_edge)]

        def made(absent) -> dict:
            out = {k: v for k, v in ctx.items() if k not in ids}
            for s in [*done, *steps]:
                sid = s if isinstance(s, str) else s.id
                if sid not in done and not self._holds_quietly(s.when, out):
                    continue
                output = {}
                for p in parts:
                    pid, *path = p.split(".")
                    if pid != sid or any(".".join([pid, *path[:i]]) in absent for i in range(1, len(path) + 1)):
                        continue
                    at = output
                    for k in path[:-1]:
                        if not isinstance(at.get(k), dict):
                            at[k] = {}
                        at = at[k]
                    if not isinstance(at.get(path[-1]), dict):
                        at[path[-1]] = True
                out[sid] = output
            return out

        best, fewest = None, None
        tries = (set(c) for k in range(len(parts) + 1) for c in itertools.combinations(parts, k))
        for absent in (tries if len(parts) <= 8 else [set()]):  # past 8, all made: a page is not kept waiting
            got = made(absent)
            n = sum(1 for s in diverts if s.id in got)
            if fewest is None or n < fewest:
                best, fewest = got, n
            if n == 0:
                break
        return best

    def _follows_to_pick(self, wf, run: dict, step, outcome: str) -> list:
        """What the work asks its holder to pick people for. Where a state has several pieces of work, the holder of
        the first piece a person holds (a task, not done once per person, that no agent of its role takes, and that
        applies: its ``when`` holds) picks the people for the work the state's edge sets going, whenever that task is
        done, and no other piece of work asks anyone. Where no person holds any of it, as with one piece of work: the
        one finishing the work the edge follows."""
        if step.outcomes or not step.at_state:
            return self.outcome_follows(run, step, outcome)
        works = [w for w in wf.steps if w.at_state == step.at_state and w.kind != "automation"]
        if len(works) < 2:
            return self.outcome_follows(run, step, outcome)
        live = {**self._live_ctx(run), step.id: {"outcome": outcome}}

        def held_by_a_person(w) -> bool:
            """A plain task a person holds (not once per person, nor one an agent of its role takes) that applies
            (its ``when`` holds, and it was not withdrawn)."""
            if w.kind != "task" or w.for_each or not (w.role or w.assign_to):
                return False
            if (run["steps"].get(w.id) or {}).get("state") == "skipped":
                return False
            if w.when and w.id != step.id and not self._holds_quietly(w.when, live):
                return False
            return not (w.agents_may and w.role
                        and any(m["kind"] != "person" for m in self.hub.step_holders(w)))

        first = next((w for w in works if held_by_a_person(w)), None)
        if first is None:  # no person holds any of it: the one finishing the work the edge follows asks, as with one
            return self.outcome_follows(run, step, outcome)
        return self.outcome_follows(run, step, outcome, ahead=True) if first.id == step.id else []

    def assignments_needed(self, run: dict, step, outcome: str, actor: dict | None = None) -> list[dict]:
        """The people's work that ``step`` ended with ``outcome`` sets going, each to be given to one person by whoever
        ends it: in this run (the steps ``outcome_follows`` names) and in the runs its automations start
        (``workflow.start``: the work waiting in the new run's first state). Each is ``{key, title, workflow, role,
        people}``: ``key`` ("<workflow>/<step>") is what the choice is sent under, ``people`` the active people who
        hold the role and whom nothing else keeps off it (``assignable``: ``actor`` ends ``step``). Work that names
        its own person (``assign_to``), is done once per person (``for_each``), that agents of its role may take, or
        that nobody holds the role for is not asked about: it goes where it goes."""
        hub = self.hub
        wf = hub.workflow_of(run)[0]
        follows = self._follows_to_pick(wf, run, step, outcome)
        live = {**self._live_ctx(run), step.id: {"outcome": outcome}}
        out, seen = [], set()

        def need(wid, wtitle, s, same=False):
            n = self.assignable(wid, wtitle, s, about=run.get("record"),
                                **({"run": run, "mover": actor, "doing": step.id, "deciding": step.kind == "gate"} if same else {}))
            if n and n["key"] not in seen:
                seen.add(n["key"])
                out.append(n)

        for s in follows:
            if s.kind in ("task", "gate"):
                need(wf.id, wf.title, s, same=True)
            elif s.kind == "automation" and s.action == "workflow.start":
                try:
                    params = self._render(s.params, live) or {}
                    child = hub.workflow(str(params.get("workflow") or ""))[0]
                except Exception:  # noqa: BLE001 - a workflow not there (yet): nothing to ask about
                    continue
                first = next((x for x in child.steps if x.on_edge == "start" and x.state), None)
                if first is None:
                    continue
                ctx = {"input": params.get("input") or {}, "run": {"record": run.get("record")}}
                for w in child.steps:
                    if w.at_state == first.state and (not w.when or self._holds_quietly(w.when, ctx)):
                        need(child.id, child.title, w)
        return out

    def may_be_given(self, member: dict, about: str | None) -> bool:
        """Whether work about the record ``about`` may be given to ``member``: they reach it (``kept_by_reach``) and,
        where the scope it falls under lists its people (a project's members), they are one of them
        (``Reach.off_team``), whether or not it is limited to them. The picker offers only such people,
        and one named by hand is refused."""
        if not about or not self.hub.anyone_kept_out():
            return True
        return not (kept_by_reach(self.hub, member, about) or self.hub.reach(member).off_team(about))

    def assignable(self, wid: str, wtitle: str, s, *, run: dict | None = None, mover: dict | None = None,
                   doing: str | None = None, rec: dict | None = None, about: str | None = None,
                   deciding: bool = False) -> dict | None:
        """People's work at step ``s`` of workflow ``wid`` as one to be given to a person where it is set going (see
        ``assignments_needed``), else None. ``people`` are those who hold its role; in ``run`` (the work it is set
        going in), only those its ``not_by`` does not keep off it (``not_by_bar``: ``mover`` finishing ``doing`` has
        done it; ``rec``, the record as the move leaves it), the others ``barred`` (``{"id", "name", "why"}``), so
        no one is given work they could not take. Nor is anyone out of reach of the record the work is about (``about``,
        else the run's), nor, where the scope it falls under lists its people (a project's members), anyone not on
        that list (``Reach.off_team``): they are left out of ``people`` and not named, and kept in ``unreached`` so that a person
        named by hand is refused in words (``pick_problems``). None when no one is left: it waits for its role, and
        says so. ``deciding``: ``mover`` ended a decision, not made a move (``default_to``'s "mover" is the one who makes
        a move: a decision judges what others wrote)."""
        about = about or (run or {}).get("record")
        (s,) = self.hub.placed([s], about)   # (of a workflow the move is about to start, too)
        if s.kind not in ("task", "gate") or not (s.role or self.hub.everyone_alone_takes(s)) or s.assign_to or s.for_each:
            return None
        holders = self.hub.step_holders(s)
        if not holders or (s.agents_may and any(m["kind"] != "person" for m in holders)):
            return None
        people, barred, unreached = [m for m in holders if m["kind"] == "person"], [], []
        if about and self.hub.anyone_kept_out():
            unreached = [{"id": m["id"], "name": m["name"], "why": visibility.kept_words(self.hub, m, about)}
                         for m in people if not self.may_be_given(m, about)]
            gone = {u["id"] for u in unreached}
            people = [m for m in people if m["id"] not in gone]
        if run is not None and s.not_by:
            kept = []
            for m in people:
                why = self.not_by_bar(run, s, m, rec=rec, doing=doing, mover=(mover or {}).get("id"))
                if why:
                    barred.append({"id": m["id"], "name": m["name"], "why": why})
                else:
                    kept.append(m)
            people = kept
        if not people:
            return None
        last = self.last_doer(about, wid, s.id)  # whoever did this work before on the record: offered first
        offered = {m["id"] for m in people}
        default = None
        if s.default_to:  # the step's own first choice (default_to): the first it names whom the work could go to
            record = rec if rec is not None else (self.hub.records.read(*about.split("/", 1)) if about and "/" in about else None)
            record = person_paths.People(self.hub).reading(record) if record else {}
            default = next((w for w in self.default_people(s, {"record": record, "run": (run or {}).get("ctx", {}).get("run") or {}},
                                                           None if deciding else mover) if w in offered), None)
        return {"key": f"{wid}/{s.id}", "title": s.title, "workflow": wtitle, "role": s.role,
                "groups": self.hub.work_takers(s) or ([s.role] if s.role else []), "people": people,
                "barred": barred, "unreached": unreached, "default": default,
                "last": last if last in offered else None}

    def default_people(self, step, ctx: dict, mover: dict | None = None) -> list[str]:
        """The members a step's ``default_to`` names, in order: ``"mover"`` is whoever makes the move (none, where nobody does),
        any other entry a placeholder over ``ctx`` that names a member. Ids only: whether they may do the work is asked after."""
        out = []
        for c in step.default_to or []:
            if c == "mover":
                who = (mover or {}).get("id")
            else:
                try:
                    who = self._render(c, ctx)
                except Exception:  # noqa: BLE001 - a placeholder that reads nothing names nobody
                    who = None
                who = (who.get("reference") if isinstance(who, dict) else who) or ""
                who = str(who).split("/")[-1].removeprefix("member:")
            if who and who not in out:
                out.append(str(who))
        return out

    def _could_hold(self, who: str, step) -> bool:
        """Whether ``who`` is an active person holding the step's role (a default that is not is passed over)."""
        try:
            m = self.hub.member(who)
        except Exception:  # noqa: BLE001
            return False
        return bool(m and m["status"] == "active" and m["kind"] == "person" and self._may_be_given(m, step))

    def last_doer(self, about: str | None, wid: str, step_id: str) -> str | None:
        """The person who last did step ``step_id`` of workflow ``wid`` in a run about the record ``about`` (the newest
        run that has an answer for it), or None: a move back to the work's state offers them again."""
        if not about:
            return None
        for r in self.runs(record=about, limit=30):
            if r["workflow_id"] != wid:
                continue
            done = (r.get("ctx") or {}).get(step_id)
            if isinstance(done, dict) and done.get("by_kind") == "person" and done.get("by"):
                return str(done["by"])
        return None

    def holding(self, picks: dict, *, if_they_may: bool = False):
        """While a transition is made: ``picks`` (checked) are who its new work goes to (``_route``). ``if_they_may``: they are not checked,
        so work whose ``not_by`` keeps off the person picked goes to whoever it would without them."""
        import contextlib

        @contextlib.contextmanager
        def held():
            saved, self._picks, self._picks_checked = (self._picks, self._picks_checked), dict(picks or {}), not if_they_may
            try:
                yield
            finally:
                self._picks, self._picks_checked = saved
        return held()

    def answering(self, answer: dict | None, ref: str | None = None):
        """While a move of the record ``ref`` by hand is made that does the open step (``Hub._step_by_move``):
        ``answer`` is what the person wrote for the step's own fields, the ones the move itself does not ask. One
        submit answers the task and moves the record. Only a step of that record takes them (``answer_for``): the move
        may set other records' runs going in the same transaction."""
        import contextlib

        @contextlib.contextmanager
        def held():
            saved = self._answer, self._answer_ref
            self._answer, self._answer_ref = dict(answer or {}), ref
            try:
                yield
            finally:
                self._answer, self._answer_ref = saved
        return held()

    def answer_for(self, run: dict) -> dict:
        """The answer a move by hand was given (``answering``), for a step of ``run``: only when the move is of the
        record the run walks."""
        return self._answer if self._answer_ref is not None and self._answer_ref == run.get("record") else {}

    def pick_problems(self, needed: list[dict], assign: dict | None, *, required: bool = False) -> dict:
        """``assign`` checked against ``needed``: the picks by key, or Invalid saying what is missing or wrong. Work
        asked for under several ``keys`` (one of them set going: ``Hub.move_assignments``) is chosen under any of
        them, and the person goes to each."""
        from .hub import Invalid
        if assign is not None and not isinstance(assign, dict):
            raise Invalid("assign is who does each piece of work it sets going: {\"<workflow>/<step>\": \"<member>\"}")
        picks, problems = {}, []
        for n in needed:
            keys = n.get("keys") or [n["key"]]
            who = str(next((assign[k] for k in keys if (assign or {}).get(k)), "")).strip()
            if not who:
                if required:
                    problems.append(f"choose who does “{n['title']}”")
                continue
            kept = next((b for b in n.get("barred") or [] if b["id"] == who), None)
            if kept:  # the engine would not let them take it: given it, it would wait on them for ever
                problems.append(f"“{n['title']}” may not go to {kept['name']}: {kept['why']}")
                continue
            gone = next((u for u in n.get("unreached") or [] if u["id"] == who), None)
            if gone:  # in the role, but out of the scope the work is about: not offered, and refused if typed
                problems.append(f"“{n['title']}”: {gone['name']} {gone['why']}, so cannot be given this work")
                continue
            if who not in {m["id"] for m in n["people"]}:
                named = (self.hub.db.members.get(who) or {}).get("name") or who  # people, not ids
                problems.append(f"“{n['title']}” is done by {'someone who is in the ' + self.hub.role_name(n['role']) + f': {named} does not' if n['role'] else f'a person here, and {named} is not one'}")
                continue
            picks.update(dict.fromkeys(keys, who))
        if problems:
            raise Invalid("; ".join(problems), problems)
        return picks

    def check_picks(self, run: dict, step, outcome: str, assign: dict, *, required: bool = False,
                    actor: dict | None = None) -> dict:
        """The people chosen for the work ``actor`` ending ``step`` with ``outcome`` sets going, checked: each one of
        the people ``assignments_needed`` offers for it (and, ``required``, every one chosen). Returns them by key."""
        return self.pick_problems(self.assignments_needed(run, step, outcome, actor), assign, required=required)

    @staticmethod
    def _holds_quietly(cond, ctx) -> bool:
        try:
            return bool(expr.holds(cond, ctx))
        except Exception:  # noqa: BLE001 - over what is not there yet
            return False

    def _render(self, value, ctx: dict):
        """``workflows.render``, naming who did a step where a sentence says it (``Hub.member``'s name)."""
        return wfmod.render(value, ctx, names=self._member_words)

    def _member_words(self, mid: str) -> str:
        row = self.hub.db.members.get(str(mid))
        return str((row or {}).get("name") or mid)

    def _live_ctx(self, run) -> dict:
        """The run's context plus ``record``: its record as it is now. Read fresh each time and never stored, so a
        step sees what earlier steps (and people) wrote. ``run.today`` is the organization's date as the step or edge is
        done, not the day the run began: a review approved a week after it started is in force from the approval."""
        rec = None
        if run.get("record") and "/" in str(run["record"]):
            rec = self.hub.records.read(*str(run["record"]).split("/", 1))
        ctx = run.get("ctx") or {}
        now = {**(ctx.get("run") or {}), "today": clock.local(self.instant(), self.zone()).date().isoformat()}
        return {**ctx, "run": now, "record": person_paths.People(self.hub).reading(rec) if rec else {}}

    @staticmethod
    def _ref_of(item):
        return item.get("reference") if isinstance(item, dict) and "reference" in item else item

    def _each_of(self, step, live):
        """What a step's ``for_each`` goes through: the list its placeholder names, or, for ``{{linked.<Type>.<field>}}``,
        the references of the records of that type (its family) whose reference field names the run's record, at most
        ``workflows.MAX_EACH`` of them (more is refused in words: the step goes through all or none)."""
        named = wfmod.linked_each(step.for_each)
        if not named:
            return self._render(step.for_each, live)
        tid, fname = named
        ref = (live.get("run") or {}).get("record")
        if not ref:
            raise ValueError(f"for_each: {step.for_each} reads the records that name this run's record, and it has none")
        found = self.hub._linked_for_check(ref, tid, fname, limit=wfmod.MAX_EACH)
        if len(found) > wfmod.MAX_EACH:
            rt = self.hub.record_type(tid)
            raise ValueError(f"for_each: more than {wfmod.MAX_EACH} {(rt.plural if rt else tid).lower()} name {ref} "
                             f"in {fname}; a step goes through {wfmod.MAX_EACH} records at most, so narrow them first")
        return [f"{x['record']['resourceType']}/{x['record']['id']}" for x in found]

    def writing_unread(self):
        """The one write under way of what an action worked out from an agent's answer (``nova/through.py``), or None."""
        return getattr(self._local, "writing", None)

    def about_to_write(self, ref: str, save_open: bool = False, fields=()) -> None:
        """An action that writes for ``through`` says which record it is about to write, before it does: it must be a draft, and it is marked.
        ``save_open``: what people have open in an editor is saved first, as theirs. ``fields``: which of its fields are written, where
        that is all that is."""
        if writing := self.writing_unread():
            writing.about_to(ref, save_open, fields)

    def _said_who_answered(self, run, step, params) -> None:
        """A parameter that says who answered (``who_did``) takes what the step writes as ``{{<work>.by}}`` of work of its own
        workflow, or nothing: checked with the workflow, and again here, as it runs. (What ``through`` writes, Nova says itself.)"""
        if step is None or not getattr(step, "action", None) or self.writing_unread() is not None:
            return
        specs = self.hub.pack.action_param_specs(step.action)[0]
        for sp in specs or ():
            name = sp.get("name")
            if sp.get("who_did") and (params or {}).get(name) not in (None, ""):
                if not wfmod.answering_work((step.params or {}).get(name), self.hub.workflow_of(run)[0]):
                    raise ValueError(f"{name} says who answered, so the workflow writes it as {{{{<work>.by}}}} of its own work, "
                                     f"and here it does not: nothing was done")

    def quotes_an_agent(self, names) -> bool:
        """Whether one of these parameters of the automation running is written from an agent's answer: it quotes work of this run
        (``{{<work>.…}}``) that an agent did. False where that can't be told."""
        run, step = getattr(self._local, "quoting", None) or (None, None)
        if step is None:
            return False
        wf = self.hub.workflow_of(run)[0]
        works = {s.id for s in wf.steps if s.kind in ("task", "gate")}
        said = [(step.params or {}).get(n) for n in names]
        if step.for_each and "{{each" in json.dumps(said, default=str):
            said.append(step.for_each)
        if agent_writes.of_an_agent(self, run, SimpleNamespace(params=said)):
            return True
        todo = [got for m in wfmod.TEMPLATE.finditer(json.dumps(said, default=str))
                if (root := m.group(1).partition(".")[0]) in works and (got := (run.get("ctx") or {}).get(root))]
        while todo:
            got = todo.pop()
            if isinstance(got, list):
                todo += got
            elif isinstance(got, dict):
                if got.get("by_kind") == "agent" or (self.hub.db.members.get(str(got.get("by") or "")) or {}).get("kind") == "agent":
                    return True
                todo += [v for v in got.values() if isinstance(v, (dict, list))]
        return False

    def _act(self, fn, run, step, params, actor, cause=None) -> dict:
        """Run one action (the one place every automation's and ``on_cancel`` action goes through). What an action stores
        (a comment, a track summary, a note, a notice's words meant for many, a field's value) is read by people the
        step was not done for, so its titles are worded for no one in particular, who is told only what is open to
        every reader, not for whoever's move happened to run the automation. A notice made for one person words its
        titles for them (``Mentions._send``, ``reading_as`` there), as before. Nobody is at a page while it runs, whoever's act there set it going."""
        self._said_who_answered(run, step, params)
        before, self._via = self._via, (run["id"], cause)  # the versions it writes name what set it going (``writers_of``)
        quoting, self._local.quoting = getattr(self._local, "quoting", None), (run, step)
        try:
            with self.hub.reading_as(None), acting.at_a_page(None):
                if step.action in agent_writes.KEEPS_WORDS:   # (a field limited since the workflow was approved)
                    refs = {"record": str(run.get("record") or ""), "each_record": str(self.each_now() or "")}
                    wf = self.hub.workflow_of(run)[0]
                    if why := agent_writes.kept_apart(
                            self.hub, step.params, refs, agent_writes.written_type(step, run.get("record"), params or {}),
                            lambda words: limited_values.of(self, run, wf, words, refs["each_record"], step.for_each)):
                        raise ValueError(why)
                if step.action == "context.set":   # kept beside the value for whatever quotes it
                    found_each = limited_values.of_params(self, run, self.hub.workflow_of(run)[0], step.params,
                                                          str(self.each_now() or ""), step.for_each)
                    kept = self._local.__dict__.setdefault("carried", {}).setdefault((run["id"], step.id), {})
                    for key, names in found_each.items():
                        kept[key] = sorted({*kept.get(key, ()), *names})
                if found := agent_writes.copying(self, run, step, params):
                    with self.hub.db:
                        return agent_writes.copy_on(self, run, step, params, found, lambda: fn(self, run, step, params, actor) or {})
                return fn(self, run, step, params, actor) or {}
        finally:
            self._via, self._local.quoting = before, quoting

    def telling_ctx(self, run: dict) -> dict:
        """What a step's parameters are filled from, as the step running now fills them (its ``for_each`` item included)."""
        live = self._live_ctx(run)
        if each := self.each_now():
            record = self.hub.records.read(*str(each).split("/", 1)) if "/" in str(each) else None
            live = {**live, "each": each, "each_record": record or {}}
        return live

    def inputs_came_from(self, run: dict, step) -> dict:
        """The limited fields behind each input a step gives to the run it starts."""
        given = (step.params or {}).get("input") if step else None   # (called with no step: nothing was filled in for it)
        wf = self.hub.workflow_of(run)[0]
        return limited_values.of_params(self, run, wf, given, str(self.each_now() or ""), step.for_each) if isinstance(given, dict) else {}

    def each_now(self):
        """What a step that is done for each of several (``for_each``) is doing now, or None."""
        return getattr(self._local, "each", None)

    def _for_each(self, run, step, fn, actor, live, cause=None):
        items = self._each_of(step, live)
        if items is None or items == "":
            items = []
        if isinstance(items, (str, dict)) and self._ref_of(items):  # one reference: a list of one
            items = [items]
        if not isinstance(items, list):
            raise ValueError(f"for_each: {step.for_each} is not a list")
        outputs, passed_over, rendered = [], [], []
        for item in items:
            each = self._ref_of(item)
            each_record = None
            if isinstance(each, str) and "/" in each:
                each_record = self.hub.records.read(*each.split("/", 1))
                if each_record is None:
                    raise ValueError(f"for_each: {each} does not exist")
            ctx = {**live, "each": each, "each_record": each_record or {}}
            if step.where and not expr.holds(step.where, ctx):
                passed_over.append(each)
                continue
            params = self._render(step.params, ctx)
            rendered.append(params)
            self._local.each = each
            try:
                outputs.append(self._act(fn, run, step, params, actor, cause))
            finally:
                self._local.each = None
        return {"each": outputs, "passed_over": passed_over}, rendered

    def cancel(self, actor: dict, run_id: str, reason: str) -> None:
        from .hub import Denied
        from .hub import Invalid
        run = self.run(run_id)
        why = self.cancel_refusal(actor, run)
        if why:
            raise Denied(why)
        with self.hub.db:
            run = self.run(run_id)
            if run["status"] != "running":
                raise Invalid(f"only running work can be cancelled; this is {run['status']}")
            run["status"] = "cancelled"
            self._save(run)
            self.hub.db.items.update({"run_id": run_id, "status": {"$in": ["open", "claimed", "held", "waiting"]}},
                                     {"$set": {"status": "cancelled", "updated_at": utcnow()}}, many=True)
            seq = self.hub.track.append(actor, "run.cancelled", run["record"] or "", run_id=run_id,
                                        data={"reason": reason})
            self.close_overdue_notices(actor, seq, run_id=run_id)
            self._on_cancel(run, actor, reason, seq)
            self._abandon(run, seq, who=actor)

    def cancel_refusal(self, actor: dict, run: dict) -> str | None:
        """Why ``actor`` may not cancel ``run``, in words, or None. A policy owner may; else whoever started it,
        until a step for one of the workflow's ``cancel_by`` roles is claimed: from then on only someone holding
        one of the roles whose step was claimed (a renewal a manager took up is the manager's to cancel). The installer
        (a seed being loaded, ``nova/seed_owner.py``) may: it is Nova's own code, never a request."""
        if actor.get("kind") == "installer" or self.hub.is_policy_owner(actor):
            return None
        try:
            wf = self.hub.workflow_of(run)[0]
        except Exception:  # noqa: BLE001 - a run whose workflow cannot be read: the plain rule
            wf = None
        guarded = set(getattr(wf, "cancel_by", None) or [])
        taken: list[str] = []
        if guarded:
            for ev in self.hub.db.events.find({"run_id": run["id"], "action": "item.claimed"}, sort=[("seq", 1)]):
                try:
                    role = wf.step((ev.get("data") or {}).get("step")).role
                except KeyError:
                    continue
                if role in guarded and role not in taken:
                    taken.append(role)
        if taken:
            if set(taken) & set(actor.get("roles") or []) or self.hub.key_for(actor, taken):
                return None
            return (f"its work was taken up by the {self.hub.role_name(taken)}: only that group or a policy owner may "
                    f"cancel it now")
        if run["started_by"] != actor["id"]:
            return "only whoever started it or a policy owner may cancel a run"
        return None

    def _on_cancel(self, run: dict, actor: dict, reason: str, cause: int) -> None:
        """The workflow's ``[[on_cancel]]`` actions, in the cancel's own transaction: one that fails refuses the
        cancel (``Invalid``), so a cancel never leaves the people it tells untold."""
        from .hub import Invalid
        try:
            wf = self.hub.workflow_of(run)[0]
        except Exception:  # noqa: BLE001
            return
        if not getattr(wf, "on_cancel", None):
            return
        hub = self.hub
        me = self.automation_actor(run)
        live = {**self._live_ctx(run), "cancel": {"reason": reason, "by": actor.get("name") or actor.get("id")}}
        for step in wf.on_cancel:
            if step.when and not expr.holds(step.when, live):
                continue
            fn = CORE_ACTIONS.get(step.action) or (hub.pack.actions.get(step.action) if hub.pack else None)
            params = self._render(step.params, live)
            try:
                if fn is None:
                    raise ValueError(f"there is no action {step.action!r}")
                output = self._act(fn, run, step, params, me)
            except Exception as exc:  # noqa: BLE001 - said in words, and nothing of the cancel is kept
                raise Invalid(f"it cannot be cancelled now: '{step.title}' did not go through ({exc})") from None
            hub.track.append(me, "action.ran", f"step:{step.id}", run_id=run["id"], cause=cause,
                             data={"step": step.id, "action": step.action, "params": params, "output": output,
                                   "on_cancel": True})

    def missing_for_move(self, run: dict, step_id: str) -> list[dict]:
        """For a failed step that moves the run's record (``state``): the fields its move requires that the record
        holds nothing in (spaces say nothing), as the record type's field definitions, in the move's order; [] when the
        step moves nothing or the move is not stopped for want of a value. The Stuck panel asks for each."""
        hub = self.hub
        ref = run.get("record") or ""
        try:
            step = hub.workflow_of(run)[0].step(step_id)
        except Exception:  # noqa: BLE001 - a workflow that cannot be read asks nothing
            return []
        if not step.state or "/" not in ref:
            return []
        rt = hub.record_type(ref.split("/", 1)[0])
        rec = hub.records.read(*ref.split("/", 1)) if rt is not None and rt.lifecycle else None
        if rec is None or step.state not in rt.states():
            return []
        rt = hub.type_for(rt, rec)
        now = schema.first(rec, rt.lifecycle["path"])
        t = rt.transition(now, step.state) if now != step.state else None
        blank = lambda v: (v.strip() if isinstance(v, str) else v) in (None, "", [], {})  # noqa: E731
        return [rt.field(n) for n in (t or {}).get("requires", [])
                if rt.field(n) and blank(schema.first(rec, rt.field(n)["path"]))]

    def _check_given(self, actor: dict, ref: str, rec: dict, names: list[str], carried: dict) -> None:
        """A retry's values are written by the workflow's move but are their giver's words: refused, as a screen that asks
        them is, where the giver may not write the field, open what it names or name that person."""
        from .hub import Denied
        hub = self.hub
        rt = hub.type_for(hub.record_type(ref.split("/", 1)[0]), rec)
        refusal = hub.asked_refusal(actor, rt, ref, rec)
        if why := next(filter(None, (refusal(rt.field(n)) for n in names)), None):
            raise Denied(why)
        after = copy.deepcopy(rec)
        for path, v in carried.items():
            after = schema.put(after, path, v)
        hub._check_refs_readable(actor, rt, after, rec)
        hub._check_people_named(actor, rt, after, rec, None)

    def retry(self, actor: dict, run_id: str, step_id: str, reason: str = "", values: dict | None = None) -> None:
        """Run a failed step again (after its module, block or the record it needed was fixed). Policy owners only:
        a retry acts with the workflow's authority, not the retrier's. ``values``: what the move of the record the step
        makes was missing (``missing_for_move``), by field name: written onto the record first, in the same go, so a
        value left out is asked for and the try goes on with it. Each is one ``actor`` may write (``_check_given``)."""
        from .hub import Denied, Invalid
        if not self.hub.is_policy_owner(actor):
            raise Denied("only a policy owner may retry a failed step")
        with self.hub.db:
            run = self.run(run_id)
            carried: dict = {}
            if values:
                ref = run.get("record") or ""
                asked = {f["name"]: f for f in self.missing_for_move(run, step_id)}
                rec = self.hub.records.read(*ref.split("/", 1)) if "/" in ref else None
                unknown = [k for k in values if k not in asked]
                if rec is None or unknown:
                    raise Invalid("the record is not missing " + ", ".join(unknown or ["anything"]))
                blank = lambda v: (v.strip() if isinstance(v, str) else v) in (None, "", [], {})  # noqa: E731
                empty = [asked[n]["label"] for n in asked if blank(values.get(n))]
                if empty:
                    raise Invalid(f"fill in {', '.join(empty)}")
                # written only as part of the move the step makes (``_move_record``), under that move's own checks: a plain
                # write of them with the run's authority would skip a locked record's refusal and a field's own rules
                carried = {asked[n]["path"]: str(v).strip() if isinstance(v, str) else v for n, v in values.items()}
                self._check_given(actor, ref, rec, list(values), carried)
            if run["status"] != "running":
                raise Invalid(f"only running work can be retried; this is {run['status']}")
            st = run["steps"].get(step_id)
            if not st or st["state"] != "failed" or st.get("failed_over"):
                wf, _ = self.hub.workflow_of(run)
                step = next((x for x in wf.steps if x.id == step_id), None)
                said = f"'{step.title}'" if step and step.title else "this step"  # as people see it, not its id
                if not st or st["state"] != "failed":
                    raise Invalid(f"{said} has not failed")
                raise Invalid(f"{said} failed and the record went on without it: it is not run again")
            tried = next((x for x in self.hub.workflow_of(run)[0].steps if x.id == step_id), None)
            run["steps"][step_id] = {"state": "pending", **({"attempt": st["attempt"]} if st.get("attempt") else {}),
                                     **({"came": True} if tried is not None and tried.at_state else {})}   # the record is there, whichever way it came
            self._save(run)
            if run.get("record") and actor.get("kind") == "person" and not acting.cause():
                self.hub.records.person_acted(run["record"])
            self.hub.db.items.update({"run_id": run_id, "step_id": step_id, "kind": "notice", "status": "open"},
                                     {"$set": {"status": "done", "updated_at": utcnow()}}, many=True)
            seq = self.hub.track.append(actor, "step.retried", f"step:{step_id}", run_id=run_id,
                                        data={"step": step_id, "error": st.get("error"), "reason": reason})
            before, self._retrying = self._retrying, (run_id, step_id, carried) if values else None
            try:
                self.advance(run_id, seq)  # in the same transaction: a worker's answer never lands halfway through it
            finally:
                self._retrying = before

    def _abandon(self, run: dict, cause: int, *, stranded_only: bool = False, who: dict | None = None) -> None:
        """A run about a record was cancelled: move the record where its lifecycle says abandoned work goes
        (its workflow's edge with ``on`` cancelled, else the type's ``abandoned``: a move of its own that needs no
        transition written for it; a state with neither, or named as its own target, stays where it is), unless other work on it is still open. ``stranded_only``: the run finished, on a way that
        never moved its record on (a request an assistant dealt with by phone): only a state that workflows alone leave is
        closed so. ``who`` cancelled it: where a way out with gates leads there too, they are asked of them (``move_gates``), so
        cancelling is no way round them."""
        ref = run.get("record") or ""
        if "/" not in ref:
            return
        hub = self.hub
        rt = hub.record_type(ref.split("/", 1)[0])
        if not rt:
            return
        if any(r["id"] != run["id"] for r in self.runs(record=ref, status="running")):
            return
        actor = self.automation_actor(run)
        rec = hub.records.read(*ref.split("/", 1))
        if rec is None:
            return
        rt = hub.type_for(rt, rec)   # (the workflow it follows says its states and where this goes, else its type)
        lc = rt.lifecycle
        if not lc or not lc.get("abandoned"):
            return
        if stranded_only and self._walked_again(run, rt, rec):
            return  # not stranded: its own workflow walks the next pass (``_re_enter``)
        st = schema.first(rec, lc["path"])
        to = lc["abandoned"].get(st)
        if to and stranded_only:
            exits = [t for t in lc["transition"] if st in t["from"]]
            to = to if exits and all(t["by"] == "workflow" for t in exits) else None
        if to and to != st:
            there = schema.put(rec, lc["path"], to)
            if stranded_only and (self._yet_to_begin(rt, rec, ref) or hub.move_gates(None, rt, ref, rec, there, offer=True)):
                return   # not left behind; or nobody is there to be told: it stays where it is
            hub.update_record(actor, ref, there, cause=cause, run_id=run["id"], _along=(None, who))

    # ------------------------------------------------------------------ blocks
    def block_of(self, run: dict, step):
        """The block a step uses, at the version pinned when the run started."""
        if not step.block:
            return None
        version = ((run["ctx"].get("run") or {}).get("blocks") or {}).get(step.block)
        return self.hub.block(step.block, version)[0]

    def _block_inputs(self, block, step, params: dict) -> dict:
        try:
            return coerce(block.inputs, params)
        except FieldError as exc:
            raise ValueError(f"the inputs for block {block.id!r} have problems: {'; '.join(exc.problems)}") from None

    def _run_block(self, run: dict, step, params: dict, *, actor: dict | None = None,
                   cause=None) -> tuple[dict, dict]:
        """Run a python or external block (or an own action): check its inputs, run it on its engine, check its
        outputs (an own action's writes are applied)."""
        block, engine, inputs, meta = self._block_call(run, step, params, cause)
        with acting.at_a_page(None):   # whoever's act there set it going
            return self._block_result(run, block, engine, engine.run(block, inputs, meta), step=step, actor=actor,
                                      cause=cause)

    # ------------------------------------------------------------------ actions that are records: the organization's own, and a module's
    def _is_own(self, run: dict, step) -> bool:
        """Whether the step runs an action that is a record. Where a module's Python has that name, the run does if it took up the
        organization's version as it started: work under way finishes on what it began with."""
        if step.action in (self.hub.pack.actions if self.hub.pack else {}):
            return step.action in visibility.own_pins(run)
        return self.hub.action_is_written(step.action)

    def _organizations_own(self, run: dict, step) -> bool:
        """Whether what the step runs is the organization's writing: an action of its own, or its version of a module's."""
        if not step.action or not self._is_own(run, step):
            return False
        aid, version = actionsmod.id_of(step.action), visibility.own_pins(run).get(step.action)
        row = self.hub.db.action_versions.get(f"{aid}@{version}") if version else None
        return step.action.startswith(actionsmod.PREFIX) or bool(row) and not row["module"]

    def _own_block(self, run: dict, step):
        """The action a step names, at the version pinned when the run started (as the track sealed it)."""
        version = ((run["ctx"].get("run") or {}).get("actions") or {}).get(step.action)
        a, row = self.hub.action(actionsmod.id_of(step.action), version)
        return actionsmod.OwnBlock(a, row["version"])

    def _own_call(self, run: dict, step, params: dict, cause=None) -> tuple:
        """What an own action is run with: its pinned version, its parameters (checked) and what the code is given. It
        works on the run's record, which must be of the action's type. Nothing is run."""
        hub = self.hub
        block = self._own_block(run, step)
        a = block.action
        if later := ((run.get("steps") or {}).get(step.id) or {}).get("later"):
            if why := self._no_longer_goes(run, a, later, cause):
                raise actionsmod.ActionRefused(why, actionsmod.details_of(block))
        try:
            checked = coerce(a.params, params)
        except FieldError as exc:
            raise actionsmod.ActionRefused(f"the parameters of {a.key} have problems: {'; '.join(exc.problems)}",
                                           actionsmod.details_of(block)) from None
        ref = str(run.get("record") or "")
        rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
        makes = not ref and self._makes(run, step)   # (the run's first automation: there is no record yet, and it is given none)
        if rec is None and not makes:
            raise actionsmod.ActionRefused(f"{a.key} works on a record, and this run has none",
                                           actionsmod.details_of(block))
        if rec is not None and not hub.is_a(ref.split("/", 1)[0], a.record):
            raise actionsmod.ActionRefused(f"{a.key} works on {a.record}, not on {ref.split('/', 1)[0]}",
                                           actionsmod.details_of(block))
        block.params = checked
        block.files = actionsmod.MAX_FILES_BYTES if any(a.file_fields(hub)) else 0
        rt = hub.record_type(ref.split("/", 1)[0])
        block.read = {f["path"]: schema.first(rec, f["path"]) for n in a.set if rt and rec and (f := rt.field(n))}
        block.follows = hub.reach(None).follows(ref if rec else "")   # (with no record yet: the usual specification)
        block.beyond = actionsmod.beyond_schemes(hub, a)
        read: dict[str, set[str]] = {}
        block.limits, block.given = limits.holding(hub, ref) if rec else set(), self._own_given(run, step, params, read)
        # what the steps it quotes read counts as read by it, where not everybody who reads the run's record reads that, or it cannot be told
        def open_to_all(r: str, names: set[str]) -> bool:
            was = hub.records.read(*r.split("/", 1))
            return (rec is not None and was is not None and not hub.restrictions.restricted(was) and not hub.in_force_rows([was])
                    and flows.within(flows.of_record(hub, ref), flows.of_record(hub, r, names, certain=True)))
        block.quoted = {r: names for r, names in read.items() if not open_to_all(r, names)}
        block.beyond = block.beyond or bool(block.quoted)
        block.said = self._own_said(step, params, rt)
        if rt is not None and not block.beyond:
            words = [(at, [f["name"] for f in at.fields]) for g in block.given if (at := hub.record_type(g.partition("/")[0])) is not None]
            words += [(rt, block.said)] if block.said else []
            block.beyond = (any(field_lines.guards(hub, rt, f) - {rt.scheme} for n in block.said if (f := rt.field(n)))
                            or actionsmod.carries_closer(hub, a, rt, words))
        block.given_limits = limits.holding(hub, *block.given)
        block.given_under = {given: hub.reach(None).follows(given) for given in block.given}
        block.asks = asksmod.Asks(hub, block, step, ref, self.automation_actor(run), cause, run["workflow_id"], run["id"])
        block.from_run = any(m.group(1) not in ("run.started_by", "run.started_by_kind")
                             for m in wfmod.TEMPLATE.finditer(json.dumps(step.params or {}, default=decimals.jsonable)))
        block.asks.run = run
        block.asks.saves = True   # (a step of a run: nothing shown, checked or tried is worked out here)
        block.asks.steered = bool(step.as_workflow) and agent_writes.steered(self, run, step)
        # (what it writes is marked as from outside when it fetches itself, or was given what an action fetched)
        block.asks.outside = bool(a.fetches or ((rec or {}).get("meta", {}).get("kept") or {}).get("fetched")) or self._reads_outside(run, step)
        flow = self.hub.workflow_of(run)[0]
        block.asks.outside = block.asks.outside or any(flow.step(sid).internet for sid in agent_writes.kept_of(flow, step))
        given = actionsmod.sandbox_input(hub, a, ref, rec, checked, self.now().date().isoformat(), utcnow())
        return block, actionsmod.OwnEngine, given, {"run": run["id"], "step": step.id, "version": block.version,
                                                    "params": checked}

    def _makes(self, run: dict, step) -> bool:
        """Whether the step is the one that makes the record its run is about (``start.makes``)."""
        return step is not None and self.hub.workflow_of(run)[0].makes == step.id

    def _reads_outside(self, run: dict, step) -> bool:
        """Whether the step reads what a step of this run answered that fetched from the internet, or was given what one fetched."""
        return step is not None and any(web_access.reads(step, sid) for sid in ((run.get("ctx") or {}).get("run") or {}).get("outside") or ())

    def _own_said(self, step, params: dict, rt) -> list[str]:
        """The fields of the run's record whose words a step's parameters give an own action."""
        named = {m.group(1).split(".")[1] for k, v in (step.params or {}).items() if not visibility.only_names(params.get(k))
                 for m in wfmod.TEMPLATE.finditer(json.dumps(v, default=decimals.jsonable)) if m.group(1).startswith("record.")}
        return [f["name"] for f in (rt.fields if rt is not None else ()) if f["path"].split(".")[0] in named]

    def _own_given(self, run: dict, step, params: dict, read: dict | None = None) -> list[str]:
        """The records, besides its own, whose words an own action's parameters may hold: those named in what the steps they quote gave or were
        shown, followed back, and in what they take from the run's input. A parameter that is a reference and no more only names a record, and
        who answered a step, and when, is of no record. Into ``read``, when it is given: each record those steps read, with the fields of it."""
        def quoted(values) -> set[str]:
            paths = (m.group(1).partition(".") for m in wfmod.TEMPLATE.finditer(json.dumps(values, default=decimals.jsonable)))
            return {head for head, _, rest in paths if rest not in visibility.ANSWERED}

        beyond = agent_writes.kept_of(self.hub.workflow_of(run)[0], step)   # (kept and shown count as the work's answer does)
        words = {k: v for k, v in (step.params or {}).items() if not visibility.only_names(params.get(k)) or (
            beyond and any(f"{sid}." in str(v) for sid in beyond))}
        steps, seen, todo = {s.id: s for s in self.hub.workflow_of(run)[0].steps}, set(), quoted(words)
        told: list = [params.get(k) for k, v in words.items() if "input" in quoted(v)]
        while todo:
            seen.add(sid := todo.pop())
            if (src := steps.get(sid)) is not None:
                told += [(run.get("ctx") or {}).get(sid), [d.get("ref") for d in self.sources_shown(run, sid)]]
                for r, names in ((((run.get("ctx") or {}).get("run") or {}).get("read_by") or {}).get(sid) or {}).items():
                    if read is not None:
                        read.setdefault(r, set()).update(names)
                todo |= quoted(src.params or {}) - seen
        own = str(run.get("record") or "")
        return [ref for ref in visibility.refs_named(self.hub, told, True) if ref != own]

    def _own_carries(self, run: dict, block, target: str, fields=()) -> bool:
        """Whether everybody who may open ``target`` (or read ``fields`` of it) may read all that the action was given, so that it may be
        written there (``nova/flows.py``): asked of the records themselves as they are now."""
        return flows.lets(self.hub, self._own_sources(run, block), target, fields, **block.when_read(str(run["record"] or "")))

    def _own_shut(self, run: dict, block, target: str, fields=()) -> str | None:
        """What an own action is refused with where what it was given of a record of one type may not go into one of another, or of its
        own: in words that name the types and quote nothing. None: no one record it was given stops it."""
        hub, then = self.hub, block.when_read(str(run["record"] or ""))
        into = schema.a_an(schema.mid_sentence(hub.record_type(target.partition("/")[0]).label))
        for ref, names in self._own_sources(run, block).items():
            if not flows.lets(hub, {ref: names}, target, fields, **then):
                one = schema.a_an(schema.mid_sentence(hub.record_type(ref.partition("/")[0]).label))
                return (f"not everybody who may read {into} may read all that the action was given of {one}: "
                        f"nothing was written")
        return None

    def _own_sources(self, run: dict, block) -> dict:
        """What the action was given, as ``flows.lets`` takes it: ``{record: field names, or None for any}``."""
        read = block.asks.read_for if block.asks is not None else {}
        recalled = block.asks.recalled if block.asks is not None else ()
        sources = {ref: None if ref in recalled else names for ref, names in read.items()}
        sources.update({ref: None for ref in block.given if ref not in sources})   # (named in a parameter: any field of it may be meant)
        for ref, names in block.quoted.items():
            sources[ref] = None if sources.get(ref, ()) is None else {*sources.get(ref, ()), *names}
        if own := str(run["record"] or ""):
            sources[own] = None if sources.get(own, ()) is None else {*sources.get(own, ()), *block.action.reads, *block.said}
        return sources

    def _own_writes_kept(self, run: dict, block, before: set[str], moves: bool, fields=()) -> None:
        """What an own action wrote on the record it works on (a field, a comment, its answer) is read by whoever may see that record: it does not
        put the record out of a limit on seeing (``before``: those that held for it), and brings it no words from under a limit that does
        not hold for it."""
        hub, ref = self.hub, str(run["record"])
        if moves and limits.missing(hub, before, on=ref):
            raise actionsmod.KeptApart("the action would put the record it works on where a limit on who may see it no longer holds: only a person does that")
        if block.asks is not None and block.asks.apart:
            raise actionsmod.KeptApart(f"the action was given a record {block.asks.apart}, and would write on the one it works on, which others may see")
        under = limits.missing(hub, {*block.given_limits, *limits.holding(hub, *block.given)}, on=ref)
        elsewhere = block.asks is not None and block.asks.elsewhere
        if (under or elsewhere or block.beyond) and not self._own_carries(run, block, ref, fields):
            if under:
                raise actionsmod.KeptApart("the action was given what another record says, which is limited to some people, and would write on the record it works "
                                           "on, which others may see: give it nothing from there, or have it make a record that is kept under the same limits")
            if not elsewhere and (shut := self._own_shut(run, block, ref, fields)):
                raise actionsmod.KeptApart(shut)
            raise actionsmod.KeptApart(f"the action was given a record {ELSEWHERE}, and would write on the one it works on, which others may see")

    def _own_change_kept(self, run: dict, block, ref: str, before: set[str], doing: str = "change", fields=()) -> None:
        """A record an own action changed says only what whoever may see it could have read where the action did, as one it makes does
        (``_own_scope_kept``): the same permission specification holds for it, and every limit on what the action was given. It stays under
        its own limits too (``before``). ``doing``: what is done to it, in the refusal's words."""
        hub = self.hub
        what = schema.a_an(schema.mid_sentence(hub.record_type(ref.partition("/")[0]).label))
        if block.asks.apart:
            raise actionsmod.KeptApart(f"the action was given a record {block.asks.apart}, and would {doing} {what}, which others may see")
        limited = f"the action was given what a record limited to some people says, and would {doing} {what}, which others may see"
        if limits.missing(hub, before, on=ref):   # (it does not leave its own limits)
            raise actionsmod.KeptApart(limited)
        types = [ref.partition("/")[0], str(run["record"] or "").partition("/")[0]]
        elsewhere = not permission_lines.alike(hub, hub.reach(None).follows(ref), block.follows, types)
        given = [*filter(None, [run["record"]]), *block.given]
        under = limits.missing(hub, {*block.limits, *block.given_limits, *limits.holding(hub, *given)}, on=ref)
        if (elsewhere or under or block.beyond or block.asks.elsewhere) and not self._own_carries(run, block, ref, fields):
            if not (under or elsewhere or block.asks.elsewhere) and (shut := self._own_shut(run, block, ref, fields)):
                raise actionsmod.KeptApart(shut)
            raise actionsmod.KeptApart(limited if under else f"the action would {doing} {what} where another permission specification holds than for the record it works on")

    def _own_apart_made(self, block, creates: list[dict]) -> None:
        """Nothing is made from what is kept apart, whoever would read it."""
        for made in creates if block.asks is not None and block.asks.apart else ():
            raise actionsmod.KeptApart(f"the action was given a record {block.asks.apart}, and would make "
                                       f"{schema.a_an(self.hub.record_type(made['type']).label)}, which others may see")

    def _own_scope_kept(self, run: dict, block, made: dict, ref: str) -> None:
        """A record the action made (``ref``, from ``made``) says what was read where one permission specification holds, or under some
        limits, only if it stands under them too, or everybody who may open it may read all of that (``_own_carries``). Asked of the record
        as it was made, in the step's transaction. The automation reaches every space and is on every list and every limit, so nothing else
        refuses this."""
        hub = self.hub
        label = schema.a_an(hub.record_type(made["type"]).label)
        types = [made["type"], str(run["record"] or "").partition("/")[0]]
        elsewhere = bool(block.follows) and not permission_lines.alike(hub, hub.reach(None).follows(ref), block.follows, types)
        held = {*block.limits, *block.given_limits, *limits.holding(hub, *filter(None, [run["record"]]), *block.given)}
        under = bool(held) and limits.missing(hub, held, on=ref)
        fields = [f["name"] for f in hub.record_type(made["type"]).fields if schema.first(made["data"], f["path"]) is not None]
        unread = block.asks is not None and block.asks.elsewhere
        if not (elsewhere or under or unread or block.beyond) or self._own_carries(run, block, ref, fields):
            return
        if under:
            raise actionsmod.KeptApart(f"the action would make {label} that people could see who may not see what "
                                       f"it read, which is limited to some people: what it makes must be kept under the same limits")
        if not (elsewhere or unread) and (shut := self._own_shut(run, block, ref, fields)):
            raise actionsmod.KeptApart(shut)
        raise actionsmod.KeptApart(f"the action would make {label} where another permission "
                                   f"specification holds than for the record it works on. Have it make that where the same one holds, or ask a "
                                   f"policy owner to give both spaces the same permission specification")

    def _take_limits(self, ref: str, source: str, cause) -> None:
        """A space an action made takes the limits ``source`` is under, as people set them, so it opens to nobody who cannot open that one: of
        those on seeing what does not hold already by where it is kept, and the one on changing ``source`` itself. Where there are none, none."""
        self.hub.limit_as(ref, [source], cause=cause)
        row = self.hub.db.records.get(source) or {}
        if change := (row.get("limits") or {}).get(limits.CHANGE):
            self.hub.write_limit(limits.NOVA, ref, limits.CHANGE, change["people"], change["groups"], f"As on {source}", cause=cause)

    def _own_result(self, run: dict, step, block, res: dict, actor: dict, cause) -> tuple[dict, dict]:
        """What an own action answered: its writes are checked against what it declared (a refusal keeps nothing) and
        then applied inside the step's savepoint as the automation: the record's fields, the records it makes, the
        comment. Returns the step's output and what the track keeps of the run."""
        a = block.action
        outside = bool(a.outside) or (block.asks is not None and block.asks.outside)   # (``outside``: its definition says what those words are)
        mark = (lambda ref: _mark_fetched(self, ref, a.title)) if outside else (lambda ref: None)
        told = block.asks is None or block.asks.kept()
        log = str(res.get("log") or "") if told else ""
        unread = bool(step.unread) and a.key.startswith(actionsmod.PREFIX)   # it writes an agent's words nobody has read
        if agent_writes.kept_of(self.hub.workflow_of(run)[0], step):   # (what its code printed may hold what the agent kept)
            log = ""
        going = block.asks.going if block.asks is not None else None
        try:
            answer = res.get("output")
            if going and isinstance(answer, dict):   # not done: it gives nothing back yet
                answer = {k: v for k, v in answer.items() if k != "output"}
            if isinstance(answer, dict) and "refuse" in answer and block.asks is not None and (going or any(True for _ in block.asks.changes_to_make())):
                raise ValueError("refuse: words, with nothing else beside it")
            # (how far it is, said by one that read as the workflow, would be shown to who may not read what it read)
            later = self._later(run, step, block, going, cause, told and not step.as_workflow) if going else None
            # (a space the definition names by name is the one its approval settled, by id and by nothing else)
            named = dataclasses.replace(a, limits_from=self.hub.limits_from_kept(actionsmod.id_of(a.key), block.version)) if a.limits_from else a
            writes = actionsmod.check_writes(self.hub, dataclasses.replace(named, output=[]) if going else named, answer,
                                             block.asks.wrote if block.asks is not None else 0)
            as_run = lambda fn, p, st=step: self._act(fn, run, st, p, actor, cause)  # noqa: E731
            changed, written, made_refs = [], {}, []
            by = agent_writes.author(self, run, step, cause) if unread else None
            # what it was given that nobody has read goes on as that: only into a draft, with the mark
            if block.asks is not None:
                taken = agent_writes.given_to(self.hub, run, block)
                mine = str(run["record"])
                taken[mine] = [*taken.get(mine, ()), *agent_writes.names_of(self.hub, mine, agent_writes.quoted(step.params).get("record", set()))]
                if found := agent_writes.carried(self.hub, taken):
                    unread, by = True, by or found["by"]
            says = {"by": by, "step": step.title or a.title, "run": run["id"]}
            wrote = bool(step.unread and by)   # its comments are words written after reading words from outside, and say so
            if unread and any(f["type"] == "attachment" and f["path"] in writes["set"] for f in self.hub.record_type(a.record).fields):
                raise actionsmod.KeptApart("the action writes a file, and what it was given holds an agent's words nobody has read: only the "
                                           "document control action that fills a template writes those into a file")
            if writes["moves"] and unread:
                raise actionsmod.KeptApart("an action moves no record when what it writes holds an agent's words nobody has read")

            def note(ref: str, names: list, *, words: bool) -> None:
                written[ref] = [*written.get(ref, ()), *(names or ["notice"])]
                if unread:
                    agent_writes.draft_only(self.hub, ref)
                if by:
                    agent_writes.mark(self.hub, ref, **says, fields=[n for n in names if n != "comment"], words=words)

            said_of_others = actionsays.Says(self, run, step, block, note=note, mark=mark, outside=outside, wrote=wrote, cause=cause)
            for ref, rt, new in block.asks.changes_to_make() if block.asks is not None else ():
                if unread:
                    agent_writes.draft_only(self.hub, ref)
                if by:   # before the write, so that nothing the write sets going finds it unmarked
                    agent_writes.mark(self.hub, ref, **says, fields=list(new), words=False)
                written[ref] = list(new)
                held = limits.holding(self.hub, ref)
                sets = {f["path"]: actionsmod.kept_value(self.hub, actor, rt, f, v) for n, v in new.items() if (f := rt.field(n))}
                why = {"_why": f"Written by the action {a.title}"} if any(rt.field(n)["type"] == "attachment" for n in new) else {}
                as_run(act_record_update, {"ref": ref, "set": sets, **why}, dataclasses.replace(step, params={"ref": ref}))
                self._own_change_kept(run, block, ref, held, fields=list(new))
                mark(ref)
                changed.append(rt.id)
            before = limits.holding(self.hub, *filter(None, [run["record"]]))
            own = [*((res.get("output") or {}).get("set") or {}), *(["comment"] if writes["comment"] else []), *(["notice"] if writes["notice"] else [])]
            if own:
                written[str(run["record"])] = [*written.get(str(run["record"]), ()), *own]
                if unread:
                    agent_writes.draft_only(self.hub, str(run["record"]))
                if by:
                    agent_writes.mark(self.hub, str(run["record"]), **says, fields=list((res.get("output") or {}).get("set") or {}),
                                      words=bool(writes["comment"] or writes["notice"]))
            def set_fields() -> None:
                if writes["set"]:
                    # the fields it sets are as the code read them: a person's edit made while it ran is not overwritten
                    now = self.hub.records.read(*str(run["record"]).split("/", 1)) or {}
                    moved = [p for p in writes["set"] if schema.first(now, p) != block.read.get(p)]
                    if moved:
                        raise ValueError(f"{', '.join(moved)} changed while the action ran: run it again")
                    # (a copy of the step with no params of its own: a parameter the action declares, such as ``ref``, is
                    # not the record.update parameter of that name)
                    shown = {f["path"] for f in self.hub.record_type(a.record).fields if f.get("show") is not False}   # (what no page shows is no news to who follows it)
                    rt = self.hub.record_type(a.record)
                    sets, why = dict(writes["set"]), {}
                    for f in rt.fields:
                        if f["type"] == "attachment" and f["path"] in sets:   # kept as a file a person adds is, with the same checks
                            sets[f["path"]] = actionsmod.kept_value(self.hub, actor, rt, f, sets[f["path"]])
                            why = {"_why": f"Written by the action {a.title}"}
                    as_run(act_record_update, {"set": sets, "_quiet": not shown & set(writes["set"]), **why}, dataclasses.replace(step, params={}))
                    mark(str(run["record"]))
                if run["record"] and (writes["set"] or writes["comment"] or writes["notice"] or any(v is not None for v in writes["output"].values())
                                      or later and later["words"]):
                    self._own_writes_kept(run, block, before, bool(writes["set"]),
                                          [f["name"] for f in self.hub.record_type(a.record).fields if f["path"] in writes["set"]]
                                          if not (writes["comment"] or writes["notice"]) and all(v is None for v in writes["output"].values()) else [])

            if not writes["later"]:
                set_fields()
            self._own_apart_made(block, writes["create"])
            for made in writes["create"]:
                made = {**made, "data": actionsmod.with_made(made["data"], made_refs)}
                ct = self.hub.record_type(made["type"])
                for f in ct.fields:
                    if f["type"] == "attachment" and (written := schema.first(made["data"], f["path"])):
                        made = {**made, "data": schema.put(made["data"], f["path"], actionsmod.kept_value(self.hub, actor, ct, f, written))}
                source = made.get("limits_from")
                if source in a.limits_from and (why := self.hub.limits_from_gone(actionsmod.id_of(a.key), block.version, source)):
                    raise ValueError(why)
                if source and not (block.asks is not None and block.asks.sees_space(source)):
                    raise ValueError(f"there is no space {source} for whoever set it going, so none can take its limits")
                new_ref = as_run(act_record_create, made)["reference"]
                if source:
                    self._take_limits(new_ref, source, cause)
                self._own_scope_kept(run, block, made, new_ref)
                mark(new_ref)
                made_refs.append(new_ref)
                if unread:   # (a workflow that starts on it may have moved it already)
                    agent_writes.draft_only(self.hub, new_ref)
                if by:
                    agent_writes.mark(self.hub, new_ref, **says, fields=[], words=True)
            if writes["later"]:   # it names records made just above: written once they are there, checked as any ``set`` is
                for path, spec in writes["later"].items():
                    writes["set"][path] = actionsmod.held_value(spec, actionsmod.with_made(writes["set"][path], made_refs))
                set_fields()
            if writes["comment"]:
                as_run(act_record_comment, {"by": block.params.get("by"), "body": writes["comment"], "outside": wrote, **({"fetched": True} if outside else {})})
            if writes["notice"]:
                if other := [r for p in writes["notice"]["text"] if isinstance(p, dict) for r in p.values() if r not in (str(run["record"]), *block.given)]:
                    raise ValueError(f"its notice names {', '.join(other)}, which it was not given")
                as_run(_tell_whoever_has, {**writes["notice"], **({"fetched": a.title} if outside else {})})
            said_of_others.comments(writes["comments"])
            left = said_of_others.notices(writes["notices"])
            moved_types = said_of_others.moves(writes["moves"], lambda name, p: as_run(act_record_update, p, actionsays.step_for(step, p["ref"])))
            if step.as_workflow and block.asks is not None:
                agent_writes.flows_kept(self.hub, run, block, step, written, made_refs)
            if block.asks is not None:
                block.asks.keep_it(run["id"], utcnow())
        except actionsmod.Refusal as exc:
            words = told or block.asks.given_nothing()
            refused = actionsmod.Refusal(str(exc) if words else actionsmod.NOT_SAID, actionsmod.details_of(block, log=log))
            refused.outside = outside
            raise refused from None
        except Exception as exc:  # noqa: BLE001 - a refusal of any kind keeps nothing and carries the run's details
            more = getattr(exc, "problems", None)
            said = f"{exc}: {'; '.join(more)}" if more and more != [str(exc)] else str(exc)
            raise actionsmod.ActionRefused(said if told or isinstance(exc, actionsmod.KeptApart) else actionsmod.NOT_SAID, actionsmod.details_of(block, log=log)) from None
        extra = {"action_version": block.version, "code_sha256": block.code_sha256, "runtime": "action",
                 "engine": actionsmod.OwnEngine.name,
                 "writes": {"set": sorted(writes["set"]), "create": [m["type"] for m in writes["create"]],
                            "comment": bool(writes["comment"]), **({"notice": True} if writes["notice"] else {}), **({"change": changed} if changed else {})}}
        if log:
            extra["log"] = log
        if outside:   # what it gives back is from outside to whatever later reads it (``_step_done``)
            extra["outside"] = True
        if block.asks is not None:   # what a later step that quotes its answer counts as having read (``_own_given``)
            extra["read_by"] = agent_writes.given_to(self.hub, run, block)
            if block.quoted:   # and what it was given that way itself
                for ref, names in block.quoted.items():
                    extra["read_by"][ref] = sorted({*extra["read_by"].get(ref, ()), *names})
        if step.as_workflow and block.asks is not None:   # who may be given its answer (``agent_writes.answer_closed``)
            given = agent_writes.given_to(self.hub, run, block)
            extra["read_for"] = given
        extra["writes"] |= {**({"comments": len(writes["comments"])} if writes["comments"] else {}), **({"tells": True} if writes["notices"] else {}),
                            **({"move": moved_types} if moved_types else {})}
        # over every go of one that goes on
        before_later = ((self.run(run["id"]).get("steps") or {}).get(step.id) or {}).get("later") or {}
        made = [*before_later.get("made", ()), *made_refs]
        untold = before_later.get("untold", 0) + len(left)
        output = dict(writes["output"])
        if self._makes(run, step) and not output.get("reference"):   # (the one of its own records the run is about from now on)
            mine = self.hub.workflow_of(run)[0].record
            output["reference"] = next((r for r in made_refs if self.hub.is_a(r.partition("/")[0], mine)), None)
        said = output.get("reference")
        if self._organizations_own(run, step) and self._makes(run, step) and said and output.get("made", True) \
                and (schema.ref_of(said) or str(said)) not in made:
            raise ValueError("the action answered with a record it did not make, for its run to be about: a run takes up only what the "
                             "action made, or nothing (made: false)")
        if not run["record"] and output:
            if self._makes(run, step) and output.get("reference") in made_refs:   # what it answers is read by whoever reads that record
                self._own_writes_kept({**run, "record": output["reference"]}, block, set(), False)
            elif not told:   # (nothing to say who may read it: its words are not kept)
                output = {k: v for k, v in output.items() if isinstance(v, bool)}
        if later:
            later |= {**({"made": made} if made else {}), **({"untold": untold} if untold else {})}   # (a count: no name is kept)
            extra["later"] = later
        else:
            if a.create and not any(p["name"] == "made" for p in a.output):
                output["made"] = made
            if untold:   # how many, and neither who nor why
                output["summary"] = ". ".join(filter(None, [str(output.get("summary") or "").strip().rstrip("."), actionsays.left_words(untold)]))
        return output, extra

    # ------------------------------------------------------------------ an action that goes on later (``goes_on``)
    def _later(self, run: dict, step, block, going: tuple, cause, told: bool) -> dict:
        """What is kept of a step whose action is not done: when it goes on, how far it says it is, and what a later go is held to."""
        minutes, words = going
        before = ((self.run(run["id"]).get("steps") or {}).get(step.id) or {}).get("later") or {}
        now = self.instant()
        goes = before.get("goes", 0) + 1
        since = before.get("since") or clock.stamp(now, self.zone())
        at = now + timedelta(minutes=minutes)
        if goes >= actionsmod.MAX_GOES:
            raise ValueError(f"it has run {goes} times and is not done: a step goes on at most {actionsmod.MAX_GOES} times")
        if at > _parse(since) + timedelta(days=actionsmod.MAX_GOING_DAYS):
            raise ValueError(f"it is not done, and a step goes on for at most {actionsmod.MAX_GOING_DAYS} days")
        if block.asks is not None and limits.missing(self.hub, {*block.given_limits, *limits.holding(self.hub, *block.given)}, on=str(run["record"])):
            told = False
        cause = before.get("cause", cause)
        return {"goes": goes, "since": since, "at": clock.stamp(at, self.zone()), "words": words if told else "", "cause": cause,
                "held": before["held"] if "held" in before else self._held_by_setter(run, cause),
                **({"model": before["model"]} if before.get("model") else acting.mark())}

    def _held_by_setter(self, run: dict, cause) -> dict | None:
        """What whoever set the step going may do that bears on it: may read the record, and may still do what set it going. None: the clock
        set it going, or Nova. A later go needs each of these that held at the first."""
        hub = self.hub
        ev = asksmod.set_going_by(hub, cause)
        if ev is None:
            return None
        member = hub.member(ev["actor"])
        ref, action = str(run.get("record") or ""), ev["action"]
        try:
            hub.read_record(member, ref)
            reads = True
        except Exception:  # noqa: BLE001 - refused, or not there for them
            reads = False
        held = {"member": member["id"], "reads": reads}
        data = ev.get("data") or {}
        if action == "run.started":
            held["may"] = bool(hub.can(member, "starter", f"workflow:{data.get('workflow')}"))
        elif action in ANSWERS and (item := hub.db.items.get(str(ev.get("subject") or "").partition(":")[2])):
            # (one task walks the workflow, so the item may be at another step by now: the event says which was answered)
            wf = hub.workflow_of(self.run(item["run_id"]))[0]
            step = wf.step(data.get("step") or item["step_id"])
            role = data.get("role")
            outcome = (data.get("output") or {}).get("outcome")
            edge = next((e for e in (wf.shape or {}).get("edges") or [] if e.get("id") == outcome and e.get("from") == step.at_state), None)
            held["may"] = bool(hub.takes_exit(member, step, role, edge["id"]) if edge else hub.takes_work(member, step, role))
        elif action == "step.retried":
            held["may"] = bool(hub.is_policy_owner(member))
        elif action.startswith("record."):
            held["may"] = bool(hub.may(member, {"record.transitioned": "move", "record.created": "create"}.get(action, "edit"), ref))
        else:
            held["groups"] = sorted(member.get("roles") or [])
        return held

    def _no_longer_goes(self, run: dict, a, later: dict, cause) -> str | None:
        """Why a later go of a step does not run, in words that name nobody and nothing, or None."""
        hub = self.hub
        if not hub.action_runs(a.id):
            return f"{a.title} is not an approved action any more, so it does not go on"
        if not (held := later.get("held")):
            return None
        stopped = "whoever set it going may no longer do what they did then, so it does not go on"
        member = hub.db.members.get(held["member"])
        if member is None or member.get("status") != "active":
            return stopped
        now = self._held_by_setter(run, cause)
        if now is None or now["member"] != held["member"] or any(held.get(k) and not now.get(k) for k in ("reads", "may")) \
                or set(held.get("groups") or ()) - set(now.get("groups") or ()):
            return stopped
        return None

    def _go_later(self, run_id: str, step, actor: dict, extra: dict, cause, more: dict | None = None) -> None:
        """Keep the step open until its action's next go (``_advance`` runs it again, woken by the clock as a wait is)."""
        later = {k: v for k, v in extra["later"].items() if k != "at"}
        at = extra["later"]["at"]
        run = self.run(run_id)
        st = run["steps"][step.id]
        run["steps"][step.id] = {"state": "waiting", "wake_at": at, "later": later,
                                 **{k: st[k] for k in ("came", "spent") if k in st},
                                 **({"model": later["model"]} if later.get("model") else {}), **(more or {})}
        self._save(run)
        self.hub.track.append(actor, "step.later", f"step:{step.id}", run_id=run_id, cause=cause,
                              data={"step": step.id, "action": step.action, "until": at, "words": later["words"], "go": later["goes"],
                                    **{k: extra[k] for k in ("action_version", "code_sha256", "writes", "log") if k in extra}})
        self._place(run_id, cause)

    def goes_on_words(self, st: dict) -> str:
        """How far a step that goes on says it is, and when it goes on."""
        said = (st.get("later") or {}).get("words")
        return (f"{said}, " if said else "") + f"goes on at {clock.shown(st['wake_at'], self.zone())}"

    def _block_call(self, run: dict, step, params: dict, cause=None) -> tuple:
        """What a block is run with: the block, its engine, its inputs (checked) and what the engine is told of the
        call. Nothing is run."""
        if self._is_own(run, step):
            return self._own_call(run, step, params, cause)
        block = self.block_of(run, step)
        inputs = self._block_inputs(block, step, params)
        return block, backend_for(block), inputs, {"run": run["id"], "step": step.id,
                                                   "version": (run["ctx"]["run"].get("blocks") or {}).get(block.id),
                                                   **({"record": self._block_record(run, block)} if block.protocol else {})}

    def _block_record(self, run: dict, block) -> dict:
        """What a block that takes a record is given of the run's: the fields its protocol names, and nothing else. A field the
        type keeps in a scheme of its own is never given to code or an engine, whose answer the record's readers see: refused
        when the workflow is approved (``Hub.block_lacks``), and here for a type changed since."""
        ref = str(run.get("record") or "")
        rec = self.hub.records.read(*ref.split("/", 1)) if "/" in ref else None
        rt = self.hub.record_type_for_reading(ref.split("/", 1)[0])
        if rec is None or rt is None:
            raise ValueError(f"the block {block.id!r} takes a record, and this run has none")
        try:
            if apart := self.hub.block_carries(block, rt):
                raise ValueError("; ".join(apart))
            return protocols.values(block.protocol, rt, rec)
        except ValueError as exc:
            raise ValueError(f"the block {block.id!r}: {exc}") from None

    def _block_result(self, run: dict, block, engine, res: dict, *, step=None, actor: dict | None = None,
                      cause=None) -> tuple[dict, dict]:
        """What a block's engine answered, as the step's output (checked) and what the track keeps of the call."""
        if isinstance(block, actionsmod.OwnBlock):
            return self._own_result(run, step, block, res, actor or self.automation_actor(run), cause)
        try:
            output = coerce(block.outputs, res.get("output") or {})
        except FieldError as exc:
            raise ValueError(f"block {block.id!r} answered with problems: {'; '.join(exc.problems)}") from None
        extra = {"block": block.id, "block_version": (run["ctx"]["run"].get("blocks") or {}).get(block.id),
                 "runtime": block.runtime, "engine": engine.name}
        if block.code:
            extra["code_sha256"] = block.code_sha256
        if res.get("log"):
            extra["log"] = res["log"]
        if res.get("ref"):
            extra["engine_ref"] = res["ref"]
        return output, extra

    def capability_of(self, run: dict, step) -> str | None:
        """What an agent's profile must list to do this step: its skill, or its prompt block's capability."""
        if step.block:
            return self.block_of(run, step).capability
        return step.skill or shownmod.skill_of(run)

    def skill_of(self, run: dict | None, step):
        """The skill behind a step (directly, or extended by its prompt block), at the version ``run`` started with; None
        when the step has none."""
        name = step.skill
        if step.block:
            name = self.block_of(run, step).extends
        name = name or shownmod.skill_of(run)
        if not name:
            return None
        version = ((run["ctx"].get("run") or {}).get("skills") or {}).get(name) if run else None
        return self.hub.skill(name, version)

    # ------------------------------------------------------------------ items
    # One item per run walks its workflow. It is made when the run starts (when the workflow has any step a person
    # does or waits on) and moves from step to step: offered to the step's role or person, then, while automations
    # run or a wait waits, shown as waiting and in nobody's to-do list. Steps people work at the same time, and a
    # step done once per person (``for_each``), get child items under it, each with its own key, which close back
    # into it. The item's ``history`` says who did which step, and when.
    STEP_KINDS = ("task", "gate", "wait")

    def open_duplicate(self, wf, record: str | None, values: dict, subject: str | None = None, space: str | None = None) -> dict | None:
        """The open run of ``wf`` that already has the value its ``trigger.one_open_per`` names, if any."""
        key = getattr(wf, "one_open_per", None)
        if not key:
            return None
        if key == "record":
            path, value = "record", record
        elif key == "subject":  # who the record is about
            path, value = "subject", subject
        else:
            path, value = f"ctx.input.{key[6:]}", values.get(key[6:])
        if isinstance(value, dict):
            value = value.get("reference") or None
        if value in (None, "", []):
            return None
        flt = {"workflow_id": wf.id, "status": "running", path: value, **({"space": space} if space else {})}
        within = getattr(wf, "one_open_within", None)
        if within:  # only the same submission twice: a run started a moment ago
            since = clock.real() - timedelta(seconds=wfmod.duration_seconds(within))  # as created_at
            flt["created_at"] = {"$gte": since.strftime("%Y-%m-%dT%H:%M:%S")}
        for name in getattr(wf, "one_open_same", None) or []:
            v = values.get(name[6:])
            flt[f"ctx.input.{name[6:]}"] = v.get("reference") if isinstance(v, dict) and "reference" in v else v
        for row in self.hub.db.runs.find(flt, sort=RUNS_OLDEST):
            ref = row.get("record") or ""
            if wf.one_open_while and ref != value and "/" in ref:
                # only while its record is still where the condition says (a request not yet booked)
                rec = self.hub.records.read(*ref.split("/", 1))
                if not rec or not expr.holds(wf.one_open_while, {"record": person_paths.People(self.hub).reading(rec)}):
                    continue
            return _plain(row)
        return None

    def _refuse_duplicate(self, wf, record, values, *, by_hand: bool, confirmed: bool,
                          subject: str | None = None, space: str | None = None) -> None:
        """``trigger.one_open_per``: a run started by hand while another open one has the same value is refused,
        unless the trigger allows another and the starter confirmed it. An event or a schedule always starts its run
        (a request that came in is never dropped)."""
        from .hub import Duplicate
        if not by_hand:
            return
        other = self.open_duplicate(wf, record, values, subject, space)
        if other is None or (confirmed and wf.allow_duplicate):
            return
        raise Duplicate(f"{wf.title} is already open for this", other, wf.allow_duplicate)

    def _run_item(self, run_id: str, wf, title: str, cause: int) -> str | None:
        if not any(s.kind in self.STEP_KINDS for s in wf.steps):
            return None  # automations only: nothing for anyone to see waiting
        item_id = _new_id("item")
        self.hub.db.items.insert(_item_doc(self.hub, id=item_id, run_id=run_id, kind="wait", title=title,
                                           status="waiting", cause=cause, persons_only=0))
        return item_id

    def due_moment(self, value) -> datetime | None:
        """When what is due by ``value`` is due, as an instant: a date at the end of that day in the organization, a time as
        it is. None when ``value`` is neither."""
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", value.strip()):
            value = value.strip() + "T23:59:00"  # a day: due by its end, as a person reads "due 26 December"
        elif isinstance(value, date) and not isinstance(value, datetime):
            value = datetime(value.year, value.month, value.day, 23, 59)
        return _moment(value, self.zone())

    def _due_by(self, run: dict, due: str) -> str | None:
        """When work due by a date (``due = "{{record.due}} - 2d"``) is due, as a track time: a date at the end of
        that day in the organization, a time as it is, then moved by the duration. None when the run's record (or what
        else it names) holds no date or time there: the work then has no due time."""
        m = wfmod.due_from(due)
        tz = self.zone()
        when = self.due_moment(wfmod.render(m.group(1), self._live_ctx(run)))
        if when is None:
            return None
        if m.group(2):
            secs = wfmod.duration_seconds(m.group(3))
            when += timedelta(seconds=secs if m.group(2) == "+" else -secs)
        return clock.stamp(when, tz)

    def _route(self, run: dict, step, person: str | None = None) -> dict:
        """Who a step's work goes to, and by when: role, assignee, persons_only, due_at, priority."""
        due_at = None
        if step.due and wfmod.due_from(step.due):  # by a date the record holds: worked out now, from what it says
            due_at = self._due_by(run, step.due)
        elif step.due:
            secs = wfmod.duration_seconds(step.due)
            tz = self.zone()  # counted in real time, from the instant: a due time across a clock change is not off
            due_at = clock.stamp(clock.utc(self.now(), tz) + timedelta(seconds=secs), tz)
        assignee = None
        who = person or (run["steps"].get(step.id) or {}).get("back_to")   # (whose answer an automation refused)
        if who is None and not step.assign_to:  # chosen by whoever made the move that set it going, used once
            key = f"{run['workflow_id']}/{step.id}"
            kept = run.get("picks") or {}
            who = self._picks.pop(key, None) or kept.get(key)
            if who and not self._picks_checked and self.not_by_bar(run, step, self.hub.member(who)):
                who = None
            if key in kept:
                kept.pop(key)
                self.hub.db.runs.set(run["id"], {"picks": kept})
        if who is None and step.assign_to:  # offered to that member only if they hold the step's role and are active
            who = self._render(step.assign_to, self._live_ctx(run))
            who = (who.get("reference") if isinstance(who, dict) else who) or ""
            who = str(who).split("/")[-1]
        if who is None and step.default_to:  # no move picked one (a record made, a revision a review asked for): the step's default
            live = self._live_ctx(run)
            who = next((w for w in self.default_people(step, live) if self._could_hold(w, step)), None)
        if who:
            try:
                m = self.hub.member(who)
            except Exception:  # noqa: BLE001
                m = None
            # the member named is given the work if they are an active person who takes it (one of the groups that take
            # the exits out of its state), an agent only if it could take this work (a step for people only, or a decision
            # a person signs, is never given to one): else it waits for the groups that take it
            if m and m["status"] == "active" and (
                    m["kind"] == "person" and self._may_be_given(m, step)
                    or (step.role and m["kind"] == "agent"
                        and self._agent_fits(m, step, self._agent_capability(step) or "", run=run))
                    or (m["kind"] == "agent" and shownmod.is_shown(run))):   # (that it may fill the screen in was asked: ``shown._who``)
                assignee = m["id"]
                if run.get("record") and kept_by_reach(self.hub, m, run["record"]):
                    assignee = None  # out of the scope the work is about: it waits for its role instead
        role, persons_only, assignee = self.waits_for(run, step, assignee)
        return {"role": role, "assignee": assignee, "persons_only": int(persons_only), "due_at": due_at,
                "priority": step.priority}

    def waits_for(self, run: dict, step, assignee: str | None = None) -> tuple[str | None, bool, str | None]:
        """The group that a step's work waits for, as the lists are now, and whether only people do it; and ``assignee``, or the one person
        who alone may be given it, where nobody was named."""
        role = step.role
        persons_only = bool(step.persons_only) or not (step.role or shownmod.is_shown(run)) or self._signed_screen(run, step)
        if run.get("record") and step.role and (self.hub.anyone_kept_out() or self.hub.restrictions.of_subject(
                self.hub.restrictions.subject_of_ref(run["record"]) or "")):
            role, people, assignee = self._directive_route(run, step, assignee)
            persons_only = persons_only or people
        # no agent may read the web now: people do it, in the step's people_role (when no person holds it, the work
        # stays where it is, for the agent once access is back on)
        if self.people_now(step) and self.hub.active_holders(step.people_role, persons_only=True):
            role, persons_only = step.people_role, True
        return role, bool(persons_only), assignee

    @staticmethod
    def _entry(step, route: dict, item_id: str, **more) -> dict:
        """One step in an item's history."""
        return {"step": step.id, "title": more.pop("title", step.title), "kind": step.kind, "role": route.get("role"),
                "assignee": route.get("assignee"), "started_at": utcnow(), "taken_at": None, "done_at": None,
                "by": None, "outcome": None, "due_at": route.get("due_at"), "escalated": 0, "item": item_id, **more}

    def hand_note(self, cause) -> str:
        """The Note on the move that handed work on, for the item of whoever it goes to: "Note from <name>: <words>".
        The move is the answer (a task's, a decision's) this work's ``cause`` leads back to, through the run's own
        automations (back round a loop to a stop of its own, a send-back, too) and the next pass a run that ends on a
        loop starts; the Note is the answer's ``comment`` (the optional Note of a
        dialog, of every module). Empty when that answer carried none. It is not a comment on the record: comments are
        written where a workflow says so (``record.comment``)."""
        hub = self.hub
        for _ in range(60):
            ev = hub.db.events.find_one({"seq": cause}, fields=["seq", "action", "actor", "cause", "data.output.comment"]) \
                if isinstance(cause, int) else None
            if ev is None:
                return ""
            if ev["action"] in ANSWERS:
                text = ((ev.get("data") or {}).get("output") or {}).get("comment")
                text = text.strip() if isinstance(text, str) else ""
                if not text:
                    return ""
                try:
                    who = hub.member(ev["actor"])["name"]
                except Exception:  # noqa: BLE001 - a member gone since: the id still says who
                    who = str(ev["actor"])
                return f"Note from {who}: {text[:2000]}"
            cause = ev.get("cause")
        return ""

    def _new_item(self, run: dict, step, cause: int, *, parent: dict, person: str | None = None, about: str = "") -> str:
        """A child item of the run's item (``parent``): a step people work beside another, or once per person, or a sub-task
        (``about``: which one, in its title)."""
        item_id = _new_id("item")
        title = f"{step.title}: {about}" if about else step.title
        route = self._route(run, step, person)
        self.hub.db.items.insert(_item_doc(
            self.hub, id=item_id, run_id=run["id"], step_id=step.id, kind=step.kind,
            title=run["title"], step_title=title, status="open", cause=cause,
            parent_id=parent["id"], step_started_at=utcnow(), marked=agent_writes.as_work_starts(self.hub, run),
            history=[self._entry(step, route, item_id, title=title)], note=self.hand_note(cause), **route))
        self.hub.db.items.update({"_id": parent["id"]}, {"$push": {"children": item_id, "wave": item_id},
                                                         "$set": {"updated_at": utcnow()}})
        if not route["assignee"] and (not route["role"] or not self.hub.step_holders(
                step, route["role"], persons_only=bool(route["persons_only"]))):
            self._nobody_holds(run, step, item_id, cause)
        else:
            self._nobody_may_take(run, step, item_id, cause)
        self._hand_told(run, step, route, cause, parent.get("history") or [])
        self.hub.wake_agents()
        return item_id

    def _move(self, run: dict, parent: dict, step, cause) -> None:
        """The run's item moves on to ``step``."""
        hub = self.hub
        route = self._route(run, step)
        parent = self.item(parent["id"])
        kids = [c["_id"] for c in hub.db.items.find({"_id": {"$in": parent.get("wave") or []},
                                                     "status": {"$in": list(OPEN_WORK)}}, fields=["_id"])]
        hub.db.items.set(parent["id"], {
            "step_id": step.id, "kind": step.kind, "step_title": step.title, "status": "open", "claimed_by": None,
            "note": self.hand_note(cause), "cause": cause, "escalated": 0, "escalate_next": None,
            "asked_again": None, "step_started_at": utcnow(), "marked": agent_writes.as_work_starts(hub, run),
            "waiting": "", "waiting_steps": [], "wave": kids, "history": (parent.get("history") or []) + [self._entry(step, route, parent["id"])],
            "updated_at": utcnow(), **route})
        if not route["assignee"] and (not route["role"] or not hub.step_holders(
                step, route["role"], persons_only=bool(route["persons_only"]))):
            self._nobody_holds(run, step, parent["id"], cause)
        else:
            self._nobody_may_take(run, step, parent["id"], cause)
        hub.work_given(run["id"], parent["id"], route["assignee"], self.automation_actor(run), cause)
        self._hand_told(run, step, route, cause, parent.get("history") or [])

    def _answer_event(self, cause) -> dict | None:
        """The answer (an ``item.completed`` or ``gate.decided`` event) this ``cause`` leads back to, through the run's own
        automations, as ``hand_note`` follows it; None when it leads to no person's answer (a start, a timer)."""
        for _ in range(60):
            ev = self.hub.db.events.get(cause) if isinstance(cause, int) else None
            if ev is None or ev["action"] in ANSWERS:
                return ev
            cause = ev.get("cause")
        return None

    def notes_ahead(self, rows: list[dict]) -> list[dict]:
        """``rows``, the items a list is about to give (``item_told``), once what is asked of the Note each came with is read for all of them:
        the events that lead back to the answers, a query for each step back, the runs of those, what they were given on, and the work the
        notices are about, with the records and the members they name. Read ahead only where a request keeps what it reads (``Store.reads_once``)."""
        db, told, said = self.hub.db, [r for r in rows if any(self._came_with(r))], [r for r in rows if r.get("says") or r.get("kind") in ("notice", "hold")]
        at, runs = {r["cause"] for r in told if isinstance(r.get("cause"), int)}, {r["run_id"] for r in (*told, *said)}
        for _ in range(60):
            evs = [ev for ev in at and db.events.prefetch(sorted(at)) or () if ev]
            runs |= {ev["run_id"] for ev in evs if ev["action"] in ANSWERS and ev.get("run_id")}
            at = {ev["cause"] for ev in evs if ev["action"] not in ANSWERS and isinstance(ev.get("cause"), int)}
            if not at:
                break
        read = [run for run in runs and db.runs.prefetch(sorted(runs)) or () if run]
        db.records.prefetch(sorted({run["record"] for run in read if "/" in str(run.get("record") or "")}.union(*map(notices.records_in, said))))
        db.members.prefetch(sorted(set().union(*map(notices.members_in, said))))
        works = {run["item"] for run in read if run.get("item")} if any(r.get("kind") == "notice" for r in (*told, *said)) else ()
        kids = [i for work in works and db.items.prefetch(sorted(works)) or () if work for i in work.get("children") or ()]
        if kids:
            db.items.prefetch(sorted(kids))
        return rows

    def runs_ahead(self, runs: list[dict]) -> list[dict]:
        """``runs``, which a list is about to give (``Hub.run_title``), once each and the records they are about are read for all of them, as ``notes_ahead``."""
        self.hub.db.runs.prefetch(r["id"] for r in runs)
        self.hub.db.records.prefetch(sorted({str(r.get(k)) for r in runs for k in ("record", "subject") if "/" in str(r.get(k) or "")}))
        return runs

    @staticmethod
    def _came_with(item: dict) -> tuple[bool, bool]:
        """Whether an item has the Note of the answer that handed it on, and whether it is a notice that says who did."""
        return (str(item.get("note") or "").startswith("Note from "),
                item.get("kind") == "notice" and bool(item.get("hands") or ". Note from " in str(item.get("title") or "")))   # (one from before ``hands`` was kept)

    def _hand_told(self, run: dict, step, route: dict, cause, before: list) -> None:
        """Work set going for a named person is told them: who gave it to them (a person's move picked them, or the
        workflow's own rule did) and, when it came back to them (they held this step before: ``before`` is the history
        of the work), the Note that came with it, which is its reason. Only for a person's task or decision, and not
        to the one who made the move. Who holds a role's queue is not told one by one: they see it in Your work."""
        who = route.get("assignee")
        if not who or step.kind not in ("task", "gate"):
            return
        if shownmod.is_shown(run):   # a screen an automation asked for: which one it is, and nothing when it opens for them now
            if not shownmod.said(run).get("opens"):
                its = notices.when(run["title"], "A screen", opens=[run["record"]] if "/" in str(run.get("record") or "") else [])
                self.told_of_work(run, step, who, ["\u201c", its, "\u201d is yours to do."], cause=cause if isinstance(cause, int) else None)
            return
        hub = self.hub
        ev = self._answer_event(cause)  # the answer that handed the work on: its person is who gave it
        by = (ev or {}).get("actor")
        if by == who or not hub.db.members.get(who):
            return
        giver = hub.member(by) if by and (ev or {}).get("actor_kind") == "person" and hub.db.members.get(by) else None
        note = self.hand_note(cause)  # "Note from <name>: <words>"
        on = self._given_on(cause)
        known = not on or on == (hub.db.runs.get(run["id"]) or {}).get("record") or hub.may_know_of(hub.member(who), on)
        back = any(e.get("step") == step.id and e.get("done_at") for e in before)
        what = ["\u201c", notices.step(step.id), "\u201d"]
        plain = [*what, " came back to you" if back else " is yours to do"]
        given = plain if not giver else [*plain, " from ", notices.who(giver)] if back else [notices.who(giver), " gave you ", *what]
        self.told_of_work(run, step, who, [notices.when([*given, f". {note}" if note else "."], [*plain, "."], came=True)],
                          cause=cause if isinstance(cause, int) else None, by=giver if known else None)

    def _given_on(self, cause) -> str | None:
        """The record the answer was given on that handed work on (``cause`` leads back to it, as in ``hand_note``): the work's own, or
        another one, as a package returned sets the work on its documents going again. None when no answer did, or one about none."""
        ev = self._answer_event(cause)
        on = (self.hub.db.runs.get(ev["run_id"]) or {}).get("record") if ev and ev.get("run_id") else None
        return on if "/" in str(on or "") else None

    def _has_work(self, member: dict, item: dict) -> bool:
        """Whether the work of ``item`` is with ``member`` now: given to them, or taken by them. Of a notice, the work it is about."""
        works = [item]
        if item.get("kind") == "notice":   # the run's item, or, of steps at the same time, one under it
            run = self.hub.db.items.get(self.run(item["run_id"]).get("item")) or {}
            works = [w for w in (run, *self.hub.db.items.get_many(run.get("children") or ())) if w and w.get("step_id") == item.get("step_id")]
        return any(w.get("status") in OPEN_WORK and member["id"] in (w.get("assignee"), w.get("claimed_by")) for w in works)

    def work_told(self, member: dict, item: dict, reach=None) -> bool:
        """Whether what somebody said of the work of ``item`` as they passed it on is ``member``'s to read: they may know of the record it is
        about, or have the work (``_has_work``)."""
        on = str(self.run(item["run_id"]).get("record") or "")
        return "/" not in on or self.hub.may_know_of(member, on, reach) or self._has_work(member, item)

    def note_told(self, member: dict, item: dict, reach=None) -> bool:
        """Whether the Note that came with ``item``, and who gave the work, is ``member``'s to read: they may know of the record that was
        said on (``_given_on``, ``Hub.may_know_of``), or have the work (``_has_work``) and it is about that very record. Being
        in a group that may take it is not enough."""
        on = self._given_on(item.get("cause"))
        return not on or self.hub.may_know_of(member, on, reach) or on == self.run(item["run_id"])["record"] and self._has_work(member, item)

    def item_told(self, member: dict | None, item: dict, reach=None, viewer=None) -> dict:
        """``item`` as ``member`` reads it: a notice in words for them (``nova/notices.py``), the step it is at only when they may see it
        (``visibility.Viewer.step_visible``) or have the work (else ``visibility.HIDDEN_STEP``), and the Note that came with it only when it is theirs
        (``note_told``). Asked whenever it is read, never only when it is written, so it holds for an item
        stored before, and from the moment what they may open changes. The item itself when all of it is told. ``None`` (the hub itself) is
        told all. ``reach``: theirs, when the caller has it; ``viewer``: theirs (``visibility.Viewer``), for a caller with a list of items."""
        viewer = viewer or visibility.Viewer(self.hub, member, reach)
        noted, _ = self._came_with(item)
        if noted and member is not None and not self.note_told(member, item, viewer.reach()):
            item = {**item, "note": ""}
        if item.get("says") or item["kind"] in ("notice", "hold"):
            return notices.told(viewer, item)
        if item.get("step_title") and item.get("status") != "waiting" and not notices.sees(viewer, item, item.get("step_id")):   # (what waits: ``wait_given``)
            item = {**item, "step_title": visibility.HIDDEN_STEP}
        return item

    def _people_of(self, run: dict, step) -> list[str]:
        """The members a step done once per person is for: its ``for_each``, as member ids."""
        got = self._render(step.for_each, self._live_ctx(run))
        if got is None or got == "":
            got = []
        if not isinstance(got, list):
            got = [got]
        out = []
        for g in got:
            g = self._ref_of(g)
            g = str(g or "").split("/")[-1]
            if g and g not in out:
                out.append(g)
        return out

    def _place(self, run_id: str, cause) -> None:
        """Put the steps that became active on the run's item: one alone moves the item on; steps at the same time
        (or once per person) become child items; with nothing for a person, the item shows what it waits on."""
        hub = self.hub
        run = self.run(run_id)
        if not run.get("item"):
            return
        parent = self.item(run["item"])
        wf, _ = hub.workflow_of(run)
        free = parent["status"] == "waiting"
        ready = [s for s in wf.steps if run["steps"][s.id]["state"] == "active" and not run["steps"][s.id].get("item")]
        single = [s for s in ready if not s.for_each and not s.subtasks]
        if ready and parent.get("wave"):
            # a new wave of work: the pieces finished before it are no part of it ("waiting on 2 of 4" counts what is
            # still open and what this wave made, never the earlier state's finished ones). Where a piece of this
            # state's work becomes ready after others of it finished, those finished are still part of the wave
            # ("1 of 3", not "1 of 1"): the pieces its own steps are still set going as, in the state being placed
            here = {s.at_state for s in ready if s.at_state}
            mine = {i for x in wf.steps if x.at_state in here and (st := run["steps"][x.id])
                    for i in [st.get("item"), *(st.get("each") or [])] if i}
            parent["wave"] = [c["_id"] for c in hub.db.items.find(
                {"_id": {"$in": parent["wave"]}}, fields=["_id", "status"])
                if c.get("status") in OPEN_WORK or c["_id"] in mine]
            hub.db.items.set(parent["id"], {"wave": parent["wave"]})
        for s in ready:
            st = run["steps"][s.id]
            at = st.pop("cause", None) or cause
            if s.for_each:
                st.update(item=parent["id"], each=[self._new_item(run, s, at, parent=parent, person=p)
                                                   for p in st.pop("people", [])])
            elif s.subtasks:  # always an item of its own, so each one done stays to be seen, with who did it
                st["item"] = self._new_item(run, s, at, parent=parent, about=st.get("about") or "")
            elif free and len(single) == 1:
                self._move(run, parent, s, at)
                st["item"] = parent["id"]
                free = False
            else:
                st["item"] = self._new_item(run, s, at, parent=parent)
        if ready:
            self._save(run)
            hub.wake_agents()
        if free:
            self._show_waiting(run, wf, parent["id"])

    def _show_waiting(self, run: dict, wf, item_id: str) -> None:
        """The run's item between people's steps: what it waits on, in words (its child items, a wait's time, a
        step that stopped), with the step each part is about beside them (``_waiting_parts``)."""
        hub = self.hub
        parent = self.item(item_id)
        if parent["status"] != "waiting":
            return
        parts = self._waiting_parts(run, wf, parent)
        step = next((s for s in wf.steps if run["steps"][s.id]["state"] == "waiting"), None)
        hub.db.items.set(item_id, {"waiting": "; ".join(x[2] for x in parts), "waiting_steps": parts, "kind": "wait", "step_id": step.id if step else "",
                                   "step_title": step.title if step else "", "role": None, "assignee": None,
                                   "claimed_by": None, "due_at": None, "escalated": 0, "escalate_next": None,
                                   "persons_only": 0, "resting": bool(_waits(run)["resting"]),
                                   "updated_at": utcnow()})

    # how the line on what work waits for says a step in each of these states
    WAIT_WORDS = {"waiting": "waiting: {}", "failed": "stopped: {} failed", "running": "under way: {}", "queued": "in the queue: {}"}

    def _waiting_parts(self, run: dict, wf, parent: dict) -> list[list[str]]:
        """What the work waits for, part by part: ``[the step it is about ("" for none), its state, the words]``. Whoever tells
        it to somebody asks of each step whether it is theirs to see (``wait_given``)."""
        wave = parent.get("wave") or []
        still = self.hub.db.items.count({"_id": {"$in": wave}, "status": {"$in": list(OPEN_WORK)}}) if wave else 0
        subs = [(s, st) for s in wf.steps if s.subtasks and (st := run["steps"][s.id])["state"] == "active"]
        parts = [[s.id, "active", f"{s.title}: {len(st.get('over') or [])} of {len(st.get('over') or []) + 1 + len(st.get('planned') or [])} done"]
                 for s, st in subs]
        others = len(wave) - len(subs)   # the sub-tasks count themselves
        if still > len(subs) or still and not subs:
            parts.append(["", "", f"waiting on {still - len(subs)} of {others}"])
        tz = self.zone()
        for state, words in self.WAIT_WORDS.items():
            for s in wf.steps:
                if run["steps"][s.id]["state"] == state:
                    st = run["steps"][s.id]
                    wake = st.get("wake_at") if state == "waiting" else None
                    said = f"{s.title}: {self.goes_on_words(st)}" if wake and st.get("later") else None
                    parts.append([s.id, state, said or (f"waiting until {clock.shown(wake, tz)}" if wake else words.format(s.title))])
        return parts

    def wait_given(self, member: dict | None, item: dict, viewer=None) -> dict:
        """``item``, which waits between people's steps, as ``member`` is told of it: in the line on what it waits for (``waiting``) and in
        the title of the step it is at, a step is named only to whoever may see it (``visibility.Viewer.step_visible``); any other
        is "a step you may not see", with no time and no count. Every page, list, tool and refusal that tells the line takes it from here.
        ``None`` (the hub itself) is told all. ``viewer``: theirs, as in ``item_told``."""
        if member is None or item.get("status") != "waiting":
            return item
        viewer = viewer or visibility.Viewer(self.hub, member)
        wf = viewer.workflow_of_run(item["run_id"])
        parts = item.get("waiting_steps")
        if not parts and item.get("waiting"):   # a line written with no steps kept beside it
            parts = self._waiting_parts(self.run(item["run_id"]), wf, item) if wf else [["?", "waiting", ""]]
        kept = {sid for sid in (*(p[0] for p in parts), item.get("step_id")) if sid and not (wf and viewer.step_visible(wf, sid)[0])}
        if not kept:
            return item
        told = [["", state, self.WAIT_WORDS.get(state, "under way: {}").format(visibility.HIDDEN_STEP)] if sid in kept else [sid, state, words]
                for sid, state, words in parts]
        told = [p for n, p in enumerate(told) if p not in told[:n]]   # several of a kind are said once
        return {**item, "waiting": "; ".join(p[2] for p in told), "waiting_steps": told,
                "step_title": visibility.HIDDEN_STEP if item.get("step_id") in kept else item.get("step_title")}

    def _hist_note(self, run: dict, step, *, done: bool = True, outcome: str | None = None,
                   by: str | None = None) -> None:
        """An automation or a wait in the run's item's history."""
        if not run.get("item"):
            return
        now = utcnow()
        entry = self._entry(step, {"role": step.role}, run["item"], done_at=now if done else None, by=by,
                            outcome=outcome)
        self.hub.db.items.update({"_id": run["item"]}, {"$push": {"history": entry}})

    def _hist_update(self, item_id: str, step_id: str, **fields) -> dict | None:
        """Update the last open entry of a step in an item's history; the entry as it is now."""
        row = self.hub.db.items.get(item_id)
        if not row:
            return None
        hist = list(row.get("history") or [])
        for e in reversed(hist):
            if e.get("step") == step_id and not e.get("done_at"):
                e.update(fields)
                self.hub.db.items.set(item_id, {"history": hist})
                return e
        return None

    def _hist_close(self, run: dict, step_id: str, **fields) -> None:
        if run.get("item"):
            self._hist_update(run["item"], step_id, done_at=utcnow(), **fields)

    def _did(self, run: dict, step_id: str, mid: str) -> bool:
        """Whether this member did that step of the run: by its items' step history (any child too), the run's own
        record of the step's answer, or by approving an agent's answer to it that was held for them (``_approved``):
        whoever let an agent's high-risk work through answered for it, as if they had done it. Work a workflow finished
        for a person (``record.advance``: the step's ``by`` is the workflow) keeps who held it as the entry's
        ``holder``, and that person did it as far as ``not_by`` goes."""
        if self._answered(run["ctx"].get(step_id), mid):
            return True
        for row in self.hub.db.items.find({"run_id": run["id"], "kind": {"$nin": ["notice", "hold"]}},
                                          fields=["history"]):
            if any(e.get("step") == step_id and mid in (e.get("by"), e.get("holder")) for e in row.get("history") or []):
                return True
        return self._approved(run, step_id, mid) or self._did_before(run, step_id, mid)

    @staticmethod
    def _answered(answer, mid: str) -> bool:
        return isinstance(answer, dict) and mid in (answer.get("by"), answer.get("approved_by"))

    def _approved(self, run: dict, step_id: str, mid: str) -> bool:
        """Whether this member approved an agent's answer to that step of the run that was held for them."""
        return bool(self.hub.db.items.count({"run_id": run["id"], "kind": "hold", "step_id": step_id,
                                             "claimed_by": mid, "output.decided": "approve"}))

    def _did_before(self, run: dict, step_id: str, mid: str) -> bool:
        """A record's earlier passes (``run.previous``: an action reopened, a request sent back) are one piece of
        work: whoever did the step in any pass before this one is kept off a ``not_by`` naming it, all the way back
        along the chain of passes, not only in the last pass that did it. The piece of work ends where a pass put the
        record in use (its lifecycle's ``in_use``: a document released): a pass after that is the next revision, so who
        wrote an approved revision may approve the next one, and two controllers never lock each other out.

        A pass before the record was moved to another space may be another workflow's (``nova/move_space.py``), whose steps are
        its own: where it has none of that name, whoever did any of its tasks did what comes before."""
        seen, own = {run["id"]}, run["workflow_id"]
        while True:
            prev = ((run.get("ctx") or {}).get("run") or {}).get("previous")
            if not prev or prev in seen or len(seen) > 200:
                return False
            seen.add(prev)
            run = self.hub.db.runs.get(prev)
            if run is None or self._put_in_use(run):
                return False
            ids = {step_id} if run["workflow_id"] == own else self._stands_for(run, step_id)
            if any(self._answered(run["ctx"].get(sid), mid) or self._approved(run, sid, mid) for sid in sorted(ids)):
                return True
            for row in self.hub.db.items.find({"run_id": run["id"], "kind": {"$nin": ["notice", "hold"]}},
                                              fields=["history"]):
                if any(e.get("step") in ids and mid in (e.get("by"), e.get("holder"))
                       for e in row.get("history") or []):
                    return True

    def _stands_for(self, run: dict, step_id: str) -> set[str]:
        """The steps of another workflow's run that count as ``step_id`` for who did it: the one of that name, else every task."""
        try:
            steps = self.hub.workflow_of(run)[0].steps
        except Exception:  # noqa: BLE001 - a workflow no longer kept: by the name alone
            return {step_id}
        return {step_id} if any(s.id == step_id for s in steps) else {s.id for s in steps if s.kind == "task"}

    def _put_in_use(self, run: dict) -> bool:
        """Whether this run moved its record into its lifecycle's ``in_use`` state (a step landing there ran)."""
        ref = run.get("record") or ""
        rt = self.hub.record_type_for_reading(ref.split("/", 1)[0]) if "/" in ref else None
        rt = self.hub.type_at(rt, ref) if rt is not None else None
        in_use = ((rt.lifecycle or {}).get("in_use") if rt is not None else None)
        if not in_use:
            return False
        try:
            wf = self.hub.workflow_of(run)[0]
        except Exception:  # noqa: BLE001 - a workflow no longer kept: no pass is known to have put it in use
            return False
        landing = [f"step:{s.id}" for s in wf.steps if s.state == in_use]
        return bool(landing) and bool(self.hub.db.events.find_one({"run_id": run["id"], "action": "action.ran",
                                                                    "subject": {"$in": landing}}))

    @staticmethod
    def what(item: dict) -> str:
        """What an item is about, in words: the step it is at, else its title."""
        return item.get("step_title") or item.get("title") or ""

    def _nobody_holds(self, run: dict, step, item_id: str, cause: int) -> None:
        """Work for groups nobody switched on is in, or work no group may take (and, for a step with no way out to take, one
        person's own work whose person is not an active person here), is never left to wait unseen: it is raised with the step's escalation role (a
        person's own work has none: the organization's), or, when nobody holds that either, with each policy owner on
        duty."""
        hub = self.hub
        if hub.everyone_alone_takes(step):  # it waits in each person's inbox, held by no group: raised only where all are kept out
            return self._nobody_may_take(run, step, item_id, cause)
        what = "Urgent: " if step.priority == "urgent" else ""
        gone = self.nobody_named(run, step.assign_to)   # it was for one person, and why there is none
        named = ["\u201c", notices.step(step.id), "\u201d"]
        text = ([f"{what}nobody on duty is in the {hub.role_name(step.takers)}: ", *named, f" is waiting ({item_id})"]
                if step.role else  # no group may take its exits
                [what, *named, f" is one person's own work, and {gone or 'they are not an active person here'}: it is waiting ({item_id})"]
                if step.assign_to and not step.exits else
                [f"{what}no group may take the ways out of the state ", *named, f" is the work of{', and ' + gone if gone else ''}: it is waiting "
                 f"({item_id}). A policy owner lists the groups on the workflow's Access tab, or on the record type's Move list"])
        seq = hub.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "item.unstaffed",
                               f"item:{item_id}", cause=cause,
                               data={"role": step.role, "escalated_to": step.escalate_to, "priority": step.priority})
        self.alert(run, step, text, role=step.escalate_to, cause=seq)

    def blocked_holders(self, item: dict) -> list[tuple[dict, str]] | None:
        """When people on duty hold an open task's or decision's role but none of them may take it (separation of
        duties: each wrote the record, or did an earlier step), each of them with why; None when someone may (or
        the role is held by nobody: ``_nobody_holds`` raises that). Work that everyone alone takes is held by every person."""
        if item.get("kind") not in ("task", "gate") or item.get("status") not in OPEN_WORK:
            return None
        if not item.get("role") and (item.get("assignee") or not item.get("run_id")
                                     or not self.hub.everyone_alone_takes(self.step_of(item)[2])):
            return None
        holders = self._item_holders(item, persons_only=bool(item.get("persons_only")))
        free = {**item, "status": "open", "claimed_by": None, "assignee": None}
        out = []
        for m in holders:
            ok, why = self.eligibility(m, free)
            if ok:
                return None
            out.append((m, why))
        return out or None

    def could_take(self, member: dict, item: dict, reach=None) -> bool:
        """Whether this member could take the work if nobody had it."""
        return self.eligibility(member, {**item, "status": "open", "claimed_by": None, "assignee": None}, reach)[0]

    def kept_from_all(self, item_id: str, kind: str, cause: int | None, reach) -> None:
        """Who may open the record of this work, or change it (``kind``: ``limits.KINDS``), was limited. Where an agent takes it that is kept
        out, it goes to people, as work made now does (``_directive_route``); and where everyone who takes it is kept out, it is raised, once.
        ``reach(member)``: the Reach of each, made once for all the work that is asked about."""
        item = self.item(item_id)
        run, _, step = self.step_of(item)
        if item["status"] == "open" and not item["assignee"] and step.role and item["role"] == step.role and not item["persons_only"]:
            role, people, _ = self._directive_route(run, step, None)
            if people:
                self.hub.db.items.set(item_id, {"role": role, "persons_only": 1, "updated_at": utcnow()})
                item = self.item(item_id)
        if self.holder(item) or not item["role"]:
            return
        holders = self._item_holders(item)
        why = "they may not open it" if kind == "see" else "they may not change it"
        if holders and not any(self.could_take(m, item, reach(m)) for m in holders) and not self.hub.db.items.exists(
                {"kind": "notice", "output.about": f"item:{item_id}", "status": {"$in": ["open", "claimed"]}}):
            self._nobody_may_take(run, step, item_id, cause, [(m, why) for m in holders])

    def _nobody_may_take(self, run: dict, step, item_id: str, cause: int | None, blocked: list[tuple[dict, str]] | None = None) -> None:
        """Work whose role is held, but by nobody who may take it (each holder is kept out by separation of duties, or may not open what it
        is about), never waits unseen: each policy owner on duty who may open it is told by name, with who is kept out and why, else
        whoever is next (``alert``), and ``item.blocked`` goes on the track. Someone must give the role to another person."""
        if step.kind not in ("task", "gate"):
            return
        item = self.hub.db.items.get(item_id)
        blocked = blocked or (self.blocked_holders(_plain(item)) if item else None)
        if not blocked:
            return
        hub = self.hub
        who = [x for m, why in blocked for x in ("; ", notices.who(m), " (", *(["they may not open it"] if kept_by_reach(hub, m, run.get("record")) else
                                                                              getattr(why, "pieces", [why])), ")")][1:]
        seq = hub.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "item.blocked",
                               f"item:{item_id}", run_id=run["id"], cause=cause,
                               data={"role": step.role, "kept_out": [{"member": m["id"], "why": why}
                                                                     for m, why in blocked]})
        text = ["Nobody may take \u201c", notices.step(step.id), f"\u201d ({item_id}): {'everyone in the ' + self.hub.role_name(step.role) if step.role else 'every person'} is "
                "kept out: ", *who, f". {'Give the group to someone else.' if step.role else 'Someone else is needed to do it.'}"]
        sees = self._sees(run)
        owners = [m["id"] for m in hub.policy_owners() if sees(m["id"])]
        for mid in owners:
            self._notice(run, step, text, assignee=mid, cause=seq, priority="urgent", about=f"item:{item_id}")
        if not owners:
            self.alert(run, step, text, role=step.escalate_to, cause=seq, priority="urgent", about=f"item:{item_id}")

    def _notice(self, run: dict, step, text, *, role: str | None = None, assignee: str | None = None,
                cause: int | None = None, priority: str | None = None, about: str | None = None,
                escalates: str | None = None, hands: bool = False, said: dict | None = None) -> str:
        """A notice that says ``text``: pieces that are put into words for whoever reads it (``nova/notices.py``), or a sentence, which is told
        only to who may see all it is about. ``said``: more of its output, in pieces. One that ``escalates`` an overdue item is the one row for that item and that recipient: told
        again, the open notice takes the new words and counts the repeat (``repeats``) instead of a new row. One that
        ``hands`` work to its assignee is done once that work is no longer theirs (``close_hand_notices``)."""
        prio = priority or (getattr(step, "priority", None) if step else None) or "normal"
        prio = prio if prio in ("normal", "urgent") else "normal"
        words = {"title": text, "says": None} if isinstance(text, str) else notices.kept(text, **said or {})
        if escalates:
            prior = self.hub.db.items.find_one({"kind": "notice", "escalates": escalates, "role": role,
                                                "assignee": assignee, "status": {"$in": ["open", "claimed"]}})
            if prior:  # told twice for one cause (one tick's two passes) counts once
                again = 0 if cause is not None and prior.get("cause") == cause else 1
                self.hub.db.items.set(prior["_id"], {
                    **words, "cause": cause, "repeats": int(prior.get("repeats") or 1) + again,
                    "priority": "urgent" if "urgent" in (prio, prior.get("priority")) else "normal",
                    "updated_at": utcnow()})
                return prior["_id"]
        item_id = _new_id("item")
        more = {"escalates": escalates, "repeats": 1} if escalates else {}
        more |= {"hands": True} if hands else {}
        self.hub.db.items.insert(_item_doc(
            self.hub, id=item_id, run_id=run["id"], step_id=step.id if step else "", kind="notice", **words,
            role=role, assignee=assignee, persons_only=1, status="open", cause=cause,
            priority=prio, output={"about": about} if about else None, **more))
        return item_id

    def _staffed(self, role: str | None, besides=None) -> list[str]:
        """The people on duty who hold ``role``, leaving out ``besides`` (one member, or several)."""
        out = _besides(besides)
        return [m["id"] for m in (self.hub.active_holders(role, persons_only=True) if role else [])
                if m["id"] not in out]

    def _sees(self, run: dict, about: str | None = None):
        """Whether a member is shown a notice of this run: a notice about a record (the run's, or ``about``) is in the list of nobody who
        may not open it, so it goes to somebody who may."""
        hub, record = self.hub, run["record"] if "record" in run else (self.hub.db.runs.get(run["id"]) or {}).get("record")
        refs = [r for r in dict.fromkeys((record, about)) if r and hub.record_type_for_reading(str(r).partition("/")[0])]
        whole = run if "space" in run else self.hub.db.runs.get(run["id"])
        if space_starts.unmade(whole):
            return lambda mid: not space_starts.kept(hub, hub.member(mid), whole) and not any(kept_by_reach(hub, hub.member(mid), r) for r in refs)
        return lambda mid: not refs or not any(kept_by_reach(hub, hub.member(mid), r) for r in refs)

    def _has_record(self, run: dict) -> str | None:
        """Who has the record a run is about."""
        ref = str((run if "record" in run else self.hub.db.runs.get(run["id"]) or {}).get("record") or "")
        return self.hub.assignee_of(self.hub.records.read(*ref.split("/", 1))) if "/" in ref else None

    def _on_duty(self, role: str | None) -> list[str]:
        """Everyone a notice for ``role`` would come to, were it about nothing that is kept from anyone."""
        owners = [m["id"] for m in self.hub.policy_owners()]
        return list(dict.fromkeys([*self._staffed(role), *self._staffed(self.hub.organization.get("escalation_role")), *owners]))

    def alert(self, run: dict, step, text, *, role: str | None = None, assignee: str | None = None,
              cause: int | None = None, priority: str | None = None, about: str | None = None,
              besides: str | None = None, owners_too: bool = False, escalates: str | None = None) -> list[str]:
        """A notice someone on duty will see: the person named if they are active, else the role named if a person
        on duty holds it, else the organization's escalation role, else each policy owner on duty. Never a notice to
        nobody. ``besides`` (whoever is late with the work) is never the only one told: when they are the role's
        only holder on duty, each other person holding it is told by name, else the next in line is; when nobody
        else is on duty at all, they are told themselves (by name), and with nobody on duty the notice waits on the
        role. Whoever may not open the record it is about is passed over (``_sees``): they would not be shown it. Where that leaves nobody,
        it goes to whoever has the record. ``escalates`` (an overdue item) keeps one notice row per item and recipient. ``about`` (a record's
        reference) closes the notice once the work on that record is finished (``close_notices_about``). ``text``: as ``_notice`` has it (or a
        function that gives it from the ids of the people a notice is for)."""
        hub, sees = self.hub, self._sees(run, about)
        out: list[str] = []
        late = _besides(besides)

        def notice(run, step, text, *, role=None, assignee=None, **kw):
            said = text([assignee] if assignee else [m for m in self._staffed(role) if sees(m)]) if callable(text) else text
            return self._notice(run, step, said, role=role, assignee=assignee, escalates=escalates, **kw)
        if assignee and assignee not in late:
            m = hub.db.members.find_one({"_id": assignee}, fields=["status", "kind"])
            if m and m["status"] == "active" and m["kind"] == "person" and sees(assignee):
                return [notice(run, step, text, assignee=assignee, cause=cause, priority=priority, about=about)]
        for r in (role, hub.organization.get("escalation_role")):
            others = [m for m in self._staffed(r, besides) if sees(m)]
            if not others:
                continue
            if late & set(self._holders(r)):  # the late one holds it too: tell the others by name
                out = [notice(run, step, text, assignee=o, cause=cause, priority=priority, about=about)
                       for o in others]
            else:
                out = [notice(run, step, text, role=r, cause=cause, priority=priority, about=about)]
            break
        told = set(out)
        if out and not owners_too:
            return out
        owners = [m for m in hub.policy_owners() if m["id"] not in late and sees(m["id"])]
        named = {r.get("assignee") for r in hub.db.items.find({"_id": {"$in": sorted(told)}}, fields=["assignee"])
                 } if told else set()
        out = out + [notice(run, step, text, assignee=m["id"], cause=cause, priority=priority, about=about)
                     for m in owners if m["id"] not in named]
        if out:
            return out
        # nobody else on duty: the late themselves, by name, rather than nobody; with no one on duty at all, the
        # notice waits on the role for whoever comes on duty first
        here = [m for m in sorted(late) if self._active_person(m) and sees(m)]
        has = self._has_record(run)
        if not here and has and sees(has) and not all(map(sees, self._on_duty(role))):
            here = [has]   # somebody is on duty, and none of them may open it
        if here:
            return [notice(run, step, text, assignee=m, cause=cause, priority=priority, about=about) for m in here]
        waits_on = role or hub.organization.get("escalation_role")
        return [notice(run, step, text, role=waits_on, cause=cause, priority=priority, about=about)] if waits_on else []

    def _active_person(self, mid: str) -> bool:
        m = self.hub.db.members.find_one({"_id": mid}, fields=["status", "kind"])
        return bool(m and m["status"] == "active" and m["kind"] == "person")

    def item(self, item_id: str) -> dict:
        row = self.hub.db.items.get(item_id)
        if not row:
            from .hub import NotFound
            raise NotFound(f"there is no work item {item_id}")
        return self._item_row(row)

    NO_ITEM = "there is no such item, or it is not yours to open"

    def open_to(self, member: dict, item: dict, run: dict, reach=None) -> bool:
        """Whether the item is one ``member`` may open (``visibility.may_see_item``) or take (``eligibility``)."""
        if visibility.may_see_item(self.hub, member, item, run, reach) or holds.waits_for(self.hub, member, item, run):
            return True
        with contextlib.suppress(KeyError):   # (its step is gone from the workflow: nobody takes it)
            return self.eligibility(member, item, reach)[0]
        return False

    @staticmethod
    def step_mark(item: dict) -> str:
        """Which visit to which step an item is at, for a form drawn for it to say (``at``): one item walks its run's steps,
        and may come to one again."""
        return f"{item.get('step_id') or ''}.{sum(h.get('step') == item.get('step_id') for h in item.get('history') or [])}"

    def step_over(self, item: dict, at: str | None) -> dict | None:
        """The step a form was drawn for (``at``: ``step_mark``) once the item has moved on from it, as the item's history has it
        (who ended it, when); None while the item is still there, and for a mark that names no visit of the item."""
        if not isinstance(at, str) or not at or at == self.step_mark(item):
            return None
        step, _, n = at.rpartition(".")
        been = [h for h in item.get("history") or [] if h.get("step") == step and h.get("done_at")]
        return been[int(n) - 1] if n.isdecimal() and 0 < int(n) <= len(been) else None

    def _still_at(self, item: dict, at: str | None) -> None:
        """Refuses the answer of a form drawn for another step than the item is at: it would end one that nobody had read."""
        if at and at != self.step_mark(item):
            from .hub import Conflict
            raise Conflict("the work has moved on since this was opened: look at the step it is at now")

    def item_for(self, member: dict, item_id: str, *, handing: bool = False, at: str | None = None) -> dict:
        """The item that an address or a tool's call names, for a member it is open to (``open_to``). ``handing``: also for one who
        may hand it on (``may_reassign``), in its group or not, where they may open the record it is about, or it is about none.
        ``at``: the step the caller's form was drawn for, for one who ended that step themselves (they are told so, and nothing else).
        For anyone else it is as an id that never was, in the same words: an item's title can name a client and why. Every
        address and tool that takes an item's id asks this before anything else (``App._dispatch``, ``mcp._answer``), so none
        answers of itself."""
        from .hub import NotFound
        from .mentions import mentions_of
        row = self.hub.db.items.get(item_id)
        if row:
            item = self._item_row(row)
            run = self.run(item["run_id"])
            if self.open_to(member, item, run) or (self.step_over(item, at) or {}).get("by") == member["id"]:
                return item
            ref = run.get("record")
            with contextlib.suppress(KeyError):   # (nor does anybody hand it on)
                if handing and self.may_reassign(member, item) and (not ref or mentions_of(self.hub).may_see(member, ref)):
                    return item
            self.hub.track.append(member, "access.denied", f"item:{item_id}", data={"relation": "reader", "what": "an item"})
        raise NotFound(self.NO_ITEM)

    def _answers_readable(self, member: dict, item: dict) -> dict:
        """``item`` with what an agent answered and nobody has applied yet (held, or passed up as a draft) as ``member`` may read it:
        without what it gave a field of the record they may not read. The item itself when that is all of it."""
        out, draft = item.get("output"), item.get("agent_draft")
        had = draft.get("answer") if isinstance(draft, dict) else None
        if not (isinstance(out, dict) and isinstance(out.get(screensmod.ANSWER), dict)) and not (
                isinstance(had, dict) and any(k.startswith(agent_screens.PRE) for k in had)):
            return item
        record = self.run(item["run_id"]).get("record")
        reads = lambda v: agent_screens.readable(self.hub, member, record, v)  # noqa: E731
        return {**item, "output": reads(out), **({"agent_draft": {**draft, "answer": reads(had)}} if had is not None else {})}

    def item_given(self, member: dict, item: dict, reach=None, viewer=None) -> dict:
        """``item`` as it is handed to ``member``: whole, but to an agent without what another step of the run left on it (one item
        walks them all): the answer, the draft, the send-back, the Note and the history entries of a step whose data it may
        not see (``visibility.Viewer.step_visible``), and what was read (``sources_seen``, ``internet_seen``, ``parts_seen``) at
        another visit than the one the item is at. A copy when anything is left out. ``inbox`` and ``queue`` give their items
        so, and the web's pages of one item. To a person, whole but for the answer of an earlier step that was given an input
        they may not read, the steps kept from them in what it waits for (``wait_given``), and those in its history
        (``_history_given``). To either, as ``item_told`` has it (and ``reach``, ``viewer``): without a Note that is not theirs to read."""
        made = next((e.get("step") for e in reversed(item.get("history") or []) if e.get("done_at") and e.get("kind") in ("task", "gate")),
                    item.get("step_id"))   # the step of the last answer given on it
        person = (member or {}).get("kind") != "agent"
        viewer = viewer or visibility.Viewer(self.hub, member, reach)
        item = self.wait_given(member, self.item_told(member, self._answers_readable(member, item), reach, viewer), viewer)
        if person:
            item = self._history_given(member, item, viewer)
        if item.get("kind") == "notice":
            return item
        if person and item.get("kind") != "hold" and viewer.record_kept(viewer.run(item["run_id"]), made):   # answered about a record they may not open (a hold's output is ids)
            item = {**item, "output": None, "agent_draft": None}
        if person and (item.get("output") is None or made == item.get("step_id")):
            return item
        wf = viewer.workflow_of_run(item["run_id"])
        if person:
            return item if viewer.given_missing(self.run(item["run_id"]), wf, made) is None else {**item, "output": None}
        sees = lambda sid: bool(sid and wf and viewer.step_visible(wf, sid)[0])  # noqa: E731
        here, hist, out = sees(item.get("step_id")), item.get("history") or [], dict(item)
        for k in ("sources_seen", "internet_seen", "parts_seen"):
            got = out.get(k) if isinstance(out.get(k), dict) else {}
            if k in out and not (here and got.get("step") == item.get("step_id") and got.get("since") == item.get("step_started_at")):
                out.pop(k)
        if out.get("output") is not None and not sees(made):
            out["output"] = None
        out.pop("frames_given", None)   # its step's view gives them
        for k in ("agent_draft", "asked_again"):
            if out.get(k) and not sees((out[k] or {}).get("step")):
                out[k] = None
        if out.get("note") and not (here and self._note_given(member, item, viewer, wf)):
            out["note"] = ""
        out["history"] = [e for e in hist if sees(e.get("step"))]
        return out

    def _history_given(self, member: dict | None, item: dict, viewer) -> dict:
        """``item`` with its history as a person may see it: an entry of a step they may not see is "a step you may not see" and has nothing
        else in it, as the item's page has it. The item itself when that is none of them."""
        hist = item.get("history") or []
        if member is None or not hist:
            return item
        wf, run = viewer.workflow_of_run(item["run_id"]), viewer.run(item["run_id"])
        told = [{k: v for k, v in e.items() if k not in visibility.Viewer.ANSWERED} if e.get("by") != member["id"] and viewer.record_kept(run, e.get("step"))
                else e for e in hist]
        if told != hist:
            hist, item = told, {**item, "history": told}
        shown = {sid: bool(wf and viewer.step_visible(wf, sid)[0]) for sid in {e["step"] for e in hist if e.get("step")}}
        if all(shown.values()):
            return item
        return {**item, "history": [e if shown.get(e.get("step"), True) else {"title": visibility.HIDDEN_STEP} for e in hist]}

    def _note_given(self, member: dict, item: dict, viewer, wf) -> bool:
        """Whether an agent is handed the item's note. A Note goes with the work from the answer before it (``hand_note``): another
        agent's is not handed on, and a person's goes to an agent with internet access only as ``Viewer.web_note_given`` says (to
        any other as it is: handing words to the next one is what it is for). What is said of this step's own work (it was sent
        back, given to the agent) is for whoever takes it."""
        if not str(item["note"]).startswith("Note from "):
            return True
        ev = self._answer_event(item.get("cause")) or {}
        if ev.get("actor_kind") == "agent" and ev.get("actor") != member["id"]:
            return False
        if not self.hub.is_web_agent(member):
            return True
        run = self.hub.db.runs.get(ev.get("run_id")) if ev.get("run_id") else None   # the pass before, where a run ends on a loop
        return bool(run and run["workflow_id"] == wf.id
                    and viewer.web_note_given(wf, item.get("step_id"), str((ev.get("data") or {}).get("step") or "")))

    @staticmethod
    def _item_row(row: dict) -> dict:
        """An item as ``item`` gives it, from its row (already read, with a list of them)."""
        row = _plain(row)
        row.pop(shownmod.KEPT, None)   # what its person typed so far is theirs alone (``shown.kept``)
        row.pop("read_as_workflow", None)   # what an agent was given that it may not open (``context_actions``): nobody's to read off the item
        row.setdefault("output", None)
        return row

    def _open_items(self) -> list[dict]:
        """Every open or claimed item, in queue order."""
        rows = self.hub.db.items.find({"status": {"$in": ["open", "claimed"]}})
        for r in rows:
            r.pop(shownmod.KEPT, None)
            r.pop("read_as_workflow", None)
        rows.sort(key=_queue_key)
        return rows

    def eligibility(self, member: dict, item: dict, reach=None, *, ticked: bool = False) -> tuple[bool, str]:
        """Whether this member may take this item, and if not, why (in words a person can act on): the first of
        ``_refusals``. ``reach``: the member's Reach, built once by a caller that asks of many items in one pass."""
        for why in self._refusals(member, item, reach=reach, ticked=ticked):
            return False, why
        return True, ""

    def bars(self, member: dict, item: dict) -> list[str]:
        """Every reason this member may not take this item (the role they do not hold, and the first ``not_by`` that
        keeps them off it, each said to them: "you reported it: ..."), as a record page tells them what is not theirs
        to do; none when they may. The same rules as ``eligibility``, which says the first."""
        out: list[str] = []
        for why in self._refusals(member, item, you=True):
            if why not in out:
                out.append(why)
        return out

    def not_by_bar(self, run: dict, step, member: dict, *, you: bool = False, rec: dict | None = None,
                   doing: str | None = None, mover: str | None = None) -> str | None:
        """Why the step's ``not_by`` keeps ``member`` off its work in ``run``, or None: whoever started the run, the
        run's record's people (``Hub.not_by_refusal``) or whoever did an earlier step. ``rec``: the record as the
        work will find it; ``doing``/``mover``: the step being done now and who does it (work a move or decision is
        about to set going, not given yet: whoever finishes that step has done it). The one rule ``eligibility`` and
        the people a move offers to give work to (``assignable``) both read."""
        hub = self.hub
        wf = hub.workflow_of(run)[0]
        for prior in () if hub.guards_give_way(member) else step.not_by:
            if prior == "run":
                if run["started_by"] == member["id"]:
                    return ("you started it: whoever started this does not also do this step" if you else
                            "whoever started this does not also do this step")
            elif wfmod.not_by_people(prior):  # the run's record's people: shared with a signature's not_by
                moved_in = (run["steps"].get(step.id) or {}).get("moved_in")
                why = hub.not_by_refusal([prior], member, run["record"], rec, before=moved_in, you=you)
                if why:
                    return why
            elif (prior == doing and mover == member["id"]) or self._did(run, prior, member["id"]):
                return self._reason(member, wf, prior, "you did '{}': whoever did it does not also do this" if you else
                                    "whoever did '{}' does not also do this")
        return None

    def _reason(self, member: dict, wf, sid: str, words: str) -> notices.Reason:
        """Why ``member`` may not do something, in ``words`` that name the step ``sid`` of ``wf`` (``{}``) as whoever this is worked out for may see
        it: the reader of the request, else ``member``."""
        reader = self.hub.reader_now() or member
        step = next((s for s in wf.steps if s.id == sid), None)
        seen = step and (reader.get("kind") == "automation" or visibility.Viewer(self.hub, reader).step_visible(wf, sid)[0])
        return notices.Reason(words, step.title if seen else visibility.HIDDEN_STEP, sid)

    def _is_its_mention(self, member: dict, item: dict) -> bool:
        """Whether this is the notice of a mention of ``member`` (a web agent the pack lets comment,
        ``Hub.web_comments``): the one notice such an agent is given. It answers it in the thread; every other notice,
        decision and approval stays refused to it."""
        return (item["kind"] == "notice" and item.get("assignee") == member["id"]
                and bool((item.get("output") or {}).get("mention")) and self.hub.web_comments(member))

    def web_mention_ok(self, item_id: str, member: dict) -> bool:
        """The bottom guard's question (``Hub.web_barred``) for what a web agent's model was sent while it answers a
        mention (``item.model_used``, on the notice it holds): whether this item is still open and is the notice of a
        mention of this agent, which the pack lets comment, and that mention is still unanswered and was made by a
        person (what the comment itself requires). False for anything else and for what cannot be read."""
        try:
            item = self.hub.db.items.get(item_id)
            if not (item and item["status"] in ("open", "claimed") and self._is_its_mention(member, item)):
                return False
            row = self.hub.db.mentions.get(item["output"]["mention"])
            return bool(row and row["member"] == member["id"] and not row.get("answered") and not row.get("declined")
                        and (self.hub.db.members.get(row["by"]) or {}).get("kind") == "person")
        except Exception:  # noqa: BLE001 - what cannot be read is not allowed
            return False

    def _refusals(self, member: dict, item: dict, *, you: bool = False, reach=None, ticked: bool = False):
        """Each reason this member may not take this item, in the order ``eligibility`` judges them. ``you``: the
        reasons a person's own history gives (``not_by``) said to them, and only the first of those. ``reach``: the
        member's Reach, one for all the questions this asks about the run's record (and for a caller's many items)."""
        hub = self.hub
        reach = reach or hub.reach(member)
        if member.get("status") != "active":
            yield f"{member['name']} is not active"
            return
        web = hub.is_web_agent(member)  # reads outside words: only a step it drafts, for a person to decide on
        if not ticked and acting.is_model(member) and (why := acting.why_not(hub, member, item)):
            yield why  # wherever a person is required, a model acting for one is not that person
            return
        if item["status"] == "waiting":
            yield self.wait_given(member, item).get("waiting") or "it is waiting for the workflow to go on"
            return
        if item["status"] not in ("open", "claimed"):
            yield "this item is finished"
            return
        if item["status"] == "claimed" and item["claimed_by"] != member["id"]:
            who = hub.db.members.get(item["claimed_by"]) or {}
            yield f"{who.get('name') or 'someone else'} is working on it"
            return
        if web and item["kind"] != "task" and not self._is_its_mention(member, item):
            yield web_access.work_barred(hub, member, item, None, None) or ""
            return
        if item["kind"] == "notice":
            ok = item["assignee"] == member["id"] or (item["role"] and member["id"] in self._holders(item["role"]))
            if not ok:
                yield "this notice is for someone else"
            return
        if item["kind"] == "hold":
            run = self.run(item["run_id"])
            if member["kind"] != "person":
                yield "only a person approves an agent's high-risk work"
            elif holds.shut(hub, member, run):
                yield holds.NOT_OPEN
            elif member["id"] not in holds.asked(hub, item, run):
                yield "this approval is for the agent's sponsor"
            return
        is_agent = member["kind"] != "person"
        if item["assignee"] and item["assignee"] != member["id"]:
            yield "it is assigned to someone else"
            return
        if not item["role"] and item["kind"] in ("task", "gate") \
                and (is_agent and not (item["assignee"] and shownmod.is_shown(self.run(item["run_id"]))) or item["assignee"] != member["id"]) \
                and not (not is_agent and not item["assignee"] and (hub.everyone_alone_takes(step := self.step_of(item)[2]) or hub.key_takes(member, step))):
            # no role: no group may take it, or it is one person's own work (a step with no way out to take), done
            # by them alone; nobody takes it in their place
            yield ("it is one person's own work: only they do it" if item["assignee"]
                   else "no group may take it: none of the ways out of its state lists a group")
            return
        run = self.run(item["run_id"])
        wf, _ = hub.workflow_of(run)
        step = wf.step(item["step_id"])
        if web:  # a draft only: a task, low risk, in a workflow that leads it to a person (fail closed)
            why = web_access.work_barred(hub, member, item, wf, step)
            if why:
                yield why
                return
        else:  # any other agent: not outside work (words from outside the organization)
            why = web_access.plain_barred(hub, member, step)
            if why:
                yield why
                return
        # overdue work is escalated to the step's escalate_to role: a person holding it may take the work itself
        # (every other rule below still holds: the data it reads, who did what, the directive, signing)
        escalated_to_them = (bool(item.get("escalated")) and not is_agent
                             and getattr(step, "escalate_to", None) in member["roles"])
        # web work routed to an agent's role before the server's internet access was turned off: its people take it
        taken_over = not is_agent and item["kind"] == "task" and self.people_now(step) in member["roles"]
        if is_agent and item["role"] and hub.role_people_only(item["role"]) and not hub.open_to_its_kind(member, step, item["role"]):
            yield f"the {hub.role_name(item['role'])} is for people only"  # an agent that was given it before it was marked
        if not is_agent and item["role"] and hub.role_agents_only(item["role"]) and not escalated_to_them \
                and not hub.open_to_its_kind(member, step, item["role"]):
            # a person who was given it before it was marked; not one the late work was passed up to, who takes the work, not the group
            yield f"the {hub.role_name(item['role'])} is for agents only"
        if not item["assignee"] and not self._takes(member, step, item["role"]) and not escalated_to_them and not taken_over:
            groups = hub.work_takers(step) if hub._is_work_role(step, item["role"]) else None   # the exits' groups, or the group that took it
            yield f"it needs the {hub.role_name(groups or item['role'])}"
        why = self.not_by_bar(run, step, member, you=you)
        if why:
            yield why
        for dc, ref in self.data_bars(member, wf, step):
            if ref is None:
                yield f"it needs to read {hub._class_label(dc) if dc.startswith(field_lines.PREFIX) else dc} records"
            else:
                yield self._reason(member, wf, ref, "it reads '{}', which holds " + f"{dc} data")
        if is_agent and (why := agent_writes.answer_closed(hub, member, wf, step, run)):
            yield why
        if space_starts.kept(hub, member, run, reach):
            yield space_starts.NOT_YOURS
            return
        out_of_reach = bool(run["record"]) and kept_by_reach(hub, member, run["record"], reach)
        if out_of_reach:
            # work about a record under a scope the member is not in: no exception for whom it is assigned to (a
            # member removed from the scope does not keep reading its records through work they were given)
            yield f"{member['name'] if is_agent else 'you'} {visibility.kept_words(hub, member, run['record'], reach, you=not is_agent)}"
        elif run["record"] and reach.change_kept_from(run["record"]) and hub.work_changes(hub.records.read(*run["record"].split("/", 1)) or {"resourceType": ""}, wf, step):
            # its work is to change the record, and somebody limited who may (``nova/limits.py``); any other work about it is theirs
            yield f"{member['name'] if is_agent else 'you'} may not change what it is about: who may is limited to some people"
        if (not is_agent and run["record"] and not out_of_reach
                and hub.kept_from(member, run["record"], reaching=True, reach=reach)):
            # the work shows the file's content: a member a directive keeps from it takes it only in an emergency
            yield (f"what it is about is withheld from you at the {hub.subject_word()}'s request: use "
                   f"emergency access on the file first, or leave it to someone the directive allows")
        if is_agent:
            if member["kind"] == "service":
                yield "services do not take work items"
                return
            if run["record"] and not out_of_reach and hub.kept_from(member, run["record"], reaching=True, reach=reach):
                # the subject's directive gives an agent nothing of what it withholds: the work's inputs copy it
                yield (f"what it is about is withheld from agents at the {hub.subject_word()}'s request: "
                       f"a person must do this")
                return
            sponsor = hub.member(member["sponsor"]) if member["sponsor"] else None
            if not sponsor or sponsor["status"] != "active":
                yield "its sponsor is not active"
                return
            if item["persons_only"] or step.persons_only:
                yield "this item is for people"
                return
            if step.kind == "gate":  # a decision is a signature: it is offered to people only, whatever the criteria
                yield "only a person may sign this" if step.signer == "person" else "only a person may decide this"
                return
            if not step.agents_may:
                yield "this step is for people"
                return
            if RISK_ORDER[step.risk] > RISK_ORDER[member["profile"].get("max_risk", "low")]:
                yield f"its risk ({step.risk}) is above what {member['name']} may take on"
                return
            capability = self.capability_of(run, step)
            if not capability:
                yield "the step has no skill for agents"
                return
            if capability not in member["profile"].get("skills", []):
                yield f"{capability} is not one of {member['name']}'s skills"
                return

    def data_bars(self, member: dict, wf, step):
        """Each data class of what ``step`` of ``wf`` is given that ``member`` may not read, as ``(class, step)``: the earlier step
        whose whole answer it is, or None for what the step reads itself. An agent or a person takes the work only with none."""
        from .visibility import step_classes
        hub = self.hub
        held = visibility.input_classes(hub, wf)
        for dc in dict.fromkeys([*sorted(step.schemes), *sorted(visibility.given_classes(wf, step, held))]):
            if not hub.reads_given(member, dc, step):
                yield dc, None
        # an earlier step's whole output carries the data classes that step read (a draft note is restricted); naming
        # one field of it (``edit.diagnosis_codes``) is a deliberate disclosure, written in the approved workflow
        ids = {s.id for s in wf.steps}
        for ref in [c for c in step.context if c in ids] + ([step.review_of] if step.review_of else []):
            if ref in ids and ref != step.id:
                for dc in sorted(step_classes(wf, wf.step(ref), held, on=True)):
                    if not hub.reads_given(member, dc, step):
                        yield dc, ref

    def agents_could(self, step, wf=None) -> bool:
        """Whether an agent of this hub, as its members stand now, could take a step's work: the rules of
        ``eligibility`` that one run does not decide. The step is a task or a decision that is not for people only,
        not signed by a person, and (a decision) gives agents criteria; and an active agent with an active sponsor
        holds its role, may take on its risk, has its skill (or its prompt block's capability) and may read the
        records the work reads. A step that names its member (``assign_to``) is the same: an agent it names takes
        the work when it fits so (``_route``); a step with no role is one person's own work, which no agent takes.
        What a run adds (who did the work before, where its record is kept, a directive of its subject) may still keep
        an agent from one item of it. What the workflow's pages mark as work an agent may do. ``wf``: the version the
        step is of, where it is not the one in force: what an earlier step of it gives is read by ``data_bars``."""
        return bool(self.agents_that_could(step, wf))

    def agents_that_could(self, step, wf=None) -> list[dict]:
        """The agents ``agents_could`` finds for a step: each active agent of this hub that could take its work, as the
        members stand now (the workflow's page names them, so a person may see which agent would do it)."""
        capability = self._agent_capability(step)
        if not capability:
            return []
        wf = wf or self.hub._workflow_in_force(step.workflow)
        return [m for m in self.hub.step_holders(step) if self._agent_fits(m, step, capability)
                and (wf is None or not any(self.data_bars(m, wf, step)))]

    def answer_agents(self, run: dict, step, f: dict) -> set[str] | None:
        """The agents a member field of ``step``'s answer with ``agents = true`` may offer: those that could take the
        work the answer names. That is each other step of the workflow whose ``assign_to`` reads the field by its
        name (``{{pick.biller}}``, ``{{record.biller}}``): an agent is offered only when it fits every one of them
        (``_agent_fits``: its role, risk, skill, sponsor and what it reads), so a step for people only, a decision a
        person signs or one with no skill for agents offers none. None when no step reads it: the field's own limits
        (its roles) are all there are. A picker that is not a field's (the work a move sets going, asked by
        ``assignable``) never offers an agent."""
        wf = self.hub.workflow_of(run)[0]
        reading = [s for s in wf.steps if s.id != step.id and s.assign_to and any(
            p.split(".")[-1] == f["name"] for p in re.findall(r"\{\{\s*([\w.]+)\s*\}\}", s.assign_to))]
        if not reading:
            return None
        caps = [(s, self._agent_capability(s)) for s in reading]
        if not all(c for _, c in caps):
            return set()
        return {m["id"] for m in self.hub.members("agent")
                if all(self._agent_fits(m, s, c, run=run) for s, c in caps)}

    def _agent_capability(self, step, groups: list[str] | None = None) -> str | None:
        """What an agent's profile must list to take this step's work (its skill, or its prompt block's capability),
        or None when no agent may take the step whoever it is: not a task (a decision is people's), for people only, or
        with no role (one person's own work, ``assign_to``). ``groups``: those that take it, where the caller has them."""
        if step.kind != "task" or not step.agents_may or not (groups or step.role):
            return None
        if step.block:
            try:
                return self.hub.block(step.block)[0].capability
            except Exception:  # noqa: BLE001 - a block not approved yet: no agent can be given it
                return None
        return step.skill

    def _agent_fits(self, m: dict, step, capability: str, run: dict | None = None, *, otherwise: bool = False) -> bool:
        """Whether this member is an agent that could take the step's work, as it stands now: it holds the role, its
        risk is within what it may take on, its sponsor is active, it has the capability, and it may read the
        records the work reads. An agent that reads outside words (the web, or text a stranger wrote) is given only a
        low-risk task, and, where ``run`` says which workflow, one the workflow leads to a person
        (``web_access.work_barred``). ``otherwise``: all of this but that it holds the role, which the caller knows, and what it
        may read (``data_bars``)."""
        if m["kind"] != "agent" or m.get("status") != "active":
            return False
        if not otherwise and not self.hub.takes_work(m, step):
            return False
        if self.hub.is_web_agent(m):
            if step.kind != "task" or step.risk != "low" or web_access.waits_for_web(step):
                return False
            if run is not None and (web_access.checked(self.hub, wf := self.hub.workflow_of(run)[0])
                                    or agent_screens.asked(wf, step)):
                return False
        elif web_access.plain_barred(self.hub, m, step):  # outside work is a web agent's alone, among agents
            return False
        if RISK_ORDER[step.risk] > RISK_ORDER[m["profile"].get("max_risk", "low")]:
            return False
        sponsor = self.hub.db.members.get(m["sponsor"]) if m.get("sponsor") else None
        wf = self.hub.workflow_of(run)[0] if run else None
        if wf and agent_writes.answer_closed(self.hub, m, wf, step, run):
            return False
        needs = step.schemes | (
            visibility.given_classes(wf, step, visibility.input_classes(self.hub, wf)) if wf else set())
        return bool(sponsor and sponsor.get("status") == "active" and capability in m["profile"].get("skills", [])
                    and (otherwise or all(self.hub.reads_given(m, c, step) for c in needs)))  # it may read what the work reads

    def agents_due(self, item: dict) -> list[dict]:
        """The agents whose queue this open item is in: each may take it as it stands (``eligibility``, which is what an agent's
        inbox, and so its runner, goes by). None for work already taken, and none for work only people may do."""
        if item["status"] != "open" or item["kind"] != "task" or item.get("persons_only"):
            return []
        return [m for m in self._item_holders(item) if m["kind"] == "agent" and self.eligibility(m, item)[0]]

    def _item_holders(self, item: dict, *, persons_only: bool = False) -> list[dict]:
        """The active members who take an item's work: the groups that take the exits out of its state, or the group that
        took it over."""
        try:
            return self.hub.step_holders(self.step_of(item)[2], item["role"], persons_only=persons_only)
        except Exception:  # noqa: BLE001 - a step no longer there: the group it was given
            return self.hub.active_holders(item["role"], persons_only=persons_only)

    def _takes(self, member: dict, step, role: str | None = None) -> bool:
        """Whether the member holds what takes the step's work (``Hub.takes_work``): one of the groups that take the exits
        out of its state."""
        return self.hub.takes_work(member, step, role)

    def _may_be_given(self, member: dict, step) -> bool:
        """Whether work may be given to this member by name (``assign_to``, a pick, a default): they take it. A step
        with no way out to take (nothing is refused them) is theirs to be given."""
        if step.kind not in ("task", "gate") or not step.exits:
            return True
        return self._takes(member, step)

    def _takes_by_exit(self, member: dict, item: dict) -> bool:
        """Whether a member who does not hold an item's group takes it through the exits out of its state (``access``). By the lists alone: an
        inbox is what is for somebody, and all the work there is is not, for whoever holds the organization's key."""
        try:
            return self.hub.holds_work(member, self.step_of(item)[2], item["role"])
        except Exception:  # noqa: BLE001 - what cannot be read is not theirs
            return False

    def _holders(self, role: str) -> list[str]:
        return [s.split(":", 1)[1] for (_, _, s) in self.hub.authz.read(obj=f"group:{role}", relation="member")]

    @_as_reader
    def inbox(self, member: dict, *, include_ineligible: bool = False, titles: bool = True) -> list[dict]:
        """Open items this member may take or is working on (and, optionally, role items it may not take, with why).
        Work is listed to a member only in a role they hold or in their own hands (``holder``): someone else's work in
        a role they do not hold (one person's own work, ``assign_to`` with no role, above all) is not theirs to see
        here, taken or not. Escalated work reaches whom it was escalated to by its notice.
        Work about a record out of their reach is not listed (a list says nothing of what it hides), unless it is
        theirs, assigned or claimed: that is listed, with the reason they may not take it, but for a record that a limit keeps from them,
        which isn't there for them at all (``nova/limits.py``). Nor is work about a record of a type they do not read, unless it is theirs or
        they may take it (``visibility.of_kind_unread``). ``titles=False``: the rows
        say no ``run_title`` (a title costs the reads of its record: a caller that counts, or draws other words, leaves it
        out)."""
        rows = self.notes_ahead(self._open_items())
        out = []
        self.hub.db.items.prefetch(r["id"] for r in rows)
        self.hub.db.runs.prefetch(r["run_id"] for r in rows)   # every run these name, read in one query (a page's request)
        walked = [self.hub.db.runs.get(i) for i in dict.fromkeys(r["run_id"] for r in rows)]
        self.hub.db.records.prefetch(x["record"] for x in walked if x and x.get("record"))   # and each record they walk
        viewer = visibility.Viewer(self.hub, member)
        reach = viewer.reach()  # one for the whole list: what it reads of the scopes is read once
        over = None  # web work a person may take over while the server's internet access is off (``people_now``)

        def taken_over(item) -> bool:
            nonlocal over
            if item["kind"] != "task" or member["kind"] != "person" or web_access.server_allows():
                return False
            if over is None:  # looked up once, and only for a person holding a people_role of such a step in force
                over = bool(set(member["roles"]) & {s.people_role for w in self.hub.workflows()
                                                    for s in w["workflow"].steps if s.people_role and web_access.waits_for_web(s)})
            return over and self.people_now(self.step_of(item)[2]) in member["roles"]
        for r in rows:
            item = self._item_row(r)
            run = self.run(item["run_id"]) if item["kind"] == "hold" else None
            # a hold that asks them, or that they are to see waits for somebody: listed by that, whoever it was given to
            theirs = run is not None and (member["id"] in holds.asked(self.hub, item, run) or holds.waits_for(self.hub, member, item, run))
            if not theirs and item["kind"] != "notice" and self.holder(item) != member["id"] and item["role"] not in member["roles"] \
                    and not self._takes_by_exit(member, item) and not taken_over(item):
                continue
            if not item["role"] and item["kind"] in ("task", "gate") and self.holder(item) not in (None, member["id"]):
                continue  # work no group holds (everyone takes it), given to one person (their own reading): listed to them alone
            run = run or self.run(item["run_id"])
            if not theirs and run["record"] and kept_by_reach(self.hub, member, run["record"], reach) and not (
                    item["kind"] in ("task", "gate") and member["id"] in (item["assignee"], item.get("claimed_by"))
                    and not reach.limit_kept_from(run["record"])):
                continue  # about a record out of reach: not listed, but for work of theirs it holds them off from
            if not theirs and space_starts.kept(self.hub, member, run, reach):
                continue
            ok, why = self.eligibility(member, item, reach)
            if include_ineligible and not ok and not theirs and visibility.of_kind_unread(self.hub, member, item, run, reach):
                continue
            if ok or include_ineligible:
                if item["kind"] == "notice" and not ok:
                    continue
                item.update(eligible=ok, reason=why, record=self.hub.ref_told(member, run["record"], reach),
                            **({"run_title": self.hub.run_title(member, run, reach)} if titles else {}))
                out.append(self.item_given(member, item, reach, viewer))
        return out

    @_as_reader
    def queue(self, member: dict | None = None, *, theirs: bool = False) -> list[dict]:
        """Every open item, for the organization board (run titles name the record only for a member who may read it; work
        about a record out of the member's reach, or of a type they do not read, is left out). ``theirs``: only those open to the member (``open_to``)."""
        out = []
        viewer = visibility.Viewer(self.hub, member)
        reach = viewer.reach() if member is not None else None  # one for the whole board
        for r in self.notes_ahead(self._open_items()):
            item = self._item_row(r)
            run = self.run(item["run_id"])
            if member is not None and run["record"] and kept_by_reach(self.hub, member, run["record"], reach):
                continue  # work about a record out of their reach is not on the board they see
            if member is not None and space_starts.kept(self.hub, member, run, reach):
                continue
            if member is not None and visibility.of_kind_unread(self.hub, member, item, run, reach):
                continue
            if theirs and not self.open_to(member, item, run, reach):
                continue
            item.update(run_title=self.hub.run_title(member, run, reach), record=self.hub.ref_told(member, run["record"], reach))
            out.append(self.item_given(member, item, reach, viewer))
        return out

    def require_in_reach(self, member: dict, item: dict) -> None:
        """Refuse an item about a record in a scope the member is not in, as the item's page refuses it ("this item is
        not yours to open": no step, no scope type), whatever they asked to do with it (claim, take, pass, finish,
        release, take over, a move on the board). Nothing for the hub's own automation or work they reach."""
        from .hub import Denied
        run = self.run(item["run_id"])
        if run["record"] and kept_by_reach(self.hub, member, run["record"]) or space_starts.kept(self.hub, member, run):
            raise Denied(space_starts.NOT_YOURS)

    def _require_exit(self, member: dict, item: dict, step, outcome) -> None:
        """A member who may take the work takes the way out it chose only if the groups that take that exit (its own
        list, or the Move list of the record's type) include them. The one the work is assigned to is held to it as
        anyone is: they were picked from the groups that take any of its exits, not from this one's."""
        from .hub import Denied
        if not outcome or outcome not in (step.exits or []):
            return
        hub = self.hub
        if hub._is_work_role(step, item["role"]) and not hub.takes_exit(member, step, item["role"], outcome):
            raise Denied(f"{member['name']} may not take {self.outcome_label(step, outcome)!r}: it is for the "
                         f"{hub.role_name(hub.exit_takers(step.workflow, outcome, under=step.under))}")

    # -------------------------------------------------------------- the gates of a way out (nova/gates.py)
    def _took(self, run: dict, wf, step, edge: dict | None) -> list[dict | None]:
        """Whose act takes the way out ``step`` is on: everyone who chose it, where there is a choice; else whoever was last to
        finish the work it follows. [None] when nobody's does: it follows no one's work. The start's is whoever started the
        run, and a step that is on no way out is its own doer's."""
        if edge is None:
            by = [(run["steps"].get(step.id) or {}).get("by") or (run.get("started_by") if step.on_edge else None)]
        else:
            here = [step] if step.at_state else [s for s in wf.steps if s.at_state == edge["from"]]
            said = [a for s in here if s.kind in ("task", "gate") and (run["steps"].get(s.id) or {}).get("state") == "done"
                    and isinstance(a := run["ctx"].get(s.id), dict)]
            by = [a.get("by") for a in [a for a in said if a.get("outcome") == edge["id"]]
                  or sorted(said, key=lambda a: a.get("event") or 0)[-1:]]
        found = [self.hub.member(b) for b in dict.fromkeys(by) if isinstance(b, str) and self.hub.db.members.exists({"_id": b})]
        return found or [None]

    def _ask_edge(self, run: dict, wf, step) -> tuple:
        """The gates of the way out ``step`` is on, asked as it is taken, before anything on it is done: refused, it raises in
        words and the record stays where it is. Asked once each time the way out is taken: the run keeps that they
        held (``gates.mark_asked``) until the record goes round to that state again, so what the way out's own automations
        then write, and a try again of one that failed, are not asked over. Work that a move by hand did was asked as the
        record was moved (``Hub.move_gates``). Returns ``(the way out, whose act took it)``, for the record's own write."""
        edge = gates.way_out(wf, step.on_edge)
        takers = self._took(run, wf, step, edge)
        if edge is None or not self._asked_on(run, edge) or gates.was_asked(run, edge):
            return step.on_edge, takers[-1]
        if step.id == FAILED.format(step=(step.needs or [""])[0]):
            return None, takers[-1]   # what keeps the answer failed: the record goes where that says, and the way out is not taken
        if not any((run["steps"].get(s.id) or {}).get("moved") is True for s in wf.steps if s.at_state == edge["from"]):
            hub, ref = self.hub, run["record"]
            rec = hub.records.read(*ref.split("/", 1)) or {}
            for who in takers:
                no = hub.edge_refusal(who, wf, edge, ref, rec, self._there(ref, rec, edge), run, told=False)
                if no is not None:
                    raise self._kept_in(who, edge, no)
        gates.mark_asked(run, edge)
        self._save(run)
        return step.on_edge, takers[-1]

    def _asked_on(self, run: dict, edge: dict) -> bool:
        """Whether anything is asked as the way out is taken: its gates, or a check its record's type once had (``nova/gates.py``)."""
        ref = run.get("record") or ""
        return bool(edge.get("gates")) or "/" in ref and bool(self.hub.former_checks(self.hub.record_type(ref.split("/", 1)[0])))

    @staticmethod
    def _ways_of(wf, step) -> list[dict]:
        """The ways out that the work of ``step`` takes, as the workflow lists them: those out of its state that it names as its
        own (``exits``). A way somebody takes by hand is none of them, wherever the workflow lists it."""
        if not step.at_state:
            return []
        outs = [e for e in (wf.shape or {}).get("edges") or [] if e["from"] == step.at_state and not e.get("hand")]
        return [e for e in outs if e["id"] in (step.exits or [])] or outs

    def _there(self, ref: str, rec: dict, edge: dict, step=None, values: dict | None = None) -> dict:
        """The record as the way out leaves it: in the state it leads to (a stop only the run keeps changes nothing of it), with
        what the answer ``values`` to ``step`` gives the fields its move asks for and those of the record's screens."""
        rt = self.hub.type_for(self.hub.record_type(ref.split("/", 1)[0]), rec)
        rec = self._with_screen(rt, rec, values)
        if not rt.lifecycle or edge["to"] not in rt.states():
            return rec
        t = rt.transition(schema.first(rec, rt.lifecycle["path"]), edge["to"]) if step is not None and step.state else None
        for n in self._own_asks(t):
            f = rt.field(n)
            if f and (values or {}).get(n) not in (None, ""):
                rec = schema.put(rec, f["path"], values[n])
        return schema.put(rec, rt.lifecycle["path"], edge["to"])

    @staticmethod
    def _own_asks(t: dict | None) -> list[str]:
        """The fields a move asks that the answer to the step may give by their names: not those of the screens its way out names,
        which the answer gives apart (``output["record"]``)."""
        return (t["said"]["asks"] if (t or {}).get("screens") and t.get("said") else (t or {}).get("asks")) or []

    @staticmethod
    def _with_screen(rt, rec: dict, values: dict | None) -> dict:
        """The record with what an answer gives its screens (``output["record"]``), as it will be once the answer is taken."""
        typed = (values or {}).get(screensmod.ANSWER)
        return Engine._with_typed(rt, rec, {n: v for n, v in typed.items() if rt.field(n)}) if isinstance(typed, dict) else rec

    def _ask_answer(self, member: dict, item: dict, run: dict, wf, step, values: dict) -> dict | None:
        """The gates of the way out this answer takes, or chooses while other work of the state is open, asked of who gives it
        before anything of the answer is kept or signed: refused, it raises in words. Returns the way out when the answer
        takes it now (``_finish`` marks it asked). Work whose answer a script keeps first (``save``) is asked once it is kept
        (``_ask_edge``), and a refusal then undoes all of it."""
        outs = self._ways_of(wf, step)
        edge = next((e for e in outs if e["id"] == values.get("outcome")), None) if step.outcomes else outs[0] if outs else None
        if edge is None or not self._asked_on(run, edge) or (run["steps"].get(step.id) or {}).get("moved") is True \
                or any(s.answers == step.id for s in wf.steps):
            return None
        last = all((run["steps"].get(s.id) or {}).get("state") in ("done", "skipped") for s in wf.steps
                   if s.at_state == step.at_state and s.id != step.id)
        others = [i for i in (run["steps"].get(step.id) or {}).get("each") or [] if i != item["id"]]   # once per person: the others'
        last = last and not (others and self.hub.db.items.count({"_id": {"$in": others}, "status": {"$ne": "done"}}))
        if not last and not step.outcomes:
            return None
        ref = run["record"]
        rec = self.hub.records.read(*ref.split("/", 1)) or {}
        no = self.hub.edge_refusal(member, wf, edge, ref, rec, self._there(ref, rec, edge, step, values), run,
                                   signing=self._signing(member, run, step, values.get("outcome") or ""))
        if no is not None:
            raise self._kept_in(member, edge, no)
        return edge if last else None

    def _signing(self, member: dict, run: dict, step, outcome: str) -> str | None:
        """The meaning ``member`` signs with by deciding ``step`` with ``outcome``, or None where that is no signature: a gate on
        the way out that asks for one of that meaning is met by the decision itself."""
        if step.kind != "gate" or not step.signs(outcome):
            return None
        return self.meaning_for(member, run, step, outcome)

    def _kept_in(self, who: dict | None, edge: dict, no) -> Exception:
        """What a refused way out raises: ``Denied`` when it is not for them, ``Invalid`` when it is not open yet."""
        from .hub import Denied, Invalid
        if no.never and who is not None:
            return Denied(f"{who['name']} may not take {edge['label']!r}: {no.words}")
        # a whole sentence is said alone, as a move's check said it
        refused = Invalid(no.words if isinstance(no.words, schema.Sentence) else f"Can't take {edge['label']!r}: {no.words}.")
        refused.gate = no   # with the records it waits for, for the page of whoever was refused (``App.waits_html``)
        return refused

    def ways_refused(self, member: dict, run: dict | None, step) -> dict:
        """The ways out of the state ``step`` is worked in that their gates keep ``member`` from taking now, by the outcome that
        takes each ("" for a state's one way out): ``{outcome: gates.Refusal}``. What a page offers and shuts; the answer
        itself is asked again (``_ask_answer``). A gate on a field the answer still gives is not judged here."""
        if run is None or not step.at_state:
            return {}
        wf = self.hub.workflow_of(run)[0]
        outs = [e for e in self._ways_of(wf, step) if self._asked_on(run, e)]
        if not outs:
            return {}
        ref, out = run["record"], {}
        rec = self.hub.records.read(*ref.split("/", 1)) or {}
        rt = self.hub.type_for(self.hub.record_type(ref.split("/", 1)[0]), rec)
        kept = any(s.answers == step.id for s in wf.steps)   # a script keeps the answer first: any field may be its to fill
        for e in outs:
            t = rt.transition(rt.state_of(rec), e["to"]) if rt.lifecycle and step.state and e["to"] in rt.states() else None
            on = self.screen_asked(run, step, e["id"] if step.outcomes else "")
            given = [f["name"] for f in rt.fields] if kept else [*((t or {}).get("asks") or []), *(on[2] if on else [])]
            no = self.hub.edge_refusal(member, wf, e, ref, rec, self._there(ref, rec, e), run, given, offer=True,
                                       signing=self._signing(member, run, step, e["id"] if step.outcomes else "approve"))
            if no is not None:
                out[e["id"] if step.outcomes else ""] = no
        return out

    def asked_at_move(self, run: dict | None, step) -> dict:
        """The ways out of the step's state with a gate that names an action, which no page asks: ``{outcome: [its title]}``."""
        if run is None or not step.at_state:
            return {}
        out = {}
        for e in self._ways_of(self.hub.workflow_of(run)[0], step):
            if (titles := [g.title for x in gates.each(e.get("gates"))
                                                          if (g := self.hub.gate(x["gate"])) is not None and g.action]):
                out[e["id"] if step.outcomes else ""] = titles
        return out

    def _require_eligible(self, member: dict, item: dict, *, ticked: bool = False) -> None:
        from .hub import Denied
        ok, why = self.eligibility(member, item, ticked=ticked)
        if not ok:
            self.hub.track.append(member, "item.refused", f"item:{item['id']}", run_id=item["run_id"],
                                  cause=item["cause"], data={"reason": why})
            self.require_in_reach(member, item)  # out of reach, said without the step or the scope
            if acting.is_model(member) and why == acting.HIDDEN:
                raise Denied(why)  # nothing of it is said to a model, not its name
            raise Denied(f"{member['name']} may not take '{self.what(self.item_told(member, item))}': {why}")

    def claim(self, member: dict, item_id: str, *, cause: int | None = None) -> dict:
        """``member`` takes the item. ``cause``: the track event that made them take it (a workflow that takes it
        for them names its own); else the event that made the item."""
        from .hub import Invalid
        with self.hub.db:
            item = self.item(item_id)
            self._require_eligible(member, item)
            given, broken = self._frames_now(member, item)
            if item["status"] == "claimed" and not broken:
                return item
            if item["kind"] == "notice":
                raise Invalid("a notice is acknowledged, not claimed")
            if item["status"] != "claimed":
                kept = {"step": item["step_id"], "frames": given} if given else None
                self.hub.db.items.set(item_id, {"status": "claimed", "claimed_by": member["id"], "updated_at": utcnow(),
                                                **({"frames_given": kept} if kept or item.get("frames_given") else {})})
                entry = next((e for e in reversed(item.get("history") or []) if e.get("step") == item["step_id"]
                              and not e.get("done_at")), None)
                if entry is not None and not entry.get("taken_at"):
                    self._hist_update(item_id, item["step_id"], taken_at=utcnow())
                seq = self.hub.track.append(member, "item.claimed", f"item:{item_id}", run_id=item["run_id"],
                                            cause=cause or item["cause"],
                                            data={"step": item["step_id"], **({"frames": given} if given else {})})
                self.hub.work_given(item["run_id"], item_id, member["id"], member, seq)
            if broken:   # it was to work with those words or not at all: a person takes the work, and is told why
                self.release(member, item_id, broken, escalate=True)
        if broken:
            raise Invalid(broken)
        return self.item(item_id)

    def _frames_now(self, member: dict, item: dict) -> tuple[list[dict], str]:
        """The Frames in force for this agent as it takes a step (``nova/agent_frames.py``), as refs, which the item keeps
        (``frames_given``) and the track names, so what it is given does not change under its work; and why it cannot be given
        them, in words, when a copy Nova keeps is not the text that was approved. None for a person."""
        refs = self._frames_for(member, item)
        try:
            for r in refs:
                frames.kept(self.hub.db, r)
        except frames.Broken as exc:
            return refs, (f"{exc}, so {member['name']} is not given this work: a policy owner takes the Frame off its list, or "
                          f"approves it again")
        return refs, ""

    def _frames_for(self, member: dict, item: dict) -> list[dict]:
        """The Frames this member works the item with: an agent's own work only (never a person's, whoever had it before, and
        never a notice), those it was taken with, or those in force while nobody has taken it."""
        if member.get("kind") != "agent" or item["kind"] not in ("task", "gate"):
            return []
        if item["status"] != "claimed":
            return self.hub.frames_of(member)
        held = item.get("frames_given") or {}
        return (held.get("frames") or []) if held.get("step") == item["step_id"] else []

    def _frames_view(self, member: dict, item: dict) -> dict | None:
        """The Frames a step gives this agent, with their text framed (:func:`nova.frames.framed`): those it took the work with, or,
        for work nobody has taken, those it would. Never a part of ``context``: an address in one is no address the step named."""
        refs = self._frames_for(member, item)
        try:
            return frames.framed([frames.kept(self.hub.db, r) for r in refs])
        except frames.Broken as exc:   # changed since it was taken: nothing is made of words nobody approved
            from .hub import Invalid
            raise Invalid(f"{exc}: this work cannot be done with it") from None

    DRAFT_MOST = 20000  # characters of an escalating agent's draft kept for whoever takes over

    def release(self, member: dict, item_id: str, note: str = "", *, escalate: bool = False,
                draft: dict | None = None, failed: bool = False, cause: int | None = None, withheld: bool = False) -> dict:
        """Give an item back. ``withheld``: the note is Nova's own, why the step gave the agent nothing (``_given_back``). ``escalate`` (what an agent does when it cannot do the work well) hands it to people; ``failed``
        says that its model could not (no answer came of it), and not that the agent would not.
        ``draft``: the answer such an agent had so far, kept on the item (``agent_draft``) for whoever takes over
        beside its reason: the work is theirs to finish, not to start again. ``cause``: the track event that gave it
        back (an MCP call); else the event that made the item."""
        from .hub import Denied
        from .hub import Invalid
        item = self.item(item_id)
        if acting.is_model(member) and (why := acting.why_not(self.hub, member, item)):
            raise Denied(why)
        if item["status"] != "claimed":
            raise Invalid("only an item someone is working on can be given back")
        if item["claimed_by"] != member["id"]:
            raise Denied("only whoever is working on an item gives it back")
        persons_only = 1 if (escalate or item["persons_only"]) else 0
        role, assignee = item["role"], item["assignee"]
        if persons_only and member["kind"] == "agent":
            role, assignee = self._to_people(item)
        given = (self.hub.db.items.get(item_id) or {}).get("read_as_workflow")
        if member["kind"] == "agent" and given and not withheld:   # its words are read by whoever takes over, who may not open
            note, draft = context_actions.GIVEN_BACK, None              # what it was given: only that it gave the work back is kept
        change = {"status": "open", "claimed_by": None, "persons_only": persons_only, "note": note,
                  "role": role, "assignee": assignee, "updated_at": utcnow()}
        if escalate and member["kind"] == "agent" and isinstance(draft, dict) and draft:
            kept = json.dumps(draft, default=str, ensure_ascii=False)
            if len(kept) <= self.DRAFT_MOST:
                change["agent_draft"] = {"by": member["id"], "step": item["step_id"], "answer": draft}
        # said while the agent still holds it: a web agent's event is allowed only on work it holds (``web_work_ok``), and
        # once given to a named person the work is no longer its own
        self.hub.track.append(member, "item.escalated" if escalate else "item.released", f"item:{item_id}",
                              run_id=item["run_id"], cause=cause or item["cause"],
                              data={"note": note, "step": item["step_id"], **({"failed": True} if escalate and failed else {}),
                                    **({"withheld": True} if withheld else {})})
        self.hub.db.items.set(item_id, change)
        return self.item(item_id)

    def _agent_escalation(self, item: dict) -> dict | None:
        """The track event of an agent's escalation of this item to people, when that is the last thing said of it at
        its step: an ``item.escalated`` by an agent since the step began, with no ``item.asked_again`` after it."""
        for ev in self.hub.db.events.find({"subject": f"item:{item['id']}",
                                           "action": {"$in": ["item.escalated", "item.asked_again"]}},
                                          sort=[("seq", -1)], limit=1):
            if (ev["action"] == "item.escalated" and ev.get("actor_kind") == "agent"
                    and (ev.get("data") or {}).get("step") == item["step_id"]
                    and (ev["at"] or "") >= (item.get("step_started_at") or "")):
                return ev
        return None

    def ask_again_refusal(self, member: dict, item: dict) -> tuple[type, str] | None:
        """Why ``member`` may not send this item back to the agents that escalated it, as (error class, words); None
        when they may (the note, which they must give, apart)."""
        from .hub import Denied, Invalid
        if member["kind"] != "person" or acting.is_model(member):
            return Denied, "only a person sends work back to an agent"
        if item["status"] not in ("open", "claimed"):
            return Invalid, "this item is finished"
        if item["status"] == "claimed" and item["claimed_by"] != member["id"]:
            who = self.hub.db.members.get(item["claimed_by"]) or {}
            return Denied, f"{who.get('name') or 'someone else'} is working on it"
        if item["kind"] != "task" or self._agent_escalation(item) is None:
            return Invalid, "no agent passed this work up to people, so there is nothing to ask again"
        ok, why = self.eligibility(member, item)
        if not ok:
            return Denied, f"{member['name']} does not have this work now: {why}"
        run, wf, step = self.step_of(item)
        capability = self._agent_capability(step)
        if capability is None:
            return Invalid, f"'{step.title}' is not work an agent may do, so it stays with people"
        route = self._route(run, step)
        if route["persons_only"]:
            return Invalid, f"'{step.title}' is for people only now: no agent may be given it"
        if route["assignee"] and (self.hub.db.members.get(route["assignee"]) or {}).get("kind") != "agent":
            return Invalid, f"'{step.title}' names a person for it, not an agent"
        if not any(self._agent_fits(m, step, capability, run=run) for m in self.hub.step_holders(step)):
            return Invalid, (f"no agent that can do '{step.title}' is in the {self.hub.role_name(step.role)} now: "
                             f"ask someone to turn one on, or do it yourself")
        return None

    def ask_agent_again(self, member: dict, item_id: str, note: str, *, cause: int | None = None) -> dict:
        """A person who holds work an agent passed up to people sends it back to the agents, with what changed or what
        to do differently (``note``, required): the item is as the step made it (its role, its assignee, people only
        only if the step says), open, and the agent's next try is given the person's words and its own earlier ones.
        ``cause``: the track event that sent it (an MCP call); else the event that made the item."""
        from .hub import Invalid
        note = (note or "").strip()
        if not note:
            raise Invalid("say what changed, or what the agent should do differently")
        with self.hub.db:
            item = self.item(item_id)
            refused = self.ask_again_refusal(member, item)
            if refused:
                raise refused[0](refused[1])
            run, wf, step = self.step_of(item)
            route = self._route(run, step)
            before = self._agent_escalation(item)
            then = {"by": member["name"], "note": note[:2000], "agent": self.hub.member(before["actor"])["name"],
                    "agent_note": str((before.get("data") or {}).get("note") or "")[:2000], "step": item["step_id"]}
            self.hub.db.items.set(item_id, {
                "status": "open", "claimed_by": None, "note": note, "asked_again": then, "role": route["role"],
                "assignee": route["assignee"], "persons_only": route["persons_only"], "updated_at": utcnow()})
            self.hub.track.append(member, "item.asked_again", f"item:{item_id}", run_id=item["run_id"],
                                  cause=cause or item["cause"], data={"note": note, "step": item["step_id"],
                                                             "agent": before["actor"]})
        self.hub.wake_agents()
        return self.item(item_id)

    THOUGHT_ENDS = ("answered", "escalated", "failed", "looped")

    def think(self, member: dict, item_id: str, attempt: int, text: str, end: str | None = None,
              model: str | None = None) -> dict:
        """What the agent's model has thought so far on the item it is working on, attempt by attempt: written again
        as it grows (the runner does, about once a second), and once more when the attempt ends (``end``: answered,
        escalated, failed, or ``looped``: stopped going round in a loop; an answer the hub refused is followed by
        another attempt). Only the agent holding the item writes it, and an attempt that has ended is not written
        again. It is kept beside the track, not on it: the
        track says what was done and by whom; this is how a model got there, shown in the record's History to
        whoever may see the step (:mod:`nova.journey`). Very long thinking keeps its start and its end."""
        from .hub import Denied, Invalid
        from .models import kept
        item = self.item(item_id)
        if member.get("kind") != "agent" or item["status"] != "claimed" or item["claimed_by"] != member["id"]:
            raise Denied("only the agent working on an item keeps its thinking")
        if not isinstance(attempt, int) or isinstance(attempt, bool) or not 1 <= attempt <= 9:
            raise Invalid("attempt is a number from 1 to 9")
        if not isinstance(text, str):
            raise Invalid("text is the model's thinking, as text")
        if end is not None and end not in self.THOUGHT_ENDS:
            raise Invalid(f"end is one of {', '.join(self.THOUGHT_ENDS)}")
        if model is not None and (not isinstance(model, str) or len(model) > 200):
            raise Invalid("model names the model, in at most 200 characters")
        if (self.hub.db.items.get(item_id) or {}).get("read_as_workflow"):   # read on the work's page by those who may not open what it was given: none of it is kept
            text = ""
        text, cut = kept(text)
        # a runner counts its attempts from 1 each time it takes the item, and an item may be taken again (passed up to
        # people, then asked again): this take's attempts follow the ones already kept, beside them, not over them
        taken = next(iter(self.hub.db.events.find({"subject": f"item:{item_id}", "action": "item.claimed"},
                                                  sort=[("seq", -1)], limit=1)), None)
        claim = (taken or {}).get("seq") or 0
        before = max([t["attempt"] for t in self.hub.db.thoughts.find({"item": item_id}) if t.get("claim") != claim],
                     default=0)
        attempt += before
        tid, now = f"{item_id}:{attempt}", utcnow()
        fields = {"text": text, "cut": cut, "at": now, "end": end, "tick": time.time_ns()}
        if model:
            fields["model"] = model
        n = self.hub.db.thoughts.update(
            {"_id": tid, "end": None},
            {"$set": fields, "$setOnInsert": {"item": item_id, "run_id": item["run_id"], "step_id": item["step_id"],
                                              "member": member["id"], "attempt": attempt, "claim": claim,
                                              "started_at": now}},
            upsert=self.hub.db.thoughts.get(tid) is None)
        if not n:
            raise Invalid("that attempt's thinking has ended")
        return {"id": tid, "end": end, "cut": cut}

    MODEL_USES = ("answer", "read", "reply")
    MODEL_OUTCOMES = ("answered", "escalated", "failed")
    USAGE_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    SIZE_KEYS = ("system", "instructions", "frames", "results", "total", "room")   # characters of a prompt's parts (``sizes``; ``context`` too: one number a key)

    def model_used(self, member: dict, item_id: str, data: dict) -> int:
        """On the track (``item.model_used``): what an agent's model was sent for the item the agent holds (a model off the
        premises, and a model here too, which has no provider, region or listing to say), as its runner says it sent it: the model asked and the one that served it, any file a runner says it
        sent (names, types and sizes, never their bytes: none goes from a runner that holds to the rule that a file
        stays on the premises, and one that does not is written all the same), the tokens it used, the sizes in characters of what it
        was sent (``sizes``: the system prompt, the instructions, the Frames, each context entry by its key, what its searches brought back, the
        whole and the room its window allows; and ``local`` for a model on the premises, which is told too), what it was doing (answering the step,
        reading a picture, replying to a mention) and how that ended. Who runs the model and where is the
        organization's pack's to say (``[[models.hosted]]``), not the runner's; a model the pack does not list for the
        agent is written all the same (``listed`` false): what left the premises is said whatever it was. Returns
        the event's number."""
        from .hub import Denied, Invalid
        from .models import THINKING_LEVELS
        item = self.item(item_id)
        if member.get("kind") != "agent" or self.holder(item) != member["id"]:
            raise Denied("only the agent working on an item says what its model was sent")
        if not isinstance(data, dict):
            raise Invalid("say what the model was sent, as an object")
        spec = data.get("spec")
        if not isinstance(spec, str) or not 0 < len(spec) <= 200:
            raise Invalid("spec names the model, in at most 200 characters")
        what, outcome, attempt = data.get("what"), data.get("outcome"), data.get("attempt")
        if what not in self.MODEL_USES:
            raise Invalid(f"what is one of {', '.join(self.MODEL_USES)}")
        if outcome not in self.MODEL_OUTCOMES:
            raise Invalid(f"outcome is one of {', '.join(self.MODEL_OUTCOMES)}")
        if attempt is not None and (not isinstance(attempt, int) or isinstance(attempt, bool) or not 1 <= attempt <= 9):
            raise Invalid("attempt is a number from 1 to 9")
        files = data.get("files") or []
        if not isinstance(files, list) or len(files) > 100 or not all(isinstance(f, dict) for f in files):
            raise Invalid("files is a list of at most 100 files")
        count = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0  # noqa: E731
        said = lambda v, n: str(v)[:n] if v not in (None, "") else None  # noqa: E731
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        where = self.hub.hosted_models(member["id"]).get(spec) or {}  # the pack's listing and the organization's own
        sizes = data.get("sizes") if isinstance(data.get("sizes"), dict) else {}
        sizes = {**{k: count(sizes[k]) for k in self.SIZE_KEYS if k in sizes},
                 **({"context": {str(k)[:100]: count(v) for k, v in list(sizes["context"].items())[:100]}}
                    if isinstance(sizes.get("context"), dict) else {})}
        here = data.get("local") is True and not where   # a model the pack lists as hosted is never written as one here
        entry = {"step": item["step_id"], "spec": spec, "served_by": said(data.get("served_by"), 200),
                 **({} if here else {"provider": where.get("provider"), "region": where.get("region"), "listed": bool(where)}),
                 "what": what, "outcome": outcome, "attempt": attempt,
                 **({"files": [{"name": said(f.get("name"), 200), "contentType": said(f.get("contentType"), 100),
                                "size": count(f.get("size"))} for f in files]} if files else {}),
                 "usage": {k: count(usage[k]) for k in self.USAGE_KEYS if k in usage},
                 **({"local": True} if here else {}), **({"sizes": sizes} if sizes else {})}
        if data.get("error"):
            entry["error"] = said(data["error"], 300)
        if data.get("thinking") in THINKING_LEVELS:  # the level its profile asked for (``thinking``)
            entry["thinking"] = data["thinking"]
        return self.hub.track.append(member, "item.model_used", f"item:{item_id}", run_id=item.get("run_id"),
                                     cause=item.get("cause"), data=entry)

    def holder(self, item: dict) -> str | None:
        """Who has this work in hand: whoever claimed it, else the one it is assigned to."""
        if item["status"] == "claimed":
            return item["claimed_by"]
        return item["assignee"] if item["status"] == "open" else None

    def may_reassign(self, member: dict, item: dict) -> bool:
        """A person holding the step's escalation role or the organization's, or a policy owner, may give work to a named
        person, and move work that is in someone else's hands (claimed, or assigned to them) to another person or
        back to the queue, at any time: a holiday is known before the work is late. Work waiting in the queue, which
        no one holds, is given to a named person the same way."""
        if item["kind"] in ("notice", "hold") or item["status"] not in ("open", "claimed"):
            return False
        run, _, step = self.step_of(item)
        if wfmod.goes_with_the_record(step) and (item.get("role") or self.hub.everyone_alone_takes(step)):
            ref = str(run.get("record") or "")   # the work of whoever has the record: who may say who has that says whose it is
            rec = self.hub.records.read(*ref.split("/", 1)) if "/" in ref else None
            if rec and member.get("kind") == "person" and member.get("status") == "active" and \
                    self.hub.assign_refusal(member, self.hub.type_for(self.hub.record_type(rec["resourceType"]), rec), rec) is None:
                return True
        if not item.get("role"):  # one person's own work (assign_to, no role): it is not moved to anyone else
            return False
        held = self.holder(item)
        if getattr(step, "reassign_by", None):  # the step names who reassigns it: those roles alone, and whoever has it
            if member.get("kind") != "person" or member.get("status") != "active":
                return False
            if (bool(held) and held == member["id"]) or set(step.reassign_by) & set(self.hub.roles_of(member["id"])) or self.hub.key_for(member, step.reassign_by):
                return True
            # but work is never stuck with someone who is away: when none of those roles' people (other than who has it,
            # and anyone the step's not_by keeps off it) is left to move it, the escalation role or a policy owner does
            roles = {r for r in (getattr(step, "escalate_to", None), self.hub.organization.get("escalation_role")) if r}
            if not (roles & set(member["roles"]) or self.hub.is_policy_owner(member)):
                return False
            return not any(m["id"] != held and m.get("status") == "active"
                           and set(step.reassign_by) & set(self.hub.roles_of(m["id"]))
                           and not self.not_by_bar(run, step, m)
                           for m in self.hub.members("person"))
        if held == member["id"]:
            return False
        if member.get("kind") != "person" or member.get("status") != "active":
            return False
        roles = {r for r in (getattr(step, "escalate_to", None), self.hub.organization.get("escalation_role")) if r}
        return bool(roles & set(member["roles"])) or self.hub.is_policy_owner(member)

    def may_read_handoff_note(self, viewer: dict, ev: dict) -> bool:
        """The note on a hand-off event (work given back, passed up, sent back to the agent or given to a named person) is for its parties: whoever
        gave it, whoever it was given to, the person it was taken from, and people who may reassign that work, or a
        policy owner. A switch-off's note is the reason someone is away, and is never read in History."""
        data = ev.get("data") or {}
        if data.get("switched_off") or not isinstance(viewer, dict):
            return False
        if viewer["id"] in (ev.get("actor"), data.get("to"), data.get("from")):
            return True
        if self.hub.is_policy_owner(viewer):
            return True
        try:
            item = self.item(str(ev.get("subject") or "").partition(":")[2])
        except Exception:
            return False
        return self.may_reassign(viewer, item)

    def reassign_refusal(self, member: dict, item: dict) -> str:
        """Why ``member`` may not move this work to someone else, in words: who does."""
        _, _, step = self.step_of(item)
        if getattr(step, "reassign_by", None):
            who = " or ".join(schema.a_an(schema.mid_sentence((self.hub.db.roles.get(r) or {}).get("name") or r))
                              for r in step.reassign_by)
            return (f"{member['name']} may not reassign this: only {who} moves “{self.what(self.item_told(member, item))}” to someone else"
                    f" (the person it is with gives it on too)")
        return f"{member['name']} may not reassign this: the escalation group or a policy owner does"

    def may_take_over(self, member: dict, item: dict) -> bool:
        """Overdue work in someone else's hands (claimed by them, or assigned to them and waiting) can be taken back
        by whoever the overdue notice went to: a person holding the step's escalation role or the organization's, or a
        policy owner."""
        return bool(item["escalated"]) and bool(self.holder(item)) and self.may_reassign(member, item)

    def reassign_options(self, item: dict, reaches: dict | None = None) -> list[dict]:
        """The active people who could do this step, but for the one who has it now. ``reaches``: a dict a caller
        asking about many items keeps, so each person's Reach is built once."""
        held = self.holder(item)
        out = []
        for m in self.hub.members("person"):
            if m["id"] == held or m.get("status") != "active":
                continue
            if reaches is not None and m["id"] not in reaches:
                reaches[m["id"]] = self.hub.reach(m)
            reach = None if reaches is None else reaches[m["id"]]
            if self.eligibility(m, {**item, "status": "open", "claimed_by": None, "assignee": None}, reach)[0]:
                out.append(m)
        return out

    def take_over(self, member: dict, item_id: str, note: str = "", to: str | None = None, *, with_record: bool = False) -> dict:
        """Take work off whoever has it, or give work waiting in the queue to a named person. ``to`` names the person it
        goes to (who must be able to do the step), or "queue" for anyone who can (work in someone's hands only);
        without it, overdue work is claimed by this member when they may do it, else it goes back to the queue (a
        manager reassigns restricted work, never does it). ``with_record``: it goes with its record, which was given to ``to``. ``note``
        says that to whoever had it; nobody wrote a reason, so none is on the work, nor said to whoever has it now."""
        from .hub import Denied, Invalid
        if self.item(item_id)["kind"] == "notice":
            return self.take_over_from_notice(member, item_id, note)
        with self.hub.db:
            item = self.item(item_id)
            self.require_in_reach(member, item)
            if to:
                if not self.may_reassign(member, item):
                    raise Denied(self.reassign_refusal(member, item))
            elif not self.may_take_over(member, item):
                raise Denied(f"{member['name']} may not take this over: only overdue work, by the escalation group or a"
                             " policy owner")
            if not (note or "").strip():
                raise Invalid("say why the work is moved: the one who had it will see it")
            before = self.holder(item)
            if to == "queue" and before is None:
                raise Invalid("the work is in the queue already: give it to a named person, or leave it there")
            free = {**item, "status": "open", "claimed_by": None, "assignee": None}
            if to and to != "queue":
                who = self.hub.member(to)
                ok, why = self.eligibility(who, free) if who and who["kind"] == "person" else (False, "not a person")
                if not ok:
                    raise Invalid(f"{(who or {}).get('name', to)} cannot do this step: {why}")
                status, claimed, assignee = "open", None, to
            elif to == "queue":
                status, claimed, assignee = "open", None, None
            else:
                ok, _ = self.eligibility(member, free)
                status, claimed, assignee = ("claimed", member["id"], member["id"]) if ok else ("open", None, None)
            self.hub.db.items.set(item_id, {"status": status, "claimed_by": claimed, "assignee": assignee,
                                            "note": "" if with_record else note, "updated_at": utcnow()})
            seq = self.hub.track.append(member, "item.taken_over", f"item:{item_id}", run_id=item["run_id"],
                                        cause=item["cause"], data={"from": before, "to": claimed or assignee,
                                                                   "claimed": bool(claimed), "note": note,
                                                                   "step": item["step_id"]})
            self.hub.work_given(item["run_id"], item_id, claimed or assignee, member, seq)
            self.close_hand_notices(member, seq, item_id=item_id)  # the work it gave them is no longer theirs
            if before and before != member["id"]:
                who = self.hub.member(before)
                if who and who["kind"] == "person":
                    run, _, step = self.step_of(item)
                    self.alert(run, step, [notices.who(member), " moved \"", *notices.work(item), "\" off you", self._said_of(item, f": {note}")],
                               assignee=before, cause=None)
            if assignee and assignee != member["id"]:  # the person it is given to is told, and follows the record
                run, _, step = self.step_of(item)
                self.told_of_work(run, step, assignee, [notices.who(member), " gave you \u201c", *notices.work(item), "\u201d", "." if with_record else self._said_of(item, f": {note}", ".")],
                                  cause=seq, by=member)
        return self.item(item_id)

    def telling_once(self):
        """While a change gives people the work of many records (a move to another space): nobody is told of each piece
        (``told_of_work``), and no group of each that is back with it (``release_claims_of``). It gives a list, to which ``(the person, the
        record)`` is added for each; the caller tells them once."""
        import contextlib

        @contextlib.contextmanager
        def held():
            saved, self._told = self._told, []
            try:
                yield self._told
            finally:
                self._told = saved
        return held()

    @staticmethod
    def _said_of(item: dict, words: str, otherwise: str = "") -> dict:
        """What somebody wrote as they passed a piece of work on: for whoever may see its step, and the record or the work (``work_told``)."""
        return notices.when(words, otherwise, step=item["step_id"], theirs=True)

    def told_of_work(self, run: dict, step, person: str, text, *, cause: int | None = None,
                     by: dict | None = None) -> str | None:
        """Work was given to the person ``person`` by name (a move that picked them, a reassignment, a switch-off that
        handed it on) or returned to them with its reason: they are told in Notices, and follow the record it is about
        (``following``, unless they stopped following it). Only a person switched on is told; never an agent, and not
        the one who made the hand-off. Returns the notice made. ``by``: who gave the work (the actor of the follow on
        the track); else the run's own automation. ``text``: as ``_notice`` has it."""
        hub = self.hub
        m = hub.db.members.find_one({"_id": person}, fields=["status", "kind"])
        if not m or m["status"] != "active" or m["kind"] != "person":
            return None
        ref = run.get("record") if "/" in str(run.get("record") or "") else None
        told = None
        if self._told is not None:
            self._told.append((person, ref))
        else:
            told = self._notice(run, step, text, assignee=person, cause=cause, about=ref, hands=True)
        if ref:  # one notice says it is theirs: the work's, which says what to do
            hub.given.close(ref, by or self.automation_actor(run), cause, "work on it was given to them", member=person)
            from .following import following_of
            from .hub import Denied, NotFound
            fol = following_of(hub)
            try:
                if fol._chosen(ref).get(person) != "off":
                    fol.follow(hub.member(person), ref, "assigned", by=by or self.automation_actor(run))
            except (Denied, NotFound):
                pass  # out of reach of the record: they are told of the work, and follow nothing
        return told

    def escalated_item(self, member: dict, notice: dict) -> dict | None:
        """The overdue item an escalation notice is about, when this member may take it over from the notice: it is
        still open, and they may claim it (it waits on a queue they can take from) or take it off whoever has it."""
        iid = notice.get("escalates") if notice.get("kind") == "notice" else None
        if not iid or notice["status"] not in ("open", "claimed") or not self.eligibility(member, notice)[0]:
            return None
        item = self.hub.db.items.get(iid)
        if not item or item["status"] not in ("open", "claimed"):
            return None
        item = self.item(iid)
        if self.holder(item) == member["id"]:
            return None
        free = {**item, "status": "open", "claimed_by": None, "assignee": None}
        if self.holder(item) is None:
            return item if self.eligibility(member, item)[0] else None
        return item if self.may_take_over(member, item) and self.eligibility(member, free)[0] else None

    def take_over_from_notice(self, member: dict, notice_id: str, note: str = "") -> dict:
        """Take it over, from the overdue notice: the item it is about is claimed by this member (taken off whoever
        had it, who is told why), and the notice is acknowledged. Returns the item taken."""
        from .hub import Denied
        notice = self.item(notice_id)
        item = self.escalated_item(member, notice)
        if item is None:
            raise Denied(f"{member['name']} may not take this over: the work is done, someone else has it, or it "
                         "needs what you do not hold")
        if self.holder(item) is None:
            taken = self.claim(member, item["id"])
        else:
            taken = self.take_over(member, item["id"], (note or "").strip() or f"Overdue: {member['name']} took it over")
        self.acknowledge(member, notice_id)
        return taken

    @staticmethod
    def people_now(step) -> str | None:
        """The role whose people do a step that reads the web while the server's internet access is off (no agent
        may take it then: ``_agent_fits``): its ``people_role``. None for any other step (one that says
        ``internet_optional`` too, which agents still do), or while access is on.
        Work routed before access was turned off keeps its role, and the people_role's holders may take it too
        (``_refusals``, ``inbox``)."""
        if getattr(step, "people_role", None) and web_access.waits_for_web(step):
            return step.people_role
        return None

    def _directive_route(self, run: dict, step, assignee: str | None) -> tuple[str, bool, str | None]:
        """Where work on a file with a subject's directive, or a record under a scope, goes: (role, persons_only,
        assignee). An agent the directive withholds the file from, or who is not in the record's scope, never gets it
        (its inputs copy the file), so the item goes to people:
        the step's people_role when a person holds it, else its own role. And when some people who hold the role
        are excluded by the directive and exactly one who holds it is allowed, it is offered to that one first."""
        hub = self.hub
        rec = run["record"]
        role, persons_only = step.role, bool(step.persons_only)
        if not persons_only and any(m["kind"] != "person" and hub.kept_from(m, rec, reaching=True)
                                    for m in hub.step_holders(step)):
            persons_only = True
            people_role = getattr(step, "people_role", None)
            if people_role and hub.active_holders(people_role, persons_only=True):
                role = people_role
        if not assignee:
            people = hub.step_holders(step, role, persons_only=True)
            allowed = [m for m in people if not hub.kept_from(m, rec, reaching=True)]
            if len(allowed) == 1 and len(allowed) < len(people):
                assignee = allowed[0]["id"]
        return role, persons_only, assignee

    def _named_person(self, run: dict, step) -> dict | None:
        """The member a step's ``assign_to`` names for this run now, as a member; None when it names none."""
        if not getattr(step, "assign_to", None):
            return None
        who = self._render(step.assign_to, self._live_ctx(run))
        who = str((who.get("reference") if isinstance(who, dict) else who) or "").split("/")[-1]
        try:
            return self.hub.member(who) if who and self.hub.db.members.get(who) else None
        except Exception:  # noqa: BLE001 - not a member
            return None

    def nobody_named(self, run: dict, placeholder) -> str | None:
        """Why ``{{record.reporter.manager}}`` names nobody who can do anything for this run now, in words ("the reporter has no
        manager"), or None: it names someone who is here, or it is not a person reached through the record."""
        m = wfmod.TEMPLATE.fullmatch(str(placeholder or "").strip())
        ref = str(run.get("record") or "")
        rec = self.hub.records.read(*ref.split("/", 1)) if m and m.group(1).startswith("record.") and "/" in ref else None
        rt = self.hub.record_type_for_reading(rec["resourceType"]) if rec else None
        if rt is None or person_paths.person_field(rt, m.group(1).split(".")[1]) is None:
            return None
        try:
            return person_paths.People(self.hub).who(rt, rec, m.group(1)[7:])[1]
        except ValueError as exc:
            return str(exc)

    def _to_people(self, item: dict) -> tuple[str | None, str | None]:
        """Where an item goes when it is handed from agents to people: (role, assignee). Never to a role no person
        holds, where it would wait for good."""
        run, wf, step = self.step_of(item)
        if shownmod.is_shown(run) and (who := shownmod.person(self, run)):   # one person's, as it would have been without the agent
            return None, who
        # a run a record's type started (``type:<id>``) or a schedule started has no member as its starter
        starter = self.hub.member(run["started_by"]) if run.get("started_by") and \
            self.hub.db.members.get(run["started_by"]) else None
        about = run.get("record")

        def reaches(m) -> bool:  # work about a record goes to people in its reach: the rest could not take it, and
            # neither could whoever the step's not_by keeps off it (who claimed it, started it, did an earlier step)
            return (not about or not kept_by_reach(self.hub, m, about)) and not self.not_by_bar(run, step, m)
        starter = starter if starter and starter["kind"] == "person" and starter["status"] == "active" \
            and reaches(starter) else None
        first = getattr(step, "people_role", None) or item["role"]
        if first and self.hub.role_agents_only(first):   # an agents' group holds it: people take it in another group of the ways out
            first = next((g for g in self.hub.work_takers(step) if g != "everyone" and not self.hub.role_agents_only(g)), first)
        if item["assignee"]:
            who = self.hub.member(item["assignee"])
            if who and who["kind"] == "person" and who["status"] == "active" and reaches(who):
                return first, item["assignee"]
        named = self._named_person(run, step)  # the person the step names (``assign_to``): a named person, the role only limits
        if named and named["kind"] == "person" and named["status"] == "active" and reaches(named) \
                and set(named["roles"]) & {r for r in (first, item["role"]) if r}:
            return (first if first in named["roles"] else item["role"]), named["id"]
        # people_role, then the step's own role, then the organization's escalation role: the first a person holds
        for role in dict.fromkeys(r for r in (first, item["role"], self.hub.organization.get("escalation_role")) if r):
            if starter and role in starter["roles"]:
                return role, starter["id"]
            if any(m and m["kind"] == "person" and m["status"] == "active" and reaches(m)
                   for m in (self.hub.member(x) for x in self._holders(role))):
                return role, None
        if starter:
            return first, starter["id"]
        roles = [r for r in dict.fromkeys((first, item["role"], self.hub.organization.get("escalation_role"))) if r]
        if step.not_by and any(m and m["kind"] == "person" and m["status"] == "active"
                               and (not about or not kept_by_reach(self.hub, m, about))
                               for r in roles for m in (self.hub.member(x) for x in self._holders(r))):
            # people hold the role, and every one of them is kept off the work by ``not_by``: nobody is left to take
            # it. Say so to the policy owners, who may change who may do it, rather than let it wait unseen
            self.alert(run, step, ["Nobody is left to take \u201c", notices.step(step.id), "\u201d: each person who holds "
                                   f"{' or '.join(self.hub.role_name(r) for r in roles)} is kept off it by the "
                                   f"step's rule on who may not do it ({item['id']})"], cause=item["cause"],
                       about=about, owners_too=True)
        return self.hub.organization.get("escalation_role") or first, None  # no person anywhere: the organization's problem

    def work_of(self, mid: str) -> list[dict]:
        """The pieces of people's work a member holds now (claimed by them, or given to them and not yet taken), oldest
        first: what asking who takes it when they are switched off is about (``release_claims_of``)."""
        return [self.item(r["id"]) for r in self.hub.db.items.find(
            {"status": {"$in": ["open", "claimed"]}, "kind": {"$in": ["task", "gate"]},
             "$or": [{"claimed_by": mid}, {"assignee": mid}]}, sort="n", fields=["id"])]

    def release_claims_of(self, mid: str, actor: dict, reason: str, *, only=None, tell: bool = True,
                          give: dict | None = None, off: bool = False) -> list[str]:
        """Work a member was doing, or that was theirs alone, goes back to its role, and the role (or whoever covers
        for it) is told: work does not wait unseen on someone who is gone. Their notices are passed on the same way,
        and approvals of an agent's held work move to someone who may approve it. ``only``: a test of one row, for
        the work to release (somebody a limit keeps out now releases the work about what is under it). ``give``: a piece of
        work (its item id) to the named person who takes it (``Hub.switch_off_work``: checked), told and following the
        record; what it does not name goes back to its role. One person's own work, which no role takes, is named only as a
        seed's people are switched off (``nova/seed_owner.py``): ``switch_off_work`` offers it to nobody. ``off``: the member
        is being switched off, which the track and History say so. Within ``telling_once`` no group is told: the caller does."""
        hub = self.hub
        who = notices.who(hub.db.members.get(mid) or {"id": mid})
        released = []
        rows = hub.db.items.find({"status": {"$in": ["open", "claimed"]}, "kind": {"$in": ["task", "gate"]},
                                  "$or": [{"claimed_by": mid}, {"assignee": mid}]}, sort="n")
        for row in rows:
            if only is not None and not only(row):
                continue
            to = (give or {}).get(row["id"])
            if to and to != "queue":  # to the person chosen for it
                run = self.run(row["run_id"])
                wf, _ = hub.workflow_of(run)
                step = wf.step(row["step_id"])
                hub.db.items.set(row["id"], {"status": "open", "claimed_by": None, "assignee": to, "note": reason,
                                             "updated_at": utcnow()})
                seq = hub.track.append(actor, "item.taken_over", f"item:{row['id']}", run_id=row["run_id"],
                                       cause=row["cause"], data={"from": mid, "to": to, "claimed": False,
                                                                 "note": reason, "step": row["step_id"],
                                                                 "switched_off": off})
                hub.work_given(row["run_id"], row["id"], to, actor, seq)
                self.told_of_work(run, step, to, [who, " cannot do \u201c", *notices.work(row), f"\u201d now ({reason}): it is yours"], cause=seq, by=actor)
                released.append(row["id"])
                continue
            if not row.get("role"):  # one person's own work (assign_to, no role): it stays theirs, and is raised
                run = self.run(row["run_id"])
                wf, _ = hub.workflow_of(run)
                hub.db.items.set(row["id"], {"status": "open", "claimed_by": None, "note": reason,
                                             "updated_at": utcnow()})
                if self._told is None:
                    self.alert(run, wf.step(row["step_id"]), ["Waiting on ", who, ", who cannot do it now: “", *notices.work(row),
                                                              f"” is their own work ({reason})"], cause=row["cause"],
                               priority=row["priority"])
                continue
            hub.db.items.set(row["id"], {"status": "open", "claimed_by": None, "assignee": None, "note": reason,
                                         "updated_at": utcnow()})
            seq = hub.track.append(actor, "item.released", f"item:{row['id']}", run_id=row["run_id"],
                                   cause=row["cause"], data={"note": reason, "from": mid, "step": row["step_id"],
                                                             **({"switched_off": True} if off else {})})
            if self._told is None:
                self.back_in_the_queue(row, [who, f": {reason}"], seq)
            released.append(row["id"])
        for row in (hub.db.items.find({"status": "open", "kind": {"$in": ["notice", "hold"]}, "assignee": mid},
                                      sort="n") if tell else []):
            self._pass_on(row, actor, f"{who['name']}: {reason}")
        return released

    def back_in_the_queue(self, row: dict, why: list, cause: int | None) -> None:
        """The group that a piece of work waits for is told that it is back (``why``: pieces, ``nova/notices.py``)."""
        run, _, step = self.step_of(row)
        self.alert(run, step, ["Back in the queue: \u201c", *notices.work(row), "\u201d (", *why, ")"],
                   role=row["role"] if self._staffed(row["role"]) else step.escalate_to, cause=cause, priority=row["priority"])

    def _pass_on(self, row: dict, actor: dict, why: str, to: str | None = None) -> None:
        """A notice or approval for someone who cannot act on it now goes to ``to``, or else to whoever covers: of those who may open the
        record it is about, where anyone may, else to whoever has the record."""
        hub, sees = self.hub, self._sees(self.run(row["run_id"]))
        if to is None:
            staffed = next((r for r in (hub.organization.get("escalation_role"),) if any(map(sees, self._staffed(r)))), None)
            owners = [m["id"] for m in hub.policy_owners()]
            to = next((m for m in (*owners, self._has_record(self.run(row["run_id"]))) if m and self._active_person(m) and sees(m)),
                      owners[0] if owners else None)
            role, to = (staffed, None) if staffed else (None, to)
        else:
            role = None
        hub.db.items.set(row["id"], {"assignee": to, "role": role, "note": why, "updated_at": utcnow()})
        hub.track.append(actor, "item.passed_on", f"item:{row['id']}", run_id=row["run_id"], cause=row["cause"],
                         data={"from": row["assignee"], "to": to, "role": role, "why": why, "step": row["step_id"]})

    def move_sponsor_work(self, agent_id: str, sponsor: str, actor: dict) -> list[str]:
        """An agent's held work and the notices about it go to its new sponsor."""
        moved = []
        for row in self.hub.db.items.find({"status": "open", "kind": {"$in": ["hold", "notice"]}}, sort="n"):
            out = row.get("output") or {}
            held = (self.hub.db.items.find_one({"_id": out.get("holds")}, fields=["claimed_by"])
                    if row["kind"] == "hold" and out.get("holds") else None)
            if (held and held["claimed_by"] == agent_id) or out.get("about") == agent_id:
                self._pass_on(row, actor, "the agent has a new sponsor", to=sponsor)
                moved.append(row["id"])
        return moved

    def step_of(self, item: dict):
        run = self.run(item["run_id"])
        wf, _ = self.hub.workflow_of(run)
        return run, wf, wf.step(item["step_id"])

    def _read_at(self, member: dict, item: dict):
        """``step_of`` for reading an item. What is at no step (a notice about the run as a whole, the item of a run whose steps
        have items of their own) is read as a step of its own title that asks for nothing. So is a notice about a step that is
        given an input ``member`` may not read, itself or by a step it reads whole: it is told to people who can't take it."""
        run = self.run(item["run_id"])
        wf, _ = self.hub.workflow_of(run)
        step = next((s for s in wf.steps if s.id == item["step_id"]), None)
        if step and item["kind"] == "notice":
            held, reads = visibility.input_classes(self.hub, wf), {step.id, step.review_of, *step.context}
            if not all(self.hub.reads_given(member, c, wf) for s in wf.steps if s.id in reads
                       for c in visibility.given_classes(wf, s, held)):
                step = None
        return run, wf, step or wfmod.Step(id="", title=self.item_told(member, item)["title"], kind=item["kind"])

    def fields_for(self, step, run: dict | None = None, member: dict | None = None, item: dict | None = None) -> list[dict]:
        """The answer a task asks for: its own fields, else its block's outputs, else its skill's. A task with
        ``outcomes`` asks first which way it ended (``outcome``). A field's ``default`` may be one placeholder read
        from the run as it is now (``{{record.documents}}``): what the record holds starts the answer (ticked in its
        form), and is the answer where none is given for it."""
        fields = self._answer_fields(step, run, member)
        if run is not None and run.get("record") and self.hub.anyone_kept_out():  # who may be named for work about it
            fields = [{**f, "_about": run["record"]} if f.get("type") == "member" else f for f in fields]
        if run is not None and not step.fields_from and any(self._read_default(f) for f in fields):
            # (a default the run or a provider holds is a value, never a placeholder to read)
            live = self._live_ctx(run)
            fields = [{**f, "default": self._render(f["default"], live)} if self._read_default(f) else f
                      for f in fields]
        if step.kind == "task" and step.outcomes:
            return [{"name": "outcome", "label": "How it ended", "type": "choice", "required": True, "help": "",
                     "choices": self.open_outcomes(run, step, member, item), **self._outcome_words(step)}, *fields]
        return fields

    def start_inputs(self, wf, rec: dict | None) -> list[dict]:
        """A workflow's inputs, each whose ``default`` is read from the record the work is about (one placeholder:
        ``{{record.title}}``) with that value as it is now (nothing, about no record): the start form opened on the
        record starts filled in with it, and it is the value where none is given."""
        return [{**f, "default": self._render(f["default"], {"record": rec or {}})}
                if isinstance(f.get("default"), str) and (m := wfmod.TEMPLATE.fullmatch(f["default"].strip()))
                and m.group(1).startswith("record.") else f for f in wf.inputs]

    @staticmethod
    def start_opens_form(wf) -> bool:
        """Whether starting this workflow asks nothing and leads straight to a form for the person who started it: it has
        no input to fill in at the start, and the one piece of work its first state sets going is a task for that person
        (``assign_to`` the starter) with a form of its own. A start dialog for it would be only a Start button before the
        form, so a page offers the start as one click and the form is what comes next."""
        if any(not f.get("hidden") for f in wf.inputs):
            return False
        first = ((wf.shape or {}).get("start") or {}).get("to")
        work = [st for st in wf.steps if first and st.at_state == first]
        if len(work) != 1:
            return False
        step = work[0]
        return step.kind == "task" and bool(step.fields or step.fields_from) \
            and str(step.assign_to or "").replace(" ", "") == "{{run.started_by}}"

    @staticmethod
    def _read_default(f: dict) -> bool:
        """The field's default is a value read from the run (one placeholder), not one written out."""
        return isinstance(f.get("default"), str) and bool(wfmod.TEMPLATE.fullmatch(f["default"].strip()))

    def open_outcomes(self, run: dict | None, step, member: dict | None = None, item: dict | None = None) -> list[str]:
        """The outcomes a person may choose now: on a workflow written as states and edges, the edges out of the
        record's state whose condition holds (an edge's ``when``), as an issue tracker offers only the transitions
        whose conditions pass. With ``member`` and the ``item`` they work, only those exits they take (``_require_exit``
        would refuse the others), so nobody is shown a move that is then refused."""
        if not step.outcome_when or run is None:
            out = list(step.outcomes)
        else:
            live = self._live_ctx(run)
            out = []
            for o in step.outcomes:
                cond = step.outcome_when.get(o)
                try:
                    if not cond or expr.holds(cond, live):
                        out.append(o)
                except Exception:  # noqa: BLE001 - a condition over what is not there: the edge is not offered
                    continue
        if member is not None and item is not None and member.get("kind") in ("person", "agent"):   # the hub's own automations take what they are given
            shut = self.ways_refused(member, run, step)
            out = [o for o in out if self.exit_open_to(member, item, step, o) and not (o in shut and shut[o].never)]
        return out

    def exit_open_to(self, member: dict, item: dict, step, edge: str) -> bool:
        """Whether the member takes the exit ``edge`` of the step an item is at (``_require_exit`` refuses it otherwise).
        Work that was taken over by a group that is not what takes the exits (an escalation) is held to that group
        alone, so every exit is theirs."""
        if edge not in (step.exits or []) or not self.hub._is_work_role(step, item["role"]):
            return True
        return self.hub.takes_exit(member, step, item["role"], edge)

    @staticmethod
    def _outcome_words(step) -> dict:
        return {"labels": dict(step.outcome_labels)} if step.outcome_labels else {}

    @staticmethod
    def outcome_label(step, outcome: str) -> str:
        """An outcome as people see it: its edge's label (Send back to review), or its code in words where it has
        none (send-back -> Send back). A refusal names the move by this, never by its edge's id."""
        return (step.outcome_labels or {}).get(outcome) or schema.state_words(outcome)

    def way_move(self, run: dict, step, outcome: str = "") -> tuple | None:
        """The move of the run's record that ending ``step`` by ``outcome`` (else along its one way on) makes, as its
        type has it (the first of its moves to the state the edge leads to, the one ``_move_record`` makes): (the type
        as the record follows it, the record, the move). None when that way makes no move of the record's own (other
        work about it, a stop only the run keeps)."""
        ref = str(run.get("record") or "")
        rt = self.hub.record_type(ref.split("/", 1)[0]) if "/" in ref else None
        rec = self.hub.records.read(*ref.split("/", 1)) if rt is not None and rt.lifecycle else None
        if rec is None or run["workflow_id"] not in self.hub.own_workflows(rt):
            return None
        rt = self.hub.type_for(rt, rec)
        wf, cur = self.hub.workflow_of(run)[0], rt.state_of(rec)
        lands = next((x.get("lands") for x in (wf.shape or {}).get("edges") or [] if x["id"] == (outcome or step.on_edge)), None)
        return next(((rt, rec, t) for to in lands or [] if to != cur and (t := rt.transition(cur, to))), None)

    def _signed_screen(self, run: dict, step) -> bool:
        """Whether a way out of the task that asks a screen makes a move somebody signs: then it is a person's, never offered to an
        agent or taken by a chat."""
        if step.kind != "task":
            return False
        return any(made[2].get("sign") for o in step.outcomes or [""] if self._screens_of(run, step, o) and (made := self.way_move(run, step, o)))

    def screen_asked(self, run: dict, step, outcome: str = "") -> tuple | None:
        """What whoever ends ``step`` by ``outcome`` (else along its one way on) fills in on the record's own screens (``screen`` on
        the work, then on the way out): (the type as the record follows it, the record, the fields asked, by name in their order, each
        ``required`` where the move needs it too, their tabs). None when neither names one, when the record has none of those names
        (any more), and when the record was moved by hand to do the step: the move asked it."""
        ref = str(run.get("record") or "")
        if "/" not in ref or (run["steps"].get(step.id) or {}).get("moved") is True:
            return None
        names = self._screens_of(run, step, outcome)
        rt = self.hub.record_type(ref.split("/", 1)[0]) if names else None
        rec = self.hub.records.read(*ref.split("/", 1)) if rt is not None else None
        if rec is None:
            return None
        rt = self.hub.type_for(rt, rec)
        t = screensmod.row_asked(rt, schema.move_row([], "", by="anyone", label="", screens=names),
                                 {n: self.hub.screen_for(rt, n, rec) for n in names})
        asks, tabs = t["asks"], t["tabs"]
        if shownmod.is_shown(run):   # no move is made by it, so nothing that only a move gives is asked
            asks = [n for n in asks if rt.field(n).get("by") != "move"]
            tabs = [schema.tab_of(tab, [n for n in tab["fields"] if n in asks]) for tab in tabs]
        if not asks:
            return None
        made = self.way_move(run, step, outcome)
        needs = made[2].get("requires") or () if made else ()
        return rt, rec, {n: {**(f := rt.field(n)), "required": f["required"] is True or n in needs} for n in asks}, tabs

    def _screens_of(self, run: dict, step, outcome: str = "") -> list[str]:
        """The names of the record's screens asked as the step ends this way: what an automation showed (``nova/shown.py``), else what the
        work and the way out say, those chosen by a condition as the record is now."""
        if shownmod.is_shown(run):
            return [shownmod.said(run).get("screen") or ""] if step.id == shownmod.STEP else []
        wf = self.hub.workflow_of(run)[0]
        if not any(isinstance(said, list) for said in (step.screen, *(e.get("screen") for e in (wf.shape or {}).get("edges") or []))):
            return screensmod.asked_by(wf, step, outcome)
        rtype, _, rid = str(run.get("record") or "").partition("/")
        return screensmod.asked_by(wf, step, outcome, self.hub.screen_conditions(rtype, {"id": rid}))

    def screen_view(self, member: dict, run: dict, step, outcome: str = "") -> dict | None:
        """The record's screens as whoever ends the step this way sees them: ``tabs``, each a label and the fields ``member`` may fill
        in (each with what the record holds now, ``value``), or None when there is none for them. A screen gives no access: a field
        they may not read, or may not change by an edit of the record, is not on it (``Hub.asked_refusal``)."""
        got = self.screen_asked(run, step, outcome)
        if got is None or self._outside_kind(member, step):   # (what is read from outside goes into no record: ``_typed_on_screen``)
            return None
        rt, rec, asked, tabs = got
        seen = self.hub.redact(member, rec) or {}
        if not self.hub.may_read(member, rt.id) or (visibility.withheld(seen) or {}).get("whole"):
            return None
        if shownmod.is_shown(run) and shownmod.run_refusal(self.hub, member, run):   # it is an edit of theirs: nothing while they may make none
            return None
        no = self.hub.asked_refusal(member, rt, run["record"], rec, given=True)
        tabs = [{**(mine := schema.tab_of(tab, [n for n in tab["fields"] if not no(asked[n])])), "fields": [
            {**asked[n], "value": schema.first(seen, asked[n]["path"])} for n in mine["fields"]]} for tab in tabs]
        return {"tabs": tabs} if any(tab["fields"] for tab in tabs) else None

    def _typed_on_screen(self, member: dict, run: dict, step, outcome: str, typed) -> dict | None:
        """The values ``typed`` for the record's screens as this step ends (field name to value), checked: each is on the screen as
        ``member`` sees it and is what its field takes, and every field the screen requires holds something afterwards. Refused, it
        raises in words that name the fields. None when no screen is asked."""
        from .hub import Invalid
        if shownmod.is_shown(run) and (why := shownmod.run_refusal(self.hub, member, run)):
            raise Invalid(f"this can't be filled in now: {why}")
        got = self.screen_asked(run, step, outcome)
        if got is None:
            if typed not in (None, {}):
                raise Invalid(f"this asks for nothing of the record itself, so the answer has no {screensmod.ANSWER!r}")
            return None
        if not isinstance(typed or {}, dict):
            raise Invalid(f"{screensmod.ANSWER}: the values of the record's fields, by their names")
        rt, rec, asked, _ = got
        view = self.screen_view(member, run, step, outcome) or {"tabs": []}
        mine = [f["name"] for tab in view["tabs"] for f in tab["fields"]]
        typed = dict(typed or {})
        if extra := [n for n in typed if n not in mine]:
            asks = ", ".join(rt.field(n)["label"] for n in mine) or "nothing you may fill in"
            raise Invalid(f"the screen asks for {asks}, not {', '.join(str(n) for n in extra)}")
        problems, after = [], self._with_typed(rt, rec, typed)
        bad = schema.field_problems(rt, schema.exact(rt, after), typed, members=self.hub._member_ids(), is_a=self.hub.is_a)
        for n, f in asked.items():
            if f["required"] and self.hub.move_requires_refusal(rt, {"requires": [n], "to": None}, after, bare=True):
                problems.append(f"{f['label']} is required" + ("" if n in mine else ", and you may not fill it in"))
        if problems or bad:
            raise Invalid("the screen has problems", [*problems, *(p for p in bad if p not in problems)])
        return typed

    @staticmethod
    def _with_typed(rt, rec: dict, typed: dict) -> dict:
        for n, v in typed.items():
            rec = schema.put(rec, rt.field(n)["path"], v)
        return rec

    def _write_typed(self, member: dict, run: dict, typed: dict, cause: int, version: str | None = None) -> None:
        """What a person or an agent typed on the record's screens goes into the record, as theirs, in the transaction their answer is
        taken in: before anything on the way out runs, so its automations and conditions read it. Nothing changed writes nothing."""
        rec = self.hub.records.read(*run["record"].split("/", 1))
        rt = self.hub.type_for(self.hub.record_type(run["record"].split("/", 1)[0]), rec)
        after = {k: v for k, v in schema.exact(rt, self._with_typed(rt, rec, typed)).items() if k != "meta"}
        changed = {k: after.get(k) for k in {rt.field(n)["path"].split(".", 1)[0] for n in typed} if after.get(k) != rec.get(k)}
        if changed:
            # (a shown screen's is a plain edit; an agent's, of the work it was given, not one made directly)
            as_theirs = None if shownmod.is_shown(run) and member.get("kind") != "agent" else (tuple(typed), run["id"])
            self.hub.update_record(member, run["record"], changed, cause=cause, expected_version=version, _screen=as_theirs)

    def asks_first(self, member: dict, run: dict, step, outcome: str = "") -> bool:
        """Whether whoever ends ``step`` by ``outcome`` (else along its one way on) is asked for anything first: a
        decision always is (its comment, its signature); a task when that way of ending it asks a field, required or
        not, when who does the work it sets going is to be picked, when it warns of something now (``warn``), and when
        the move it makes is signed, says something before it is made (``confirm``) or puts the record aside. When not, a
        page ends the step on the press or the drop, with no dialog. What the answer needs is checked as it is given
        (``complete``), whatever a page showed. ``Hub.move_asks`` says the same of a move by hand."""
        if step.kind != "task" or any(f["name"] != "outcome" and field_asked(f, outcome)
                                      for f in self.fields_for(step, run, member)) or self.screen_view(member, run, step, outcome):
            return True
        made = self.way_move(run, step, outcome)
        if made and (made[2].get("sign") or made[2].get("confirm") or made[2]["to"] in made[0].lifecycle["gone"]):
            return True
        return bool(self.warnings(member, run, step) or self.assignments_needed(run, step, outcome, member))

    MAX_WARNINGS = 50  # the lines a step's warning says at most

    def warnings(self, member: dict, run: dict, step) -> list[str]:
        """What whoever does ``step`` is warned of before they do it (its ``warn``: a data provider, as a context's
        ``provider:`` is, or a list of them, whose words are a line or a list of lines): shown in its dialog, never refusing it, and not part
        of what a decision signs. [] when it names none or its provider says nothing; a provider that is not running, or
        fails, is said in words, as what could not be checked."""
        unread = agent_writes.warning(self, run, step, member)
        wf = self.hub.workflow_of(run)[0]   # why it is open again (``_ask_again``, ``_open_again``)
        if again := visibility.Viewer(self.hub, member).again_words(wf, run, step.id):
            unread = [f"{again}.", *unread]
        lines: list[str] = []
        hub = self.hub
        for name in step.warns():
            fn = CORE_PROVIDERS.get(name) or (hub.pack.providers.get(name) if hub.pack else None)
            if name.startswith(context_actions.PREFIX):
                fn = functools.partial(context_actions.warned, entry=name)
            if fn is None:
                lines.append(f"This could not be checked: {hub.provider_missing(name)}.")
                continue
            try:
                got = fn(self, run, step, member)
            except Exception as exc:  # noqa: BLE001 - a warning that cannot be worked out says so, and refuses nothing
                lines.append(f"This could not be checked: {exc}.")
                continue
            said = [got] if isinstance(got, str) else got if isinstance(got, list) else []
            lines += [str(x).strip() for x in said if str(x or "").strip()]
        return unread + lines[:self.MAX_WARNINGS]

    def _answer_fields(self, step, run: dict | None = None, member: dict | None = None) -> list[dict]:
        if shownmod.is_shown(run):
            return []   # only what its screen asks, whatever the skill of an agent that fills it in puts out
        if step.fields_from and run is not None:  # the fields the run holds (a document's own), when it holds any
            held = from_run(self._fields_source(step, run, member))
            if held:
                return held
        if step.fields:
            return step.fields
        if step.block and run is not None:
            block = self.block_of(run, step)
            if block.outputs:
                return block.outputs
        skill = self.skill_of(run, step) if run is not None else (
            self.hub.skill(step.skill) if step.skill else None)
        return skill.output if skill else []

    def _fields_source(self, step, run: dict, member: dict | None = None):
        """What a step's ``fields_from`` names: what the run holds, or (``provider:<name>.<key>``) what the provider says
        now, so the form is read afresh each time it is shown. A provider whose code is not running says nothing.
        ``action:<id>.form``: the form the action works out for ``member``; nothing for no one in particular."""
        if step.fields_from.startswith(context_actions.PREFIX):
            got = context_actions.shown(self, run, step, member, step.fields_from.rpartition(".")[0]) if member else None
            return (got or {}).get("form")
        if not step.fields_from.startswith("provider:"):
            return expr.lookup(run.get("ctx") or {}, step.fields_from)
        name, _, path = step.fields_from[len("provider:"):].partition(".")
        fn = CORE_PROVIDERS.get(name) or (self.hub.pack.providers.get(name) if self.hub.pack else None)
        return expr.lookup({"got": fn(self, run, step, None)}, f"got.{path}") if fn else None

    def _draft_fields(self, run: dict, wf, step) -> list[dict]:
        """The fields of the answer a step reviews (its ``review_of``), so the draft is said in words."""
        return self.said_fields(run, wf, step.review_of)

    def said_fields(self, run: dict, wf, step_id) -> list[dict]:
        """The fields of a step's answer, so it is said in words wherever it shows (a draft, what a later step
        reads): each field's own label and its choices' words, else those of the run's record's field of the same
        name (an answer's ``kind = "deep-clean"`` reads as the record's Kind of job: Deep clean). A provided choice
        (``choices_from``) reads in the words the record's field has for it. An answer that names no fields (an
        action's) is said by the record's own fields, for the keys it shares with them."""
        try:
            fields = self._answer_fields(wf.step(step_id), run)
        except KeyError:
            return []
        rt = self.hub.record_type(run["record"].split("/", 1)[0]) if run.get("record") else None
        if not fields:
            return list(rt.fields) if rt else []
        out = []
        for f in fields:
            own = (rt.field(f["name"]) if rt else None) or {}
            plain = f["name"].replace("_", " ").capitalize()  # the label a field has when it names none
            out.append({**f, "label": own["label"] if f["label"] == plain and own.get("label") else f["label"],
                        "labels": {**(own.get("labels") or {}), **(f.get("labels") or {})}})
        return out

    def _holds_outside(self, run: dict, wf, sid: str, seen: set | None = None) -> bool:
        """Whether what the step ``sid`` answered holds words from outside: an action fetched them, an agent answered after reading
        them, or an automation made it of such an answer."""
        ctx, seen = run.get("ctx") or {}, set() if seen is None else seen
        if sid in (ctx.get("run") or {}).get("outside", ()):
            return True
        got = ctx.get(sid)
        if isinstance(got, dict) and isinstance(got.get("outside"), dict) and got["outside"].get("kind"):
            return True
        seen.add(sid)
        step = next((s for s in wf.steps if s.id == sid), None)
        return step is not None and step.kind == "automation" and any(
            s.id not in seen and web_access.reads(step, s.id) and self._holds_outside(run, wf, s.id, seen) for s in wf.steps)

    @_as_reader
    def context(self, member: dict, item_id: str) -> dict:
        """What the member sees to do this item: the step, its instructions, the data it reads (only what the
        member's data classes allow), and the shape of the answer."""
        from .hub import NotAllowed, Withheld
        item, run, wf, step = self._opened(member, item_id)
        try:
            return self._step_view(member, item, run, wf, step)
        except Withheld as exc:
            self._given_back(member, item, str(exc), at_once=isinstance(exc, NotAllowed), page=getattr(exc, "page", ""))
            raise

    def _given_back(self, member: dict, item: dict, why: str, *, at_once: bool = False, page: str = "") -> None:
        """An agent's work whose step may not give it what it was to be given goes back with the reason, so a person reads why and can take it;
        after as many times as an answer is refused, it goes to people. ``at_once``: it goes to people now, and the person who set the run
        going is told where the work did not go to them. ``page``: that of an action that failed, told to the policy owners once it goes to
        people."""
        if item["status"] != "claimed" or item.get("claimed_by") != member["id"]:
            return
        before = sum(1 for e in self.hub.db.events.find({"subject": f"item:{item['id']}", "action": {"$in": ["item.released", "item.escalated"]}})
                     if (e.get("data") or {}).get("withheld"))
        left = self.release(member, item["id"], why, escalate=at_once or before + 1 >= self.MAX_REFUSED_AGENT, withheld=True)
        if page and left["persons_only"]:
            run, _, step = self.step_of(left)
            for owner in self.hub.policy_owners():
                if self._sees(run)(owner["id"]):
                    self._notice(run, step, f"{step.title}: {why}. The action's page is {page}.", assignee=owner["id"])
        if not at_once:
            return
        run, _, step = self.step_of(left)
        starter = self.hub.db.members.get(run.get("started_by") or "")
        if starter and starter["kind"] == "person" and starter.get("status") == "active" and starter["_id"] != left["assignee"] \
                and self._sees(run)(starter["_id"]):
            self._notice(run, step, f"{step.title}: {why}", assignee=starter["_id"])

    def _opened(self, member: dict, item_id: str):
        """``(item, run, workflow, step)`` of an item the member may open: out of their reach, or one their roles do not
        let them do, or about a record withheld from them, is refused (and the refusal is on the track)."""
        from .hub import Denied
        item = self.item(item_id)
        if acting.is_model(member) and acting.hides_item(self.hub, member, item):
            raise Denied(acting.HIDDEN)  # before anything of it is read, or said in a refusal
        run, wf, step = self._read_at(member, item)
        hub = self.hub
        if run["record"] and kept_by_reach(hub, member, run["record"]):
            # work about a record in a scope the member is not in (a step, a notice, a hold: its words copy the
            # record): refused as the item's page refuses it, saying nothing of the step or the scope
            hub.track.append(member, "access.denied", f"item:{item_id}", run_id=run["id"],
                             data={"relation": "reader", "what": "read the work's inputs, out of their reach"})
            raise Denied("this item is not yours to open")
        self._require_eligible(member, item)
        if run["record"] and hub.kept_from(member, run["record"], reaching=True):
            # a step's inputs are copies of the file (a transcript, a result's value): never handed to an agent, or
            # to a person, the subject's directive keeps it from (MCP and the API read context through here too)
            hub.track.append(member, "access.denied", f"item:{item_id}", run_id=run["id"],
                             data={"relation": "reader", "what": "read the work's inputs, withheld at the subject's "
                                                                "request"})
            raise Denied(f"what '{self.what(self.item_told(member, item))}' is about is withheld from {member.get('name') or member['id']} "
                         f"at the {hub.subject_word()}'s request")
        return item, run, wf, step

    @_as_reader
    def _step_view(self, member: dict, item: dict, run: dict, wf, step) -> dict:
        return self._build_step_view(member, item, run, wf, step)

    def _build_step_view(self, member: dict, item: dict, run: dict, wf, step) -> dict:
        """What ``member`` is shown of ``item``'s step (``context`` after its checks of who may open it): the data the
        step reads, its fields and their schema. Nothing here asks whether the member may take the work, so the
        workflow itself (``record.advance``, as its automation actor, which is not limited by reach or data class)
        builds what a guard on the answer is given from it."""
        hub = self.hub
        if run["workflow_id"] == drawing_agent.WORKFLOW and run["version"] == 0:   # a picture asked for in words
            return drawing_agent.given(hub, item, run)
        if shownmod.is_shown(run) and acting.reads_as_model(member):
            step = shownmod.for_a_model(hub, run, step)
        data: dict = {}
        shut = False   # whether a record was left out of what the step reads because the member may not open it
        per_visit: list[str] = []  # the providers whose answer is new at each visit of the step (a loop's next piece)
        for c in step.context:
            if c.startswith(f"record:{field_lines.PREFIX}"):
                continue   # gives no record: it says that whoever does the step reads that field (``Step.schemes``)
            if c.startswith("record:"):
                given = step.gives(c[7:])
                recs, seen = [], set()
                # the run's record, and the file of whom it is about (its subject, or the record itself)
                about = run.get("subject") or run["record"]
                for ref in dict.fromkeys(r for r in (run["record"], about) if r):
                    rtype, rid = ref.split("/", 1)
                    main = hub.records.read(rtype, rid)
                    if main and hub.context_class(rtype) in given and ref not in seen:
                        recs.append(main)
                        seen.add(ref)
                if about and not step.own_record_only:  # the others of that class about them
                    for r in hub.without_gone(hub.records.search(subject=about, limit=None)):
                        ref = f"{r['resourceType']}/{r['id']}"
                        if hub.context_class(r["resourceType"]) in given and ref not in seen:
                            recs.append(r)
                            seen.add(ref)
                from . import keep  # an agent's kept words, written after it read outside ones, are framed for an agent
                if member.get("kind") != "automation":   # only what they may open: having the work gives no right to see more
                    kept = [r for r in recs if not hub.closed_record(member, f"{r['resourceType']}/{r['id']}")]
                    shut, recs = shut or len(kept) < len(recs), kept
                told = [r for r in hub.redact_all(member, recs) if not (visibility.withheld(r) or {}).get("limited")]  # (limited: not there)
                data[c] = keep.framed_all(hub, member, told)  # no field of a class it may not read
            elif c.startswith("file:"):
                data[c] = self._file_context(member, run, step, c[5:])
            elif c.startswith(context_actions.PREFIX):
                if (got := context_actions.shown(self, run, step, member, c, item)) is not None:
                    data[c] = got
            elif c.startswith("provider:"):
                name = c[9:]
                if version := provided.standing(run, name):
                    # the organization's version in its place, as the run began with it (``nova/provided.py``)
                    if (got := context_actions.shown(self, run, step, member, provided.entry(name), item, version)) is not None:
                        data[provided.entry(name)] = got
                        if getattr(hub.pack.providers.get(name), "per_visit", False):
                            per_visit.append(provided.entry(name))
                    else:   # Nova's own automation, which checks an answer the workflow itself gives: the module's
                        data[c] = hub.pack.providers[name](self, run, step, member)
                    continue
                fn = CORE_PROVIDERS.get(name) or hub.pack.providers.get(name)
                if fn is None:  # its module's code is not running, or no part has it: said in words
                    from .hub import ProviderMissing
                    raise ProviderMissing(hub.provider_missing(name))
                data[c] = fn(self, run, step, member)
                if getattr(fn, "per_visit", False):
                    per_visit.append(c)
            else:
                data[c] = limited_values.entry_told(hub, member, run, wf, c, expr.lookup(run["ctx"], c))
                if acting.reads_as_model(member) and self._holds_outside(run, wf, c.split(".")[0]):
                    data[c] = _framed_for(step, c, data[c])
        for c, recs in list(data.items()):  # what the member is shown is a view of each record in it
            if c.startswith("record:"):
                for r in recs:
                    if (visibility.withheld(r) or {}).get("whole"):
                        continue  # a stub: nothing of it was seen
                    hub.note_view(member, f"{r['resourceType']}/{r['id']}", how=f"work item {item['id']}")
                if any(visibility.withheld(r) for r in recs):  # never silently incomplete, for a person or an agent
                    if all((visibility.withheld(r) or {}).get("scope") for r in recs if visibility.withheld(r)):
                        data["withheld"] = UNOPENED
                    else:
                        data["withheld"] = hub.restrictions.note(run["record"]) + (
                            ": what you were given of this file is incomplete; say so in anything you write from it")
        if shut:
            data.setdefault("withheld", UNOPENED)
        # what an agent reads goes on in what it writes: it is handed nothing that names a record it may not open (a person's page says that there is one)
        handed = (lambda v: visibility.told(hub, member, v)) if member.get("kind") == "agent" else (lambda v: v)
        data = {c: handed(v) for c, v in data.items()}
        ctx_for_choices = {**run["ctx"], **{k.replace(":", "_"): v for k, v in data.items()}}
        fields = self.fields_for(step, run, member, item)
        if step.kind == "task" and acting.reads_as_model(member):   # (a person's dialog draws the screens in their tabs)
            fields = [*fields, *agent_screens.fields(self, member, run, step, self.open_outcomes(run, step, member, item) or [""])]
            fields = [{**f, "now": handed(f["now"])} if "now" in f else f for f in fields]
        draft = handed(limited_values.entry_told(hub, member, run, wf, step.review_of, run["ctx"].get(step.review_of))) if step.review_of else None
        if draft and acting.reads_as_model(member) and self._holds_outside(run, wf, step.review_of):
            draft = _framed_values(draft)
        skill = self.skill_of(run, step)
        instructions = step.instructions
        block = self.block_of(run, step)
        if block and block.runtime == "prompt":
            # the injected prompt: author-written values are filled in; values read from the run stay data
            # ``{{record.x}}`` reads the run's record as this member may see it (no field of a class they may not
            # read), and travels as data like any value read from the run
            live = self._live_ctx(run)
            live["record"] = hub.redact(member, live["record"]) if live["record"] else {}
            params = limited_values.params_told(hub, member, run, wf, step, self._render(step.params, live))
            inputs = self._block_inputs(block, step, params)
            literal = {k for k, v in step.params.items() if not wfmod.TEMPLATE.search(str(v))}
            literal |= {f["name"] for f in block.inputs if f["name"] not in step.params}
            for name, value in inputs.items():
                if name not in literal:
                    data[f"block-input.{name}"] = handed(_framed_values(value) if self._reads_outside(run, step) else value)
            if block.protocol and (rt := hub.record_type_for_reading(str(run.get("record") or "").split("/", 1)[0])) is not None:
                may = visibility.sees(hub, member, rt, run["record"])   # of the fields it names, those this member may read
                for name, value in protocols.held(block.protocol, rt, self._live_ctx(run)["record"] or {})[0].items():
                    if may(rt.field(name)):
                        data[f"block-record.{name}"] = handed(value)
            instructions = "\n\n".join(p for p in (blockmod.render_prompt(block, inputs, literal), step.instructions) if p)
        if run["workflow_id"] == "mention" and run["version"] == 0 and (item.get("output") or {}).get("mention"):
            from .mentions import mentions_of
            data["mention"] = mentions_of(hub).context(member, item["output"]["mention"])
        if step.kind == "gate":
            fields = [{"name": "outcome", "label": "Decision", "type": "choice", "required": True,
                       "choices": self.open_outcomes(run, step, member, item), "help": "", **self._outcome_words(step)},
                      {"name": "comment", "label": "Comment", "type": "text", "required": False, "help": ""}]
        needs, needs_for = self.links_needed(run, step)
        out = {
            "item": self.item_given(member, item), "run": {"id": run["id"], "title": self.hub.run_title(member, run), "record": run["record"],
                                  "workflow": wf.id, "version": run["version"],
                                  "today": self.now().date().isoformat(), "time_zone": self.zone().key},
            "step": {"id": step.id, "title": step.title, "kind": step.kind, "risk": step.risk, "role": step.role,
                     "instructions": instructions, "outcomes": self.open_outcomes(run, step, member, item),
                     "outcome_labels": dict(step.outcome_labels),
                     "meaning": self.meaning_for(member, run, step),
                     "meanings": {o: self.meaning_for(member, run, step, o) for o in step.outcomes
                                  if o not in step.unsigned},
                     # the gate's outcomes decided without a signature (a decline): no meaning, nothing signed
                     "unsigned": [o for o in step.outcomes if o in step.unsigned],
                     "signer": step.signer, "skill": skill.id if skill else step.skill, "block": step.block,
                     # the links its record must have before it is done (``requires_links``) that it does not yet:
                     # however it ends, and those only some of a gate's decisions need, by decision
                     "needs": needs, "needs_for": needs_for},
            "skill": ({"id": skill.id, "title": skill.title, "instructions": skill.instructions}
                      | ({"reading": skill.reading} if skill.reading else {})
                      | ({} if skill.organization_rules else {"organization_rules": False})) if skill else None,
            "context": data, "draft": draft, "draft_fields": self._draft_fields(run, wf, step) if draft else [],
            "fields": fields,
            "schema": json_schema([f for f in fields if not f.get("hidden")], self._choice_ctx(fields, data, run)),
            "choices": {f["name"]: self._choices(f, data, run) for f in fields if f["type"] == "choice" or f.get("choices_from")},
        }
        if (given := self._frames_view(member, item)):   # the organization's context for its agents
            out["frames"] = given
        if per_visit:
            out["per_visit"] = per_visit
        lines = {f["name"]: names for f in fields if f.get("lines_for") and (names := wfmod.names_for(data, f["lines_for"]))}
        if lines:   # the names each such list takes a line for, as the step reads them now
            out["lines_for"] = lines
        if step.in_parts:  # the agent works through a list one element at a time (``AgentRunner._parts``)
            out["step"]["in_parts"] = dict(step.in_parts)
        kept = self._answers_readable(member, item).get("agent_draft")
        if isinstance(kept, dict) and kept.get("step") == item["step_id"]:  # what an agent had when it passed this up
            out["agent_draft"] = {"by": kept.get("by"), "answer": kept.get("answer")}
        was = (run["steps"].get(step.id) or {})
        if was.get("from"):   # an automation refused the last answer (``_open_again``): why, and that answer for whoever gave it
            why = visibility.Viewer(hub, member).again_words(wf, run, step.id)
            out["refused"] = web_access.framed("written by an automation of this work", why) if member.get("kind") == "agent" else why
            if was.get("back_to") == member["id"]:
                out["answered"] = was.get("kept")
        said = item.get("asked_again")
        if isinstance(said, dict) and said.get("step") == item["step_id"]:  # a person sent this work back to the agents
            out["sent_back"] = {k: said.get(k) for k in ("by", "note", "agent", "agent_note")}
        if step.internet:  # what the step may read of the web: the tools (only a web agent is given any) and the addresses seen
            seen = self._internet_state(item, _own_words(item, step, data))
            out["internet"] = {"tools": web_access.step_tools(hub, member, step) if hub.is_web_agent(member) else [],
                               "seen": seen["urls"], "calls": seen["calls"], "most": web_access.MAX_CALLS}
            if web_access.without_web(step):   # done without the web this time: the agent is told, and so are the people on it
                out["internet"]["off"] = web_access.WITHOUT_WEB_SAID
                if member.get("kind") == "agent":
                    out["step"]["instructions"] = "\n\n".join(x for x in (instructions, web_access.WITHOUT_WEB) if x)
        if step.sources:  # the organization's own documents the step names: tools for an agent, what it read for a guard
            seen = self._sources_state(item)
            out["sources"] = {
                "of": [srcs.source_id(x) for x in step.sources],
                "named": srcs.named(hub, step.sources),
                "tools": [{k: t[k] for k in ("name", "description", "schema")} for t in srcs.STEP_TOOLS]
                if member.get("kind") == "agent" else [],
                "calls": seen["calls"], "most": srcs.MAX_STEP_CALLS,
                **self._sources_count(run, step, member),
                # the documents the agent was shown a passage of in this visit: what a draft may cite (a guard reads it)
                **({"read": seen["docs"]} if member.get("kind") in ("agent", "automation") else {})}
        if step.scratch is not None:  # a scratchpad kept with the item: its tools for an agent, and how far it is for anyone
            doc = self._pad_of(member, item["id"], step)
            out["scratch"] = {
                "tools": pad.tools((step.in_parts or {}).get("notes") or ())
                if member.get("kind") == "agent" else [],
                **pad.progress(doc, self._expected(step, item, data)),
                # what is already written, from an earlier visit or an earlier run of the step: names and sizes, never the words (an
                # agent is told of its own only)
                "sections": pad.rows(doc)}
        return out

    def _expected(self, step, item: dict, data: dict | None = None) -> int | None:
        """How many sections a step's scratchpad is expected to hold: what the step says, or for one that works in parts, the elements
        of its list it will go through (the list itself when the view is built, the count the runner told the hub after)."""
        if step.scratch.get("expected"):
            return step.scratch["expected"]
        if not step.in_parts:
            return None
        if data is not None:
            got = wfmod.parts_list(data, step.in_parts)
            if isinstance(got, list):
                return min(len(got), step.in_parts["max"]) or None
        seen = item.get("parts_seen") if isinstance(item.get("parts_seen"), dict) else {}
        return (int(seen["total"]) if seen.get("step") == item.get("step_id") and seen.get("since") == item.get("step_started_at")
                and seen.get("total") else None)

    # ------------------------------------------------------------------ what a step reads of the web
    def _internet_state(self, item: dict, data: dict | None = None) -> dict:
        """What the item has read of the web in the step it is at now (``items.internet_seen``): ``kept``, the addresses
        a search result or a page it read named (the newest ``MAX_SEEN``); ``urls``, those and the ones the step's own words
        name (``data``: what it is given to read, :func:`_own_words`), all of which may be read; and the calls made and characters that came back. Each visit
        to a step starts afresh."""
        got = item.get("internet_seen") if isinstance(item.get("internet_seen"), dict) else {}
        if got.get("since") != item.get("step_started_at") or got.get("step") != item.get("step_id"):
            got = {}
        kept = list(got.get("urls") or [])
        urls = list(kept)
        for u in web_access.addresses_in(data or {}):
            if u not in urls:
                urls.append(u)
        return {"kept": kept, "urls": urls, "calls": int(got.get("calls") or 0), "chars": int(got.get("chars") or 0)}

    @staticmethod
    def _web_most(step) -> int:
        """The characters of web results a step may read in all: ``MAX_TOTAL``, or, for one that works in parts, what ``in_parts`` says
        one element may (``web_chars``)."""
        return int((getattr(step, "in_parts", None) or {}).get("web_chars") or web_access.MAX_TOTAL)

    def _internet_reserve(self, item: dict, most: int = web_access.MAX_TOTAL) -> bool:
        """Take one of the step's calls, atomically: the count goes up by one only while it is below ``MAX_CALLS`` and the
        characters read are below ``most`` (:meth:`_web_most`), in one update, so calls that arrive together cannot both take the last.
        False when none is left. A step visit that has none kept yet starts its count here."""
        items, since, step = self.hub.db.items, item.get("step_started_at"), item.get("step_id")
        items.update({"_id": item["id"], "$or": [{"internet_seen": {"$exists": False}}, {"internet_seen.since": {"$ne": since}},
                                                 {"internet_seen.step": {"$ne": step}}]},
                     {"$set": {"internet_seen": {"since": since, "step": step, "urls": [], "calls": 0, "chars": 0}}})
        return items.find_one_and_update(
            {"_id": item["id"], "internet_seen.since": since, "internet_seen.step": step,
             "internet_seen.calls": {"$lt": web_access.MAX_CALLS}, "internet_seen.chars": {"$lt": most}},
            {"$inc": {"internet_seen.calls": 1}}) is not None

    def _internet_keep(self, item: dict, body: str, most: int = web_access.MAX_TOTAL, got: dict | None = None) -> str:
        """The characters of a call's result counted and the addresses it named kept (the newest ``MAX_SEEN``: one
        named again is new again, and the oldest go), in one update; the result cut to what the step has left (of ``most``), counted atomically too. What the call read (``got``:
        ``web_access.run``) is kept for :meth:`web_opened`, as far as the text kept holds it. Returns the text kept."""
        items = self.hub.db.items
        after = items.find_one_and_update(
            {"_id": item["id"], "internet_seen.since": item.get("step_started_at"), "internet_seen.step": item.get("step_id")},
            {"$inc": {"internet_seen.chars": len(body), "internet_seen.seq": 1}})
        if after is None:  # the step was left while it read: nothing of it is kept
            return ""
        over = max(int(after["internet_seen"]["chars"]) - most, 0)
        if over:  # another call took the room first: this one keeps the rest, and gives back what it cannot
            cut = min(over, len(body))
            body = body[:len(body) - cut]
            items.update({"_id": item["id"]}, {"$inc": {"internet_seen.chars": -cut}})
        new = web_access.addresses(body)
        if new:   # ``$literal``: an address is words from outside, never a part of the update
            items.update({"_id": item["id"], "internet_seen.since": item.get("step_started_at"), "internet_seen.step": item.get("step_id")},
                         [{"$set": {"internet_seen.urls": {"$slice": [{"$concatArrays": [
                             {"$filter": {"input": "$internet_seen.urls", "cond": {"$not": [{"$in": ["$$this", {"$literal": new}]}]}}},
                             {"$literal": new}]}, -web_access.MAX_SEEN]}}}])
        seen, opened = after["internet_seen"], [r for r in (got or {}).get("opened") or []
                                                if (r["url"] in new if r.get("via") else len(body) >= got["enough"])]
        for where, rows in (("opened", [r for r in opened if not r.get("via")]), ("named", [r for r in opened if r.get("via")])):
            had = {(r["url"], r.get("via")) for r in seen.get(where) or []}
            if rows := [{**r, "seq": seen["seq"]} for r in rows if (r["url"], r.get("via")) not in had]:
                items.update({"_id": item["id"], "internet_seen.since": item.get("step_started_at"), "internet_seen.step": item.get("step_id")},
                             {"$push": {f"internet_seen.{where}": {"$each": rows, "$slice": -web_access.MAX_OPENED}}})
        return body

    def web_opened(self, run: dict, step_id: str) -> list[dict]:
        """The pages the agent working a step of ``run`` read with success, in the visit the step's work item is at now, across all the
        elements of one that works in parts: a list of ``{url, final, title}`` (the address asked for, the one after redirects, "" when it is
        too long to keep, and the page's title), in the order first read. The hub keeps it, never the model's text, so a script or
        guard may hold what an agent cites to what it read. An address only named in a result, a refused fetch, one that failed or
        came back with an error page, a file that is not text, and a page of which the step's limit left the agent no words are not in it.
        An outside MCP server reads for the agent, so the addresses its successful results named to it are given too, each with
        ``via``: the server's id. The newest ``web_access.MAX_OPENED`` (1000) pages are kept, and as many addresses with ``via``: the
        oldest of each go. Titles and addresses are words from outside: escape or frame them. A copy: changing it changes nothing the
        engine keeps. Empty when the item is not at the step, or nothing was read."""
        item = ((run.get("steps") or {}).get(step_id) or {}).get("item")
        row = self.hub.db.items.get(item) if item else None
        return self._pages_opened(row, step_id)

    @staticmethod
    def _pages_opened(row: dict | None, step_id: str) -> list[dict]:
        """:meth:`web_opened`, of one item's stored row."""
        got = (row or {}).get("internet_seen") or {}
        if not got or got.get("step") != step_id or row.get("step_id") != step_id or got.get("since") != row.get("step_started_at"):
            return []
        rows, out = sorted([*(got.get("opened") or []), *(got.get("named") or [])], key=lambda r: r["seq"]), {}
        for r in rows:   # two calls at once may have kept one page twice
            out.setdefault((r["url"], r.get("via")), {k: v for k, v in r.items() if k != "seq"})
        return list(out.values())

    def internet(self, member: dict, item_id: str, name: str, args) -> dict:
        """One internet call by a web agent for the step it holds: ``{"body", "error"}``, the framed text of what came
        back (or why it was refused). The hub does it, as the agent, on the track (``agent.internet``, the item as its
        subject): the step must name the tool (``internet``), the item must be the agent's and a draft a person
        decides on (``web_access.work_barred``), the address of a page read must have been seen (in a search result,
        in a page read, or in the step's own words), and there are at most ``MAX_CALLS`` calls and ``MAX_TOTAL``
        characters in a step (in an element of one that works in parts, its ``web_chars``). A refusal says ``refused``; one because the step's calls or characters are spent says
        ``spent`` too (the caller stops asking)."""
        from . import mcp
        from .hub import Denied
        hub = self.hub
        item = self.item(item_id)
        if not hub.is_web_agent(member) or item["status"] != "claimed" or item.get("claimed_by") != member["id"]:
            raise Denied("only an agent with internet access, working on the step, reads the web for it")
        run, wf, step = self.step_of(item)
        why = web_access.work_barred(hub, member, item, wf, step)
        if why:
            raise Denied(why)
        ctxview = self.context(member, item_id)  # what it may read here, checked as for the work itself
        state = self._internet_state(item, _own_words(item, step, ctxview["context"]))
        subject = f"item:{item_id}"
        args = args if isinstance(args, dict) else {}
        cause = item.get("cause")
        spec = next((t for t in web_access.step_tools(hub, member, step) if t["name"] == name), None)
        if spec is None:
            text = ("internet access is off on this server" if not web_access.server_allows() else
                    f"{str(name)[:60]} is not a tool this step gives you: it names {', '.join(step.internet) or 'none'}")
            return web_access.refused(hub, member, None, subject, str(name), args, cause, text)
        problems = mcp.check_args(spec["schema"], args)
        if problems:
            return {"body": "the arguments have problems: " + "; ".join(problems), "error": True}
        refusal, spent = None, False
        if not self._internet_reserve(item, self._web_most(step)):  # the call is counted before it is made, so it holds however calls arrive
            left = self._internet_state(self.item(item_id))
            refusal = (f"you have made {web_access.MAX_CALLS} calls in this step, which is all it has"
                       if left["calls"] >= web_access.MAX_CALLS else "you have read as much as this step allows")
            spent = True
        elif spec["kind"] == "fetch" and str(args.get("url") or "").rstrip(".,;:") not in state["urls"]:
            refusal = ("that address was not in a search result, a page you read, or this step's own words, so it is "
                       "not read: search for it, or read a page that names it")
        if refusal:
            said = web_access.refused(hub, member, None, subject, str(name), args, cause, refusal)
            return {**said, "spent": True} if spent else said  # "spent": the step has read all it may: stop asking
        got = web_access.run(hub, member, None, subject, spec, args, cause, pages=self._pages_of(item))
        body = self._internet_keep(item, str(got.get("body") or ""), self._web_most(step), got)
        return {"body": body, "error": bool(got.get("error"))}

    # ------------------------------------------------------------------ what a step reads of the organization's documents
    def _sources_state(self, item: dict) -> dict:
        """What the item has read of its step's sources in the visit it is at now (``items.sources_seen``): the calls made,
        the warm-up done, and the documents a passage of which it was shown (``{doc, ref, key, number, title}``)."""
        got = item.get("sources_seen") if isinstance(item.get("sources_seen"), dict) else {}
        if got.get("since") != item.get("step_started_at") or got.get("step") != item.get("step_id"):
            got = {}
        return {"calls": int(got.get("calls") or 0), "warmed": bool(got.get("warmed")),
                "docs": [d for d in got.get("docs") or [] if isinstance(d, dict)]}

    def sources_shown(self, run: dict, step_id: str) -> list[dict]:
        """The documents the agent working a step of ``run`` was shown a passage of, in the visit the step's work item is at now: a list of
        ``{doc, ref, key, number, title}``, in the order they were first shown. The hub keeps it (``sources_search`` and ``sources_read``),
        never the model's text, so a script or guard may hold what an agent cites to what it was shown. A copy: changing it changes nothing
        the engine keeps. Empty when the step has no work item (it is not reached, or it names no sources) or nothing was shown."""
        item = ((run.get("steps") or {}).get(step_id) or {}).get("item")
        row = self.hub.db.items.get(item) if item else None
        return copy.deepcopy(self._sources_state(self._item_row(row))["docs"]) if row else []

    def _sources_reserve(self, item: dict) -> bool:
        """Take one of the step's calls to its sources, atomically (as :meth:`_internet_reserve`): False when none is left."""
        items, since, step = self.hub.db.items, item.get("step_started_at"), item.get("step_id")
        items.update({"_id": item["id"], "$or": [{"sources_seen": {"$exists": False}}, {"sources_seen.since": {"$ne": since}},
                                                 {"sources_seen.step": {"$ne": step}}]},
                     {"$set": {"sources_seen": {"since": since, "step": step, "calls": 0, "warmed": False, "docs": []}}})
        return items.find_one_and_update(
            {"_id": item["id"], "sources_seen.since": since, "sources_seen.step": step,
             "sources_seen.calls": {"$lt": srcs.MAX_STEP_CALLS}}, {"$inc": {"sources_seen.calls": 1}}) is not None

    def _sources_count(self, run: dict, step, member: dict) -> dict:
        """What an agent is told of how many documents its step's sources hold: ``{"documents": n}``, those the person the
        step is for and the agent may both read now (the number only: what they are is ``sources_list``). Nothing for
        anyone else, and 0 where there is no person to read for."""
        if member.get("kind") != "agent":
            return {}
        person = self.sources_person(run, step)
        return {"documents": srcs.count_readable(self.hub, person, member, step.sources) if person else 0}

    def sources_person(self, run: dict, step) -> dict | None:
        """The person a step's sources are read for: the member its ``sources_for`` names (a template, as ``assign_to``), else
        whoever started the run, when that is an active person. None when there is none: nothing is read then."""
        who = run.get("started_by")
        if step.sources_for:
            who = self._render(step.sources_for, self._live_ctx(run))
            who = (who.get("reference") if isinstance(who, dict) else who) or ""
        who = str(who or "").split("/")[-1].removeprefix("member:")
        row = self.hub.db.members.get(who) if who else None
        if row and row.get("kind", "person") == "person" and row.get("status") == "active":
            return self.hub.member(who)
        return None

    @_as_reader
    def sources(self, member: dict, item_id: str, name: str, args) -> dict:
        """One call of a step's three sources tools (``sources_search``, ``sources_read``, ``sources_list``) by the agent holding the item:
        ``{"body", "error"}`` (``refused`` and ``spent`` as :meth:`internet` says them). The step must name sources; what is
        found is what the person the step is for (:meth:`sources_person`) may read now AND the agent may (``sources.readable``),
        and comes back framed as content. Each call is ``agent.sources`` on the track, the
        item as its subject: the query, how many passages came back and which documents they were from and, for each (at most
        ``srcs.TRACK_HITS``), the version of the record read, the passage and its place (``hits`` or ``read``), never a passage. The
        documents a passage of which was shown are kept on the item for the visit, for the checks on a draft."""
        from . import mcp
        from .hub import Denied
        hub = self.hub
        item, run, wf, step = self._opened(member, item_id)
        if member.get("kind") != "agent" or item["status"] != "claimed" or item.get("claimed_by") != member["id"]:
            raise Denied("only the agent working on the step reads its sources")
        if not step.sources:
            raise Denied("this step names no sources")
        if hub.is_web_agent(member):  # an agent that reads outside words keeps to the steps it may draft
            why = web_access.work_barred(hub, member, item, wf, step, taking=False)
            if why:
                raise Denied(why)
        subject, name, args = f"item:{item_id}", str(name), args if isinstance(args, dict) else {}
        base = {"agent": member["id"], "item": item_id, "step": step.id, "tool": name[:60]}

        def refuse(text: str, spent: bool = False) -> dict:
            hub.track.append(member, srcs.TALK, subject, run_id=run["id"], cause=item.get("cause"),
                             data={**base, "status": "refused", "reason": text[:300]})
            return {"body": text, "error": True, "refused": True, **({"spent": True} if spent else {})}
        tool = next((t for t in srcs.STEP_TOOLS if t["name"] == name), None)
        if tool is None:
            return refuse(f"{name[:60]} is not a tool this step gives you: use sources_search, sources_read or sources_list")
        problems = mcp.check_args(tool["schema"], args)
        if problems:
            return {"body": "the arguments have problems: " + "; ".join(problems), "error": True}
        if not self._sources_reserve(item):
            return refuse(f"you have made {srcs.MAX_STEP_CALLS} calls to the documents in this step, which is all it has",
                          spent=True)
        person = self.sources_person(run, step)
        if person is None:
            return refuse("there is no person this step's documents can be read for, so none is read: say what you could "
                          "not look up")
        state = self._sources_state(self.item(item_id))
        base["person"] = person["id"]
        if name == "sources_list":  # what there is to read, never a passage: a document listed is not a document read
            got = srcs.step_list(hub, person, member, step.sources, args.get("folder"), args.get("page"))
            hub.track.append(member, srcs.TALK, subject, run_id=run["id"], cause=item.get("cause"), data={
                **base, "status": "ok" if got["rows"] else "empty", "found": len(got["rows"]), "documents": got["total"],
                "page": got["page"], **({"folder": str(args["folder"])[:200]} if args.get("folder") else {})})
            return {"body": got["body"], "error": bool(got["unknown"])}
        if name == "sources_read":
            count = int(args["count"]) if args.get("count") else None
            got = srcs.step_read(hub, person, member, step.sources, str(args["ref"]), int(args["part"]), count)
            read = got["got"] if got else None
            hub.track.append(member, srcs.TALK, subject, run_id=run["id"], cause=item.get("cause"), data={
                **base, "status": "ok" if read else ("withheld" if got else "empty"), "ref": str(args["ref"])[:200],
                "found": bool(read), "refs": [read["ref"]] if read else [],
                **({"read": srcs.track_hit(read, read["part"])} if read else {}),
                **({"count": count} if count else {}),
                **({"first": read["first"], "last": read["last"]} if read and count else {})})
            if got is None:
                return {"body": "there is no such document among this step's that you may read for this person",
                        "error": True}
            if read is None:  # a file its model keeps from it: said in words, so it can tell people why
                return {"body": got["body"], "error": False}
            self._sources_keep(item, [read], state)
            return {"body": got["body"], "error": False}
        got = srcs.step_search(hub, person, member, step.sources, str(args["query"]), args.get("limit"),
                               warmed=state["warmed"], within=args.get("in"))
        hub.track.append(member, srcs.TALK, subject, run_id=run["id"], cause=item.get("cause"), data={
            **base, "status": "ok" if got["hits"] else "empty", "query": str(args["query"])[:300],
            **({"in": str(args["in"])[:200]} if args.get("in") else {}),
            "found": len(got["hits"]), "documents": got["documents"],
            **({"files_withheld": got["files_withheld"]} if got.get("files_withheld") else {}),
            "refs": sorted({h["ref"] for h in got["hits"]}), "passages": sorted({h["doc"] for h in got["hits"]}),
            **({"hits": [srcs.track_hit(h, h["n"]) for h in got["hits"][:srcs.TRACK_HITS]]} if got["hits"] else {})})
        self._sources_keep(item, got["hits"], state, warmed=True)
        return {"body": got["body"], "error": bool(got.get("unknown"))}

    # ------------------------------------------------------------------ the scratchpad of an item
    def _pad_of(self, member: dict, item_id: str, step) -> dict:
        """The item's scratchpad as ``member`` is given it at a step: whole for a person or an automation, and for an agent only its
        own part of it (``scratch.own``). One item walks the steps of a run, so what an agent that reads the organization's documents
        kept must not reach one that searches the web."""
        doc = pad.get(self.hub, item_id)
        return pad.own(doc, member["id"], step.id) if member.get("kind") == "agent" else doc

    @_as_reader
    def scratch(self, member: dict, item_id: str, name: str, args) -> dict:
        """One call of a step's scratchpad tools (``scratch_write``, ``scratch_read``, ``scratch_list``: ``nova/scratch.py``) by the
        agent holding the item: ``{"body", "error"}`` (``refused`` as :meth:`internet` says it). The step must say ``scratch``;
        what is kept is kept with the item, and what comes back is framed as content to read. A write is on the track
        (``agent.scratch``: the section, the part and its size, never the words), made in the same transaction as the
        write, as is a call the scratchpad refuses (a limit passed, a section that is not there). The agent reads, lists and
        replaces only what is its own (:meth:`_pad_of`), never what another agent kept at another step of the item."""
        from . import mcp
        from .hub import Denied
        hub = self.hub
        item, run, wf, step = self._opened(member, item_id)
        if member.get("kind") != "agent" or item["status"] != "claimed" or item.get("claimed_by") != member["id"]:
            raise Denied("only the agent working on the step uses its scratchpad")
        if step.scratch is None:
            raise Denied("this step has no scratchpad")
        if hub.is_web_agent(member):  # an agent that reads outside words keeps to the steps it may draft
            why = web_access.work_barred(hub, member, item, wf, step, taking=False)
            if why:
                raise Denied(why)
        subject, name, args = f"item:{item_id}", str(name), args if isinstance(args, dict) else {}
        base = {"agent": member["id"], "item": item_id, "step": step.id, "tool": name[:60]}

        def refuse(text: str) -> dict:
            hub.track.append(member, pad.TALK, subject, run_id=run["id"], cause=item.get("cause"),
                             data={**base, "status": "refused", "reason": text[:300],
                                   **{k: str(args[k])[:pad.MAX_NAME] for k in ("section", "part") if isinstance(args.get(k), str)}})
            return {"body": text, "error": True, "refused": True}
        tool = next((t for t in pad.TOOLS if t["name"] == name), None)
        if tool is None:
            return refuse(f"{name[:60]} is not a tool this step gives you: use scratch_write, scratch_read or scratch_list")
        problems = mcp.check_args(tool["schema"], args)
        if problems:
            return {"body": "the arguments have problems: " + "; ".join(problems), "error": True}
        wanted = (step.in_parts or {}).get("notes") or []
        if (name == "scratch_write" and wanted and pad.DEFAULT_PART not in wanted
                and (args.get("part") or pad.DEFAULT_PART).strip().casefold() in ("", pad.DEFAULT_PART)):
            # each note has a name: one written without, or under the name a part has when none is given (a small model says it
            # in words), is no note, and each such write would replace the one before
            return {"body": f"not kept: say which part this is, one of {', '.join(wanted)}. Call {name} again with \"part\" set to that "
                            f"name", "error": True}
        try:
            if name == "scratch_write":
                with hub.db:  # the words and their entry on the track are kept together or not at all
                    got = pad.write(hub, item_id, run["id"], member, step.id, args["section"], args.get("part"), args["text"])
                    hub.track.append(member, pad.TALK, subject, run_id=run["id"], cause=item.get("cause"), data={
                        **base, "status": "ok", "section": got["section"], "part": got["part"], "size": got["size"],
                        "total": got["total"], "sections": got["sections"], "replaced": got["replaced"]})
                return {"body": f"Kept: section '{got['section']}', part '{got['part']}', {got['size']:,} characters "
                                f"({pad.progress_words(self._pad_of(member, item_id, step), self._expected(step, item))}).", "error": False}
            doc = self._pad_of(member, item_id, step)
            if name == "scratch_list":
                return {"body": pad.framed(pad.listing(doc, self._expected(step, item))), "error": False}
            got = pad.read(doc, args["section"], args.get("part"))
            return {"body": pad.framed(pad.reading(got)[:pad.LIST_LIMIT]), "error": False}
        except pad.Refusal as exc:
            return refuse(str(exc))

    @_as_reader
    def scratchpad(self, member: dict, item_id: str, *, framed: bool = False) -> dict:
        """The scratchpad of an item, for a person to read, read only: ``{"item", "step", "count", "expected", "size", "words",
        "sections": [{name, size, at, by, parts: [{name, size, text}]}]}``. Only a person (or a model acting for one) who may see
        the item as its page shows it (``visibility.may_see_item``: the step's people, within their reach, and not past a
        directive on the record); never another agent. ``framed``: each text framed as content to read, for a program or a
        model to be given it (the page shows the words as they are, with the note ``words`` says)."""
        from .hub import Denied
        hub = self.hub
        item = self.item(item_id)
        run, wf, step = self._read_at(member, item)
        if member.get("kind") == "agent" or not visibility.may_see_item(hub, member, item, run):
            raise Denied("this item is not yours to open")
        doc = pad.get(hub, item_id)
        sections = []
        for sec in sorted((doc.get("sections") or {}).values(), key=lambda s: (s.get("n") or 0, s.get("name") or "")):
            parts = [{"name": p["name"], "size": p["size"], "text": pad.framed(p["text"]) if framed else p["text"]}
                     for p in sorted(sec["parts"].values(), key=lambda p: (p.get("n") or 0, p["name"]))]
            sections.append({"name": sec["name"], "size": sec["size"], "at": sec.get("at"), "by": sec.get("by"), "parts": parts})
        expected = self._expected(step, item) if step.scratch is not None else None
        return {"item": item_id, "step": step.id, **pad.progress(doc, expected),
                "words": pad.progress_words(doc, expected), "sections": sections}

    # ------------------------------------------------------------------ an agent working through a list in parts
    PARTS_STATUS = {"start", "assessed", "not_assessed"}
    PARTS_WHY = {"past_max", "missing_notes", "no_key", "duplicate_key", "bad_key", "too_long", "budget"}

    @_as_reader
    def parts(self, member: dict, item_id: str, args) -> dict:
        """What the runner says of an agent working a step through its list in parts (``in_parts``), one call for each element
        it starts and each it ends: ``{"status": "start", "index", "total"}`` gives the element a fresh count of its reading calls and
        characters (the web's and the documents'), leaves it none of the addresses an earlier element's results named (it may read
        those its own text names, :func:`_own_words`, and those its own searches find; the documents shown, which the answer may cite,
        are kept), and keeps ``total`` (at most ``in_parts.max``) for the scratchpad's progress; ``"assessed"`` and ``"not_assessed"`` (with a ``why`` of
        :attr:`PARTS_WHY`) end it, with the calls and prompts it took, the notes still missing and the questions of its
        list left open (``in_parts.settle``). Each is on the track
        (``agent.parts``): numbers and a reason word, never a key or a word of the work. ``{"body", "error"}``.

        The agent calls this itself, so the fresh counts are bounded where the hub keeps them: ``index`` is 1 to ``in_parts.max``
        (refused in words otherwise), and a visit to the step (``step_started_at``; a release and a re-claim inside it are the
        same visit) gives a fresh count for at most ``max + 2`` starts (the 2 for an element started again after a crash). A start
        past that is on the track and resets nothing, and the answer says ``spent``: the step's reading is at most ``(max + 2)``
        times the limits one element has (``MAX_CALLS``, its ``web_chars``, ``MAX_STEP_CALLS``)."""
        from .hub import Denied
        hub = self.hub
        item, run, wf, step = self._opened(member, item_id)
        if member.get("kind") != "agent" or item["status"] != "claimed" or item.get("claimed_by") != member["id"]:
            raise Denied("only the agent working on the step reports its parts")
        if not step.in_parts:
            raise Denied("this step does not work in parts")
        if hub.is_web_agent(member):
            why = web_access.work_barred(hub, member, item, wf, step, taking=False)
            if why:
                raise Denied(why)
        args = args if isinstance(args, dict) else {}
        status = args.get("status")

        def whole(name: str, low: int = 0, high: int = 1000000):
            v = args.get(name)
            return v if isinstance(v, int) and not isinstance(v, bool) and low <= v <= high else None
        data = {"agent": member["id"], "item": item_id, "step": step.id, "status": status, "index": whole("index", -10**9, 10**9),
                "total": whole("total", 0, 100000)}
        if status not in self.PARTS_STATUS or data["index"] is None:
            return {"body": "parts: a status (start, assessed or not_assessed) and the element's number", "error": True}
        most = step.in_parts["max"]
        if not 1 <= data["index"] <= most:
            return {"body": f"parts: the element's number is 1 to {most}, the most this step works through", "error": True}
        spent = False
        if status == "start":
            items, since, sid = hub.db.items, item.get("step_started_at"), item["step_id"]
            items.update({"_id": item_id, "$or": [{"parts_seen": {"$exists": False}}, {"parts_seen.since": {"$ne": since}},
                                                  {"parts_seen.step": {"$ne": sid}}]},
                         {"$set": {"parts_seen": {"step": sid, "since": since, "total": 0, "starts": 0}}})   # a new visit begins at 0
            if data["total"] is not None:
                items.update({"_id": item_id, "parts_seen.since": since}, {"$set": {"parts_seen.total": min(data["total"], most)}})
            fresh = items.find_one_and_update(    # counted before it is given, so starts that arrive together cannot pass the bound
                {"_id": item_id, "parts_seen.since": since, "parts_seen.step": sid, "parts_seen.starts": {"$lt": most + 2}},
                {"$inc": {"parts_seen.starts": 1}, "$set": {"parts_seen.index": data["index"]}}) is not None
            if fresh:
                for seen in ("internet_seen", "sources_seen"):   # a fresh count for the element, and no address of another's
                    items.update({"_id": item_id, f"{seen}.since": since, f"{seen}.step": sid},
                                 {"$set": {f"{seen}.calls": 0, **({f"{seen}.chars": 0, f"{seen}.urls": []} if seen == "internet_seen" else {})}})
            spent = not fresh
        else:
            data.update({k: whole(k, 0, 100000) for k in ("calls", "prompts", "missing", "open")})
            if status == "not_assessed":
                data["why"] = args.get("why") if args.get("why") in self.PARTS_WHY else "missing_notes"
        hub.track.append(member, "agent.parts", f"item:{item_id}", run_id=run["id"], cause=item.get("cause"),
                         data={k: v for k, v in data.items() if v is not None})
        if spent:
            return {"body": f"the step's reading for its elements is spent: it gives {most + 2} elements a count of their own and "
                            f"this is past them, so nothing is reset", "error": False, "spent": True}
        return {"body": "Kept.", "error": False}

    def _sources_keep(self, item: dict, hits: list[dict], state: dict, warmed: bool = False) -> None:
        """Keep, for the visit, the documents a passage of which the agent was shown (at most ``srcs.MAX_SEEN``), by key
        and title only: what the draft's citations are checked against. Never a passage."""
        new = []
        for h in hits:
            c = h.get("cite") or {}
            row = {"doc": h["doc"], "ref": h["ref"], "key": c.get("key") or "", "number": c.get("number") or "",
                   "title": str(h.get("title") or "")[:200]}
            if row not in state["docs"] and row not in new:
                new.append(row)
        ops: dict = {}
        if new and len(state["docs"]) < srcs.MAX_SEEN:
            ops["$addToSet"] = {"sources_seen.docs": {"$each": new[:srcs.MAX_SEEN - len(state["docs"])]}}
        if warmed and not state["warmed"]:
            ops["$set"] = {"sources_seen.warmed": True}
        if ops:
            self.hub.db.items.update({"_id": item["id"], "sources_seen.since": item.get("step_started_at"),
                                      "sources_seen.step": item.get("step_id")}, ops)

    def _pages_of(self, item: dict) -> dict:
        """The pages fetched in this visit to the item's step, by address, so one read in parts (``start``) is fetched
        once: held in this process's memory only, for the latest ``PAGES_KEPT`` visits, and never written."""
        with _PAGES_LOCK:
            kept = self.__dict__.setdefault("_pages", {})
            key = (item["id"], item.get("step_id"), item.get("step_started_at"))
            pages = kept.pop(key, None)
            kept[key] = pages = {} if pages is None else pages
            while len(kept) > PAGES_KEPT:
                kept.pop(next(iter(kept)))
            return pages

    def web_work_ok(self, item_id: str, member: dict) -> bool:
        """The bottom guard's question (``Hub.web_barred``): whether this web agent may write what it is writing on
        this item: a task that is a low-risk draft in a workflow that leads it to a person (``web_access.work_barred``,
        without the server's key, so an agent can still give a step back), and that the agent holds, or may take (open,
        for a role it holds). False for anything else, and for whatever cannot be read: it fails closed."""
        try:
            item = self.hub.db.items.get(item_id)
            if not item or item.get("kind") != "task":
                return False
            me = self.hub.member(member["id"])  # as the hub fills it: its roles are not on its row
            if item["status"] == "open":
                if item.get("claimed_by") or item.get("assignee") not in (None, member["id"]):
                    return False
            elif item.get("claimed_by") != member["id"]:
                return False
            run = self.hub.db.runs.get(item["run_id"])
            wf = self.hub.workflow_of(run)[0]
            step = wf.step(item["step_id"])
            if item["status"] == "open" and item.get("assignee") != member["id"] and not self._takes(me, step):
                return False
            return web_access.work_barred(self.hub, me, item, wf, step, taking=False) is None
        except Exception:  # noqa: BLE001 - what cannot be read is not allowed
            return False

    def _file_context(self, member: dict, run: dict, step, name: str) -> dict | None:
        """``file:<field>``: the file in that attachment field of the run's record, as the member may read it: what
        it is, its words (``filetext.text_of``; an agent's, the part it is given: ``nova/agent_reads.py``), whether it is a picture a model that can see is shown, and, for a
        scan (a PDF with no words), how many of its pages are pictures (``pages``: a model that can see is shown
        each, ``filetext.page_pictures``). No bytes: an agent fetches those through the record (``Hub.read_file``),
        on the track. For an agent kept from files (``Hub.kept_from_files``), what the file is and nothing it says
        (``models.files_withheld``). Only a record of a data class the step reads (``record:<class>`` beside it):
        what the step's answer carries stays what the workflow says. None: no such file."""
        from . import agent_reads, filetext
        hub, ref = self.hub, run.get("record")
        rtype = (ref or "").split("/", 1)[0]
        rt = hub.record_type(rtype) if ref else None
        f = rt.field(name) if rt else None
        if not f or f["type"] != "attachment" or hub.context_class(rtype) not in visibility.step_classes_own(step):
            return None
        rec = hub.face_of(member, hub.records.read(*ref.split("/", 1)) or {})  # a revision in force for one with no part in the draft
        att = schema.first(rec, f["path"])
        got = hub.db.get_file(att["blob"]) if isinstance(att, dict) and att.get("blob") else None
        if not got:
            return None
        data, meta = got
        ctype = att.get("contentType") or meta.get("contentType") or ""
        facts = {"ref": ref, "field": name, "blob": att["blob"], "name": att.get("name") or "", "contentType": ctype,
                 "size": len(data)}
        if hub.kept_from_files(member):
            from .models import WITHHELD
            return {**facts, "withheld": WITHHELD}
        hub.note_view(member, ref, how="file")
        part = agent_reads.of(hub, member, ref, att)
        text = agent_reads.words(hub, part, att["blob"], data, att.get("name") or "", ctype, filetext.text_of)
        if text and ((rec.get("meta") or {}).get("kept") or {}).get("fetched") and acting.reads_as_model(member):
            text = web_access.framed("a file of a record that holds what an action fetched from the web", text)
        if part is not None:   # what it is given of it is words, never its pages or the picture itself
            return {**facts, "text": text, "picture": None}
        pages = filetext.scanned_pages(data) if text is None else 0
        return {**facts, "text": text, "picture": filetext.picture_type(data, ctype), **({"pages": pages} if pages else {})}

    def decision_signs(self, item_id: str, outcome: str) -> bool:
        """Whether deciding this outcome of the item is a signature (its passphrase asked): not for an outcome its gate
        leaves unsigned (a decline); an approval of held work is signed as before."""
        item = self.item(item_id)
        if item.get("kind") != "gate":
            return True
        return self.step_of(item)[2].signs(outcome)

    def meaning_for(self, member: dict, run: dict, step, outcome: str | None = None) -> str:
        """What signing this gate says for this member: a ``meanings_if_did`` meaning when they did that earlier
        step (by the run's step history, so a reassignment or take-over does not change it), else the outcome's
        own meaning, else the step's. An outcome with its own meaning (e.g. discard) says that, whoever signs. An
        outcome the gate leaves unsigned (a decline) says nothing: deciding it signs nothing."""
        if outcome and outcome in (getattr(step, "unsigned", None) or []):
            return ""
        if outcome and outcome in step.meanings:
            return step.meanings[outcome]
        for sid, text in (getattr(step, "meanings_if_did", None) or {}).items():
            if self._did(run, sid, member["id"]):
                return text
        return step.meanings.get(outcome, step.meaning) if outcome else step.meaning

    def _choice_ctx(self, fields, data, run):
        ctx = dict(run["ctx"])
        for k, v in data.items():
            ctx[k.replace(":", "_")] = v
        return ctx

    def _choices(self, f, data, run):
        if f.get("choices"):
            return [{"value": c, "label": schema.choice_words(f, c)} for c in f["choices"]]
        src = (expr.lookup(self._choice_ctx([f], data, run), f["choices_from"]) if f.get("choices_from") else None) or []   # no choices: none offered
        return [c if isinstance(c, dict) else {"value": c, "label": c} for c in src]

    def links_needed(self, run: dict, step) -> tuple[list[str], dict[str, list[str]]]:
        """What a step's ``requires_links`` still wants of its record, in words: what it needs however it ends, and,
        on a gate, what only some of its open decisions need (a need whose ``outcomes`` leave others out), by
        decision."""
        if not step.requires_links or not run.get("record"):
            return [], {}
        if step.kind != "gate":
            return self.hub.missing_links(step, run["record"]), {}
        by = {o: self.hub.missing_links(step, run["record"], o) for o in self.open_outcomes(run, step)}
        always = [x for x in self.hub.missing_links(step, run["record"]) if by and all(x in v for v in by.values())]
        return always, {o: [x for x in v if x not in always] for o, v in by.items() if set(v) - set(always)}

    def _require_links(self, run: dict, step, outcome: str | None = None) -> None:
        """A step's ``requires_links``: the record must have them before the step is done (or, on a gate, before
        the outcomes they are for are decided)."""
        from .hub import Invalid
        if not step.requires_links or not run.get("record"):
            return
        missing = self.hub.missing_links(step, run["record"], outcome)
        if missing:
            rt = self.hub.record_type(run["record"].split("/", 1)[0])
            raise Invalid(f"this step needs the {schema.mid_sentence(rt.label) if rt else 'record'} to have: {'; '.join(missing)}", missing)

    @_as_reader
    @gates.once()
    def complete(self, member: dict, item_id: str, output: dict, *, assign: dict | None = None,
                 assign_required: bool = False, cause: int | None = None, version: str | None = None, at: str | None = None) -> dict:
        """Finish a task with its fields. ``at``: the step it was answered at (``step_mark``); the work moved on since, nothing is
        taken. ``assign``: who does each piece of work it sets going (``check_picks``).
        Where the work, or the way out it takes, asks a screen of the record (``screen_asked``), ``output["record"]`` is what was
        filled in there, by the names of the record's fields, and ``version`` the record's version it was filled in from: changed
        since by someone else, nothing is taken.
        An agent's answer refused is on the track (``_answer_refused``). ``cause``: the track event that finished it
        (an MCP call), so what the answer changes follows from it; else the event that made the item."""
        from .hub import Invalid
        out = dict(output or {})
        try:
            with self._picking(item_id, str(out.get("outcome") or ""), assign, assign_required, member), context_actions.answering(item_id):
                return self._complete(member, item_id, out, cause, version, at)
        except Invalid as exc:
            self._answer_refused(member, item_id, exc)
            raise

    def _answer_refused(self, member: dict, item_id: str, exc, outcome: str | None = None) -> None:
        """An agent's answer to its own open work that the hub refused, on the track (``item.answer_refused``): the
        step, which of its answers to the step this was (``attempt``), the outcome a decision chose, and the hub's
        reasons (``problems``), never the answer itself: the model's words are data, kept with its thinking beside
        the track. Whoever reviews the work reads in its History that an answer was refused and why, before the one
        taken. It stays though the refused write is rolled back; a person's refusal is said to them."""
        from .hub import Conflict
        if member.get("kind") != "agent" or isinstance(exc, Conflict):  # changed meanwhile: not the answer refused
            return
        try:
            item = self.item(item_id)
        except Exception:  # noqa: BLE001 - no such item: nothing was answered
            return
        mine = item["status"] == "claimed" and item.get("claimed_by") == member["id"] or (
            item["status"] == "open" and self.eligibility(member, item)[0])
        if item["kind"] not in ("task", "gate") or not mine:  # not theirs to answer: refused as that, not as an answer
            return
        n = self.hub.db.events.count({"subject": f"item:{item_id}", "action": "item.answer_refused",  # (one item
                                      "run_id": item["run_id"], "data.step": item["step_id"]})  # walks its steps)
        problems = [str(p)[:300] for p in dict.fromkeys(getattr(exc, "problems", None) or [str(exc)])][:10]
        if getattr(exc, "unrecorded", False):
            problems = [agent_writes.CHECK_NOT_SAID]
        data = {"step": item["step_id"], "attempt": n + 1, "problems": problems}
        if outcome:
            data["outcome"] = str(outcome)[:80]
        # kept although a transaction around the refused answer is rolled back
        self.hub.db.surviving(lambda: self.hub.track.append(member, "item.answer_refused", f"item:{item_id}",
                                                            run_id=item["run_id"], cause=item.get("cause"), data=data))

    # where a take of an item begins or ends: after any of these, whoever answers it has not yet been told what was
    # wrong. Finishing open work claims it first (``_complete``), so a completion needs no entry of its own
    TAKE_ENDS = ("item.claimed", "item.released", "item.escalated")

    def _to_refuse(self, member: dict, item: dict, problems: list) -> list:
        """What of a step's guard's ``problems`` refuses this answer, in the words given to whoever answered. One marked
        ``ONCE`` (``nova/fields.py``) refuses only an agent, and only while no answer of its has been refused on this
        take of the item (``TAKE_ENDS``): the first answer is refused with every problem, the mark taken off, and the next
        with the unmarked ones alone. Whether it was told is read from the track (``item.answer_refused``, which Nova
        writes itself for every answer of an agent's it refuses, however the answer came), never from the client. A
        person, a model acting for one and a workflow's own answer are not refused for a marked problem."""
        if not any(str(p).startswith(ONCE) for p in problems):
            return problems
        if member.get("kind") == "agent" and not self._refused_on_this_take(member, item):
            return [str(p).removeprefix(ONCE) for p in problems]
        return [p for p in problems if not str(p).startswith(ONCE)]

    def _refused_on_this_take(self, member: dict, item: dict) -> bool:
        subject, events = f"item:{item['id']}", self.hub.db.events
        ended = next(iter(events.find({"subject": subject, "action": {"$in": list(self.TAKE_ENDS)}},
                                      sort=[("seq", -1)], limit=1)), None)
        return events.count({"subject": subject, "action": "item.answer_refused", "actor": member["id"],
                             "seq": {"$gt": ended["seq"] if ended else 0}}) > 0

    def _picking(self, item_id: str, outcome: str, assign: dict | None, required: bool, member: dict | None = None):
        """While a transition is made: the people chosen for the work it sets going, checked, for ``_route``. A step
        finished with no choice of its own inside a transition already being made (a move on the record's page that
        does the open step) keeps that transition's choices: they are for the work the same move sets going."""
        if assign is None and not required:
            return contextlib.nullcontext()
        picks = {}
        item = self.item(item_id)
        if item["kind"] in ("task", "gate"):
            run, _, step = self.step_of(item)
            picks = self.check_picks(run, step, outcome, assign or {}, required=required, actor=member)
        else:
            self.pick_problems([], assign)
        return self.holding(picks)

    def _complete(self, member: dict, item_id: str, output: dict, cause: int | None = None, version: str | None = None, at: str | None = None) -> dict:
        from .hub import Invalid
        hub = self.hub
        with hub.db:
            item = self.item(item_id)
            if item["kind"] != "task":
                raise Invalid("this item is a decision or a notice, not a task")
            self._require_eligible(member, item)
            self._still_at(item, at)
            run, wf, step = self.step_of(item)
            signed = self._signed_move(run, step)
            if signed:  # the workflow cannot sign for a person: Done here would leave the record where it is
                raise Invalid(f"{step.title} moves the {signed[0]} to {signed[1]}, which is signed {signed[2]!r}: "
                              f"make that move on the record's page, with your signature")
            ctxview = self.context(member, item_id)
            fields, why, wrong = self.fields_for(step, run, member), {}, []
            if acting.reads_as_model(member):   # it answers the record's screens among the step's fields
                output, why, wrong = agent_screens.read(self, member, run, step, output or {})
            try:
                values = coerce(fields, output or {}, self._choice_ctx(fields, ctxview["context"], run),
                                model=acting.reads_as_model(member))
            except FieldError as exc:
                raise Invalid("the answer has problems", [*exc.problems, *wrong]) from None
            picked = [*self._pick_problems(fields, values), *wrong]
            if picked:
                raise Invalid("the answer has problems", picked)
            if screensmod.ANSWER not in values:   # (a workflow that asks a screen has no field of its own by that name)
                typed = self._typed_on_screen(member, run, step, values.get("outcome") or "", (output or {}).get(screensmod.ANSWER))
                if typed is not None:
                    values.update({screensmod.ANSWER: typed, **({agent_screens.LEFT: why} if why else {})})
            guard = None
            if hub.pack:
                block = self.block_of(run, step)
                owned = []  # the definitions whose part's pack.py would hold this answer's guard
                if block:  # a block's own guard; the extended skill's guard only while its answer has that shape
                    guard = hub.pack.guards.get(f"block:{block.id}")
                    owned.append(("block", block.id))
                    if not guard and not block.outputs and block.extends:
                        guard = hub.pack.guards.get(block.extends)
                        owned.append(("skill", block.extends))
                elif step.skill:
                    guard = hub.pack.guards.get(step.skill)
                    owned.append(("skill", step.skill))
                if not guard:
                    # no guard is loaded: that means "this answer has no hard rule" only while the code that would
                    # hold one is running. Code waiting for review is not run, so its guards fail closed, as its
                    # actions do: the answer is not taken unchecked.
                    why = next((w for w in (hub.code_not_running(k, d) for k, d in owned) if w), None)
                    if why:
                        raise Invalid("the answer cannot be checked now, so it is not taken: the code that checks "
                                      f"this step is not running ({why})")
            if guard:  # it sees what the answerer was shown, and who answers (a person or an agent)
                # a model is not the person a guard may ask for
                by = {"id": member["id"], "kind": "agent" if acting.is_model(member) else member["kind"]}
                checked = provided.for_checks(self, ctxview, run, step, member)
                found = guard(values, {**checked, "by": by}, **taken(guard, hub=hub)) or []
            else:
                found = []
            if why := self._answer_checked(member, item, run, step, values, ctxview["context"]):
                found = [*found, why]
            if found:
                problems = self._to_refuse(member, item, found)
                if problems:
                    refused = Invalid("the answer does not pass the step's checks", problems,
                                      once=all(str(p).startswith(ONCE) for p in found))
                    # (a check given what the agent kept may say any of it: its words go to the agent and are not recorded)
                    refused.unrecorded = member.get("kind") == "agent" and bool(self._kept_for_check(run, step))
                    raise refused
            self._require_exit(member, item, step, values.get("outcome"))
            self._ask_answer(member, item, run, wf, step, values)
            # (a move asked for already was checked as it was asked)
            refused = None if (run["steps"].get(step.id) or {}).get("held_move") else self._refused_move(run, step, values, member)
            if refused:  # finished, its move would fail after it: the record would stay where it is
                raise Invalid(self.cant(step, refused))
            self._require_links(run, step)
            agent_writes.finished(self, member, item, run, step, values)
            if acting.is_model(member) and (why := self._into_force(run, step, values)):
                raise Invalid(self.cant(step, why))
            if item["status"] == "open":  # Done on an open item takes it first, on the record: nobody presses
                # Assign to me only to be allowed to finish
                given = self._frames_for(member, item)   # an agent's: those in the view it answered from
                hub.track.append(member, "item.claimed", f"item:{item_id}", run_id=item["run_id"],
                                 cause=cause or item["cause"], data={"step": item["step_id"], "how": "taken by finishing it",
                                                                     **({"frames": given} if given else {})})
            if member["kind"] == "agent" and step.risk == "high":
                return self._hold(member, item, run, step, values, action="item.completed")
            return self._finish(member, item, run, step, values, action="item.completed", cause=cause, version=version)

    def _answer_checked(self, member: dict, item: dict, run: dict, step, values: dict, inputs: dict) -> str | None:
        """Why the check of the step's skill (its ``check``, an action) does not take this answer, or None. It is given what the
        answerer was shown, and, for an agent, what it read and searched in this visit of the step: never more than the agent had."""
        skill = self.skill_of(run, step)
        if skill is None or not skill.check:
            return None
        agent = member.get("kind") == "agent"
        row = self.hub.db.items.get(item["id"]) if agent else None
        row = self._item_row(row) if row else None
        return self.hub.answer_refusal(
            skill.check, by={"id": member["id"], "kind": "agent" if acting.is_model(member) else member["kind"]}, answer=values,
            inputs=inputs, kept=self._kept_for_check(run, step) if agent else [], read=self._pages_opened(row, step.id) if row else [],
            named=self._internet_state(row)["kept"] if row else [], documents=self._sources_state(row)["docs"] if row else [])

    def _kept_for_check(self, run: dict, step) -> list[dict]:
        """What the check of the step's skill is given of the agent's scratchpad: the sections kept at this step."""
        skill = self.skill_of(run, step)
        return agent_writes.kept_sections(self, run, step.id) if step.scratch is not None and skill and skill.check else []

    def _pick_problems(self, fields: list[dict], values: dict) -> list[str]:
        """A member field with ``roles`` names only someone switched on who holds one of them (a job's lead, a
        team lead), and one that does not say ``agents = true`` names a person, never an agent, a service or Nova's
        automation: what its form offers (``member_choices``), checked here for an answer however it came. The
        record's own field says the same when the answer is written onto it (``Hub._role_problems``,
        ``Hub._check_people_named``)."""
        hub, out = self.hub, []
        for f in fields:
            about = f.get("_about")  # the record the work is about: only people it may be given to are named
            for who in ([values.get(f["name"])] if not isinstance(values.get(f["name"]), list)
                        else values[f["name"]]) if about and f["type"] == "member" else []:
                m = hub.db.members.get(str(who).removeprefix("member:")) if who else None
                if m and not self.may_be_given(m, about):
                    out.append(f"{f['label']}: {m['name']} {visibility.kept_words(hub, m, about)}, so cannot be picked")
            named = values.get(f["name"]) if f["type"] == "member" and not f.get("agents") else None
            m = hub.db.members.get(str(named).removeprefix("member:")) if named else None
            if m and m.get("kind", "person") != "person":
                kind = {"agent": "an agent", "service": "a service", "automation": "Nova's own automation"}
                out.append(f"{f['label']} is for a person: {m.get('name') or m['id']} is {kind.get(m['kind'], m['kind'])}")
                continue
            picked = values.get(f["name"]) if f["type"] == "member" and f.get("roles") else None
            if not picked:
                continue
            held = {m["id"] for r in f["roles"] for m in hub.active_holders(r)}
            if str(picked).removeprefix("member:") not in held:
                names = [hub.role(r)["name"] for r in f["roles"] if hub._role_known(r)] or f["roles"]
                out.append(f"{f['label']}: only someone who is {schema.a_an(' or '.join(names).lower())} may be chosen")
        return out

    def shown_digest(self, member: dict, item_id: str) -> str:
        """The SHA-256 of exactly what this member is shown to decide an item: the step's words, the data it reads
        (as this member may see it), the draft under review, or an agent's held answer. A decision signs this hash,
        and is refused if what the member read has changed since (a dose edited, a note rewritten)."""
        import hashlib
        item = self.item(item_id)
        if item["kind"] == "hold":
            shown = {"held": self.item(item["output"]["holds"])["output"], "hold": item["output"].get("action")}
        else:
            ctx = self.context(member, item_id)
            shown = {"step": {k: ctx["step"].get(k) for k in ("id", "title", "instructions", "outcomes", "meaning", "meanings")},
                     "context": ctx["context"], "draft": ctx.get("draft")}
        blob = json.dumps(shown, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _check_shown(self, member: dict, item_id: str, seen: str | None) -> str:
        from .hub import Invalid
        now = self.shown_digest(member, item_id)
        if seen is not None and seen != now:
            raise Invalid("what you were shown has changed since you opened it; read it again before you decide")
        return now

    @_as_reader
    @gates.once()
    def decide(self, member: dict, item_id: str, outcome: str, comment: str = "", *, seen: str | None = None,
               assign: dict | None = None, assign_required: bool = False, record: dict | None = None, version: str | None = None,
               at: str | None = None) -> dict:
        """Decide a gate (``_decide``). ``at``: the step it was decided at, as ``complete`` has it. ``assign``: who does each
        piece of work the decision sets going. ``record`` and
        ``version``: what was filled in on the screen its way out asks (``complete``: never a signed one's). A decision
        refused is on the track (``_answer_refused``): an agent's is, always, for a decision is people's alone."""
        from .hub import Invalid
        try:
            with self._picking(item_id, outcome, assign, assign_required, member):
                return self._decide(member, item_id, outcome, comment, seen=seen, record=record, version=version, at=at)
        except Invalid as exc:
            self._answer_refused(member, item_id, exc, outcome)
            raise

    def _decide(self, member: dict, item_id: str, outcome: str, comment: str = "", *, seen: str | None = None,
                record: dict | None = None, version: str | None = None, at: str | None = None) -> dict:
        """Decide a gate. A person's decision is an electronic signature with the step's meaning, by this signer, over
        the hash of what they were shown (``seen``: the hash the page showed them; refused if it no longer matches).
        An outcome the gate leaves unsigned (``unsigned``: a decline, a send-back) is no signature: it is recorded,
        by whom and with its comment (still needed when ``say_why`` names it), and nothing is signed or hashed.

        A decision is a person's alone: an agent is offered no gate (``eligibility``), whichever way it calls (the API,
        the agent runner, MCP), and is refused one in words. Only a person's decision is made here."""
        from .hub import Invalid
        hub = self.hub
        with hub.db:
            item = self.item(item_id)
            if item["kind"] == "hold":
                self._require_eligible(member, item)
                return self._decide_hold(member, item, outcome, comment,
                                         shown=self._check_shown(member, item_id, seen))
            if item["kind"] != "gate":
                raise Invalid("this item is not a decision")
            self._require_eligible(member, item)
            self._still_at(item, at)
            run, wf, step = self.step_of(item)
            if outcome not in self.open_outcomes(run, step):
                said = [self.outcome_label(step, o) for o in self.open_outcomes(run, step)]
                raise Invalid(f"the decision is one of: {', '.join(said)}")
            self._require_exit(member, item, step, outcome)
            self._require_links(run, step, outcome)
            if outcome in step.say_why and not str(comment or "").strip():
                raise Invalid(f"{self.outcome_label(step, outcome)} needs a comment: {step.why_words.get(outcome) or 'say why'}.")
            values = {"outcome": outcome, "comment": comment or ""}
            typed = self._typed_on_screen(member, run, step, outcome, record)
            if typed is not None:
                values[screensmod.ANSWER] = typed
            guard = hub.pack.guards.get(step.skill) if step.checked and hub.pack and step.skill else None
            if guard:  # the skill's guard sees the decision as it sees a task's answer, before anything is signed
                problems = self._to_refuse(member, item, guard(
                    dict(values), {**provided.for_checks(self, self.context(member, item_id), run, step, member),
                                   "by": {"id": member["id"], "kind": member["kind"]}},
                    **taken(guard, hub=hub)) or [])
                if problems:
                    raise Invalid("the answer does not pass the step's checks", problems)
            agent_writes.finished(self, member, item, run, step, values)
            refused = self._refused_move(run, step, values, member)
            if refused:  # as a task's finish: the move it makes would be refused after it, so nothing is signed
                raise Invalid(self.cant(step, refused))
            signs = step.signs(outcome)
            what = {"run": run["id"], "step": step.id, "outcome": outcome,
                    "meaning": self.meaning_for(member, run, step, outcome),
                    "record": run["record"], "workflow": f"{wf.id}@v{run['version']}",
                    "shown_sha256": self._check_shown(member, item_id, seen) if signs else "", "comment": comment or ""}
            if signs and run["record"] and "/" in run["record"]:  # the decision is also a signature on the record it is about
                rec = hub.records.read(*run["record"].split("/", 1))
                if rec is not None:
                    what.update(version=hub.record_version(run["record"]), record_sha256=hub._record_digest(rec),
                                **hub._signed_extra(rec))
                    agent_writes.signed(self, member, item, run, item["cause"])
            return self._finish(member, item, run, step, values, action="gate.decided",
                                signed={**what, "signer": member["id"]} if signs else None, version=version)

    # ------------------------------------------------------------------ high risk: held for the sponsor
    def _hold(self, agent, item, run, step, values, *, action) -> dict:
        """An agent's high-risk answer waits, unapplied, until its sponsor approves it. What it gives the record's screens waits on the
        item: the track says which fields only, as when it is applied."""
        hub = self.hub
        hub.db.items.set(item["id"], {"status": "held", "claimed_by": agent["id"], "output": values,
                                      "updated_at": utcnow()})
        seq = hub.track.append(agent, "item.held", f"item:{item['id']}", run_id=run["id"], cause=item["cause"],
                               data={"step": step.id, "output": {k: v for k, v in values.items() if k not in (screensmod.ANSWER, agent_screens.LEFT)},
                                     **({"filled": sorted(on_record)} if isinstance(on_record := values.get(screensmod.ANSWER), dict) else {}),
                                     **({"left_empty": sorted(why)} if (why := values.get(agent_screens.LEFT)) else {})})
        hold_id = _new_id("item")
        hub.db.items.insert(_item_doc(
            hub, id=hold_id, run_id=run["id"], step_id=step.id, kind="hold",
            **notices.kept(["Approve ", notices.who(agent), "'s '", notices.step(step.id), "'" + (" (high risk)" if step.risk == "high" else "")]),
            role=None, assignee=agent["sponsor"],
            persons_only=1, status="open", output={"holds": item["id"], "action": action}, cause=seq))
        sp = hub.db.members.find_one({"_id": agent["sponsor"]}, fields=["status"])
        if not sp or sp["status"] != "active":
            self._pass_on(self.item(hold_id), agent, "the agent's sponsor is not active")
        return self.item(item["id"])

    def _decide_hold(self, member, hold, outcome, comment, *, shown: str = "") -> dict:
        from .hub import Invalid
        hub = self.hub
        if outcome not in ("approve", "reject"):
            raise Invalid("approve or reject the agent's work")
        self._require_eligible(member, hold)
        held = self.item(hold["output"]["holds"])
        run, wf, step = self.step_of(held)
        agent = hub.member(held["claimed_by"])
        if outcome == "approve" and agent["status"] != "active":
            raise Invalid(f"{agent['name']} has been switched off since; reject its work instead")
        if outcome == "approve":   # the move is the agent's whose work it is; asked before the sponsor signs
            self._ask_answer(agent, held, run, wf, step, held["output"])
        meaning = f"I approve {agent['name']}'s work on '{step.title}'" if outcome == "approve" else ""
        signed = None
        if outcome == "approve":
            signed = {"run": run["id"], "step": step.id, "outcome": outcome, "meaning": meaning,
                      "item": held["id"], "signer": member["id"], "shown_sha256": shown}
        seq = hub.track.append(member, "hold.decided", f"item:{hold['id']}", run_id=run["id"], cause=hold["cause"],
                               data={"step": step.id, "outcome": outcome, "comment": comment or "", "agent": agent["id"]},
                               signed=signed)
        hub.db.items.set(hold["id"], {"status": "done", "claimed_by": member["id"],
                                      "output": {**hold["output"], "decided": outcome}, "updated_at": utcnow()})
        if outcome == "approve":
            self._finish(agent, held, run, step, held["output"], action=hold["output"]["action"],
                         cause=seq, approved_by=member["id"], signature=seq)
        else:  # back to people, with the sponsor's reason
            role, assignee = self._to_people(held)
            hub.db.items.set(held["id"], {
                "status": "open", "claimed_by": None, "output": None, "persons_only": 1,
                "note": f"{member['name']} rejected {agent['name']}'s answer: {comment or 'no reason given'}",
                "role": role, "assignee": assignee, "updated_at": utcnow()})
        return self.item(hold["id"])

    def _finish(self, member, item, run, step, values, *, action, signed=None, cause=None,
                approved_by=None, signature=None, version: str | None = None) -> dict:
        """Apply a step's answer. What it gives the record's own screens is written into the record, and kept nowhere else: the
        track says only which fields were filled in there (``version``: ``complete``). ``signed``: a person's signature on it (``signature``: the event of the person who
        signed their approval of an agent's held answer, if any). The engine refuses a signature by anyone but a person, whatever the
        caller passes."""
        from .hub import Denied
        hub = self.hub
        if signed is not None and (member.get("kind") != "person" or acting.is_model(member)):
            raise Denied("only a person signs: agents never sign")
        way = self._ask_answer(member, item, run, hub.workflow_of(run)[0], step, values)
        values = self._outside_marked(member, item, run, step, values)
        typed, why, outcome = None, {}, values.get("outcome") or ""
        if screensmod.ANSWER in values and self._screens_of(run, step, outcome):
            typed = self._typed_on_screen(member, run, step, outcome, values[screensmod.ANSWER])   # (held since: the record may differ)
            why = values.get(agent_screens.LEFT) or {}   # (an agent's: why it left a field empty)
            values = {k: v for k, v in values.items() if k not in (screensmod.ANSWER, agent_screens.LEFT)}
        # the run's own item waits for its next step; a child is done
        walks = item["id"] == run.get("item")
        hub.db.items.set(item["id"], {"status": "waiting" if walks else "done", "claimed_by": member["id"],
                                      "output": values, "updated_at": utcnow(), **({shownmod.KEPT: None} if shownmod.is_shown(run) else {})})
        entry = self._hist_update(item["id"], step.id, done_at=utcnow(), by=member["id"],
                                  outcome=values.get("outcome") or "done")
        if entry and item.get("parent_id"):  # a child closes back into the run's item: its history has the step
            hub.db.items.update({"_id": item["parent_id"]}, {"$push": {"history": entry}})
        data = {"step": step.id, "output": values, **({"filled": sorted(typed)} if typed else {}), **({"left_empty": sorted(why)} if why else {}),
                **({"approved_by": approved_by} if approved_by else {}),
                # a group the task was handed to, which takes it in place of the step's own: a later go asks it again
                **({} if hub._is_work_role(step, item.get("role")) else {"role": item["role"]})}
        seq = hub.track.append(member, action, f"item:{item['id']}", run_id=run["id"], cause=cause or item["cause"],
                               data=data, signed=signed)
        if typed:
            self._write_typed(member, run, typed, seq, version)
        if why:
            agent_screens.say_why(self, member, run, why, seq)
        # told it was late: it is done now, by whoever (an agent that reads outside words writes no notice: the workflow does)
        self.close_overdue_notices(self.automation_actor(run) if hub.is_web_agent(member) else member, seq,
                                   item_id=item["id"])
        run = self.run(run["id"])
        context_actions.count_read(self, run, step, item)   # what an agent was given as the workflow counts as read by this step
        # ``by_name``: who did it as their name then, for text a later step writes ("2026-11-30, Paul Mercer: approved")
        answer = {**values, "by": member["id"], "by_kind": member["kind"], "by_name": member.get("name") or member["id"],
                  "event": seq,
                  **({"approved_by": approved_by} if approved_by else {}),
                  # a signature keeps what it meant: a note filed from it names its signer's meaning
                  **({"signature": seq, "meaning": signed.get("meaning") or ""} if signed
                     else {"signature": signature} if signature else {})}
        st = run["steps"][step.id]
        if step.for_each and st.get("each"):  # once per person: done when each of them is
            got = run["ctx"].get(step.id) if isinstance(run["ctx"].get(step.id), dict) else {}
            got = {"each": [*(got.get("each") or []), {**answer, "person": item.get("assignee") or member["id"]}],
                   "by": member["id"]}
            run["ctx"][step.id] = got
            left = hub.db.items.count({"_id": {"$in": st["each"]}, "status": {"$ne": "done"}})
            if not left:
                run["steps"][step.id] = {**st, "state": "done", "by": member["id"]}
        else:
            run["ctx"][step.id] = answer
            run["steps"][step.id] = {"state": "done", "item": item["id"], "by": member["id"],
                                     **{k: st[k] for k in ("about", "over", "planned") if step.subtasks and st.get(k)},
                                     **({"held_move": st["held_move"]} if st.get("held_move") else {}),   # (the move to make, ``Hub._hold_move``)
                                     **({"refusals": st["refusals"]} if st.get("refusals") else {})}
        if way:
            gates.mark_asked(run, way)
        self._save(run)
        if step.held and self.there() == member["id"]:   # the page they are sent to says where the record is (``Web._moving_now``)
            self._local.there["moving"].append((run["id"], step.id))
        if member["kind"] == "agent" and RISK_ORDER[step.risk] == 1:
            self.alert(run, step, [notices.who(member), " did '", notices.step(step.id), f"' ({step.risk} risk): take a look"],
                       assignee=member["sponsor"], cause=seq, about=member["id"])
        before, self._local.answering = getattr(self._local, "answering", None), (run["id"], step.id)
        try:
            self.advance(run["id"], seq)
        finally:
            self._local.answering = before
        return self.item(item["id"])

    def _answering(self, run_id: str) -> str | None:
        """The step of this run whose answer is being taken now, in this transaction: what an automation that ``refuses`` may still refuse."""
        got = getattr(self._local, "answering", None)
        return got[1] if got and got[0] == run_id else None

    def _outside_marked(self, member: dict, item: dict, run: dict, step, values: dict) -> dict:
        """What an agent answered to a step it did from outside words, with the mark the hub puts on it: ``outside =
        {"web": the internet calls made for it, "kind": "web" (it read the web) or "words" (it read text strangers
        wrote), "without": true when the step says it can be done without the web and was: access was off and no call was
        made}``. Worked out here, never taken from the model (an ``outside`` of its own is written over). It goes into
        the run, the event and what the person who decides on the draft is shown, which says where it came from."""
        hub = self.hub
        kind = self._outside_kind(member, step)
        if not kind:
            return values
        calls = self._internet_state(hub.db.items.get(item["id"]) or item)["calls"]
        without = kind == "web" and not calls and web_access.without_web(step)
        return {**values, "outside": {"web": calls, "kind": kind, **({"without": True} if without else {})}}

    def acknowledge(self, member: dict, item_id: str) -> dict:
        from .hub import Invalid
        item = self.item(item_id)
        if item["kind"] != "notice":
            raise Invalid("only notices are acknowledged")
        if item["status"] not in ("open", "claimed"):
            raise Invalid("this notice has been acknowledged already")
        model = acting.is_model(member)   # theirs to tick off where the model is told of it (``acting.notices_for_model``)
        self._require_eligible(member, item, ticked=model and any(
            n["id"] == item_id for n in acting.notices_for_model(self.hub, member)["notices"]))
        with self.hub.db:  # one unit: an event the track refuses (the bottom guard) undoes the item's change too
            # the event is written first, while the notice is still open: the bottom guard (``Hub.web_barred``) lets a
            # web agent acknowledge only its own mention notice, and only an open one
            self.hub.track.append(member, "notice.acknowledged", f"item:{item_id}", run_id=item["run_id"],
                                  cause=item["cause"])
            self.hub.db.items.set(item_id, {"status": "done", "claimed_by": member["id"], "updated_at": utcnow()})
            if self._is_its_mention(member, item):
                self._tell_mentioner(member, item)
        return {"id": item_id, "status": "done"} if model else self.item(item_id)   # (a notice's words are the person's)

    def _tell_mentioner(self, agent: dict, item: dict) -> None:
        """A web agent put its own mention notice aside without answering it: the mention is closed (``declined``; a
        later answer of the agent's is refused) and the person who mentioned it is told, in a notice of their own and
        in words true whatever the reason. Written by the hub, not by the agent: no event of the agent's, and no words
        of the agent's in it. Only that person is told: if they are no longer an active person nothing is sent, and if
        they can no longer read the record the notice names no title. Either way the track says so."""
        hub = self.hub
        mid = (item.get("output") or {}).get("mention") or ""
        row = hub.db.mentions.get(mid)
        if not row:
            return
        hub.db.mentions.set(mid, {"declined": True, "declined_at": utcnow()})
        who = row.get("by")
        run = self.run(item["run_id"])
        if not who or not self._active_person(who):
            hub.track.append(self.automation_actor(run), "mention.notice_skipped", row["ref"], run_id=item["run_id"],
                             cause=item["cause"], data={"mention": mid, "why": "the person who mentioned it is not an active person"})
            return
        on = notices.when([" on \u201c", notices.named(row["ref"]), "\u201d"], opens=[row["ref"]])
        self.alert(run, None, [notices.who(agent), " could not answer your mention", on, ". Nobody has answered; please look."],
                   assignee=who, cause=item["cause"], about=row["ref"] if hub.may_know_of(hub.member(who), row["ref"]) else None)

    # ------------------------------------------------------------------ inbound events
    def _starts_on(self, wf, event_type: str, ctx: dict) -> bool:
        if wf.event != event_type:
            return False
        try:
            return expr.holds(wf.when, ctx) if wf.when else True
        except expr.ExprError:
            return False

    def _listening(self, event_type: str, record: str | None) -> list:
        """The workflows that hear an event from outside: each whose trigger names it. About a record whose type runs a
        workflow of its own in place of one of them (``instead_of``), that one; and a workflow that stands in for another is
        only for the records of the type that says so."""
        flows = {w["workflow"].id: w["workflow"] for w in self.hub.workflows()}
        rt = self.hub.record_type(record.split("/", 1)[0]) if record and "/" in record else None
        out = {}
        for wf in [w for w in flows.values() if w.event == event_type]:
            if rt is not None:
                wf = flows.get(self.hub.runs_instead(rt, wf.id), wf)
                if (wf.event or "").partition(":")[0] != event_type.partition(":")[0]:
                    continue   # its own is there from the record's start: it walks the record
                if not rt.is_a(wf.record or "") and self.hub.stands_in_for(wf.id):
                    continue
            out[wf.id] = wf
        return list(out.values())

    def emit(self, actor: dict, event_type: str, *, record: str | None = None, data: dict | None = None) -> list[dict]:
        """An event from outside (a feed, a client portal, a schedule) starts the workflows listening for it
        (``_listening``), when their ``trigger.when`` holds. The emitter must be a member allowed to start them."""
        from .hub import Conflict, Invalid
        if record and "/" in record:  # an event about a record the sender does not reach is refused, as a start is
            self.hub.reached_record(actor, record, f"send an event about this {self.hub._label_of(record.split('/')[0])}")
        seq = self.hub.track.append(actor, "event.received", record or "", data={"type": event_type, **(data or {})})
        started, refused = [], []
        rec = self.hub.records.read(*record.split("/", 1)) if record and "/" in record else None
        for wf in self._listening(event_type, record):
            if self._starts_on(wf, wf.event, {"event": data or {}, "record": rec or {}}):
                try:
                    started.append(self.start(actor, wf.id, record=record, inputs=data or {}, cause=seq))
                except Conflict:
                    raise  # the same work is already open for this (the event sent again): it is being handled
                except Invalid as exc:
                    # what the event carried does not pass the workflow's start form (a lab flag the form does not
                    # list), or the workflow cannot be read: nothing started, so it is not dropped either
                    refused.append((wf, exc))
        if refused:
            self._unhandled(actor, event_type, record, seq, refused=refused)
            raise refused[0][1]  # the sender is told as well: the event was not taken
        if not started:
            self._unhandled(actor, event_type, record, seq)
        return started

    def _unhandled(self, actor: dict, event_type: str, record: str | None, cause: int, refused=()) -> str:
        """An event that no workflow took (none listens for it, none's ``when`` held, or the one that listens refused
        to start on what it carried: ``refused``, ``[(workflow, error)]``) is not dropped: the track records it and
        the escalation role gets an urgent notice, on a run of its own so the notice has a home. Only the event's
        type is kept on the run and in the notice; what it carried, and what was wrong with it, stay in the track
        (shown, like the event, to those who read its data classes)."""
        hub = self.hub
        who = notices.who(actor)
        if refused:
            names = ", ".join(f"\u201c{wf.title}\u201d" for wf, _ in refused)
            n = sum(len(getattr(exc, "problems", None) or [1]) for _, exc in refused)
            title = f"An event a workflow did not start on: {event_type}"
            words = ["Urgent: ", who, f" sent the event \u201c{event_type}\u201d and {names} did not start on it: what it "
                     f"carried did not pass the start form ({n} problem{'s' if n != 1 else ''}; the track says "
                     "which). Nothing was started for it. Deal with what it was about by hand, and check the "
                     "sender or the workflow's start form."]
            data = {"type": event_type, "refused": [{"workflow": wf.id, "problems": list(
                getattr(exc, "problems", None) or [str(exc)])[:20]} for wf, exc in refused]}
        else:
            title = f"An event no workflow took: {event_type}"
            words = ["Urgent: ", who, f" sent the event \u201c{event_type}\u201d and no workflow took it. Check the "
                     "sender, or the workflow meant to listen for it."]
            data = {"type": event_type}
        with hub.db:
            seq = hub.track.append(actor, "event.unhandled", record or "", cause=cause, data=data)
            run_id = home_run(hub, UNHANDLED_WORKFLOW, title=title, started_by=actor["id"], cause=cause, record=record,
                              ctx={"event": {"type": event_type}})
            run = {"id": run_id}
            self.alert(run, None, words, role=hub.organization.get("escalation_role"), cause=seq, priority="urgent")
        return run_id

    def on_record(self, change: str, rt, rec: dict, before: dict | None, actor: dict, cause: int,
                  event: dict | None = None) -> list[dict]:
        """A record was created, updated, moved through its lifecycle or signed: start the workflows listening for
        ``record.<change>:<Type>`` whose ``trigger.when`` holds: of its own type or any type above it (a change to an
        individual is a change to a client), but for one its type has a workflow of its own in place of (``instead_of``).
        The record change is the cause; the workflow was approved to start this
        way, so no starter role is needed. A run never restarts its own workflow. ``event``: what else the event
        carries for ``trigger.when`` and the run (a signature's ``meaning``, ``by`` and ``seq``); every event carries
        ``by`` (who made the change: a member's id), ``by_kind`` (``person``, ``agent``, ``service`` or
        ``automation``) and ``by_workflow`` (the id of the workflow whose run made it, or whose ``record.advance`` asked
        for it, else empty: a person's move by the work they did is made by the workflow, so a trigger that must
        not hear another workflow's own moves names it). That move still says who did the work: ``by`` and ``by_kind``
        are theirs (a person's), as the workflow's own automatic moves say ``automation``."""
        ref = f"{rt.id}/{rec['id']}"
        kin = (rt.id, *rt.ancestors)
        state = rec.get((rt.lifecycle or {}).get("field") or "")
        if change == "transitioned" and rt.is_terminal(state):   # nothing is left to do about it: the work on it is finished
            why = f"the {schema.mid_sentence(rt.label)} it is about is {schema.mid_sentence(rt.state_label(state))}"
            self.close_notices_about([f"{t}/{rec['id']}" for t in kin], actor, cause, why)
            if state in (rt.lifecycle.get("locked") or ()) or state in (rt.lifecycle.get("gone") or ()):   # and nothing can be filled in
                shownmod.finished(self, [f"{t}/{rec['id']}" for t in kin], actor, cause, why)
        if change in ("updated", "transitioned"):
            self.withdraw_unmet(rec, ref, actor, cause)
        events = {f"record.{change}:{t}" for t in kin}
        if change == "transitioned":
            events |= {f"record.updated:{t}" for t in kin}
        started = []
        for w in self.hub.workflows():
            wf = w["workflow"]
            if not wf.event or wf.event not in events or self.hub.runs_instead(rt, wf.id):
                continue
            if str(actor.get("id", "")).startswith(f"workflow:{wf.id}@"):
                continue
            by = str(actor.get("id") or "")
            made_by = self._advanced_by[0] if self._advanced_by and self._advanced_by[1] == ref else (
                by.removeprefix("workflow:").partition("@")[0] if by.startswith("workflow:") else "")
            who = self._doing[0] if self._doing and self._doing[1] == ref and by.startswith("workflow:") else actor
            ctx = {"event": {"by": who.get("id"), "by_kind": who.get("kind"), "by_workflow": made_by,
                             **(event or {}), "type": wf.event, "change": change, "ref": ref}, "record": rec,
                   "before": before or {}}
            if not self._starts_on(wf, wf.event, ctx) or (wf.where and not self._where_holds(wf, rec)):
                continue
            starter = actor if actor.get("kind") in ("person", "agent", "service") else self.automation_actor_for(wf)
            inputs = {f["name"]: rec.get(f["name"]) for f in wf.inputs if f["name"] in rec}
            altered = {k: v for k, v in (before or {}).items()  # what this change altered, as it was (short values only)
                       if k != "meta" and v != rec.get(k) and len(json.dumps(v, default=str)) <= 2000} \
                if change in ("updated", "transitioned") else {}
            try:
                # fired over what a model wrote, with no person since (a person's own write has taken the stamp off)
                with acting.caused_by(self.hub.records.changed_by_model(ref)):
                    started.append(self.start(starter, wf.id, record=ref if wf.record in kin else None, inputs=inputs,
                                              cause=cause, via_automation=True, before=altered or None))
            except Exception as exc:  # noqa: BLE001 - a trigger that cannot start is reported, not fatal to the write
                self._trigger_failed(w, rt, ref, change, exc, cause)
        self.recheck_waits(cause, ref)
        return started

    CHANGED = {"created": "was made", "updated": "was changed", "transitioned": "moved", "signed": "was signed"}

    def _trigger_failed(self, w: dict, rt, ref: str, change: str, exc: Exception, cause: int) -> None:
        """A workflow that listens for a record's events did not start on one: the track says so (``trigger.failed``, with
        each of the problems when the error lists them) and the escalation role gets an urgent notice, on a run of its own
        (as ``_unhandled`` gives one). The notice names the workflow and the record by its key; what was wrong quotes the
        record's values, so it stays in the track, for those who read them. One notice for each workflow and record while
        it is open, however often the record changes. A type's own workflow that is walking the record already is no
        failure to tell of."""
        hub, wf = self.hub, w["workflow"]
        actor, problems = self.automation_actor_for(wf), list(getattr(exc, "problems", None) or [])[:20]
        seq = hub.track.append(actor, "trigger.failed", ref, cause=cause, data={
            "workflow": wf.id, "version": w["row"]["version"], "event": wf.event, "error": str(exc),
            **({"problems": problems} if problems and problems != [str(exc)] else {})})
        try:
            with hub.db:  # a savepoint: telling of it never fails the write
                if (rt.workflow or {}).get("id") == wf.id and hub.db.runs.find_one(
                        {"workflow_id": wf.id, "record": ref, "status": "running"}, fields=["id"]):
                    return
                told = hub.db.items.find({"kind": "notice", "status": {"$in": ["open", "claimed"]}, "output.about": ref},
                                         fields=["run_id"])
                if told and hub.db.runs.find_one({"_id": {"$in": [i["run_id"] for i in told]},
                                                  "workflow_id": UNHANDLED_WORKFLOW, "ctx.event.workflow": wf.id},
                                                 fields=["id"]):
                    return
                n = len(problems) or 1
                run_id = home_run(hub, UNHANDLED_WORKFLOW, title=f"A workflow that did not start: {wf.title}",
                                  started_by=actor["id"], cause=seq, record=ref,
                                  ctx={"event": {"type": wf.event, "workflow": wf.id}})
                self.alert({"id": run_id}, None,
                           [f"Urgent: \u201c{wf.title}\u201d did not start when ",
                            notices.when([f"the {schema.mid_sentence(rt.label)} ", notices.key(ref)], notices.RECORD, opens=[ref]),
                            f" {self.CHANGED.get(change, 'was changed')} ({n} problem{'s' if n != 1 else ''}; the track says which). "
                            "Do by hand what the workflow was to do, and check its trigger and start form."],
                           role=hub.organization.get("escalation_role"), cause=seq, priority="urgent", about=ref)
        except Exception:  # noqa: BLE001 - the track has the failure
            pass

    def _where_holds(self, wf, rec: dict) -> bool:
        try:
            return expr.holds(wf.where, self.where_context(rec))
        except expr.ExprError:
            return False

    BEGUN = ("item.claimed", "item.held", "item.taken_over", "item.passed_on", "item.completed", "gate.decided")
    GIVEN_BACK = ("item.released", "item.escalated")   # a claim handed back (to the queue, or an agent's to people)

    def _begun(self, run_id: str) -> bool:
        """Whether anyone has begun the run's work, as its track says: an item held, taken over, passed on, answered or
        decided, or one claimed and still claimed. A claim that was given back (released, or an agent's escalated to
        people) is not a beginning: the work is where it was before anyone took it."""
        claimed, begun = set(), False
        for ev in self.hub.db.events.find({"run_id": run_id, "action": {"$in": [*self.BEGUN, *self.GIVEN_BACK]}},
                                          fields=["action", "subject"], sort=[("seq", 1)]):
            if ev["action"] == "item.claimed":
                claimed.add(ev.get("subject"))
            elif ev["action"] in self.GIVEN_BACK:
                claimed.discard(ev.get("subject"))
            else:
                begun = True
        return begun or bool(claimed)

    def withdraw_unmet(self, rec: dict, ref: str, actor: dict, cause: int | None) -> list[str]:
        """A record was saved: each running run about it of a workflow with ``trigger.ends_when_not`` whose record no
        longer meets ``trigger.where`` is withdrawn (``stop``, with the reason), provided nobody has begun it: no work
        of it was claimed (and kept: one given back, released or escalated to people, is not a beginning), held, taken
        over, passed on, answered or decided (a person's answer given), as its track says. A run someone has acted on
        is left to them, and one whose record still meets the condition is not touched. The ids withdrawn."""
        ids = [w["workflow"].id for w in self.hub.workflows() if w["workflow"].ends_when_not and w["workflow"].where]
        if not ids:
            return []
        out = []
        for run in self.hub.db.runs.find({"record": ref, "status": "running", "workflow_id": {"$in": ids}},
                                         fields=["id", "workflow_id", "version"]):
            wf = self.hub.workflow_of(run)[0]
            if wf.ends_when_not and wf.where and not self._where_holds(wf, rec) and not self._begun(run["id"]):
                self.stop(actor, run["id"], "withdrawn: the record no longer meets its start condition", cause)
                out.append(run["id"])
        return out

    def close_notices_about(self, refs: list[str], actor: dict, cause: int | None, why: str) -> list[str]:
        """The notices about a record (``about``: its reference, by its own type or one above it) are done once the work
        on it is finished (``RecordType.is_terminal``, asked in ``on_record``): nothing is left to do about it.
        Each closing is on the track with why."""
        rows = self.hub.db.items.find({"kind": "notice", "status": {"$in": ["open", "claimed"]},
                                       "output.about": {"$in": refs}}, fields=["run_id"], sort="n")
        for row in rows:
            self.hub.db.items.set(row["_id"], {"status": "done", "updated_at": utcnow()})
            self.hub.track.append(actor, "notice.closed", f"item:{row['_id']}", run_id=row.get("run_id"), cause=cause,
                                  data={"why": why})
        return [row["_id"] for row in rows]

    def close_overdue_notices(self, actor: dict, cause: int | None, *, run_id: str | None = None,
                              item_id: str | None = None) -> list[str]:
        """The overdue notices (``escalates``) about work that is no longer open at the step they name (done by
        anyone, cancelled, or the item moved on) are done: nothing is left to take over. Each closing is on the
        track. ``run_id`` / ``item_id`` narrow it to a run's notices or one item's; neither looks at all of them."""
        where = {"kind": "notice", "status": {"$in": ["open", "claimed"]}, "escalates": {"$ne": None}}
        if run_id:
            where["run_id"] = run_id
        if item_id:
            where["escalates"] = item_id
        closed = []
        for row in self.hub.db.items.find(where, fields=["run_id", "escalates", "step_id"], sort="n"):
            late = self.hub.db.items.get(row["escalates"])
            if late and late["status"] in ("open", "claimed") and late.get("step_id") == row.get("step_id"):
                continue  # still late, and still at that step
            self.hub.db.items.set(row["_id"], {"status": "done", "updated_at": utcnow()})
            self.hub.track.append(actor, "notice.closed", f"item:{row['_id']}", run_id=row.get("run_id"), cause=cause,
                                  data={"why": "the work it was about is no longer open"})
            closed.append(row["_id"])
        return closed + self.close_hand_notices(actor, cause, run_id=run_id, item_id=item_id)

    def close_hand_notices(self, actor: dict, cause: int | None, *, run_id: str | None = None,
                           item_id: str | None = None) -> list[str]:
        """The notices that gave a person work (``told_of_work``) are done once the work is no longer theirs: it was
        done, sent back or on to someone else, taken from them, or its run ended. Each closing is on the track.
        ``run_id`` / ``item_id`` (an item of the run) narrow it to one run; neither looks at all of them."""
        where = {"kind": "notice", "status": {"$in": ["open", "claimed"]}, "hands": True}
        run_id = run_id or ((self.hub.db.items.get(item_id) or {}).get("run_id") if item_id else None)
        if run_id:
            where["run_id"] = run_id
        closed = []
        for row in self.hub.db.items.find(where, fields=["run_id", "step_id", "assignee"]):
            mine = {"run_id": row.get("run_id"), "step_id": row.get("step_id"), "kind": {"$ne": "notice"},
                    "status": {"$in": ["open", "claimed"]},
                    "$or": [{"assignee": row.get("assignee")}, {"claimed_by": row.get("assignee")}]}
            if self.hub.db.items.find_one(mine, fields=["_id"]):
                continue  # still theirs, and still at that step
            self.hub.db.items.set(row["_id"], {"status": "done", "updated_at": utcnow()})
            self.hub.track.append(actor, "notice.closed", f"item:{row['_id']}", run_id=row.get("run_id"), cause=cause,
                                  data={"why": "the work it gave is no longer theirs to do"})
            closed.append(row["_id"])
        return closed

    def automation_actor_for(self, wf) -> dict:
        return {"id": f"trigger:{wf.id}", "kind": "automation", "name": wf.title, "status": "active"}

    # ------------------------------------------------------------------ time: schedules and deadlines
    def tick(self, now: datetime | None = None) -> dict:
        """Run what time makes due: scheduled workflows (once per slot, remembered in settings) and overdue items
        (flagged, and escalated to the step's ``escalate_to`` role), waits whose time or timeout has come, and runs
        past their deadline (flagged once). Safe to call as often as you like."""
        tz = self.zone()
        # schedules fire by the organization's wall clock (a daily 08:00 is 08:00 in the organization, whatever the server's
        # zone); an aware ``now`` (an instant) is turned into it, a naive one already is it
        now = clock.local(now, tz) if now else self.now()
        now_utc = clock.utc(now, tz)
        stamp = now.strftime("%Y-%m-%dT%H:%M")
        self._tick_at = now_utc
        try:
            out = self._tick(now, now_utc, stamp)
        finally:
            self._tick_at = None
        # jobs: one cut short is failed or queued again, and one no worker has taken for two minutes is run here
        # (the workers stopped, or this hub is not served and something else queued it)
        self.recover_jobs()
        old = [st for row in self.hub.db.runs.find({"status": "running", "jobs": {"$ne": None}}, fields=["steps"])
               for st in (row.get("steps") or {}).values() if isinstance(st, dict) and st.get("state") == "queued"
               and (clock.real() - _parse(st["queued_at"])).total_seconds() > 120]
        if old:
            self.run_jobs()
        ticked = self._module_ticks(now_utc)  # after the rest: outside I/O never holds up what time makes due
        return {**out, "ticks": ticked} if ticked else out

    # ------------------------------------------------------------------ clock work a module brings (TICKS)
    CLOCK_ACTOR = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
    FRAMES_TICK = "core.frames"
    TICK_FAILS = 3  # failures in a row that raise the escalation role's notice

    def _module_ticks(self, now_utc: datetime) -> list[str]:
        """Run each module's clock work (``TICKS`` in a pack.py: ``{"<module>.<verb>": {"every": seconds, "run":
        fn(hub, now)}}``) that is due, each at most once in its ``every`` seconds (the last run of each is kept in the
        ``tick_last`` setting, stamped as it starts, so a function that keeps failing is tried on its interval and not
        on every tick). Outside any database transaction: the function reaches an outside service first and writes
        through the hub after, as an automation actor. ``now`` is the tick's time, an aware UTC datetime. Code that is
        not running (a module changed since it was reviewed, never installed) is not in the table, so it runs none.
        A function that raises stops nothing: ``_tick_failed``. Returns the ids that ran."""
        hub = self.hub
        table = dict(getattr(hub.pack, "ticks", None) or {}) if hub.pack else {}
        if frames.is_set():   # the core's own: whether the registry has a newer version of a Frame agents are given
            table[self.FRAMES_TICK] = {"every": 3600, "run": lambda hub, now: hub.look_at_frames(self.CLOCK_ACTOR)}
        ran = []
        for tid in sorted(table):
            if hub.module_problems.get(tid.partition(".")[0]):
                continue
            key = tid.replace(".", ":")  # a dot is a path in a stored document
            last = hub.db.get_setting("tick_last", {}) or {}
            if last.get(key):
                since = (now_utc - _parse(last[key])).total_seconds()
                if 0 <= since < table[tid]["every"]:
                    continue  # (a clock set back is not "not yet": it runs again)
            if not self._claim_tick(key, last.get(key), clock.stamp(now_utc, self.zone())):
                continue  # another ticker took it between the read and now: it runs it, this one does not
            ran.append(tid)
            try:
                table[tid]["run"](hub, now_utc)
            except Exception as exc:  # noqa: BLE001 - one module's clock work never stops the tick or the others
                self._tick_failed(tid, f"{type(exc).__name__}: {exc}"[:300])
            else:
                self._tick_ok(tid)
        return ran

    def _claim_tick(self, key: str, old: str | None, new: str) -> bool:
        """Take the right to run one clock work this period: its last-run stamp (``old``, as it was read; None: never
        run) is set to ``new`` in one atomic update that matches only while it is still ``old``. Whoever gets it
        runs the work; a second ticker that read the same ``old`` gets False. Two tickers (a served hub and a cron
        ``nova tick``) never both run it in one period."""
        coll = self.hub.db["settings"]
        try:  # the setting exists (an upsert on its id alone never inserts twice)
            coll.update({"_id": "tick_last"}, {"$setOnInsert": {"value": {}}}, upsert=True)
        except DuplicateKey:  # another ticker made it first
            pass
        field = f"value.{key}"
        return bool(coll.update({"_id": "tick_last", field: old if old is not None else {"$exists": False}},
                                {"$set": {field: new}}))

    def _tick_failed(self, tid: str, words: str) -> None:
        """A module's clock work raised: on the track once for each different thing it says (``tick.failed``: the id
        and the exception's words, which the module's code must keep free of secrets), counted in a row; the third
        failure in a row gives the organization's escalation role ONE notice, which the next success clears."""
        hub, key = self.hub, tid.replace(".", ":")
        failed = hub.db.get_setting("tick_failed", {}) or {}
        state = failed.get(key) or {"n": 0, "words": "", "notice": []}
        n = int(state["n"]) + 1
        if words != state["words"]:
            hub.track.append(self.CLOCK_ACTOR, "tick.failed", f"tick:{tid}", data={"id": tid, "error": words, "in_a_row": n})
        notice = list(state.get("notice") or [])
        if n >= self.TICK_FAILS and not notice:
            with hub.db:
                seq = hub.track.append(self.CLOCK_ACTOR, "tick.escalated", f"tick:{tid}",
                                       data={"id": tid, "in_a_row": n})
                run_id = home_run(hub, UNHANDLED_WORKFLOW, title=f"Clock work failed: {tid}", started_by="clock",
                                  cause=seq, ctx={"tick": tid})
                notice = self.alert({"id": run_id}, None,
                                    [f"Urgent: the clock work {tid} has failed {n} times in a row. The track says why "
                                     "(tick.failed); it is tried again on its own interval."],
                                    role=hub.organization.get("escalation_role"), cause=seq, priority="urgent")
        hub.db.set_setting("tick_failed", {**failed, key: {"n": n, "words": words, "notice": notice}})

    def _tick_spaces(self, wf, slot: str | None, last: dict) -> list[str]:
        """The clock's part of a workflow that starts in each space that uses it: one run for each such space, each slot remembered by the
        workflow and the space. A space that the clock sees using it for the first time (also one that uses it again) is given the slot that
        has come round by then, if one has, as done: it starts with the next one."""
        hub, started = self.hub, []
        keys = {f"{wf.id}@{space}": space for space in space_starts.spaces(hub, wf)}
        gone = [k for k in last if k.startswith(f"{wf.id}@") and k not in keys]
        for k in gone:
            del last[k]
        new = [k for k in keys if k not in last]
        last.update({k: slot or "" for k in new})
        if gone or new:
            hub.db.set_setting("schedule_last", last)
        actor = self.automation_actor_for(wf)
        for k, space in keys.items():
            if not slot or last[k] == slot:
                continue
            last[k] = slot
            hub.db.set_setting("schedule_last", last)
            seq = hub.track.append(actor, "schedule.fired", f"workflow:{wf.id}", data={"slot": slot})
            try:
                started.append(self.start(actor, wf.id, cause=seq, via_automation=True, space=space)["id"])
            except Exception as exc:  # noqa: BLE001 - the others go on
                self._not_started_in(wf, actor, space, exc, seq)
        return started

    def _not_started_in(self, wf, actor: dict, space: str, exc: Exception, cause: int) -> None:
        """The clock could not start ``wf`` in a space: the track says so, and those who manage the space are told why, for the start is lost
        until the next slot. Both are kept, as a run without a record is, to whoever may see work of its type there (``of``)."""
        hub = self.hub
        seq = hub.track.append(actor, "trigger.failed", space, cause=cause, data={"error": str(exc), "workflow": wf.id, "of": wf.record})
        try:
            with hub.db:  # a savepoint: telling of it never stops the clock
                run_id = home_run(hub, UNHANDLED_WORKFLOW, title=f"A workflow that did not start: {wf.title}", started_by=actor["id"],
                                  cause=seq, ctx={"run": {"space": space}})
                hub.db.runs.set(run_id, {"space": space, "of": wf.record})
                run = self.run(run_id)
                self.tell_space(run, wf.title, None, self._why_told(run, f": {exc}".rstrip(". ")), seq)
        except Exception:  # noqa: BLE001 - the track has the failure
            pass

    def _tick_ok(self, tid: str) -> None:
        """A module's clock work ran: what it had failed is cleared, and the notice it raised is done."""
        hub, key = self.hub, tid.replace(".", ":")
        failed = hub.db.get_setting("tick_failed", {}) or {}
        if key not in failed:
            return
        with hub.db:
            for item_id in failed[key].get("notice") or []:
                row = hub.db.items.get(item_id)
                if row and row["status"] in ("open", "claimed"):
                    hub.db.items.set(item_id, {"status": "done", "updated_at": utcnow()})
                    hub.track.append(self.CLOCK_ACTOR, "notice.closed", f"item:{item_id}", run_id=row.get("run_id"),
                                     data={"why": f"the clock work {tid} ran again"})
            hub.db.set_setting("tick_failed", {k: v for k, v in failed.items() if k != key})

    def _tick(self, now: datetime, now_utc: datetime, stamp: str) -> dict:
        from .hub import Invalid
        hub = self.hub
        tz = self.zone()
        started, overdue = [], []
        last = hub.db.get_setting("schedule_last", {}) or {}
        for w in hub.workflows():
            wf = w["workflow"]
            slot = _slot(wf.schedule, now) if wf.schedule else None
            if wf.in_spaces:
                started += self._tick_spaces(wf, slot, last)
                continue
            if not slot or last.get(wf.id) == slot:
                continue
            last[wf.id] = slot
            hub.db.set_setting("schedule_last", last)
            actor = self.automation_actor_for(wf)
            seq = hub.track.append(actor, "schedule.fired", f"workflow:{wf.id}", data={"slot": slot})
            if wf.for_each:
                # nor what a pattern holds: it is not among the records in use, so no clock asks anything of it
                for rec in hub.without_gone(hub.without_patterns(hub.records.search(hub.family(wf.for_each), limit=None))):
                    if wf.where and not expr.holds(wf.where, {**self.where_context(rec), "run": {"today": now.date().isoformat()}}):
                        continue
                    if hub.runs_instead(hub.record_type(rec["resourceType"]), wf.id):
                        continue   # its type has a workflow of its own in place of this one
                    ref = f"{rec['resourceType']}/{rec['id']}"
                    on = wf.record and hub.is_a(rec["resourceType"], wf.record)
                    try:
                        # picked over what a model wrote, with no person since: it does not put that into force
                        with acting.caused_by(hub.records.changed_by_model(ref)):
                            started.append(self.start(actor, wf.id, record=ref if on else None,
                                                      cause=seq, via_automation=True)["id"])
                    except Exception as exc:  # noqa: BLE001
                        hub.track.append(actor, "trigger.failed", ref, cause=seq, data={"error": str(exc)})
            else:
                try:
                    started.append(self.start(actor, wf.id, cause=seq, via_automation=True)["id"])
                except Exception as exc:  # noqa: BLE001
                    hub.track.append(actor, "trigger.failed", f"workflow:{wf.id}", cause=seq,
                                     data={"error": str(exc)})
        with hub.db:  # told it was late, and no longer: whatever ended the work without finishing it
            self.close_overdue_notices({"id": "clock", "kind": "automation"}, None)
        for item in hub.db.items.find({"status": {"$in": ["open", "claimed"]},
                                       "due_at": {"$ne": None, "$lt": clock.stamp(now_utc, tz)},
                                       "kind": {"$ne": "notice"}}, sort="n"):
            # escalation repeats until the work is done: once per the step's own time allowed (at least 15 minutes),
            # first to the step's escalation role, then also to the organization's escalation role and its owners
            level = int(item["escalated"] or 0)
            if item.get("escalate_next") and now_utc < _parse(item["escalate_next"]):
                continue
            due = _parse(item["due_at"])
            began = _parse(item.get("step_started_at") or item["created_at"])
            allowed = min(max(timedelta(minutes=15), due - began), timedelta(days=1))
            run = self.run(item["run_id"])
            try:
                wf, _ = hub.workflow_of(run)
            except Invalid:
                continue  # its version no longer reads (``Hub.workflow`` says why): the clock goes on for the rest
            step = wf.step(item["step_id"])
            # whom it is stuck with: who took it, else everyone on duty it waits for
            held = item["claimed_by"] or item["assignee"]
            pool = set() if held else set(self._staffed(item.get("role")))
            with hub.db:
                hub.db.items.set(item["id"], {"escalated": level + 1,
                                              "escalate_next": clock.stamp(now_utc + allowed, tz),
                                              "updated_at": utcnow()})
                self._hist_update(item["id"], item["step_id"], escalated=level + 1)
                seq = hub.track.append(self.automation_actor(run), "item.overdue", f"item:{item['id']}",
                                       run_id=run["id"], cause=item["cause"],
                                       data={"due_at": item["due_at"], "level": level + 1, "step": item["step_id"]})
                text = ["Overdue: " if level == 0 else f"Still not done ({level + 1}): ", *notices.work(item),
                        ". You may take it over." if item.get("role") else "."]  # no role: one person's own work
                once = dict(cause=seq, escalates=item["id"])
                if held:  # never only to the one who is late: whoever else holds the escalation role, else the next
                    self.alert(run, step, text, role=step.escalate_to, priority=item.get("priority"), besides=held,
                               **once)
                else:
                    # a pool nobody took: each holder of the escalation role is named, though they are in the pool
                    # (the director is a manager); when that tells no one outside the pool, the organization's
                    # escalation role hears too, so it is never only those it already waits on
                    named = [m for m in self._staffed(step.escalate_to) if self._sees(run)(m)]
                    for m in named:
                        self._notice(run, step, text, assignee=m, priority=item.get("priority"), **once)
                    chasers = self._staffed(hub.organization.get("escalation_role"), pool)
                    if not named:
                        self.alert(run, step, text, role=step.escalate_to, priority=item.get("priority"),
                                   besides=pool, **once)
                    elif not set(named) - pool and chasers:
                        self.alert(run, step, text, role=hub.organization.get("escalation_role"),
                                   priority=item.get("priority"), besides=pool, **once)
                if level >= 1:  # the second time and after: the organization's escalation role and owners hear too
                    self.alert(run, step, text, role=hub.organization.get("escalation_role"), priority="urgent",
                               besides=held or pool, owners_too=True, **once)
            overdue.append(item["id"])
        missed = self._missed_deadlines(now_utc)
        checked = hub.db.get_setting("waits_checked", "") or ""
        if (clock.stamp(now_utc - timedelta(minutes=15), tz) >= checked
                and hub.db.runs.exists({"status": "running", **_WAITING})) \
                or hub.db.runs.exists({"status": "running", **_timers_due(clock.stamp(now_utc, tz))}):
            hub.db.set_setting("waits_checked", clock.stamp(now_utc, tz))
            tick_seq = hub.track.append({"id": "clock", "kind": "automation"}, "clock.ticked", "", data={"at": stamp})
            self.recheck_waits(tick_seq)  # a wait on something time changes (or that changed outside the hub)
        return {"started": started, "overdue": overdue, "deadlines_missed": missed, "at": stamp}


def _parse(stamp: str) -> datetime:
    """A track time (UTC, ISO, Z) as an aware datetime."""
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _alive(pid: int) -> bool:
    """Whether a process of this machine still runs."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # it is there, and not ours to signal
        return True
    return True


def _finished(st: dict) -> bool:
    """Whether a step of a run is finished: done, skipped, or failed with its record sent on without it
    (``on_fail``), which is never run again. A run whose steps are all finished completes."""
    return st["state"] in ("done", "skipped") or (st["state"] == "failed" and bool(st.get("failed_over")))


def _timing(step) -> dict:
    """A wait's time settings, for the track."""
    return {k: v for k, v in (("for", getattr(step, "wait_for", None)), ("at", getattr(step, "at", None)),
                              ("timeout", getattr(step, "timeout", None))) if v}


def _timers_due(now_stamp: str) -> dict:
    """Runs with a waiting step whose time (``wake_at``) or timeout (``timeout_at``) has come."""
    due = lambda k: {"$lte": [{"$ifNull": [f"$$s.v.{k}", "~"]}, now_stamp]}  # "~" sorts after every time
    return {"$expr": {"$gt": [{"$size": {"$filter": {
        "input": {"$objectToArray": {"$ifNull": ["$steps", {}]}}, "as": "s",
        "cond": {"$and": [{"$eq": ["$$s.v.state", "waiting"]}, {"$or": [due("wake_at"), due("timeout_at")]}]}}}}, 0]}}


def _moment(value, tz) -> datetime | None:
    """A value a wait's ``at`` gives, as an aware instant: a date is its midnight in the organization, a time without
    an offset the organization's wall time, one with an offset (or Z) that instant. None for anything else."""
    from datetime import date
    if isinstance(value, dict) and "start" in value:
        value = value["start"]
    if isinstance(value, datetime):
        return clock.utc(value, tz)
    if isinstance(value, date):
        return clock.utc(datetime(value.year, value.month, value.day), tz)
    text = str(value or "").strip()
    if not text:
        return None
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return clock.utc(t, tz)


DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _slot(schedule: str, now: datetime) -> str | None:
    """The slot a schedule is in at ``now`` (once it has come round), or None if it has not fired yet in this
    period. A slot is the label that makes a schedule fire once: the hour, the stretch of minutes, the day, the week
    or the month."""
    import calendar
    if schedule == "hourly":
        return now.strftime("%Y-%m-%dT%H")
    parts = schedule.split()
    if parts[0] == "every":  # every 15m, every 2h: stretches counted from midnight, so each day starts afresh
        n, unit = int(parts[1][:-1]), parts[1][-1]
        size = n * (60 if unit == "h" else 1)
        start = (now.hour * 60 + now.minute) // size * size
        return f"{now:%Y-%m-%d}T{start // 60:02d}:{start % 60:02d}"
    hh, mm = map(int, parts[-1].split(":"))
    if (now.hour, now.minute) < (hh, mm):
        return None
    if parts[0] == "daily":
        return now.strftime("%Y-%m-%d")
    if parts[0] == "weekdays":
        return now.strftime("%Y-%m-%d") if now.weekday() < 5 else None
    if parts[0] == "weekly":
        days = [DAYS.index(d) for d in parts[1].split(",")]
        if now.weekday() not in days:
            return None
        # one day keeps its old label (the week), so a schedule already fired this week does not fire again
        return now.strftime("%G-W%V") if len(days) == 1 else now.strftime("%Y-%m-%d")
    if parts[0] == "monthly":
        day = calendar.monthrange(now.year, now.month)[1] if parts[1] == "last" else int(parts[1])
        return now.strftime("%Y-%m") if now.day == day else None
    return None
