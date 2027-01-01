"""An organization's own version of a module's action, which stands in for the module's (#769).

The module says what the action is given and what it gives back: an action in ``actions/<name>.json`` in that file, one in its
``pack.py`` in the tables ``ACTION_PARAMS`` and ``ACTION_OUTPUT``. A version takes each of those parameters and gives back each of
those outputs, under the same name and of the same type; it may give more. Everything else of it is an own action's: what it reads,
asks for and writes is what its definition names, which is what its approver signs."""

from __future__ import annotations

import hashlib
import json
import re
import types

from . import actions as actionsmod, decimals, provided, schema
from .fields import TYPES
from .db import utcnow
from .store import DESC

UNSAID = "{name} does not say what {what} this action {does}, so no version of yours can stand in for it yet"


def _signature(part, aid: str, params: dict, outputs: dict):
    """``(its parameters, its outputs, what it gives, the file field it stands for where agents are concerned)`` as ``part`` says the action
    ``aid``, or None where it has none."""
    if name := provided.name_of(aid):   # a version of a data provider takes and gives what every action that shows a step does
        return ([], [], "", "") if says(part, aid, params, outputs) else None
    if aid in part.action_sources:
        a = actionsmod.parse(part.action_sources[aid])
        return a.params, a.output, a.gives, a.agent_reads
    return (params.get(aid), outputs.get(aid), "", "") if says(part, aid, params, outputs) else None


def of_module(hub, aid: str):
    """``(the part that brought it, its parameters, its outputs, what it gives, the file it stands for)`` of the action ``aid`` that a module or a connector
    brought; None for any other. Either list is None where the part does not say it."""
    if "." not in aid or not hub.pack:
        return None
    if name := provided.name_of(aid):
        return (part, [], [], "") if (part := provided.part_of(hub, name)) else None
    for part in (*hub.pack.modules, *hub.pack.connectors):
        if brings(part, aid) and (said := _signature(part, aid, hub.pack.action_params, hub.pack.action_outputs)):
            return (part, *said)
    return None


def cannot(hub, aid: str) -> str | None:
    """Why no version of a module's action can stand in for it, whatever it says, or None."""
    if (got := of_module(hub, aid)) is None:
        return None
    if name := provided.name_of(aid):
        return provided.cannot(hub, name)
    part, params, output, *_ = got
    name = str(part.organization.get("name") or part.id)
    from .web_access import unread_of
    if aid in unread_of(hub.pack) or getattr(hub.pack.actions.get(aid), "into", None):
        return ("It writes an agent's words before anybody has read them, through checks of Nova's that an action of your own "
                "does not have, so no version of yours can stand in for it yet")
    if params is None:
        return UNSAID.format(name=name, what="parameters", does="takes")
    if output is None:
        return UNSAID.format(name=name, what="outputs", does="gives")
    if odd := [o["name"] for o in output if o.get("type", "string") not in TYPES | {"table"}]:
        return (f"It gives back {', '.join(odd)} as a nest of values, which an action of your own cannot give, so no version of yours "
                f"can stand in for it yet")
    return None


def problems(hub, a) -> list[str]:
    """Why the action ``a`` cannot stand in for the module's action of its id; [] for one no module brought."""
    if (got := of_module(hub, a.id)) is None:
        return []
    if name := provided.name_of(a.id):
        return provided.problems(hub, name, a)
    if a.provider_gives:
        return ["provider_gives: of a version of a module's provider only"]
    if why := cannot(hub, a.id):
        return [why]
    return _differences(hub, a, *got[1:])


def _differences(hub, a, params, output, gives, stands_for) -> list[str]:
    """Where the action ``a`` does not take or give what a module says its own does; a list the module does not say is not compared."""
    out = []
    for key, verb, mine, theirs in (("params", "is given", a.params, params), ("output", "gives back", a.output, output)):
        have = {f["name"]: f for f in mine}
        for f in theirs or ():
            kind = f.get("type", "string")
            if (own := have.get(f["name"])) is None or own["type"] != kind:
                out.append(f"{key}: the module's action {verb} {f['name']} ({schema.field_type_words({**f, 'type': kind})}): "
                           f"{'take' if key == 'params' else 'give'} it too, under that name and as that kind")
    if a.gives != gives:
        out.append("gives: the module's action " + ("gives a list, so yours does too" if gives else "gives no list, so yours does not"))
    if a.agent_reads != stands_for:
        rt = hub.record_type(a.record)
        f = rt.field(stands_for) if rt is not None and stands_for else None
        out.append(f"agent_reads: the module's action now stands for the file {f['label'] if f else stands_for} where agents are concerned: "
                   f"until yours does, agents get that file whole" if stands_for else
                   "agent_reads: the module's action stands for no file, so yours does not")
    return out


