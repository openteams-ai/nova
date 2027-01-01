"""An organization's own version of a module's action, which stands in for the module's (#769).

The module says what the action is given and what it gives back: an action in ``actions/<name>.json`` in that file, one in its
``pack.py`` in the tables ``ACTION_PARAMS`` and ``ACTION_OUTPUT``. A version takes each of those parameters and gives back each of
those outputs, under the same name and of the same type; it may give more. Everything else of it is an own action's: what it reads,
asks for and writes is what its definition names, which is what its approver signs."""

from __future__ import annotations

import json
import types

from . import actions as actionsmod, decimals, schema
from .db import utcnow

UNSAID = "{name} does not say what {what} this action {does}, so no version of yours can stand in for it yet"


def of_module(hub, aid: str):
    """``(the part that brought it, its parameters, its outputs, what it gives)`` of the action ``aid`` that a module or a connector
    brought; None for any other. Either list is None where the part does not say it."""
    if "." not in aid or not hub.pack:
        return None
    for part in (*hub.pack.modules, *hub.pack.connectors):
        if aid in part.action_sources:
            a = actionsmod.parse(part.action_sources[aid])
            return part, a.params, a.output, a.gives
        if aid in part.actions:
            return part, hub.pack.action_params.get(aid), hub.pack.action_outputs.get(aid), ""
    return None


def cannot(hub, aid: str) -> str | None:
    """Why no version of a module's action can stand in for it, whatever it says, or None."""
    if (got := of_module(hub, aid)) is None:
        return None
    part, params, output, _ = got
    name = str(part.organization.get("name") or part.id)
    from .web_access import unread_of
    if aid in unread_of(hub.pack) or getattr(hub.pack.actions.get(aid), "into", None):
        return ("It writes an agent's words before anybody has read them, through checks of Nova's that an action of your own "
                "does not have, so no version of yours can stand in for it yet")
    if params is None:
        return UNSAID.format(name=name, what="parameters", does="takes")
    if output is None:
        return UNSAID.format(name=name, what="outputs", does="gives")
    return None


def problems(hub, a) -> list[str]:
    """Why the action ``a`` cannot stand in for the module's action of its id; [] for one no module brought."""
    if (got := of_module(hub, a.id)) is None:
        return []
    if why := cannot(hub, a.id):
        return [why]
    _, params, output, gives = got
    out = []
    for key, verb, mine, theirs in (("params", "is given", a.params, params), ("output", "gives back", a.output, output)):
        have = {f["name"]: f for f in mine}
        for f in theirs:
            kind = f.get("type", "string")
            if (own := have.get(f["name"])) is None or own["type"] != kind:
                out.append(f"{key}: the module's action {verb} {f['name']} ({schema.field_type_words({**f, 'type': kind})}): "
                           f"{'take' if key == 'params' else 'give'} it too, under that name and as that kind")
    if a.gives != gives:
        out.append("gives: the module's action " + ("gives a list, so yours does too" if gives else "gives no list, so yours does not"))
    return out


def uses(hub, key: str):
    """``[(workflow, step, on cancel)]`` of the workflows in force that name the action ``key``."""
    out = []
    for w in hub.workflows():
        wf = w["workflow"]
        out += [(wf, s, cancel) for steps, cancel in ((wf.steps, False), (wf.on_cancel, True)) for s in steps
                if key in (s.action, s.through.action if s.through else None)]
    return out


def barred(step, cancel: bool) -> str | None:
    """Why no version of a module's action can be run as this step runs it (what ``Hub._own_action_problems`` refuses), or None."""
    if cancel:
        return "runs it when the work is cancelled"
    if step.for_each:
        return "runs it once for each item of a list"
    if step.refuses:
        return "lets it refuse the answer being given"
    return "runs it to keep each answer as it is handed in" if step.answers else None


def may_try(hub, member: dict) -> bool:
    """Trying a version runs code nobody has approved, so it is a policy owner's, who could approve it; and a person's."""
    return member.get("kind") == "person" and member.get("status") == "active" and hub.is_policy_owner(member)


def try_on(hub, member: dict, source: str, record: str, params: dict) -> dict:
    """Run the text of an action on a record and say what it would write. Nothing is written: the code is given what ``member`` may
    read, may only read while it runs (``asks.SHOWING``), as the first step that names the action would let it, and what it answers is
    checked and not applied. ``{"ref", "set", "create", "comment", "notice", "output", "missing", "log"}``."""
    from . import asks as asksmod
    from .hub import Denied, Invalid, NotFound
    if not may_try(hub, member):
        raise Denied("trying code that nobody has approved yet is for a policy owner")
    a = hub.check_action(source)
    said = str(record or "").strip()
    held = hub.records.by_key(said)
    ref = hub.resolve_ref(f"{held['resourceType']}/{held['id']}" if held else said) if said else None
    try:
        rec = hub.read_record(member, ref) if ref else None
    except (NotFound, Denied):
        rec = None
    if rec is None or not hub.is_a(ref.split("/", 1)[0], a.record):
        raise Invalid(f"name a {schema.mid_sentence(hub.record_type(a.record).label)} you may open, by its key or as Type/id")
    try:
        checked = actionsmod.coerce(a.params, params)
    except actionsmod.FieldError as exc:
        raise Invalid("the parameters have problems", exc.problems) from None
    step = next((s for _, s, cancel in uses(hub, a.key) if not barred(s, cancel)), None) \
        or types.SimpleNamespace(id="try", title="Try", reads=[], writes=[], as_workflow=False, params={})
    block = actionsmod.OwnBlock(a, 0)
    block.files = actionsmod.MAX_FILES_BYTES if any(a.file_fields(hub)) else 0
    block.read, block.quoted, block.given, block.given_limits, block.limits, block.given_under = {}, {}, [], set(), set(), {}
    block.follows, block.beyond = hub.reach(None).follows(ref), False
    block.asks = asksmod.Asks(hub, block, step, ref, member, None)
    block.asks.trying = True
    given = actionsmod.sandbox_input(hub, a, ref, rec, checked, hub.engine.now().date().isoformat(), utcnow())
    got = actionsmod.run_sandboxed(block.code, given, answer=block.asks, files=block.files)
    try:
        writes = actionsmod.check_writes(hub, a, got.get("output"))
    except ValueError as exc:
        raise Invalid(str(exc)) from None
    theirs = of_module(hub, a.id)
    return {"ref": ref, **{k: writes[k] for k in ("set", "create", "comment", "notice", "output")}, "log": str(got.get("log") or ""),
            "missing": [f["name"] for f in (theirs[2] if theirs else ()) if writes["output"].get(f["name"]) is None]}


def in_words(done: dict) -> list[tuple[str, str]]:
    """What a try found it would do, as ``(what, words)``."""
    say = lambda v: json.dumps(v, default=decimals.jsonable, ensure_ascii=False)   # noqa: E731
    return [(what, say(done[key])) for key, what in (("set", "It would set"), ("create", "It would make"), ("comment", "It would comment"),
                                                    ("notice", "It would tell whoever has it"), ("output", "It gives back")) if done[key]]
