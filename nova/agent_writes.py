"""What an action an organization wrote itself may do with an agent's work (#770), in two keys of its step.

``"unread": true``: it writes what an agent answered before a person has read it. It writes only into a draft (:func:`not_a_draft`), and the
record then says so (``meta.unread``, :func:`mark`): written by the core alone and carried by every version, as ``meta.kept`` is. Only a person
takes the mark off (:func:`read`, :func:`finished`, :func:`moved`); until then only a person's own move puts the record into force
(:func:`force_refusal`).

``"as": "workflow"``: after an agent's step it reads and changes what its definition and its step both name, as when the clock set it going
(``nova/asks.py``). The agent is given nothing more by it: what the action was given is kept with the run, and a step that reads its answer is
given only to an agent that may read all of it (:func:`answer_closed`); and writing what such an agent may not read into what it may is a flow,
which the step names in ``tells_agent`` for the workflow's approver (:func:`flow_problems`, :func:`flows_kept`)."""

from __future__ import annotations

import hashlib
import json
import re
from types import SimpleNamespace

from . import acting, cited, field_lines, limited_values, schema, visibility, web_access
from .store import utcnow
from .workflows import TEMPLATE

SAID = "Written by an agent, not read yet"
FLOW = re.compile(r"\s*([A-Za-z]\w*(?:\.\w+)?)\s*->\s*([A-Za-z]\w*(?:\.\w+)?)\s*")   # ``Batch -> Submission.summary``


def mark_of(rec) -> dict | None:
    got = ((rec or {}).get("meta") or {}).get("unread")
    return got if isinstance(got, dict) else None


# ----------------------------------------------------------------------------------- the marks in an export, and back from one
# ``meta.unread`` (this module) and ``meta.kept`` (``nova/keep.py``) go out with a record's JSON and come back with an import of it.
SOMEONE, SOME_STEP = "an agent", "a step not named here"


def source_shown(hub, member: dict, found: dict, reach=None) -> bool:
    """Whether the member may be told the step and run of an unread mark: the run it names, if there is one here, that run's record and
    the step are theirs to see. A mark that names no run of this organization is words, and says what it says."""
    viewer = visibility.Viewer(hub, member, reach)
    run = viewer.run(str(found.get("run") or "")) if found.get("run") else None
    if run is None:
        return True
    if run.get("record") and not _opens(hub, member, run["record"]):
        return False
    if not visibility.may_see_run(hub, member, run, reach) or (wf := viewer.workflow_of_run(run["id"])) is None:
        return False
    steps = [s for s in wf.steps if found.get("step") in (s.title, s.id)]
    return all(viewer.step_visible(wf, s.id)[0] for s in steps) if steps else viewer.full(wf)


def marks_told(hub, member: dict, rec: dict, reach=None) -> dict:
    """The marks of ``rec`` (as ``member`` is given it) as an export says them to the member. A mark is never left off the words it is about;
    what it names that they are not given is left out of it. (No ``unread`` where they are given the revision in force in place of the draft
    that was written into: the agent's words are not in the file.)"""
    meta, ref = rec.get("meta") or {}, f"{rec.get('resourceType')}/{rec.get('id')}"
    whole = bool((visibility.withheld(rec) or {}).get("whole"))
    out = {}
    if isinstance(kept := meta.get("kept"), dict):
        out["kept"] = {**kept, "by": SOMEONE} if whole else dict(kept)
    if mark_of(rec) and (found := hub.unread_told(member, ref, rec)):
        fields = list(found.get("fields") or [])
        shown = [n for n in fields if not whole and _sees(hub, member, hub.records.read(*ref.split("/", 1)), [n])]
        # (a field not named still counts: the mark then says that more than its fields was written)
        said = {**found, "fields": shown, "words": bool(found.get("words") or shown != fields)}
        if whole or not source_shown(hub, member, found, reach):
            said.update(by=SOMEONE, step=SOME_STEP, run="")
        out["unread"] = said
    return out


def _words(value, most: int, else_: str = "") -> str:
    return value[:most] if isinstance(value, str) and value.strip() else else_


def restore_marks(hub, ref: str, meta) -> None:
    """Put the marks a file's ``meta`` carries on ``ref``, which the import has just written. A mark is only ever added to
    or made stricter, never taken off: one that does not read as a mark still counts, and what it names is kept as words."""
    if not isinstance(meta, dict):
        return
    rtype, rid = ref.split("/", 1)
    rec = hub.records.read(rtype, rid) or {}
    if (said := meta.get("kept")) not in (None, False):
        said = said if isinstance(said, dict) else {"outside": True}
        had = (rec.get("meta") or {}).get("kept") or {}
        new = {"by": _words(said.get("by"), 80, SOMEONE), "at": _words(said.get("at"), 40) or utcnow(),
               "outside": bool(said.get("outside")), **{k: True for k in ("fetched", "model") if said.get(k)}}
        hub.records.mark_kept(rtype, rid, {**new, **had, **{k: True for k in ("outside", "fetched", "model") if new.get(k)}})
    if (said := meta.get("unread")) not in (None, False):
        said = said if isinstance(said, dict) else {}
        rt = hub.type_at(hub.record_type_for_reading(rtype), ref)
        named = [n for n in said.get("fields") or [] if isinstance(n, str)] if isinstance(said.get("fields"), list) else []
        fields = [n for n in named if rt.field(n)]
        n = str(said.get("n") or "")
        new = {"by": _words(said.get("by"), 80, SOMEONE), "step": _words(said.get("step"), 120, SOME_STEP),
               "run": _words(said.get("run"), 120), "at": _words(said.get("at"), 40) or utcnow(),
               "n": int(n) if n.isdecimal() and len(n) < 10 and int(n) else 1}
        had = mark_of(rec)
        hub.records.mark_unread(rtype, rid, {
            **new, **(had or {}), "fields": sorted({*((had or {}).get("fields") or []), *fields}),
            "words": bool(said.get("words") or (had or {}).get("words") or fields != named or not fields),
            "n": max(new["n"], int((had or {}).get("n") or 0) + 1)})


def copied(hub, reader: dict, source: str, ref: str) -> None:
    """``ref`` has just been made of what ``source`` holds, so its marks go with it, as they do when an action copies words. Refused where
    ``ref`` is then in force and nobody has read them: ``reader``, who asked for the copy, is told what to read first where they may
    open it. Call it in the block that makes ``ref``, so a refusal leaves nothing behind."""
    rec = hub.records.read(*source.split("/", 1))
    found = mark_of(rec)
    if not (found or ((rec or {}).get("meta") or {}).get("kept")):
        return
    restore_marks(hub, ref, {"kept": rec["meta"].get("kept"), "unread": found})
    if found and unread_in_force(hub, ref):
        from .hub import Invalid
        what = f"“{hub.title(hub.face_of(reader, rec))}”" if _opens(hub, reader, source) else "what it is copied from"
        raise Invalid(f"an agent wrote into {what} and nobody has read it yet, so it is not copied into one that is in force: it has to "
                      f"be read first")