def uses(hub, key: str):
    """``[(workflow, step, on cancel)]`` of the workflows in force that name the action ``key``, or the provider it is a version of."""
    if name := provided.name_of(key):
        return [(wf, s, False) for wf, s in provided.uses(hub, name)]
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


def record_of(hub, member: dict, said: str, types: list[str]) -> tuple[str, dict]:
    """``(ref, record as they read it)`` of the record ``said`` names (its key, or Type/id): one of ``types`` that ``member`` may open, else it is
    refused in the same words whether there is none or it is not theirs."""
    from .hub import Denied, Invalid, NotFound
    said = str(said or "").strip()
    held = hub.records.by_key(said)
    ref = hub.resolve_ref(f"{held['resourceType']}/{held['id']}" if held else said) if said else None
    try:
        rec = hub.read_record(member, ref) if ref else None
    except (NotFound, Denied):
        rec = None
    if rec is None or not any(hub.is_a(ref.split("/", 1)[0], t) for t in types):
        named = " or ".join(schema.mid_sentence(rt.label) for t in types if (rt := hub.record_type(t))) or "record"
        raise Invalid(f"name a {named} you may open, by its key or as Type/id")
    return ref, rec


def try_on(hub, member: dict, source: str, record: str, params: dict) -> dict:
    """Run the text of an action on a record and say what it would write. Nothing is written: the code is given what ``member`` may
    read, may only read while it runs (``asks.SHOWING``), as the first step that names the action would let it, and what it answers is
    checked and not applied. ``{"ref", "set", "create", "comment", "notice", "output", "missing", "log"}``; of a version of a data
    provider, ``output`` is what a step would be given."""
    from . import asks as asksmod
    from .hub import Denied, Invalid
    if not may_try(hub, member):
        raise Denied("trying code that nobody has approved yet is for a policy owner")
    a = hub.check_action(source)
    if name := provided.name_of(a.id):
        return _try_shown(hub, member, a, name, record)
    ref, rec = record_of(hub, member, record, [a.record])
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


def _try_shown(hub, member: dict, a, name: str, record: str) -> dict:
    """:func:`try_on` for a version of a data provider: worked out as for the first step that names it, about the record of the run,
    as ``member`` would be given it."""
    from . import asks as asksmod, context_actions
    from .hub import Invalid
    wf, step = next(((w, s) for w, s in provided.uses(hub, name) if not provided.barred(hub, s, name)), (None, None))
    types_of = [wf.record] if wf is not None and wf.record else [a.record]
    ref, _ = record_of(hub, member, record, types_of)
    answer = context_actions.worked_out(hub.engine, a, 0, ref, member, asksmod.Shows, step=step.id if step else "try")[0]
    try:
        shown = context_actions.held(answer)
    except ValueError:
        raise Invalid('it did not return "sections" as a step is shown them') from None
    return {"ref": ref, "set": {}, "create": [], "comment": None, "notice": None, "output": shown, "log": "", "missing": []}


def in_words(done: dict) -> list[tuple[str, str]]:
    """What a try found it would do, as ``(what, words)``."""
    say = lambda v: json.dumps(v, default=decimals.jsonable, ensure_ascii=False)   # noqa: E731
    return [(what, say(done[key])) for key, what in (("set", "It would set"), ("create", "It would make"), ("comment", "It would comment"),
                                                    ("notice", "It would tell whoever has it"), ("output", "It gives back")) if done[key]]


# ------------------------------------------------------------------------------------------- the module moves on
def _of(mid: str) -> dict:
    """The rows of versions of what the module ``mid`` brings: its actions, ``<mid>.<name>``, and its providers, ``provider.<mid>-<name>``."""
    return {"$or": [{"action_id": {"$regex": "^" + re.escape(mid + ".")}}, {"action_id": {"$regex": "^" + re.escape(provided.aid(mid) + "-")}}]}


