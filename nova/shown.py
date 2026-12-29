"""A screen an automation shows (``screen.show``, issue #592): after something happened to a record, someone is asked to fill in one
of its screens, by the name the record has it under.

- **It opens at once for the person whose act set it off,** when they are there: the act came from a page of theirs
  (``Engine.someone_there``), and they may fill the screen in. When one act sets off several, one opens; the others wait in Your work.
- **Else it is one named person's work,** in Your work, and opens from there: whoever the automation says (``to``), else who has the
  record, else whoever set it off, else someone of the escalation group. The first of them who may fill it in, never a group.
- **It holds nothing up.** It is work of its own, a run of the hub's workflow ``show-screen`` (version 0: written here, never stored),
  and the record goes on without it. Closed, it stays in their work, with what was typed (``keep``), until it is filled in, or until
  the work on the record is finished.
- **It gives no access.** What is typed is that person's own edit of the record: nobody is asked who may not edit it, a field they may not
  change isn't on it, and a record that is closed to editing stays closed (a way out that ends in such a state asks its screen itself).
"""

from __future__ import annotations

import functools
import json

from . import schema, visibility, workflows
from .store import utcnow

SCREEN_WORKFLOW = "show-screen"
STEP = "fill"
KEPT = "typed_aside"   # on its item: what its person typed when they closed it, for them alone (``kept``)
SCREEN_SOURCE = json.dumps({
    "id": SCREEN_WORKFLOW, "title": "A screen to fill in", "summary": "An automation asked someone to fill in a screen of a record.",
    "record": "Record", "start": {"to": "screen-to-fill-in"},   # (states of its own, which no record's field has: it moves nothing)
    "state": [{"id": "screen-to-fill-in", "label": "To fill in",
               "work": [{"id": STEP, "title": "Fill it in", "kind": "task", "screen": "shown"}]},   # (which one, each run says: ``said``)
              {"id": "screen-filled-in", "label": "Filled in", "tone": "done", "terminal": True}],
    "edge": [{"id": "save", "label": "Save", "from": "screen-to-fill-in", "to": "screen-filled-in"}]})


def workflow():
    """The hub's workflow of a shown screen, read. No group takes its way out: it is the work of whoever is asked, and of nobody else."""
    wf = workflows.parse(SCREEN_SOURCE)
    wf.step(STEP).exits = []
    return wf


def is_shown(run: dict | None) -> bool:
    """Whether a run is a screen an automation showed."""
    return bool(run) and run.get("version") == 0 and run.get("workflow_id") == SCREEN_WORKFLOW


def said(run: dict) -> dict:
    """What the automation said of it: ``screen`` (its name on the record) and ``say`` (what it is for); and ``opens``, when it opened for
    whoever set it off."""
    return (run.get("ctx") or {}).get("input") or {}


def why_not(hub, member: dict, ref: str, name: str) -> str | None:
    """Why ``member`` would not fill in the screen ``name`` of the record, in words, or None: they may not edit it now, or nothing on
    the screen is theirs to change."""
    rec = hub.records.read(*ref.split("/", 1))
    rt = hub.record_type(ref.split("/", 1)[0]) if rec else None
    if rt is None:
        return "the record is gone"
    rt = hub.type_for(rt, rec)
    what = schema.mid_sentence(rt.label)
    if hub.deleted_mark(rec) is not None:
        return f"the {what} is deleted"
    if member.get("status") != "active" or not hub.may_read(member, rt.id) or hub.kept_from(member, ref, reaching=True) or not hub.may_write(member, rt.id):
        return f"{member.get('name') or 'they'} may not edit this {what}"
    st = rt.state_of(rec) if rt.lifecycle else None
    if st is not None and st in (rt.lifecycle.get("locked") or []):
        return f"the {what} is not edited while it is {schema.mid_sentence(rt.state_label(st))}"
    if hub.package_lock(rec, rt) is not None:
        return f"the {what} is not edited while its package holds it"
    if why := hub.edit_by_refusal(member, rt, ref, rec):
        return why
    sc = hub.screen_for(rt, name, rec)
    if sc is None:
        return f"the {what} has no screen {name!r}"
    may = {f["name"] for f in schema.form_fields(rt)}
    if not any(n in may and visibility.may_field(hub, member, f := rt.field(n)) and visibility.may_field(hub, member, f, write=True)
               and not hub.change_by_refusal(member, rt, f, rec) for n in sc.fields):
        return f"nothing on this screen is {member.get('name') or 'theirs'}'s to change"
    return None