def unread_in_force(hub, ref: str) -> str | None:
    """Why ``ref``, which holds or held words nobody has read, may not stand as an import left it: it is in force."""
    if not_a_draft(hub, hub.records.read(*ref.split("/", 1))) != "is in force":
        return None
    return ("it was written by an agent and nobody has read it yet, so it is not brought in as one in force: bring it in as a draft, "
            "and a person puts it into force")


# ------------------------------------------------------------------------------------------------------ G5: written unread
def of_an_agent(engine, run: dict, step) -> tuple[str, str, bool] | None:
    """The agent whose own work the step's parameters quote (``.kept``, ``.shown``, ``.opened``), or None: ``(its name, its id, whether it
    read the web there)``. What it kept, was shown or opened is its own, whoever finished the work."""
    hub = engine.hub
    for sid, names in kept_of(hub.workflow_of(run)[0], step).items():
        item = ((run.get("steps") or {}).get(sid) or {}).get("item")
        if not item:
            continue
        opened = cited.opened_addresses(engine, run, sid)
        who = []
        if KEPT in names:
            from . import scratch
            who = [p.get("by") for sec in scratch.get(hub, item).get("sections", {}).values() for p in sec["parts"].values() if p.get("step") == sid]
        if SHOWN in names and engine.sources_shown(run, sid) or OPENED in names and opened:
            from . import sources
            who += [e.get("actor") for e in hub.db.events.find({"subject": f"item:{item}", "action": {"$in": [sources.TALK, "agent.internet"]}},
                                                               sort=[("_id", 1)]) if (e.get("data") or {}).get("step") == sid]
        for mid in who:
            member = hub.db.members.get(mid) if isinstance(mid, str) else None
            if member and member.get("kind") == "agent":
                return member.get("name") or mid, mid, bool(opened)
    return None


def author(engine, run: dict, step, cause) -> str | None:
    """Who wrote what the step's parameters carry: the agent whose own work they quote (:func:`of_an_agent`), the agent that did the step
    they quote, or a model that answered it for a person. None: a person did it by hand, so their own words are written."""
    hub = engine.hub
    if found := of_an_agent(engine, run, step):
        return found[0]
    ids = {s.id for s in hub.workflow_of(run)[0].steps}
    quoted = [m.group(1).split(".")[0] for m in TEMPLATE.finditer(json.dumps(step.params or {}, default=str))]
    for sid in dict.fromkeys(quoted):
        by = ((run.get("steps") or {}).get(sid) or {}).get("by") if sid in ids else None
        member = hub.db.members.get(by) if isinstance(by, str) else None
        if member and member.get("kind") == "agent":
            return member.get("name") or by
    from .asks import set_going_by
    ev = set_going_by(hub, cause)
    if ev is not None and (ev.get("data") or {}).get("via") == "model":
        return f"a model acting for {(hub.db.members.get(ev['actor']) or {}).get('name') or ev['actor']}"
    return None


def not_a_draft(hub, rec: dict) -> str | None:
    """Why the record is no draft an agent's unread words may be written into, in words that follow "it", or None."""
    if hub.is_gone(rec):
        return "was deleted"
    rt = hub.record_type_for_reading(rec.get("resourceType"))
    own = hub.type_for(rt, rec) if rt is not None else None
    if own is None or not own.lifecycle:
        return None
    ref = f"{rec['resourceType']}/{rec['id']}"
    at = (hub.stops_of({"kind": "automation"}, [rec]).get(ref) or {}).get("at")   # where its work waits, for a state its field has no value for
    states = [own.state_of(rec), *([at] if at else [])]
    for name, words in (("in_force", "is in force"), ("locked", "is locked"), ("finished", "is finished"), ("put_aside", "is put aside")):
        if any(own.is_marked(st, name) for st in states):
            return words
    if any(own.is_final(st) for st in states):
        return "is final"
    return None


def draft_only(hub, ref: str) -> None:
    from .actions import KeptApart
    rec = hub.records.read(*ref.split("/", 1))
    if rec is not None and (why := not_a_draft(hub, rec)):
        label = schema.mid_sentence(hub.record_type_for_reading(rec["resourceType"]).label)
        raise KeptApart(f"an agent's answer that nobody has read is written only into a draft, and the {label} it would be written into {why}")


def mark(hub, ref: str, *, by: str, step: str, run: str, fields: list[str], words: bool) -> None:
    """Say on the record that an agent wrote into it and nobody has read that. ``words``: something besides its fields was written (a comment,
    a notice, a new record), so seeing the fields alone is not reading it."""
    store = getattr(hub.records, "mark_unread", None)
    if store is None:
        from .actions import KeptApart
        raise KeptApart("an agent's answer that nobody has read is not written into a record Nova can't mark as unread")
    had = mark_of(hub.records.read(*ref.split("/", 1))) or {}
    store(*ref.split("/", 1), {"by": str(by)[:80], "step": str(step)[:120], "run": run, "at": utcnow(),
                               "n": int(had.get("n") or 0) + 1,
                               "fields": sorted({*(had.get("fields") or []), *fields}), "words": bool(words or had.get("words"))})


def clear(hub, member: dict, ref: str, how: str, cause=None) -> None:
    hub.records.mark_unread(*ref.split("/", 1), None)
    hub.track.append(member, "record.read", ref, cause=cause, data={"how": how})


def _a_person(member: dict) -> bool:
    """A person acting themselves: never an agent, an automation, or a model acting for a person."""
    return member.get("kind") == "person" and not acting.is_model(member) and not acting.cause()


def held(hub, pkg: str, prt) -> dict[str, dict]:
    """The records the package ``pkg`` (of the type ``prt``) holds that hold what an agent wrote and nobody has read, by ``Type/id``. One search
    finds them among all that is under it, and only those are read."""
    below = hub.owned_below(pkg)
    found = [r["_id"] for r in hub.db.records.find({"_id": {"$in": below}, "data.meta.unread": {"$exists": True}}, fields=["_id"])]
    out = {}
    for ref, rec in (hub.records.read_many(found) if found else {}).items():
        crt = hub.record_type_for_reading(ref.split("/", 1)[0])
        if crt is not None and any(crt.is_a(c) for c in prt.package["contents"]) and not hub.is_gone(rec, crt):
            out[ref] = rec
    return out


