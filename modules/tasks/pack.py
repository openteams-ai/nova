"""Tasks: whoever has a task that is past its due date is told, once for each due date (the workflow tasks-overdue)."""

from __future__ import annotations

from nova import notices


def act_tell_overdue(engine, run, step, params, actor):
    """tasks.tell-overdue: the run's task was due before today and is not over: whoever has it is told, with its number and the date and
    nothing of what it says, and the date is kept on it, so the next morning tells nobody of it again. When they can no longer be
    told or open it, whoever the organization names for late work is (``Engine.alert``). Nobody who follows the task is told of
    the date kept: nothing they would read has changed."""
    hub, ref = engine.hub, str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None:
        raise ValueError(f"tasks.tell-overdue: there is no task {ref}")
    due = str(rec.get("due") or "")
    if hub.finished([rec]) or not due or rec.get("overdue_told") == due:   # (the clock that started it read the date)
        return {"told": False, "summary": "Nothing to say: it is finished, has no due date, or they were told."}
    who = (rec.get("meta") or {}).get("assignee")
    opens = bool(who and hub.db.members.get(who)) and hub.following.may_read(hub.member(who), ref)
    engine.alert(run, step, [notices.key(ref), f" was due on {due}"], assignee=who if opens else None, about=ref, priority="urgent")
    hub.update_record(actor, ref, {"overdue_told": due}, run_id=run["id"], tell=False)
    return {"told": True, "summary": f"It was due on {due}: whoever has it was told."}


ACTIONS = {"tasks.tell-overdue": act_tell_overdue}
ACTION_PARAMS = {"tasks.tell-overdue": []}   # reads no parameter: the run's record is the task
