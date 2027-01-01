"""Which limited fields a value in a run came from, so that a workflow that carries it on (``context.set``, a step's
answer, an input) is held to what a direct copy is held to (``agent_writes.kept_apart``). A limited field is named
``Type.field``: names only, never a value. A person's own answer is theirs and comes from nothing."""
from __future__ import annotations

import json
import re

from . import field_lines, schema, visibility
from .workflows import TEMPLATE, linked_each

_PATH = re.compile(r"(?<![\w.'\"-])([A-Za-z_][\w-]*)((?:\.[\w-]+)*)")
_NOT_WORDS = ("ref", "by", "type")   # say which record is written, and by whom


def _words(params) -> dict:
    return {k: v for k, v in (params or {}).items() if k not in _NOT_WORDS}


def _of_record(hub, ref: str, path: str) -> set[str]:
    rt = hub.record_type_for_reading(str(ref or "").partition("/")[0])
    if rt is None:
        return set()
    fields = field_lines.held(hub, rt)   # (one it no longer has is still held by records)
    if path:
        here = {f["name"] for f in visibility.fields_at(rt, path)}
        fields = [f for f in fields if f["name"] in here or f["name"] == path or f["path"].split(".")[0] == path]
    return {f"{rt.id}.{f['name']}" for f in fields if field_lines.guards(hub, rt, f) - {rt.scheme}}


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
                for tid in [each_record] if each_record else _each_types(engine.hub, run, for_each):
                    out |= _of_record(engine.hub, tid, rest[0] if rest else "")
            elif head == "each" and for_each is not None:
                out |= of(engine, run, wf, for_each, seen=seen)
            elif head == "input":
                for name in rest[:1] or [i["name"] for i in wf.inputs]:
                    out |= _of_input(engine, run, wf, name)
            else:
                out |= _of_step(engine, run, wf, head, rest[0] if rest else "", seen)
    return out


def _each_types(hub, run: dict, for_each) -> list[str]:
    """The types a step's ``for_each`` may go through, where the run doesn't say which record it was at."""
    text = str(for_each or "").strip()
    if linked := linked_each(text):
        return [linked[0]]
    rt = hub.record_type_for_reading(str(run.get("record") or "").partition("/")[0])
    if rt is not None and (m := TEMPLATE.fullmatch(text)) and m.group(1).startswith("record."):
        if found := [t for f in visibility.fields_at(rt, m.group(1)[7:].split(".")[0]) for t in f.get("target") or ()]:
            return found
    return list(hub.record_types_for_reading())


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
    if step.kind == "automation":   # read from its definition too: a run may hold no names (an earlier one)
        return out | _of_automation(engine, run, wf, step, key, seen)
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
    rc = (run.get("ctx") or {}).get("run") or {}
    if not out and rc.get("parent") and (parent := hub.db.runs.get(rc["parent"])):   # a run from before the names were kept
        out = _of_parents_step(engine, parent, (rc.get("origin") or {}).get("step"), name)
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
    given = ((run.get("ctx") or {}).get("input") or {}).get(name)
    for tid, path in sources:
        found = _of_record(hub, tid, path.split(".")[0])
        if found and "/" in record and rc.get("started_by_kind") == "person" and not rc.get("parent"):
            rec = hub.records.read(*record.split("/", 1)) or {}
            if str(rec.get(path.split(".")[0], "")) != str(given if given is not None else ""):
                continue
        out |= found
    return out


def _of_parents_step(engine, parent: dict, sid: str | None, name: str) -> set[str]:
    try:
        wf = engine.hub.workflow_of(parent)[0]
    except Exception:  # noqa: BLE001 - not there, or not as it was approved
        return set()
    step = next((s for s in wf.steps if s.id == sid), None)
    given = (step.params or {}).get("input") if step else None
    return of(engine, parent, wf, given.get(name), for_each=step.for_each) if isinstance(given, dict) else set()


def of_params(engine, run: dict, wf, params, each_record: str = "", for_each=None) -> dict[str, list[str]]:
    """Key by key, what each parameter of ``params`` came from; those that came from nothing limited are left out."""
    return {k: sorted(found) for k, v in (params or {}).items()
            if (found := of(engine, run, wf, v, each_record, for_each))}


def _of_automation(engine, run: dict, wf, step, key: str, seen: set) -> set[str]:
    """What an automation's output came from, by its definition: ``context.set`` keeps what its parameters say; of an
    action Nova can't tell what it made of what it was given, so all of that; the rest of Nova's own give back nothing a
    record says. One that reads as the workflow (``as_workflow``) gives back what its approver read it may."""
    from .engine import CORE_ACTIONS
    hub = engine.hub
    if step.action == "context.set":
        said = (step.params or {}).get(key) if key else step.params
        return of(engine, run, wf, said, for_each=step.for_each, seen=seen)
    if step.action in CORE_ACTIONS or step.as_workflow or not (step.action or step.block):
        return set()
    found = of(engine, run, wf, _words(step.params), for_each=step.for_each, seen=seen)
    stored = (run.get("ctx") or {}).get("run") or {}
    given = {**((stored.get("read_for") or {}).get(step.id) or {}), **((stored.get("read_by") or {}).get(step.id) or {})}
    record = str(run.get("record") or "")
    if hub.action_is_written(step.action) and (action := hub.written_action(step.action)):
        given = {**given, record: [*given.get(record, ()), *action.reads]}
    if step.block:
        found |= {name.removeprefix(field_lines.PREFIX) for name in (visibility.block_classes(hub, run, step) or ())
                  if name.startswith(field_lines.PREFIX)}
    for ref, names in given.items():
        for name in names:
            found |= _of_record(hub, ref, name)
    return found