def labels_told(hub, member: dict, rec: dict, found: dict) -> list[str]:
    """The labels of the fields an unread mark covers, of those ``member`` may read."""
    ref = f"{rec['resourceType']}/{rec['id']}"
    rt = hub.type_at(hub.record_type_for_reading(rec["resourceType"]), ref)
    return [f["label"] for n in found.get("fields") or [] if (f := rt.field(n)) and _sees(hub, member, rec, [n])]


def _sees(hub, member: dict, rec: dict, names) -> bool:
    ref = f"{rec['resourceType']}/{rec['id']}"
    rt = hub.type_at(hub.record_type_for_reading(rec["resourceType"]), ref)
    return all(visibility.may_field(hub, member, rt, f, where=ref) for n in names if (f := rt.field(n)))


def read_refusal(hub, member: dict, ref: str) -> str | None:
    """Why ``member`` may not say they have read what an agent wrote into ``ref``, or None. A lock doesn't stop it, by the record's own
    state (``closed``) or by a package that holds it (``package_locked``): reading is what a review is for, and it changes nothing in
    the record. Whoever could edit it before the lock may, and nobody else."""
    rec = hub.records.read(*ref.split("/", 1))
    found = mark_of(rec)
    if not found:
        return "nothing on it waits to be read"
    if not _a_person(member):
        return "only a person says they have read it"
    if why := hub.edit_refusal(member, hub.record_type_for_reading(rec["resourceType"]), ref, rec, closed=True, package_locked=True):
        return why
    if not _sees(hub, member, rec, found.get("fields") or []):
        return "some of what was written is not yours to read"
    return None


def read(hub, member: dict, ref: str, n: int | None = None) -> None:
    """The button beside the mark: "I have read it". ``n``: which write they were shown; one written since is still unread."""
    from .hub import Conflict, Denied
    with hub.db:
        hub.read_record(member, ref)   # (one they may not open is refused as that)
        if why := read_refusal(hub, member, ref):
            raise Denied(why)
        if n is not None and mark_of(hub.records.read(*ref.split("/", 1)))["n"] != n:
            raise Conflict("an agent wrote on it again since you opened it: read it again")
        clear(hub, member, ref, "said so")


def leads_into_force(engine, run: dict, step) -> bool:
    """Whether finishing the step moves the run's record into a state marked in force, by the step's own state or a way out of it."""
    hub, ref = engine.hub, str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    rt = hub.record_type_for_reading(ref.partition("/")[0]) if rec is not None else None
    own = hub.type_for(rt, rec) if rt is not None else None
    if own is None or not own.lifecycle:
        return False
    shape = hub.workflow_of(run)[0].shape or {}
    to = [step.state, *(x for e in shape.get("edges") or [] if e.get("from") == step.at_state for x in e.get("lands") or [e.get("to")])]
    return any(x and own.is_marked(x, "in_force") and not own.is_marked(own.state_of(rec), "in_force") for x in to)


def warning(engine, run: dict, step, member: dict) -> list[str]:
    """What whoever finishes work that puts an unread record into force is told first."""
    ref = str(run.get("record") or "")
    found = mark_of(engine.hub.records.read(*ref.split("/", 1))) if "/" in ref else None
    if not found or not leads_into_force(engine, run, step):
        return []
    return [moving_words(engine.hub, member, found)]


def moving_words(hub, member: dict | None, found: dict) -> str:
    at = f" at “{found['step']}”" if member is not None and source_shown(hub, member, found) else ""
    return f"{SAID}: {found['by']} wrote into it{at}. Putting it into force says you have read it."


def finished(engine, member: dict, item: dict, run: dict, step, values: dict) -> None:
    """A person finishes work on a record, on a page of Nova's: the mark goes where the work showed them what was written, or where finishing it
    puts the record into force, which they were told first (:func:`warning`). Off a page (a token, the command line) the mark stays, and work
    that would put the record into force with it is not finished."""
    hub, ref = engine.hub, str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    found = mark_of(rec)
    if not found or not _a_person(member):
        return
    if not acting.is_at_a_page(member):
        if into := engine.into_force_by(run, step, values):
            from .hub import Invalid
            raise Invalid(engine.cant(step, _only_by_hand(*into)))
        return
    if not _sees(hub, member, rec, found.get("fields") or []):
        return
    if leads_into_force(engine, run, step):
        clear(hub, member, ref, "put it into force")
    elif (not found.get("words") and found["at"] <= str(item.get("step_started_at") or "")
          and any(c.startswith("record:") and hub.context_class(rec["resourceType"]) in step.gives(c[7:]) for c in step.context)):
        clear(hub, member, ref, f"finished {step.title}")


def force_refusal(hub, member: dict, rt, before: dict, new: str, *, by_hand: bool, asked_at_a_page: bool = False) -> str | None:
    """Why a record an agent wrote into that nobody has read does not go into the state ``new`` this way, or None. ``by_hand`` counts where a
    person does it from a page of Nova's, or asked for it there (:func:`moved`): not a token's move, nor the command line's."""
    if not mark_of(before) or not rt.is_marked(new, "in_force") or by_hand and _a_person(member) and (asked_at_a_page or acting.is_at_a_page(member)):
        return None
    return _only_by_hand(rt, new)


def _only_by_hand(rt, new: str) -> str:
    return (f"it was written by an agent and nobody has read it yet: only a person puts it into {schema.mid_sentence(rt.state_label(new))}, "
            f"by hand, or by saying first that they have read it")


def moved(hub, member: dict, rt, ref: str, before: dict, new: str, *, signed: bool, cause=None, asked_at_a_page: bool = False) -> None:
    """A person's own move of the record, made from a page of Nova's: into force, or signed, it says they have read it. ``asked_at_a_page``:
    they asked for it there and it is made now, after what runs on the way (``Engine._make_asked_move``)."""
    found = mark_of(before)
    if found and _a_person(member) and (asked_at_a_page or acting.is_at_a_page(member)) and (rt.is_marked(new, "in_force") or signed and _sees(hub, member, before, found.get("fields") or [])):
        clear(hub, member, ref, "signed it" if signed else "put it into force", cause)


# ------------------------------------------------------------------------------------------------ a signed decision says it too
def as_work_starts(hub, run: dict) -> dict | None:
    """What is unread on the run's record as a step's work begins, kept on its item (``marked``) for :func:`signed`: which mark it is and
    what it covers says then. None: nothing is."""
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    found = mark_of(rec)
    return None if not found else {"n": found["n"], "at": found["at"], "run": found["run"], "sha": _says(hub, rec, found)}