def ours(hub, mid: str) -> dict:
    """The organization's versions in force of the actions and providers of the module ``mid``, by their ids."""
    return {r["action_id"]: r for r in hub.db.action_versions.find({"status": "active", "module": "", **_of(mid)})}


def brings(part, aid: str) -> bool:
    if name := provided.name_of(aid):
        return name in part.providers
    return aid in part.actions or aid in part.action_sources


def says(part, aid: str, params: dict, outputs: dict) -> bool:
    """:func:`brings` for a module whose code was read and not run: what it declares is what can be told of it."""
    return brings(part, aid) or aid in params or aid in outputs or provided.name_of(aid) in part.provider_gives


def _steps_that_fail(hub, actor: dict, a, theirs, coming: dict) -> list[str]:
    """The steps that name ``a`` with what the module's action takes or gives and ``a`` does not; where none does yet, every step
    that runs it. ``coming``: workflows not in force yet, by id, read beside those that are. Those ``actor`` may not open are counted."""
    takes, gives = {f["name"] for f in a.params}, {f["name"] for f in a.output}
    needs = [f["name"] for f in a.params if f.get("required") and f.get("default") is None]
    missing = [f["name"] for f in theirs[1] or () if f["name"] not in gives]
    found, runs = [], []
    for wf in {**{w["workflow"].id: w["workflow"] for w in hub.workflows()}, **coming}.values():
        for s in wf.steps:
            if s.action != a.key:
                continue
            why = [f"passes {n}, which yours does not take and so ignores" for n in s.params or {} if n not in takes]
            why += [f"does not pass {n}, which yours needs, so the step fails" for n in needs if n not in (s.params or {})]
            why += [f"reads {n}, which yours does not give" for n in missing
                    if re.search(rf"(?<![\w-]){re.escape(s.id)}\.{re.escape(n)}\b", wf.source)]
            (found if why else runs).append((wf, f"{wf.title}: {s.title or s.id} " + (" and ".join(why) or "runs it")))
    said = found or runs
    shut = {wf.id for wf, _ in said if hub.definition_shut(actor, "workflow", wf.id)}
    return [w for wf, w in said if wf.id not in shut] + ([f"{schema.counted(len(shut), 'workflow')} you may not open"] if shut else [])


def drift(hub, actor: dict, part, params: dict, outputs: dict, coming: dict | None = None, only: str | None = None) -> list[tuple]:
    """``[(action id, what differs, the steps)]`` of the organization's versions that no longer take or give what ``part`` (the
    module as it is, or as it is coming) says its action does."""
    out = []
    for aid in sorted(ours(hub, part.id)):
        if only not in (None, aid) or not (theirs := _signature(part, aid, params, outputs)):
            continue
        a = hub.action(aid)[0]
        if found := _moved_on(hub, actor, a, theirs, coming or {}, part):
            out.append((aid, *found))
    return out


def _moved_on(hub, actor: dict, a, theirs, coming: dict, part) -> tuple | None:
    """``(what differs, the steps)`` of the version ``a`` beside what the module says of its action, or None where nothing does."""
    if name := provided.name_of(a.id):
        differs = provided.beyond(hub, name, a, part)
        return (differs, []) if differs else None
    differs = _differences(hub, a, *theirs)
    if theirs[0] is not None:
        differs += [f"params: yours needs {f['name']}, which the module's action is no longer given" for f in a.params
                    if f.get("required") and f.get("default") is None and f["name"] not in {t["name"] for t in theirs[0]}]
    return (differs, _steps_that_fail(hub, actor, a, theirs, coming)) if differs else None


def _as_approved(hub, row: dict | None) -> bool:
    """Whether the stored text of a version is still the text the track sealed as approved."""
    from .hub import Invalid
    try:
        hub._require_sealed("action", row or {})
    except (Invalid, KeyError):
        return False
    return True


