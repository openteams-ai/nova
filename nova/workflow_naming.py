"""Where records follow a workflow, in words, for whoever writes or approves it (#768). A record type is its fields only: the
workflow specification a space follows says which workflow its records follow there. A type may still name one (``workflow``), which
its records follow where no specification names another."""
from __future__ import annotations

import contextlib
from contextvars import ContextVar

from . import approved, schema, specifications, state_moves, workflow_says, written_for

UNNAMED = "No workflow specification names it yet."
WHERE = "Records follow it in the spaces whose workflow specification names it."
LIST = f"/records/{specifications.WORKFLOWS}"


def of(hub, wf) -> dict | None:
    """What is to be said of the workflow ``wf`` and the record type it is about, or None: that type names it and no specification
    names another, or it only runs beside the one that walks the record. ``says``: the parts of a ``specifications.reason``.
    ``listed``: whether the list of workflow specifications is where to go on. ``nameable``: no specification names it yet, and one
    may."""
    rt = hub.record_type(wf.record) if wf.record else None
    if rt is None:
        return None
    other = (rt.workflow or {}).get("id")
    stops = [s.state for s in wf.steps if s.state]
    started = bool(wf.event or wf.schedule)
    if rt.states():
        if not any(s in rt.states() for s in stops) and (other not in (None, wf.id) or started):
            return None   # it moves no record, and something else walks or starts it
    elif other != wf.id and (other or started or not stops):
        return None
    family = hub.family(rt.id)
    rows = [g for g in specifications.workflows_given(hub) if g["type"] in family]
    naming = list(dict.fromkeys(g["by"] for g in rows if g["workflow"] == wf.id))
    instead = list(dict.fromkeys(g["by"] for g in rows if g["workflow"] != wf.id))
    records = schema.mid_sentence(rt.plural)
    usual = other is not None and any(t.id == rt.id for t in workflow_says.left_by(hub, other))   # (no text of a type names it)
    named = f"which is the usual one for {records}" if usual else f"which the {rt.label} record type still names"
    if other == wf.id:
        if not instead:
            return None
        return _said([f"{rt.plural} follow it where no workflow specification names another for them: "
                      + ("it is their usual one" if usual else f"the {rt.label} record type still names it")
                      + ". Another is named for them by ", *_each(instead), "."])
    if scope := schema.scope_of(rt):
        written = hub._written_type(rt.id)
        if written is not None and wf.id in hub._scope_choices(written, {})[0]:
            return None
        return _said([f"Which workflow {records} follow is chosen by their {schema.mid_sentence(rt.field(scope[0])['label'])}: "
                      f"add this one to its choices."], listed=False)
    title = None
    if other:
        now = hub._workflow_in_force(other)
        title = now.title if now else other
    if naming:
        return _said([f"It is named for {records} by ", *_each(naming), "."]
                     + ([f" Where none names one, they follow {title}, {named}."] if other else []))
    if n := hub.db.records.count({"type": {"$in": family}, "workflow": wf.id}):   # the type named it once: they go on with it
        return _said([f"{n} {schema.mid_sentence(rt.plural if n != 1 else rt.label)} made with it follow{'s' if n == 1 else ''} it; "
                      f"new ones follow " + (f"the {other} workflow." if other else "no workflow.")])
    if specifications.WORKFLOWS in specifications.KINDS and hub.record_type(specifications.WORKFLOWS) is not None \
            and set(family) & set(hub.kept_in_spaces()):
        return _said([f"{UNNAMED} {WHERE}"]
                     + ([f" Elsewhere {records} follow {title}, {named}."] if other else []), nameable=True)
    return _said([f"{rt.plural} are kept in no space, so no workflow specification can name it."]
                 + ([f" They follow {title}, " + (f"{named}." if usual else "which their record type names.")] if other else []), listed=False)


def _each(refs: list[str]) -> list:
    return [x for ref in refs for x in (" and ", specifications.Of(ref))][1:]


def _said(says: list, listed: bool = True, nameable: bool = False) -> dict:
    return {"says": says, "listed": listed, "nameable": nameable}