def _says(hub, rec: dict, found: dict) -> str | None:
    """A hash of what a mark covers, as a signature covers it: the fields it names, or, where it names none (a record an agent made), all
    the record says. None: it names one a signature does not cover (a workflow's note), so no signature speaks for it."""
    from .track import canonical
    names = found.get("fields") or []
    if not names:
        return hub._own_digest(rec)
    ref = f"{rec['resourceType']}/{rec['id']}"
    rt = hub.type_at(hub.record_type_for_reading(rec["resourceType"]), ref)
    fields = [rt.field(n) for n in names]
    if any(f is None or f.get("note") for f in fields):
        return None
    exact = schema.unnoted(rt, schema.exact(rt, rec))
    return hashlib.sha256(canonical({f["name"]: schema.get(exact, f["path"]) for f in fields}).encode()).hexdigest()


def signed(engine, member: dict, item: dict, run: dict, cause=None) -> None:
    """A person signs a decision about a record, on a page of Nova's: the mark goes where what it covers was written before their work
    began, says now what it said then, and is theirs to see. Otherwise it stays as it was."""
    hub, ref, start = engine.hub, str(run.get("record") or ""), item.get("marked")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    found = mark_of(rec)
    if not found or not start or not (acting.is_at_a_page(member) and _a_person(member)):
        return
    if any(found[k] != start.get(k) for k in ("n", "at", "run")) or start.get("sha") is None or _says(hub, rec, found) != start["sha"]:
        return   # written again since the work began, or changed since
    if _opens(hub, member, ref) and _sees(hub, member, rec, found.get("fields") or []):
        clear(hub, member, ref, "signed the decision", cause)


# ------------------------------------------------------------------------------------- what is copied on by another automation
_QUOTED = re.compile(r"(?<![\w.])(each_record|record)(?:\.(\w+))?")
_WRITES_WORDS = ("record.update", "record.create", "record.child", "record.comment")
KEEPS_WORDS = (*_WRITES_WORDS, "booking.book")   # what of a record a step quotes stays here for people to read (``kept_apart``)


def quoted(params: dict) -> dict[str, set[str]]:
    """The paths of the run's record (``record``) and of the one a ``for_each`` is at (``each_record``) that the parameters' text quotes;
    ``*``: the record whole. The parameters that say which record is written, and by whom, carry nothing."""
    out: dict[str, set[str]] = {}
    said = {k: v for k, v in (params or {}).items() if k not in ("ref", "by", "type")}
    for found in TEMPLATE.finditer(json.dumps(said, default=str)):
        for m in _QUOTED.finditer(found.group(1)):
            out.setdefault(m.group(1), set()).add(m.group(2) or "*")
    return out


def names_of(hub, ref: str, paths: set[str]) -> list[str]:
    """The fields of the record's type at the quoted paths."""
    rt = hub.record_type_for_reading(ref.partition("/")[0])
    return [f["name"] for f in field_lines.held(hub, rt) if "*" in paths or f["path"].split(".")[0] in paths]


def kept_apart(hub, params: dict, refs: dict, writes: str | None, carried=None) -> str | None:
    """Why one of Nova's own automations may not write what its parameters quote: a field that not everyone who reads the record may read
    goes only where the same people read it (``field_lines.guards``, as for an own action: ``actions.param_flows``). ``refs``: the records
    quoted, by how a parameter names them. ``writes``: the type whose fields ``set``, ``append`` or ``data`` say, None where the words go to
    no field. ``carried``: the limited fields (``Type.field``) behind words that quote them at second hand (``limited_values``). The words name the field and never what it holds."""
    into = hub.record_type(writes) if writes else None
    for target, _, words in _places(into, params):
        named = [(str(refs[head]).partition("/")[0], name) for head, paths in quoted(words).items() if refs.get(head)
                 for name in names_of(hub, refs[head], paths)]
        named += [tuple(found.split(".", 1)) for found in sorted(carried(words) if carried else ())]
        for tid, name in named:
            if found := _stopped(hub, tid, name, into, target):
                rt, f = found
                return (f"only some may see the {schema.mid_sentence(f['label'])} of {schema.mid_sentence(rt.plural)}, and what is "
                        "written here is read by more people: nothing was written")
    return None


def _places(into, params: dict) -> list[tuple]:
    """The places a core automation's parameters write to, as ``(the field written or None, its name in the parameters, the
    words that go there)``."""
    said = {k: v for k, v in (params or {}).items() if k not in ("ref", "by", "type")}
    places = [(None, "", {k: v for k, v in said.items() if k not in ("set", "append", "data")})]
    places += [(into.field(n) if into else None, n, {n: v}) for k in ("set", "append", "data") if isinstance(said.get(k), dict)
               for n, v in said[k].items()]
    return places + [(None, k, {k: said[k]}) for k in ("set", "append", "data") if k in said and not isinstance(said[k], dict)]


def _stopped(hub, tid: str, name: str, into, target) -> tuple | None:
    """``(type, field)`` where a value of the field may not go into ``target`` (None: a place everyone who reads the record
    reads)."""
    rt = hub.record_type_for_reading(tid)
    f = next((g for g in field_lines.held(hub, rt) if g["name"] == name), None)
    if f is None:
        return None
    goes = field_lines.guards(hub, into, target) if target is not None else set()
    return (rt, f) if field_lines.guards(hub, rt, f) - {rt.scheme} - goes else None


def apart_ahead(hub, wf) -> list[tuple]:
    """Each place a workflow as written would put a limited field where more people read, as ``(step, type, field, place,
    how, the agent's step)``; ``how``: "copied" (the parameters quote the field itself, so it is stopped at every write),
    "carried" (it comes by way of something kept or answered), "shown" (the answer of a step an agent may do that is given
    the field; what an agent writes of it is its own unless a specification limits the field)."""
    out = []
    if not wf.record:
        return out
    ahead = {"record": f"{wf.record}/", "ctx": {}}
    works = {s.id: s for s in wf.steps if s.kind in ("task", "gate")}
    for s in (*wf.steps, *wf.on_cancel):
        if s.action not in KEEPS_WORDS:
            continue
        writes = written_type(s, f"{wf.record}/-", s.params or {})
        into = hub.record_type(writes) if writes else None
        for target, key, words in _places(into, s.params):
            if not (heads := [m.group(1).split(".") for m in TEMPLATE.finditer(json.dumps(words, default=str))]):
                continue
            if target is not None:
                place = target["label"]
            elif s.action == "record.comment":
                place = "a comment"
            elif s.action == "booking.book":
                place = "a booking"
            else:
                place = f"a new {schema.mid_sentence(into.label)}" if into else key or "the record"
            seen = set()
            for how, names in (("copied", [(wf.record, n) for head, paths in quoted(words).items() if head == "record"
                                            for n in names_of(hub, f"{wf.record}/-", paths)]),
                               ("carried", [tuple(x.split(".", 1)) for x in
                                            sorted(limited_values.of(hub.engine, ahead, wf, words, for_each=s.for_each))])):
                for tid, name in names:
                    if (tid, name) not in seen and (found := _stopped(hub, tid, name, into, target)):
                        seen.add((tid, name))
                        out.append((s, *found, place, how, None))
            for head, *rest in heads:
                work = works.get(head)
                if work is None or (rest and rest[0] in visibility.ANSWERED) or not _for_an_agent(work):
                    continue
                for tid, rt in sorted(hub.record_types_for_reading().items()):
                    if hub.context_class(tid) not in work.schemes:
                        continue
                    for f in field_lines.held(hub, rt):
                        if (tid, f["name"]) not in seen and _stopped(hub, tid, f["name"], into, target):
                            seen.add((tid, f["name"]))
                            out.append((s, rt, f, place, "shown", work))
    return out


