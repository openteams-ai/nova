"""Which limited fields a value in a run came from, so that a workflow that carries it on (``context.set``, a step's
answer, an input) is held to what a direct copy is held to (``agent_writes.kept_apart``). A limited field is named
``Type.field``: names only, never a value. A person's own answer is theirs and comes from nothing."""
from __future__ import annotations

import json
import re

from . import field_lines, visibility
from .workflows import TEMPLATE

_PATH = re.compile(r"(?<![\w.'\"-])([A-Za-z_][\w-]*)((?:\.[\w-]+)*)")
_NOT_WORDS = ("ref", "by", "type")   # say which record is written, and by whom


def _words(params) -> dict:
    return {k: v for k, v in (params or {}).items() if k not in _NOT_WORDS}


def _of_record(hub, ref: str, path: str) -> set[str]:
    rt = hub.record_type_for_reading(str(ref or "").partition("/")[0])
    if rt is None:
        return set()
    return {f"{rt.id}.{f['name']}" for f in (visibility.fields_at(rt, path) if path else rt.fields)
            if field_lines.guards(hub, rt, f) - {rt.scheme}}


def of(engine, run: dict, wf, value, each_record: str = "", for_each=None, seen: set | None = None) -> set[str]:
    """The limited fields behind what ``value`` (parameters as written, with their placeholders) says in ``run``."""
    seen = set() if seen is None else seen
    out: set[str] = set()
    record = str(run.get("record") or "")
    for found in TEMPLATE.finditer(json.dumps(value, default=str)):
        for m in _PATH.finditer(found.group(1)):
            head, rest = m.group(1), m.group(2)[1:].split(".") if m.group(2) else []
            if head == "run" and rest[:1] == ["before"]:
                head, rest = "record", rest[1:]
            if head == "record":
                out |= _of_record(engine.hub, record, rest[0] if rest else "")
            elif head == "each_record":
                out |= _of_record(engine.hub, each_record, rest[0] if rest else "")
            elif head == "each" and for_each is not None:
                out |= of(engine, run, wf, for_each, seen=seen)
            elif head == "input":
                for name in rest[:1] or [i["name"] for i in wf.inputs]:
                    out |= _of_input(engine, run, wf, name)
            else:
                out |= _of_step(engine, run, wf, head, rest[0] if rest else "", seen)
    return out


def _kept(run: dict, head: str, key: str) -> set[str]:
    by_key = (((run.get("ctx") or {}).get("run") or {}).get("carried") or {}).get(head) or {}
    if key:
        return {*by_key.get(key, ()), *by_key.get("*", ())}
    return {name for names in by_key.values() for name in names}


def _by_an_agent(hub, answer) -> bool:
    todo = [answer]
    while todo:
        got = todo.pop()
        if isinstance(got, list):
            todo += got
        elif isinstance(got, dict):
            if got.get("by_kind") == "agent" or (hub.db.members.get(str(got.get("by") or "")) or {}).get("kind") == "agent":
                return True
            todo += [v for v in got.values() if isinstance(v, (dict, list))]
    return False


def _of_step(engine, run: dict, wf, sid: str, key: str, seen: set) -> set[str]:
    step = next((s for s in wf.steps if s.id == sid), None)
    if step is None or (sid, key) in seen:
        return set()
    seen.add((sid, key))
    out = _kept(run, sid, key)
    if step.kind not in ("task", "gate") or key in visibility.ANSWERED or not _by_an_agent(engine.hub, (run.get("ctx") or {}).get(sid)):
        return out
    # an agent's answer: what its words quote, and of what it was given the fields a permission specification limits
    given = visibility.step_given(engine.hub, wf).get(f"^{sid}", ())
    out |= {c.removeprefix(field_lines.PREFIX) for c in given if c.startswith(field_lines.PREFIX)}
    said = [step.params, [f.get("default") for f in step.fields], step.instructions, step.for_each]
    return out | of(engine, run, wf, said, for_each=step.for_each, seen=seen)


def _of_input(engine, run: dict, wf, name: str) -> set[str]:
    """What a run's input was filled from: by the run that started this one, by the input's default, or by the change of
    a record that started it. A person who started it with other words than the field holds gave their own."""
    hub = engine.hub
    out = _kept(run, "input", name)
    record = str(run.get("record") or "")
    declared = next((i for i in wf.inputs if i["name"] == name), None)
    if declared is None:
        return out
    sources = []   # (the record type, the path of it) the input may hold
    if "/" in record and (m := TEMPLATE.fullmatch(str(declared.get("default") or "").strip())) and m.group(1).startswith("record."):
        sources.append((record.partition("/")[0], m.group(1)[7:]))
    change, _, changed_type = (wf.event or "").partition(":")
    if change.startswith("record."):
        sources += [(t, name) for t in hub.of_base(changed_type)]
    rc = (run.get("ctx") or {}).get("run") or {}
    given = ((run.get("ctx") or {}).get("input") or {}).get(name)
    for tid, path in sources:
        found = _of_record(hub, tid, path.split(".")[0])
        if found and "/" in record and rc.get("started_by_kind") == "person" and not rc.get("parent"):
            rec = hub.records.read(*record.split("/", 1)) or {}
            if str(rec.get(path.split(".")[0], "")) != str(given if given is not None else ""):
                continue
        out |= found
    return out


def of_params(engine, run: dict, wf, params, each_record: str = "", for_each=None) -> dict[str, list[str]]:
    """Key by key, what each parameter of ``params`` came from; those that came from nothing limited are left out."""
    return {k: sorted(found) for k, v in (params or {}).items()
            if (found := of(engine, run, wf, v, each_record, for_each))}


def of_output(engine, run: dict, step, extra: dict) -> dict[str, list[str]]:
    """What an automation's output came from, key by key (``*``: any of it). Where Nova can't tell what an action made
    of what it was given, all of it counts as what it gives back. One that reads as the workflow (``as_workflow``) gives
    back what its approver read it may."""
    hub = engine.hub
    from .engine import CORE_ACTIONS
    if not step.action and not step.block:
        return {}
    if not field_lines.limited(hub) and not any(rt.classed_fields for rt in hub.record_types_for_reading().values()):
        return {}
    wf = hub.workflow_of(run)[0]
    if step.action in CORE_ACTIONS:
        return {}
    if step.as_workflow:
        return {}
    found = of(engine, run, wf, _words(step.params), for_each=step.for_each)
    given = {**(extra.get("read_for") or {}), **(extra.get("read_by") or {})}
    record = str(run.get("record") or "")
    if hub.action_is_written(step.action) and (action := hub.written_action(step.action)):
        given = {**given, record: [*given.get(record, ()), *action.reads]}
    if step.block:
        found |= {name.removeprefix(field_lines.PREFIX) for name in (visibility.block_classes(hub, run, step) or ())
                  if name.startswith(field_lines.PREFIX)}
    for ref, names in given.items():
        for name in names:
            found |= _of_record(hub, ref, name)
    return {"*": sorted(found)} if found else {}