# ------------------------------------------------------------------ proposing the workflow and naming it, as one change
# While this is set, the specification's next version is being approved with the workflow it names.
_APPROVING: ContextVar[str] = ContextVar("nova_specification_approved_with_a_workflow", default="")
# While this is set, the specification is sent for review as a part of a change whose approvers are told of the whole.
_SENDING: ContextVar[str] = ContextVar("nova_specification_sent_with_a_workflow", default="")


@contextlib.contextmanager
def _waits_with(ref: str):
    token = _SENDING.set(ref)
    try:
        yield
    finally:
        _SENDING.reset(token)


def told_with_the_whole(ref: str) -> bool:
    """Whether those who approve are told of ``ref`` in the notice of the whole change it is being sent with, and of it alone."""
    return _SENDING.get() == ref


def offer(hub, member: dict, wf) -> tuple[list[dict], list[str], list[str]]:
    """The workflow specifications in force in whose next version ``member`` may name ``wf`` for its record type, each ``{ref, name}``
    (those spaces use first, Standard first of them), those left out because records there follow another workflow, which only
    the specification's own page asks about, and why no specification can name it for that type as the two are."""
    said = of(hub, wf)
    tid = wf.record
    if not said or not said["nameable"] or tid not in hub.kept_in_spaces():
        return [], [], []
    from .catalog import lifecycle_fit   # (which imports this)
    written = hub._written_type(tid)
    if unfit := hub._unlike(written, wf) or lifecycle_fit(written, wf):
        return [], [], unfit
    out, asked = [], []
    for ref in specifications.in_force_of(hub, specifications.WORKFLOWS):
        rec, now = hub.records.read(*ref.split("/", 1)), specifications.says(hub, ref)
        records = written_for.linked(now)
        if written_for.unlisted(hub, written_for.said(hub, records) or {})(tid) if records else False:
            continue
        if not (hub.may(member, "view", ref) and hub.may(member, "edit", ref)) or not _unchanged(rec, now):
            continue
        if state_moves.would_ask(hub, ref, tid, wf.id):
            asked.append(ref)
            continue
        used = bool(specifications.spaces_using(hub, ref))
        out.append((not used, ref != f"{specifications.WORKFLOWS}/{specifications.STANDARD}", str(now.get("name")).casefold(), ref,
                    str(now.get("name"))))
    return [{"ref": ref, "name": name} for *_, ref, name in sorted(out)], asked, []


def _unchanged(rec: dict, now: dict) -> bool:
    """Whether the record holds no change that waits or is being written: it is in force, or a draft that says what is in force."""
    said = lambda x: (x.get("name"), x.get("about") or None, specifications.lists(specifications.WORKFLOWS, x))   # noqa: E731
    return rec.get(approved.STATUS) == approved.IN_FORCE or rec.get(approved.STATUS) == approved.DRAFT and said(rec) == said(now)


def write(hub, actor: dict, ref: str, versions: list[dict]) -> None:
    """Write the next version of the specification ``ref``, as ``actor``, with a line for the one workflow among ``versions`` (those
    just proposed together), send it for approval, and keep on that workflow's version what goes with it. Refused as any part would be.
    Inside the transaction that proposes them."""
    from . import specification_set
    from .hub import Invalid
    flows = [v for v in versions if v["kind"] == "workflow"]
    if len(flows) != 1:
        raise Invalid("a workflow specification is named with one workflow")
    table, col = hub.KINDS["workflow"]
    key = {col: flows[0]["id"], "version": flows[0]["version"]}
    row = hub.db[table].find_one(key)
    wf = hub._parsed_workflow(row["source"])
    if ref not in [x["ref"] for x in offer(hub, actor, wf)[0]]:
        raise Invalid("that workflow specification cannot be changed with this workflow now: see its own page")
    new = {wf.id: row["source"]} if hub._active_workflow(wf.id) is None else {}
    with specifications.proposing(new):
        rec = hub.read_record(actor, ref, raw=True)
        if rec.get(approved.STATUS) == approved.IN_FORCE:
            hub.move_record(actor, ref, approved.DRAFT)
        lines = [r for r in rec.get("workflows") or [] if r.get("type") != wf.record]
        hub.update_record(actor, ref, {"workflows": [*lines, {"type": wf.record, "workflow": wf.id}],
                                       "moves": [r for r in rec.get("moves") or [] if r.get("type") != wf.record]})
        with _waits_with(ref):
            hub.move_record(actor, ref, approved.REVIEW)
    if _waiting_move(hub, ref) is None:
        raise Invalid("Setup’s workflow has more steps before a specification is approved: propose the workflow on its own, "
                      "then change the specification on its page")
    hub.db[table].update(key, {"$set": {"named_in": {"ref": ref, "type": wf.record, "workflow": wf.id,
                                                     "content": specification_set.content(hub, ref)}}})