def _for_an_agent(work) -> bool:
    """Whether the step is written as one an agent may do: it has what an agent works from, and isn't kept to people."""
    return not work.persons_only and work.signer != "person" and bool(work.skill or work.block or work.agent_criteria)


def _who_reads(hub, rt, f: dict) -> str:
    """Who may read a limited field, in words."""
    groups = {g for lines in field_lines.lines(hub).values() for line in lines for t, name, entry in field_lines.said_fields(line)
              if name == f["name"] and t in (rt.id, *rt.ancestors) for g in entry.get("view") or []}
    if groups:
        return f"only {hub.role_name(sorted(groups))} may read"
    return f"only those who may read {hub._class_label(rt.field_class(f))} may read"


def apart_lines(hub, wf) -> list[str]:
    """:func:`apart_ahead` in words, for who approves the workflow: one line for what a step copies to one place, and one for
    what an agent's answer takes on from one step to another."""
    out, shown = [], {}
    for s, rt, f, place, how, work in apart_ahead(hub, wf):
        what = f"the {schema.field_words(f['label'])} of {schema.mid_sentence(rt.plural)}"
        if how != "shown":
            verb = "copies" if how == "copied" else "writes what came from"
            out.append(f"“{s.title}” {verb} {what} into {place}, which more people read: the run stops there, and nothing is written.")
            continue
        fields, places, stops = shown.setdefault((work.title, s.title), ({}, {}, set()))
        fields[f"{what}, which {_who_reads(hub, rt, f)}"] = places[place] = None
        if any(x["name"] == f["name"] for x in field_lines.of_type(hub, rt)):
            stops.add(True)
    for (work, writer), (fields, places, stops) in shown.items():
        out.append(f"An agent doing “{work}” is shown {'; '.join(fields)}. “{writer}” writes what is answered there into "
                   f"{', '.join(places)}, which more people read.{' The run stops there when an agent answered.' if stops else ''}")
    return out


def written_type(step, record: str | None, params: dict) -> str | None:
    """The type whose fields a core automation's parameters set: the written record's for ``record.update``, the one made for
    ``record.create`` and ``record.child``; None where the words go to no field."""
    if step.action == "record.update":
        return str((params.get("ref") if "ref" in (step.params or {}) else record) or "").partition("/")[0] or None
    return str(params.get("type") or "") or None if step.action in ("record.create", "record.child") else None


def carried(hub, given: dict[str, list[str]]) -> dict | None:
    """The mark of the first record of ``given`` (``ref: the fields taken from it``) from which what nobody has read is taken: a field an
    agent wrote, or any of a record an agent also wrote on in other words."""
    for ref, names in given.items():
        found = mark_of(hub.records.read(*ref.split("/", 1))) if "/" in ref else None
        if found and names and (found.get("words") or set(names) & set(found.get("fields") or [])):
            return found
    return None


def copying(engine, run: dict, step, params: dict):
    """For one of Nova's own automations that writes what a record says: ``(the mark it takes along, or None)``."""
    if step.action not in _WRITES_WORDS:
        return None
    hub, at = engine.hub, {"record": str(run.get("record") or ""), "each_record": str(engine.each_now() or "")}
    given: dict[str, list[str]] = {}
    for head, paths in quoted(step.params).items():
        if "/" in at[head]:
            given.setdefault(at[head], []).extend(names_of(hub, at[head], paths))
    return carried(hub, given)


def copy_on(engine, run: dict, step, params: dict, found: dict, act) -> dict:
    """Do the automation's write (``act``) as one of what nobody has read: only into a draft, and the record written is marked."""
    hub = engine.hub
    says = {"by": found["by"], "step": step.title or step.id, "run": run["id"]}
    if step.action in ("record.update", "record.comment"):
        ref = str((params.get("ref") if step.action == "record.update" and "ref" in step.params else run.get("record")) or "")
        if "/" not in ref:
            return act()   # (refused by the action itself)
        draft_only(hub, ref)
        written = [*(params.get("set") or {}), *(params.get("append") or {})] if step.action == "record.update" else []
        mark(hub, ref, **says, fields=names_of(hub, ref, {p.split(".")[0] for p in written}), words=step.action == "record.comment")
        return act()
    out = act()
    if ref := str((out or {}).get("reference") or ""):
        draft_only(hub, ref)
        mark(hub, ref, **says, fields=[], words=True)
    return out


# ------------------------------------------------------------------------------------------------------ G8: as the workflow
def reads_as_workflow(step, who: dict | None, client) -> bool:
    """Whether the step's action reads and changes as the workflow: an agent set it going (or nobody did). A person, and a model acting for
    one, are given what they may read."""
    return bool(getattr(step, "as_workflow", False)) and who is not None and who.get("kind") == "agent" and not client


def steered(engine, run: dict, step) -> bool:
    """Whether what the step gives its action may hold an agent's answer, which could then name the record the action asks for: its parameters
    quote a step an agent may take (or did), or what such a parameter was made from; or the run's own record holds what nobody has read."""
    hub, ref = engine.hub, str(run.get("record") or "")
    if "/" in ref and mark_of(hub.records.read(*ref.split("/", 1))):
        return True
    steps = {s.id: s for s in hub.workflow_of(run)[0].steps}

    def heads(values) -> set[str]:
        return {m.group(1).split(".")[0] for m in TEMPLATE.finditer(json.dumps(values or {}, default=str))}

    todo, seen = heads(step.params), set()
    while todo:
        seen.add(sid := todo.pop())
        src = steps.get(sid)
        by = ((run.get("steps") or {}).get(sid) or {}).get("by")
        member = hub.db.members.get(by) if isinstance(by, str) else None
        if sid == "input":
            if (hub.db.members.get(run.get("started_by") or "") or {}).get("kind") == "agent":
                return True
        elif src is not None and src.kind != "automation":
            if web_access.agent_may(src) or (member or {}).get("kind") == "agent":
                return True
        elif src is not None:
            todo |= heads(src.params) - seen
    return False