def run_refusal(hub, member: dict, run: dict) -> str | None:
    """``why_not``, of what a run asks."""
    return why_not(hub, member, str(run.get("record") or ""), str(said(run).get("screen") or ""))


def step_problems(hub, wf) -> list[str]:
    """Why the screens a workflow's automations show cannot be: each type it can be on has a screen of the name, with something on it
    a person changes by an edit; the record is open to editing where the way out leads; and whoever it names is a person here."""
    out: list[str] = []
    for s in [*wf.steps, *wf.on_cancel]:
        if s.action != "screen.show":
            continue
        where, name, to = f"step {s.id}: screen.show", str((s.params or {}).get("screen") or "").strip(), (s.params or {}).get("to")
        if not name:
            out.append(f"{where}: screen says which: the name the record has it under")
        if isinstance(to, str) and to.strip() and "{{" not in to:
            m = hub.db.members.get(to.strip().removeprefix("member:"))
            if not m or m.get("kind") != "person":
                out.append(f"{where}: to names {to!r}, and this organization has no such person")
        if not wf.record and not (s.params or {}).get("ref"):
            out.append(f"{where}: ref says whose screen: the workflow is about no record")
        if not name or "{{" in name or (s.params or {}).get("ref"):
            continue   # (read when it runs: which record it is, or which screen, isn't known before)
        lands = next((e["to"] for e in (wf.shape or {}).get("edges") or [] if e["id"] == s.on_edge), None)
        for rt in hub.types_walked(wf):
            sc, label = hub.screen_for(rt, name), schema.mid_sentence(rt.label)
            if sc is None:
                out.append(f"{where}: screen: {rt.label} has no screen {name!r}" + (f" (it has {', '.join(rt.screen_names)})" if rt.screen_names else ""))
            elif not {f["name"] for f in schema.form_fields(rt)} & set(sc.fields):
                out.append(f"{where}: screen: nothing on it is a person's to change on {rt.label} by an edit")
            elif lands and lands in ((rt.lifecycle or {}).get("locked") or ()):
                out.append(f"{where}: {schema.a_an(label)} is not edited while it is {schema.mid_sentence(rt.state_label(lands))}, where this "
                           f"way out leads: ask the screen on the way out itself (its screen)")
    return out


def keep(hub, member: dict, item_id: str, typed: dict) -> None:
    """What ``member`` typed on a shown screen as they closed it, as the form sent it: kept on the work, for them alone, until they save
    it, or close it with nothing typed. It is not the record's yet, so nothing checks it and the track says nothing."""
    from .hub import Denied, Invalid
    item = hub.engine.item(item_id)
    if not is_shown(hub.engine.run(item["run_id"])):
        raise Invalid("only a screen that was asked for keeps what was typed when it is closed")
    ok, why = hub.engine.eligibility(member, item)
    if not ok:
        raise Denied(why)
    hub.db.items.set(item_id, {KEPT: {"by": member["id"], "typed": typed} if typed else None})


def kept(hub, member: dict, item_id: str) -> dict:
    """What ``member`` typed and has not saved (``keep``)."""
    got = (hub.db.items.get(item_id) or {}).get(KEPT) or {}
    return got.get("typed") or {} if got.get("by") == member.get("id") else {}


def _who(engine, run, step, params: dict, ref: str, name: str) -> tuple[dict | None, bool]:
    """Who fills it in, and whether they are there now: the first who may."""
    hub = engine.hub
    there = engine.there()
    after = [str(schema.ref_text(params.get("to")) or params.get("to") or "").split("/")[-1].removeprefix("member:"),
             hub.assignee_of(hub.records.read(*ref.split("/", 1))), engine.set_off_by(run, step)]
    after += engine._staffed(hub.organization.get("escalation_role"))
    for mid in dict.fromkeys(m for m in [there, *after] if m):
        m = hub.db.members.get(mid)
        if m and m.get("status") == "active" and m.get("kind") == "person" and why_not(hub, hub.member(mid), ref, name) is None:
            return hub.member(mid), mid == there
    return None, False