def returning(hub, mid: str) -> list[tuple[str, dict | None]]:
    """``[(action id, row)]`` of the versions that went with an action of the module ``mid`` and have not come back. The row is None
    where its stored text is no longer what was approved: it does not come back."""
    out = []
    for aid in sorted({e["subject"].partition(":")[2] for e in hub.track.trusted({"action": "action.put_aside", "data.module": mid})}):
        if aside(hub, aid):
            row = hub.db.action_versions.get(f"{aid}@{_last(hub, aid)['data']['version']}")
            out.append((aid, row if _as_approved(hub, row) else None))
    return out


def coming_back(hub, actor: dict, part, params: dict, outputs: dict, coming: dict) -> list[tuple]:
    """For the review of ``part`` as it is coming: ``[(action id, comes back, says, what differs, the steps)]`` of :func:`returning`.
    ``says``: what was read of the module tells that it has the action."""
    out = []
    for aid, row in returning(hub, part.id):
        theirs = row and _signature(part, aid, params, outputs)
        found = _moved_on(hub, actor, actionsmod.parse(row["source"]), theirs, coming, part) if theirs else None
        out.append((aid, row is not None, says(part, aid, params, outputs), *(found or ([], []))))
    return out


def not_restored(hub, aid: str) -> bool:
    """Whether a version of ``aid`` did not come back with its action because its stored text had changed."""
    return "." in aid and (_last(hub, aid) or {}).get("action") == "action.not_restored"


def _last(hub, aid: str) -> dict | None:
    return next(iter(hub.track.trusted({"subject": f"action:{aid}", "action": {"$in": ["action.put_aside", "action.restored",
                                        "action.not_restored",
                                        "action.approved"]}}, sort=[("seq", DESC)], limit=1)), None)


def aside(hub, aid: str) -> bool:
    """Whether the organization's version of ``aid`` was retired because its module no longer had the action."""
    return "." in aid and (_last(hub, aid) or {}).get("action") == "action.put_aside"


def put_aside(hub, actor: dict, mid: str, gone, why: str, root: int) -> list[str]:
    """Retire the organization's versions of the actions of ``mid`` that ``gone(id)`` says it no longer has, and close those that
    wait: a version is of the module's action, and goes with it (:func:`restore` brings it back). Returns those retired."""
    out = []
    rows = hub.db.action_versions.find({"status": {"$in": ["active", "proposed"]}, **_of(mid)})
    for row in rows:
        aid = row["action_id"]
        # (where the organization's version came first, the module's own text, put in force or waiting since, goes here too;
        # elsewhere what the module brought is retired with its other definitions)
        if not gone(aid) or row["module"] and hub._owner_of("action", aid) != "":
            continue
        if row["status"] == "proposed":
            hub._withdraw("action", actor, aid, row["version"], why)
            continue
        hub.db.action_versions.update({"_id": row["_id"]}, {"$set": {"status": "retired"}})
        hub.track.append(actor, "action.retired", f"action:{aid}", cause=root, data={"version": row["version"], "reason": why},
                         signed={"action": aid, "version": row["version"], "meaning": f"I retire the action {aid}"})
        if not row["module"]:
            hub.track.append(actor, "action.put_aside", f"action:{aid}", cause=root, data={"module": mid, "version": row["version"]})
            out.append(aid)
    hub._defs_reset()
    return out


def restore(hub, actor: dict, part, root: int) -> None:
    """Put back in force the versions that went with an action ``part`` has again: the text that was approved, as a new version.
    One whose stored text has changed since stays out, and the module's own stands."""
    for aid, held in returning(hub, part.id):
        if not brings(part, aid):
            continue
        if held is None:
            hub.track.append(actor, "action.not_restored", f"action:{aid}", cause=root, data={"module": part.id})
            continue
        version = (hub.db.action_versions.max("version", {"action_id": aid}) or 0) + 1
        note = f"Back with the {part.id} module"
        hub.db.action_versions.update({"action_id": aid, "status": "active"}, {"$set": {"status": "retired"}}, many=True)
        hub.db.action_versions.insert({**held, "_id": f"{aid}@{version}", "version": version, "status": "active", "note": note,
                                       "created_at": utcnow()})
        hub.track.append(actor, "action.restored", f"action:{aid}", cause=root,
                         data={"version": version, "note": note, "source_sha256": hashlib.sha256(held["source"].encode()).hexdigest()})
    hub._defs_reset()