def _above(hub, ref: str) -> list[str]:
    """What the record belongs to: what it sits under in its tree, what it is a part of and where it is kept, at any level."""
    out, todo = [], [ref]
    while todo and len(out) <= 50:
        t, _, rid = todo.pop().partition("/")
        rec = hub.records.read(t, rid)
        rt = hub.record_type_for_reading(t)
        if rec is None or rt is None:
            continue
        rt = hub.type_for(rt, rec)
        kept = rt.field((rt.owner or {}).get("field") or "")
        for up in (hub.parent_of(rt, rec), hub.owner_of(rec), schema.ref_of(schema.first(rec, kept["path"])) if kept else None):
            if up and "/" in up and up != ref and up not in out:
                out.append(up)
                todo.append(up)
    return out


def related(hub, ref: str, own: str) -> bool:
    """Whether ``ref`` is the run's record ``own``, one it belongs to, or one belonging to it."""
    return ref == own or ref in _above(hub, own) or own in _above(hub, ref)


def agent_before(wf, step) -> bool:
    """Whether a step an agent may take comes before ``step``."""
    by_id, todo, seen = {s.id: s for s in wf.steps}, list(step.needs or []), set()
    while todo:
        sid = todo.pop()
        if sid in seen or sid not in by_id:
            continue
        seen.add(sid)
        if web_access.agent_may(by_id[sid]):
            return True
        todo += by_id[sid].needs or []
    return False


def _agents(hub) -> list[dict]:
    return [hub.member(m["_id"]) for m in hub.db.members.find({"kind": "agent", "status": "active"}, sort=[("_id", 1)])]


def _may(hub, agent: dict, tid: str, field: str | None = None, where=None) -> bool:
    """``where``: None, the field is open in every space the agent reads the type in (the careful answer for what is read from);
    ``SOMEWHERE``, in any of them (the careful one for what is written into)."""
    if not hub.may_read(agent, tid):
        return False
    rt = hub.record_type(tid)
    return not field or (f := rt.field(field)) is None or visibility.may_field(hub, agent, rt, f, where=where)


def _sources(hub, action, step, rtype: str | None) -> list[tuple[str, str | None]]:
    """What the action may be given as the workflow: each type both name with its fields, and the fields of the run's record it reads."""
    types = [t for t in action.asks if any(hub.is_a(t, x) or hub.is_a(x, t) for x in step.reads)]
    out = [(t, n) for t in types for n in [None, *action.asks[t]]]
    if rtype and action.reads:
        out += [(rtype, n) for n in [None, *action.reads] if (rtype, n) not in out]
    return out


def _targets(hub, action, step, rtype: str | None) -> list[tuple[str, str | None]]:
    """Where it may write: ``(type, field)``; a field of None: a record it makes."""
    out = [(rtype, n) for n in [*action.set, *(["comment"] if action.comment else []), *(["notice"] if action.notice else [])] if rtype]
    out += [(t, n) for t, names in action.change.items() for n in names]
    out += [(t, "comment") for t in action.comments]
    out += [(t, rt.lifecycle["field"]) for t in action.move if (rt := hub.record_type(t)) is not None and rt.lifecycle]
    if rtype and (action.tell_groups or action.tell_people) and (rtype, "notice") not in out:
        out.append((rtype, "notice"))
    return out + [(t, None) for t in action.create]


def _name(tid: str, field: str | None) -> str:
    return f"{tid}.{field}" if field else tid


def _pairs(hub, sources, targets) -> dict[tuple[str, str], str]:
    """The flows from ``sources`` to ``targets`` for some agent that may read the one and not the other, each with that agent's name."""
    agents = _agents(hub) if sources and targets else []
    out: dict[tuple[str, str], str] = {}
    for agent in agents:
        closed = {(t, n) for t, n in sources if not _may(hub, agent, t, n)}
        closed = {(t, n) for t, n in closed if n is None or (t, None) not in closed}   # (a type it may not read, once)
        if not closed:
            continue
        for tid, n in targets:
            if _may(hub, agent, tid, None if n in ("comment", "notice") else n, field_lines.SOMEWHERE):
                for source in sorted(closed, key=str):
                    out.setdefault((_name(*source), _name(tid, n)), agent["name"])
    return out


def _named(step) -> set[tuple[str, str]]:
    return {m.groups() for x in getattr(step, "tells_agent", None) or [] if (m := FLOW.fullmatch(x))}


def _said(hub, name: str) -> str:
    """``Batch.note`` as words: "the note of batches"; ``Batch``: "batches"."""
    tid, _, field = name.partition(".")
    rt = hub.record_type(tid)
    if rt is None:
        return name
    if not field:
        return schema.mid_sentence(rt.plural)
    f = rt.field(field)
    return f"the {schema.field_words(f['label']) if f else field} of {schema.mid_sentence(rt.plural)}"


def _flow_words(hub, pair, agent: str) -> str:
    return f"reads {_said(hub, pair[0])}, which {agent} may not read, and writes {_said(hub, pair[1])}, which it may"


def flow_problems(hub, wf, step, action, also=()) -> list[str]:
    """What is wrong with ``as`` and ``tells_agent`` on an automation of the workflow."""
    if not getattr(step, "as_workflow", False):
        return ["tells_agent goes with as: workflow"] if getattr(step, "tells_agent", None) else []
    problems = []
    if not agent_before(wf, step):
        problems.append("as: workflow is for an action that runs after a step an agent may take")
    for x in step.tells_agent:
        m = FLOW.fullmatch(x)
        ends = [n.partition(".") for n in m.groups()] if m else []
        if not ends or any(hub.record_type(t) is None or f and f not in ("comment", "notice") and hub.record_type(t).field(f) is None
                           for t, _, f in ends):
            problems.append(f'tells_agent: {x!r} is not written as "Type -> Type.field" of types and fields there are')
    needed = _pairs(hub, _sources(hub, action, step, wf.record), [*_targets(hub, action, step, wf.record), *also])
    for pair, agent in sorted(needed.items()):
        if pair not in _named(step):
            problems.append(f'{action.title} {_flow_words(hub, pair, agent)}: name it in the step\'s tells_agent as "{pair[0]} -> {pair[1]}"')
    for other in [*wf.steps, *(wf.on_cancel or [])]:
        if other.kind == "automation" and other.id != step.id and (web_access._holds(json.dumps(other.params, default=str), step.id)
                                                                  or any(c.split(".")[0] == step.id for c in other.context)):
            problems.append(f"{other.id} copies what {action.title} answered, which was read as the workflow: only the work of a step and a "
                            f"condition may read it")
    return problems