def of_output(engine, run: dict, step, extra: dict) -> dict[str, list[str]]:
    """What the output of an action of the organization's came from (``*``: any of it), kept with the run as it ends;
    ``context.set``'s is kept key by key as it runs."""
    from .engine import CORE_ACTIONS
    if step.action in CORE_ACTIONS or not (step.action or step.block) or not anything_limited(engine.hub):
        return {}
    ran = {**run, "ctx": {**(run.get("ctx") or {}), "run": {**((run.get("ctx") or {}).get("run") or {}),
                                                            **{k: {step.id: v} for k in ("read_for", "read_by") if (v := extra.get(k))}}}}
    found = _of_automation(engine, ran, engine.hub.workflow_of(run)[0], step, "", set())
    return {"*": sorted(found)} if found else {}


def anything_limited(hub) -> bool:
    return bool(field_lines.limited(hub)) or any(rt.classed_fields for rt in hub.record_types_for_reading().values())


# --------------------------------------------------------------------------------------------------------- at reading
def withheld(hub, member: dict | None, run: dict, names) -> str | None:
    """The words that stand for a value in place of ``names`` (``Type.field``) for a member who may not read one of
    them: the fields' names, and that they are not shown. None where they read them all."""
    if visibility._sees_all(member):   # Nova itself, as it builds what a step is given
        return None
    labels = []
    record = str(run.get("record") or "")
    for tid, name in sorted(found.split(".", 1) for found in names):
        rt = hub.record_type_for_reading(tid)
        if rt is None or (f := next((g for g in field_lines.held(hub, rt) if g["name"] == name), None)) is None:
            continue
        where = record if record.partition("/")[0] == tid else None
        # (``sees``: the type's records and what is kept at the field's place; ``may_field``: a field the type no longer has too)
        if not (visibility.sees(hub, member, rt, where)(f) and visibility.may_field(hub, member, rt, f, where=where)):
            labels.append(f["label"])
    return f"{', '.join(dict.fromkeys(labels))}: not shown to you" if labels else None


def _params_told(hub, member, engine, run, wf, step, raw, value):
    """``value`` (parameters as rendered) with what ``raw`` (as written) quotes of a field the member may not read
    replaced by its name."""
    if isinstance(raw, dict) and isinstance(value, dict):
        return {k: _params_told(hub, member, engine, run, wf, step, raw.get(k), v) for k, v in value.items()}
    return withheld(hub, member, run, of(engine, run, wf, raw, for_each=step.for_each)) or value


def _words_in(value):
    """Each thing long enough to tell of that a field's value holds."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for one in value:
            yield from _words_in(one)
    elif value not in (None, "") and not isinstance(value, bool) and len(str(value)) >= 3:
        yield str(value)


def told(hub, member: dict, run: dict, wf, sid: str, data: dict) -> dict:
    """``data`` (the state of the automation ``sid`` of ``run``, or an event about it) as ``member`` may read it: no value
    of a field they may not read, in its parameters, what it gave back or why it failed. The stored values stay."""
    keys = [k for k in ("params", "output", "error", "log", "traceback") if data.get(k)]
    if not keys or not anything_limited(hub):
        return data
    engine = hub.engine
    step = next((s for s in (*wf.steps, *(wf.on_cancel or ())) if s.id == sid), None) if wf else None
    if wf is None:   # its version can't be read: every limited field of the run's record
        ref = str(run.get("record") or "")
        rt = hub.record_type_for_reading(ref.partition("/")[0])
        behind = _of_record(hub, rt.id, "") if rt else set()
        if not (says := withheld(hub, member, run, behind)):
            return data
        # an error is a failure's own words: it goes only where it holds what one of those fields holds
        rec = hub.records.read(*ref.split("/", 1)) or {}
        held = [schema.get(rec, f["path"]) for f in field_lines.held(hub, rt)
                if f"{rt.id}.{f['name']}" in behind and withheld(hub, member, run, {f"{rt.id}.{f['name']}"})]
        quotes = any(v in str(data.get("error") or "") for v in _words_in(held))
        return {**data, **dict.fromkeys([k for k in keys if k != "error" or quotes], says)}
    if step is None or step.kind != "automation":   # (an answer is read by those who read what its step was given)
        return data
    out = dict(data)
    every = of(engine, run, wf, _words(step.params), for_each=step.for_each) | _of_automation(engine, run, wf, step, "", set())
    said = withheld(hub, member, run, every)
    if said is None:
        return data
    if "params" in keys:
        out["params"] = _params_told(hub, member, engine, run, wf, step, step.params, data["params"])
    if "output" in keys:
        if step.action == "context.set" and isinstance(data["output"], dict) and "each" not in data["output"]:
            out["output"] = {k: withheld(hub, member, run, _of_step(engine, run, wf, sid, k, set())) or v for k, v in data["output"].items()}
        elif withheld(hub, member, run, _of_step(engine, run, wf, sid, "", set())):
            out["output"] = said
    for k in ("error", "log", "traceback"):   # (Nova's own refusal names the field and no value)
        if k in keys and not str(data[k]).startswith("only some may see the "):
            out[k] = said
    return out


def input_told(hub, member: dict, run: dict, wf, name: str) -> str | None:
    """The words in place of the run's input ``name`` for a member who may not read a field it came from."""
    return withheld(hub, member, run, _of_input(hub.engine, run, wf, name)) if anything_limited(hub) else None