def show(engine, run: dict, step, params: dict, actor: dict) -> dict:
    """The action ``screen.show``: ``screen`` (its name on the record), ``to`` (who fills it in when whoever set it off isn't there),
    ``ref`` (the record; this run's when not given), ``say`` (what it is for). When the record's own way out carries it, it is asked once the
    record has moved, as it is then."""
    ref = schema.record_named(params.get("ref"), "screen.show", "ref") if params.get("ref") else str(run.get("record") or "")
    name = str(params.get("screen") or "").strip()
    ask = functools.partial(_ask, engine, run, step, params, actor, ref, name)
    if not engine.after_advancing(ref, ask):
        ask()
    return {"screen": name}


def _ask(engine, run: dict, step, params: dict, actor: dict, ref: str, name: str) -> None:
    """The screen is asked of one person (``_who``). Asked again of the same person while it is still open, it is the same work. With nobody
    who may fill it in, whoever looks after late work is told, and nothing is held up."""
    from .engine import _new_id, _run_doc
    hub = engine.hub
    cause = (run["steps"].get(step.id) or {}).get("cause") or run.get("root_event")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    sc = hub.screen_for(hub.type_for(hub.record_type(ref.split("/", 1)[0]), rec), name, rec) if rec else None
    who, there = _who(engine, run, step, params, ref, name) if sc else (None, False)
    if who is None:
        why = "nobody was found who may fill it in" if sc else f"the record has no screen {name!r}" if rec else "there is no such record"
        engine.alert(run, step, f"The screen “{(sc.title if sc else '') or name}” was not shown: {why}", cause=cause,
                     role=hub.organization.get("escalation_role"), about=ref or None)
        return
    for row in hub.db.runs.find({"workflow_id": SCREEN_WORKFLOW, "version": 0, "record": ref, "status": "running"}):
        item = hub.db.items.get(row.get("item") or "")
        if item and item["status"] in ("open", "claimed") and item.get("assignee") == who["id"] and said(row).get("screen") == name:
            if there:
                engine.opens_for_them(item["_id"])
            return
    title = f"Fill in {sc.title or schema.mid_sentence(name.replace('-', ' '))}"
    wf, run_id, subject = hub.workflow(SCREEN_WORKFLOW, 0)[0], _new_id("run"), hub.subject_of(rec)
    hub.db.runs.insert(_run_doc(
        id=run_id, n=hub.db.next_seq("runs"), workflow_id=SCREEN_WORKFLOW, version=0, title=title, record=ref, subject=subject,
        started_by=actor["id"], steps={s.id: {"state": "pending"} for s in wf.steps}, picks={f"{SCREEN_WORKFLOW}/{STEP}": who["id"]},
        ctx={"run": {"id": run_id, "record": ref, "subject": subject, "started_by": actor["id"], "workflow": SCREEN_WORKFLOW,
                     "parent": run["id"], "now": utcnow(), "today": engine.now().date().isoformat()},
             "input": {"screen": name, "say": str(params.get("say") or "").strip()[:500], **({"opens": True} if there else {})}}))
    seq = hub.track.append(actor, "screen.shown", ref, run_id=run_id, cause=cause, data={"screen": name, "to": who["id"], "opens": there})
    iid = engine._run_item(run_id, wf, title, seq)
    hub.db.runs.set(run_id, {"root_event": seq, "item": iid})
    engine.advance(run_id, seq)
    hub.db.items.set(iid, {"title": title, "step_title": title})   # which screen, not only that there is one
    if there:
        engine.opens_for_them(iid)


def finished(engine, refs: list[str], actor: dict, cause: int | None, why: str) -> None:
    """These records are finished and closed to editing, or deleted: what was still to fill in on them is not asked any more."""
    hub = engine.hub
    for row in hub.db.runs.find({"workflow_id": SCREEN_WORKFLOW, "version": 0, "record": {"$in": refs}, "status": "running"}):
        hub.db.runs.set(row["_id"], {"status": "cancelled", "updated_at": utcnow()})
        hub.db.items.update({"run_id": row["_id"], "status": {"$in": ["open", "claimed"]}},
                            {"$set": {"status": "cancelled", KEPT: None, "updated_at": utcnow()}}, many=True)
        hub.track.append(actor, "run.cancelled", row["record"], run_id=row["_id"], cause=cause, data={"reason": why})