def flows_kept(hub, run: dict, block, step, written: dict[str, list[str]], made: list[str]) -> None:
    """Asked again as it writes, of the records themselves. ``written``: the records it wrote, each with what of them; ``made``: those it
    made."""
    from .actions import KeptApart
    rtype = str(run["record"]).partition("/")[0]
    targets = [(ref.partition("/")[0], n) for ref, names in written.items() for n in names] + [(ref.partition("/")[0], None) for ref in made]
    pairs = _pairs(hub, _sources(hub, block.action, step, rtype), targets)
    given = given_to(hub, run, block)
    for agent in _agents(hub) if given else []:
        closed = {name for ref, names in given.items() for name in _closed(hub, agent, ref, names)}
        if not closed:
            continue
        for ref, names in [*written.items(), *((ref, [None]) for ref in made)]:
            if not _opens(hub, agent, ref):
                continue
            for n in names:
                if n in (None, "comment", "notice") or _sees(hub, agent, hub.records.read(*ref.split("/", 1)), [n]):
                    pairs.update({(source, _name(ref.partition("/")[0], n)): agent["name"] for source in closed})
    if left := sorted(set(pairs) - _named(step)):
        raise KeptApart(f"the action {_flow_words(hub, left[0], pairs[left[0]])}, which its step does not name (tells_agent)")


def given_to(hub, run: dict, block) -> dict[str, list[str]]:
    """What the action was given, record by record: what it asked for, and the fields of the run's record it reads."""
    given = {ref: sorted(names) for ref, names in block.asks.read_for.items()}
    if block.action.reads and run["record"]:
        mine = str(run["record"])
        given[mine] = sorted({*given.get(mine, ()), *block.action.reads})
    return given


def _closed(hub, agent: dict, ref: str, names) -> list[str]:
    """What of the record the agent may not read, as flows name it: the type, or each field."""
    tid = ref.partition("/")[0]
    if not _opens(hub, agent, ref):
        return [tid]
    rec = hub.records.read(*ref.split("/", 1))
    return [f"{tid}.{n}" for n in names if rec is not None and not _sees(hub, agent, rec, [n])]


def _opens(hub, member: dict, ref: str) -> bool:
    from .hub import HubError
    try:
        return hub.may_read(member, ref.partition("/")[0]) and not (visibility.withheld(hub.read_record(member, ref)) or {}).get("whole")
    except HubError:
        return False


def answer_closed(hub, member: dict, wf, step, run: dict) -> str | None:
    """Why an agent is not given ``step``: it reads what an action answered that read as the workflow, from a record the agent may not read."""
    held = ((run.get("ctx") or {}).get("run") or {}).get("read_for") or {}
    for sid, given in held.items():
        if sid == step.id or not web_access.reads(step, sid):
            continue
        for ref, names in given.items():
            tid = ref.partition("/")[0]
            if not _opens(hub, member, ref):
                return f"it needs to read {schema.mid_sentence(hub.record_type_for_reading(tid).plural)}"
            rec = hub.records.read(*ref.split("/", 1))
            if rec is not None and not _sees(hub, member, rec, names):
                return f"it needs to read all the {schema.mid_sentence(hub.record_type_for_reading(tid).plural)} fields it was worked out from"
    return None


# ------------------------------------------------------------------------------------------------------ for the approver
def told(hub, wf) -> list[str]:
    """What the workflow lets happen to an agent's words, a line each, for who approves it: a module's (``web_access.unread_in``), and the
    steps of the organization's own actions."""
    out = web_access.unread_in(wf, hub.pack)
    out += apart_lines(hub, wf)
    for s in (*wf.steps, *wf.on_cancel):
        for found in sorted(limited_values.says_quoted(hub.engine, wf, s)):
            tid, _, name = found.partition(".")
            rt = hub.record_type_for_reading(tid)
            f = next((g for g in field_lines.held(hub, rt) if g["name"] == name), None)
            if f is None:
                continue
            if s.action == "message.send" and limited_values.goes_outside(hub, wf, s):
                who = _who_reads(hub, rt, f)
                out.append(f"“{s.title}” sends the {schema.mid_sentence(f['label'])} of {schema.mid_sentence(rt.plural)} to somebody outside. "
                           f"{who[0].upper()}{who[1:]} it here.")
            else:
                what = "a message" if s.action == "message.send" else "a notice"
                out.append(f"“{s.title}” puts the {schema.mid_sentence(f['label'])} of {schema.mid_sentence(rt.plural)} in {what}. Only some "
                           "may read it: everyone else is told that it is not shown to them.")
    steps = {s.id: s for s in wf.steps}
    from . import through
    for s in wf.steps:
        if s.through:
            out += through.lines(hub, wf, s)
        if s.kind != "automation" or not hub.action_is_written(s.action) or not (s.unread or getattr(s, "as_workflow", False)):
            continue
        a = hub.written_action(s.action)
        if a is None:
            continue
        rt = hub.record_type(wf.record) if wf.record else None
        if s.unread:
            sources = dict.fromkeys(m.group(1).split(".")[0] for m in TEMPLATE.finditer(json.dumps(s.params, default=str)))
            answers = ", ".join(f"the answer of the agent doing “{steps[x].title}”" for x in sources if x in steps)
            into = [_said(hub, _name(wf.record, n)) for n in a.set if rt]
            into += [_said(hub, _name(t, n)) for t, names in a.change.items() for n in names]
            into += [f"new {_said(hub, t)}" for t in a.create]
            into += ["a comment"] if a.comment else []
            into += [f"a comment on {_said(hub, t)}" for t in a.comments]
            into += ["a notice"] if a.notice or a.tell_groups or a.tell_people else []
            out.append(f"workflow {wf.id}: {s.title} ({a.title}) writes {answers} into {', '.join(into) or 'nothing'} before anybody "
                       f"has read it")
        if getattr(s, "as_workflow", False):
            types: dict[str, list[str]] = {}
            for t, n in _sources(hub, a, s, wf.record):
                types.setdefault(t, []).extend([n] if n else [])
            reads = "; ".join(f"{_said(hub, t)} ({', '.join(names) or 'that they are there'})" for t, names in types.items())
            changes = "; ".join(f"{_said(hub, t)} ({', '.join(names)})" for t, names in a.change.items())
            out.append(f"workflow {wf.id}: {s.title} ({a.title}), after an agent's step, reads as the workflow "
                       f"{reads or 'nothing'}" + (f" and changes {changes}" if changes else ""))
            agents = _pairs(hub, _sources(hub, a, s, wf.record), _targets(hub, a, s, wf.record))
            for pair in sorted({*agents, *_named(s)}):
                who = agents.get(pair)
                out.append(f"workflow {wf.id}: {s.title} " + (_flow_words(hub, pair, who) if who else
                           f"may write what is read from {_said(hub, pair[0])} into {_said(hub, pair[1])}"))
    return out