def entry_told(hub, member: dict, run: dict, wf, path: str, value):
    """What a step's context names by ``path`` (an earlier step, an input) as ``member`` may read it."""
    head, _, rest = path.partition(".")
    key = rest.partition(".")[0]
    if head == "input":
        if not key and isinstance(value, dict):
            return {k: input_told(hub, member, run, wf, k) or v for k, v in value.items()}
        return input_told(hub, member, run, wf, key) or value
    step = next((s for s in wf.steps if s.id == head), None)
    if step is None or step.kind != "automation" or value is None or not anything_limited(hub):
        return value
    if step.action == "context.set" and not key and isinstance(value, dict) and "each" not in value:
        return {k: entry_told(hub, member, run, wf, f"{head}.{k}", v) for k, v in value.items()}
    return withheld(hub, member, run, _of_step(hub.engine, run, wf, head, key, set())) or value


def params_told(hub, member: dict, run: dict, wf, step, params: dict) -> dict:
    """A step's parameters, filled in, as ``member`` may read them."""
    return _params_told(hub, member, hub.engine, run, wf, step, step.params, params) if anything_limited(hub) else params


# ----------------------------------------------------------------------------------------------------- at telling people
def quoted_in(engine, run: dict, wf, step, keys, each_record: str = "") -> set[str]:
    """The limited fields the parameters ``keys`` of ``step`` put in words."""
    said = [(step.params or {}).get(k) for k in keys] if step else []
    return of(engine, run, wf, said, each_record, step.for_each) if step and anything_limited(engine.hub) else set()


def words_for(engine, member: dict | None, run: dict, wf, step, key: str, value, ctx: dict, each_record: str = ""):
    """The parameter ``key`` of ``step`` (``value``, as filled in) as it is told to ``member`` (None: somebody outside, who
    reads no limited field): where it quotes a field they may not read, the field's name stands in its place."""
    raw = (step.params or {}).get(key)
    if not isinstance(raw, str):
        return value

    def named(m):
        says = withheld(engine.hub, member, run, of(engine, run, wf, m.group(0), each_record, step.for_each))
        return f"({says})" if says else m.group(0)
    changed = TEMPLATE.sub(named, raw)
    return value if changed == raw else engine._render({key: changed}, ctx)[key]


def says_quoted(engine, wf, step) -> set[str]:
    """As :func:`quoted_in`, of a workflow as it is written, before any run of it."""
    ahead = {"record": f"{wf.record or ''}/", "ctx": {}}
    return quoted_in(engine, ahead, wf, step, TOLD.get(step.action, ()))


TOLD = {"message.send": ("subject", "body"), "notice.send": ("text",)}   # what of each is words people are told


def member_at(hub, to: str, address: str | None = None) -> dict | None:
    """Who of the organization a message to ``to`` (or to the ``address`` taken from the record it names) is to: a member
    by name, or the one whose account has that address. None: somebody outside."""
    mid = to.removeprefix("member:").removeprefix("Member/")
    if "/" not in mid and hub.db.members.exists({"_id": mid}):
        return hub.member(mid)
    found = str(address or to).strip().lower()
    if "@" not in found:
        return None
    return next((hub.member(m["_id"]) for m in hub.db.members.find({"email": {"$type": "string"}}, fields=["email"])
                 if str(m["email"]).strip().lower() == found), None)


def goes_outside(hub, wf, step) -> bool:
    """Whether a ``message.send`` step as written may write to somebody outside: anything but a group, a member, who did
    or started the work, and who has the record."""
    to = str((step.params or {}).get("to") or "").strip()
    if to.startswith(("role:", "member:", "Member/")):
        return False
    if not (m := TEMPLATE.fullmatch(to)):
        return member_at(hub, to) is None
    head, _, rest = m.group(1).partition(".")
    if rest in ("by", "started_by", "meta.assignee"):
        return False
    rt = hub.record_type_for_reading(wf.record) if wf.record and head == "record" else None
    f = rt.field(rest) if rt is not None else None
    return not (f and (f.get("type") == "member" or "Member" in (f.get("target") or ())))
