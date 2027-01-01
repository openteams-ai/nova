"""A type whose workflow makes the record itself from a template (its ``start.makes`` step is an action that says ``from_template``):
**Add** starts that workflow, for an empty record of it would never be filled."""

from __future__ import annotations

from . import schema, specifications
from .space_starts import stub


def _from_template(hub, wf) -> bool:
    made = wf.makes and next((s for s in wf.steps if s.id == wf.makes), None)
    return bool(made) and any(p.get("from_template") for p in hub.pack.action_param_specs(made.action)[0] or ())


def for_new(hub, member: dict, rt, rec: dict | None) -> tuple:
    """``(workflow, sure)`` for a new record of ``rt`` kept as ``rec`` says (None, or no owner in it: not said yet). ``workflow``: the
    one that makes it from a template, or None. ``sure``: that is the workflow of every place it could be, as far as ``member`` may open
    them; when it is not, some make it from a template and others do not."""
    flows = {wf.id: wf for w in hub.workflows() if (wf := w["workflow"]).record and rt.is_a(wf.record) and _from_template(hub, wf)}
    if not flows:
        return None, True
    usual = hub.record_workflow(rt)
    if rec is not None and rt.owner and schema.first(rec, rt.owner["path"]):
        kept = [rec]
    else:
        spaces = [f"{s['resourceType']}/{s['id']}" for t in hub.space_types() if rt.owner and any(hub.is_a(t, x) for x in rt.owner["target"])
                  for s in hub.records.search(t, limit=None)]
        kept = [stub(rt, ref) for ref in spaces if not hub.kept_from(member, ref)]
    ids = {specifications.workflow_of(hub, rt, at) or usual for at in kept} or {usual}
    found = next((flows[i] for i in sorted(filter(None, ids)) if i in flows), None)
    return found, len(ids) == 1 or found is None