# ------------------------------------------------------------------------------------------------ what the agent kept, and was shown
# ``{{<step>.kept}}``, ``{{<step>.shown}}`` and ``{{<step>.opened}}``: the sections the agent kept in its scratchpad while it worked that step, the
# references of the documents it was shown a passage of, and the addresses of the pages it opened on the web. They are worked out as the unread action
# after it is run, and kept nowhere: not in the run, not on the track. What the action says where others read it (its refusal, its failure, its log)
# is not recorded.
KEPT, SHOWN, OPENED = "kept", "shown", "opened"
CHECK_NOT_SAID = "the answer did not pass the step's checks; what was said is not recorded, since a check was given what the agent kept"
NOT_SAID = "the action that was given what an agent kept or was shown failed; what it said is not recorded"


def kept_of(wf, step) -> dict[str, set[str]]:
    """``{work: {"kept", "shown", "opened"}}``: what the step's parameters, and those of the action it goes ``through``, name of an earlier agent's
    work beyond its answer. A field the work's own answer declares by the name is that field."""
    out: dict[str, set[str]] = {}
    works = {s.id: s for s in wf.steps if s.kind == "task"}
    between = getattr(step, "through", None)
    for m in TEMPLATE.finditer(json.dumps([getattr(step, "params", None), between.params if between else None], default=str)):
        head, _, rest = m.group(1).partition(".")
        if head in works and rest in (KEPT, SHOWN, OPENED) and not any(f.get("name") == rest for f in works[head].fields or []):
            out.setdefault(head, set()).add(rest)
    return out


def kept_sections(engine, run: dict, sid: str) -> list[dict]:
    """``[{"section", "parts": {name: words}}]``: what was kept at the work ``sid`` in its item's scratchpad, in the order first written."""
    from . import scratch
    item = ((run.get("steps") or {}).get(sid) or {}).get("item")
    out = []
    for sec in sorted((scratch.get(engine.hub, item).get("sections") or {}).values(), key=lambda s: s.get("n") or 0) if item else ():
        parts = {p["name"]: p["text"] for p in sorted(sec["parts"].values(), key=lambda p: p.get("n") or 0) if p.get("step") == sid}
        if parts:
            out.append({"section": sec["name"], "parts": parts})
    return out


def with_kept(engine, run: dict, wf, step, live: dict) -> dict:
    """``live`` with what ``step``'s parameters name of an agent's work beside its answer (:func:`kept_of`), for the unread action alone.
    A document is named only where everybody who may open the run's record may read it."""
    from . import flows
    if not (step.unread and (want := kept_of(wf, step))):
        return live
    out, own = dict(live), str(run.get("record") or "")
    for sid, names in want.items():
        got = dict(out.get(sid) or {})
        if KEPT in names:
            got[KEPT] = json.dumps(kept_sections(engine, run, sid), ensure_ascii=False)
        if SHOWN in names:
            got[SHOWN] = [d["ref"] for d in engine.sources_shown(run, sid) if d.get("ref") and own and flows.lets(engine.hub, {d["ref"]: None}, own)]
        if OPENED in names:
            got[OPENED] = cited.opened_addresses(engine, run, sid)
        out[sid] = got
    return out


def as_written(wf, step, params: dict, given: dict) -> dict:
    """``given`` (what is recorded of the action's parameters) with the ones that hold what an agent kept or was shown put back as the
    workflow writes them."""
    if not kept_of(wf, step):
        return given
    named = {k: v for k, v in (step.params or {}).items() if kept_of(wf, SimpleNamespace(params={k: v}))}
    return {**given, **{k: named[k] for k in given if k in named}}


def kept_problems(hub, wf, step, a) -> list[str]:
    """What is wrong with a step that names ``{{<work>.kept}}``, ``{{<work>.shown}}`` or ``{{<work>.opened}}``, as it is proposed (``a``: its action, or the one
    between the answer and the document where the step goes ``through`` one)."""
    want = kept_of(wf, step)
    if not want:
        return []
    where, out = f"step {step.id}", []
    if not step.unread:
        return [f"{where}: {{{{<work>.kept}}}}, {{{{<work>.shown}}}} and {{{{<work>.opened}}}} are given only to the action that writes that "
                f"work's answer unread (unread = true)"]
    works = {s.id: s for s in wf.steps}
    for sid, names in want.items():
        if KEPT in names and works[sid].scratch is None:
            out.append(f"{where}: {{{{{sid}.kept}}}}: {sid} keeps no scratchpad (scratch)")
        if SHOWN in names and not works[sid].sources:
            out.append(f"{where}: {{{{{sid}.shown}}}}: {sid} is shown no documents (sources)")
        if OPENED in names and not works[sid].internet:
            out.append(f"{where}: {{{{{sid}.opened}}}}: {sid} reads nothing on the web (internet)")
    said = [w for w, on in (("comments", a.comment or a.comments), ("notices", a.notice), ("fetches", a.fetches),
                            ("goes_on", a.goes_on), ("tell_groups", a.tell_groups), ("tell_people", a.tell_people)) if on]
    if not step.through:   # (what goes into a document is never at rest: it goes into the draft alone, which is marked)
        said += [f"output {p['name']}" for p in a.output if p["type"] not in ("number", "boolean", "reference")]
    if said:
        out.append(f"{where}: {step.through.action if step.through else step.action} is given what an agent kept, was shown or opened, so it may not have {', '.join(said)}: that is written "
                   f"only into records")
    return out


def into_problems(hub, wf) -> list[str]:
    """What a step's action says it writes of the run's record (``UNREAD[action]["into"]`` for an unread step, else the ``into`` of the
    action's code), asked against what its parameters may be made of as a proposal is read, as ``through`` asks it of a document
    (``through.answer_problems``; the records themselves at the write)."""
    from . import through, web_access
    out, rt = [], hub.record_type(wf.record) if wf.record else None
    table = web_access.unread_of(hub.pack) if hub.pack else {}
    for s in wf.steps:
        spec = table.get(s.action or "") or {}
        said = spec.get("into") if s.unread else getattr((hub.pack.actions if hub.pack else {}).get(s.action or ""), "into", None)
        if not s.through and rt is not None and said:
            into = {wf.record: [n for names in said.values() for n in names if rt.field(n)]}
            out += [f"step {s.id}: {p}" for p in through.answer_problems(hub, wf, s, rt, into)]
    return out