def _waiting_move(hub, ref: str) -> dict | None:
    from . import specification_set   # (which imports the hub, which imports this)
    return specification_set._power_move(hub, ref)


def moved_on(hub, named: dict) -> str:
    """Why the specification proposed with a workflow is not approved with it as it stands, or ""."""
    from . import specification_set
    if specification_set.content(hub, named["ref"]) == named["content"] and _waiting_move(hub, named["ref"]):
        return ""
    return (f"{schema.sentence(specifications.called(hub, named['ref']))} changed since it was proposed, so none of it is approved: "
            f"decline it and propose it again")


@contextlib.contextmanager
def _approving(ref: str):
    token = _APPROVING.set(ref)
    try:
        yield
    finally:
        _APPROVING.reset(token)


def approve(hub, actor: dict, named: dict, row: dict) -> None:
    """Sign the specification into force, as its own page would: every check of that move is asked."""
    ref = named["ref"]
    hub._request_forgets()
    t, comment = _waiting_move(hub, ref), row.get("_comment") or ""
    with _approving(ref):
        hub._move_record(actor, ref, approved.IN_FORCE, None,
                         {"meaning": t["sign"], "comment": comment, "seen": hub._record_digest(hub.records.read(*ref.split("/", 1)))},
                         comment=comment if t["comment"] else None, _sole=row.get("_alone") or {})
    hub._request_forgets()


def withdraw(hub, actor: dict, named: dict, reason: str) -> None:
    """With the change declined or taken back, the specification goes back to a draft that says what is in force. One that was changed
    since is left as it is."""
    from . import specification_set
    ref = named["ref"]
    if specification_set.content(hub, ref) != named["content"] or not _waiting_move(hub, ref):
        return
    # Nova's own write, not a move of theirs: whoever may decline the workflow needs no right to write the specification
    tid, _, rid = ref.partition("/")
    said, rec = specifications.says(hub, ref), hub.records.read(tid, rid)
    was = specifications.lists(specifications.WORKFLOWS, said)
    now = {**{k: v for k, v in rec.items() if k not in was}, **{k: said[k] for k in was if k in said}, approved.STATUS: approved.DRAFT}
    why = reason or "Declined with the change it was proposed with"
    now = hub.records.update(tid, rid, now)
    hub._write_version(hub.record_type(tid), now, approved.HUB, None, comment=why)
    seq = hub.track.append(approved.HUB, "record.updated", ref, data={"changed": sorted(was), approved.PUT: hub._record_digest(now)})
    hub.track.append(approved.HUB, "record.transitioned", ref, cause=seq, data={"from": approved.REVIEW, "to": approved.DRAFT, "comment": why})
    hub._settle_approval(f"record:{ref}")
    hub._request_forgets()


def pending(hub, ref: str) -> dict | None:
    """The workflow's version that waits with a line of the specification ``ref``, as ``named_in`` and its ``together``, while the
    specification still has that line; else None."""
    if ref.partition("/")[0] != specifications.WORKFLOWS:
        return None
    row = hub.db.workflow_versions.find_one({"status": "proposed", "named_in.ref": ref})
    if not row:
        return None
    named = row["named_in"]
    rec = hub.records.read(*ref.split("/", 1)) or {}
    if not any(r.get("type") == named["type"] and r.get("workflow") == named["workflow"] for r in rec.get("workflows") or []):
        return None
    return {**named, "together": row["together"]}


def alone_refusal(hub, ref: str) -> str | None:
    """Why the specification is not put into force on its own page: it was proposed with a workflow."""
    if _APPROVING.get() == ref or not (got := pending(hub, ref)):
        return None
    flow = next(r for k, r in hub.rows_together(got["together"]) if r.get("named_in"))
    return f"it was proposed together with {hub._together_name('workflow', flow)}: they are approved together"
