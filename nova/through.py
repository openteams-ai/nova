"""An agent's answer that goes through an action which changes nothing, into a document (#770): ``through`` on the one unread automation of the
way out of an agent's work.

    {"id": "write", "action": "<a part's writing action, listed in UNREAD with through>", "unread": true,
     "through": {"action": "own.work-out", "params": {"body": "{{draft.body}}"}, "reads": ["Document"]},
     "params": {"document": "{{through.document}}", "values": "{{through.values}}"}}

One automation, not two, so that what the action works out is never at rest: it is made, taken by the one write and dropped, in one
transaction. No step, field, notice, run page, history, chat or export holds it, and ``{{through....}}`` means something only in the
parameters of the automation that says ``through``.

The action changes nothing and reaches nothing outside (:func:`not_pure`), asked of its definition when the workflow is checked and again as it
runs, where it is refused what only a call can do too (``Asks.pure``). The write goes only into drafts, is marked as not read by anybody, carries
what the action read only where an action of its own that copied it could (:func:`into_problems`, ``Engine._own_change_kept``), and whatever else
the writing action tries to do on the way is undone with it (:data:`WRITES`)."""

from __future__ import annotations

import dataclasses

from . import actions, agent_writes, field_lines, flows, keep, limits, schema, visibility, web_access
from .workflows import TEMPLATE

HEAD = "through"
# what the one write may leave on the track: a record's new version and its file, and telling who follows it that it changed
WRITES = ("record.updated", "file.added", "file.commented", "follow.told")


def not_pure(a) -> str | None:
    """Why the action may not stand between an agent's answer and what is written, as words that follow "it", or None."""
    if a.gives:
        return "gives a list"
    if a.writes_any():
        return f"changes something (it {a.writes_in_words()})"
    if a.fetches:
        return "fetches from the web"
    if a.goes_on:
        return "goes on later"
    if a.refuses:
        return "may refuse the answer"
    return None


def spec_of(pack, action) -> dict | None:
    """What the part that gives ``action`` says of writing through another: ``UNREAD[action]["through"]``."""
    got = web_access.unread_of(pack).get(action) if isinstance(action, str) else None
    return got.get("through") if isinstance(got, dict) else None


def as_writer(a, into: dict):
    """``a`` as the checks of what an action carries read it: as if it wrote the fields ``into`` itself."""
    return dataclasses.replace(a, change={t: list(names) for t, names in into.items()})


def targets(into: dict) -> list[tuple[str, str]]:
    return [(t, n) for t, names in into.items() for n in names]


def outputs_named(step) -> list[str]:
    return [m.group(1).partition(".")[2] for v in (step.params or {}).values() for m in TEMPLATE.finditer(str(v))
            if m.group(1).split(".")[0] == HEAD]


def problems(hub, wf, step) -> list[str]:
    """What is wrong with ``through`` on ``step``, asked of the actions in force (the shape and the placeholders: ``web_access.work_problems``)."""
    s, where = step.through, f"step {step.id}"
    spec = spec_of(hub.pack, step.action)
    if spec is None:
        return [f"{where}: {step.action} does not write what another action works out (through): an action its module lists so in UNREAD does"]
    if not hub.action_is_written(s.action):
        return [f"{where}: through names an action that is in Nova's list of actions (own.<id>, or a module's); {s.action!r} is not"]
    try:
        a = hub.action(actions.id_of(s.action))[0]
    except Exception:  # noqa: BLE001 - said by the pack's check: there is no such action in force
        return []
    out = []
    if why := not_pure(a):
        out.append(f"{where}: {a.title} is between the agent's answer and the document only if it changes nothing and reaches nothing outside, "
                   f"and it {why}")
        return out
    given = {f["name"] for f in a.output}
    out += [f"{where}: {a.title} gives back no {n!r}" for n in dict.fromkeys(outputs_named(step)) if n not in given]
    if wf.record and (rt := hub.record_type(wf.record)) is not None:
        eff = as_writer(a, spec["into"])
        out += [f"{where}: {a.title}: {p}" for p in [*actions.class_flows(hub, eff)["refused"], *answer_problems(hub, wf, s, rt, spec["into"])]]
    return out


def answer_problems(hub, wf, s, rt, into: dict) -> list[str]:
    """What the answer may be made of, against where it goes: a value of one scheme goes into a document of another only where, by the
    specifications, everybody who may read the document may read every record of that scheme it could be of (``flows.between``). Asked of
    the records themselves at the write too."""
    reads, unknown = visibility.param_reads(wf, s, rt, visibility.input_classes(hub, wf), hub)
    out = [f"{{{{{p}}}}} names no field of {schema.a_an(rt.label)}" for p in dict.fromkeys(unknown)]
    types = list(hub.record_types().values())
    for t, field in targets(into):
        target = hub.record_type(t)
        if target is None:
            continue
        kept = target.field_class(target.field(field))
        for c in sorted({c for _, _, classes in reads for c in classes} - {kept}):
            sources = [(x, [f["name"] for f in x.fields if x.field_class(f) == c]) for x in types if not x.abstract]
            sources = [(x, names if c.startswith(field_lines.PREFIX) else []) for x, names in sources if x.scheme == c or names]
            if not sources or not all(flows.between(hub, x, names, target, [field]) for x, names in sources):
                out.append(f"the answer may hold a value kept in scheme {field_lines.label(hub, c) if c.startswith(field_lines.PREFIX) else c}, "
                           f"and not everybody who may read {schema.a_an(schema.mid_sentence(target.label))} may read all of that")
    return out


def lines(hub, wf, step) -> list[str]:
    """What the workflow's approver reads of it."""
    s = step.through
    spec, a = spec_of(hub.pack, step.action), hub.written_action(s.action)
    if spec is None or a is None:
        return []
    steps = {x.id: x for x in wf.steps}
    heads = dict.fromkeys(m.group(1).split(".")[0] for v in s.params.values() for m in TEMPLATE.finditer(str(v)))
    answers = []
    for sid in heads:
        if (w := steps.get(sid)) is None:
            continue
        kind = web_access.outside_kind(w, hub.web_roles(), web_access.outside_of(hub.pack))
        read = " (it read the web)" if w.internet else " (it read words from outside)" if kind else ""
        answers.append(f"the answer of the agent doing “{w.title}”{read}")
    into = ", ".join(f"the {f['label'].lower() if (f := rt.field(n)) else n} of {rt.plural.lower()}"
                     for t, n in targets(spec["into"]) if (rt := hub.record_type(t)) is not None)
    sources = agent_writes._sources(hub, a, s, wf.record)
    types: dict[str, list[str]] = {}
    for t, n in sources:
        types.setdefault(t, []).extend([n] if n else [])
    reads = "; ".join(f"{agent_writes._said(hub, t)} ({', '.join(names) or 'that they are there'})" for t, names in types.items())
    out = [f"workflow {wf.id}: {step.title}: {' and '.join(answers) or 'what the step is given'} goes through {a.title}, which changes "
           f"nothing, into {into}, only while each is a draft, and each then says that nobody has read it yet, until a person has",
           f"workflow {wf.id}: {step.title}: what {a.title} reads may go into that too: {reads or 'nothing but what it is given'}; only "
           f"where everybody who may read the document may read it, asked at each write"]
    if s.as_workflow:
        flows = agent_writes._pairs(hub, sources, targets(spec["into"]))
        for pair in sorted({*flows, *agent_writes._named(s)}):
            who = flows.get(pair)
            out.append(f"workflow {wf.id}: {step.title} " + (agent_writes._flow_words(hub, pair, who) if who else
                       f"may write what is read from {agent_writes._said(hub, pair[0])} into {agent_writes._said(hub, pair[1])}"))
    return out


# ------------------------------------------------------------------------------------------------------ running
@dataclasses.dataclass
class Writing:
    """The one write under way: which records the writing action has said it writes, and what each is marked with."""
    engine: object
    run_id: str
    step: str
    by: str | None
    outside: bool
    written: dict = dataclasses.field(default_factory=dict)   # ref -> (the limits that held before, the unread mark it had)

    def about_to(self, ref: str) -> None:
        hub = self.engine.hub
        if ref in self.written:
            return
        agent_writes.draft_only(hub, ref)
        rec = hub.records.read(*ref.split("/", 1))
        self.written[ref] = (limits.holding(hub, ref), agent_writes.mark_of(rec))
        if self.by:   # before the write, so that nothing the write sets going finds it unmarked
            agent_writes.mark(hub, ref, by=self.by, step=self.step, run=self.run_id, fields=[], words=True)
        if self.outside:
            keep.mark_kept(hub, ref, by=self.by or self.step, outside=True)


def run(engine, run_: dict, wf, step, live: dict, actor: dict, cause) -> tuple[dict, dict]:
    """The automation ``step``, which says ``through``: ``(its output, what the track keeps)``. Called inside the step's savepoint, so all of
    it is kept or none."""
    hub, s = engine.hub, step.through
    spec = spec_of(hub.pack, step.action)
    title = step.title or step.id
    if spec is None:
        raise actions.KeptApart(f"{step.action} no longer writes what another action works out: nothing was written")
    block = engine._own_block(run_, s)
    now = hub.written_action(s.action)
    for a in (block.action, now or block.action):
        if why := not_pure(a):
            raise actions.KeptApart(f"{a.title} is between the agent's answer and the document only while it changes nothing and reaches "
                                    f"nothing outside, and it now {why}: nothing was written")
    try:
        block, runner, inputs, _ = engine._own_call(run_, s, engine._render(s.params, live), cause)
        block.asks.pure = True
        answer = actions.check_writes(hub, block.action, runner.run(block, inputs, {}).get("output"), 0)
    except actions.KeptApart:
        raise
    except Exception:  # noqa: BLE001 - its words may quote the agent's answer or what was read, and a step's error is shown further
        raise actions.KeptApart(f"{block.action.title} could not work out what goes into the document, and nothing was written. Why is not "
                                f"said: it may quote the agent's answer") from None
    block.beyond = True   # every write is asked who may read the document against who may read what it was made of
    by = agent_writes.author(engine, run_, s, cause)
    taken = agent_writes.given_to(hub, run_, block)
    if found := agent_writes.carried(hub, taken):
        by = by or found["by"]
    heads = dict.fromkeys(m.group(1).split(".")[0] for v in s.params.values() for m in TEMPLATE.finditer(str(v)))
    answered = [got for sid in heads if isinstance(got := (run_.get("ctx") or {}).get(sid), dict) and sid in (run_.get("steps") or {})]
    params = engine._render(step.params, {**live, HEAD: answer["output"]})
    if name := spec.get("answered_by"):   # (who answered is Nova's to say, never the action's: what an agent may not do hangs on it)
        params[name] = next((got["by"] for got in answered if got.get("by")), "")
    outside = block.asks.outside or any(isinstance(got.get("outside"), dict) and got["outside"].get("kind") for got in answered)
    writing = Writing(engine, run_["id"], title, by, outside)
    head = hub.track.head()["_id"]
    before, engine._local.writing = getattr(engine._local, "writing", None), writing
    try:
        out = engine._act(hub.pack.actions[step.action], run_, step, params, actor, cause)
    except (actions.KeptApart, actions.ActionRefused):
        raise
    except Exception:  # noqa: BLE001 - as above
        raise actions.KeptApart(f"“{title}” wrote nothing: the document did not take what {block.action.title} worked out, and nothing was "
                                f"written. A person can fill it in by hand") from None
    finally:
        engine._local.writing = before
    changed = set()
    for ev in hub.db.events.find({"_id": {"$gt": head}}, sort=[("_id", 1)]):
        if ev["action"] not in WRITES or ev["action"] == "record.updated" and ev["subject"] not in writing.written:
            raise actions.KeptApart(f"“{title}” would do more than write the draft ({ev['action']}), and an agent's answer that nobody has "
                                    f"read is written only there: nothing was written")
        if ev["action"] == "record.updated":
            changed.add(ev["subject"])
    for ref, (held, mark) in writing.written.items():
        if ref not in changed:   # nothing went into it: it says what it said
            if by:
                hub.records.mark_unread(*ref.split("/", 1), mark)
            continue
        engine._own_change_kept(run_, block, ref, held, "fill", fields=list(dict.fromkeys(n for _, n in targets(spec["into"]))))
    extra: dict = {"through": {"action": s.action, "action_version": block.version, "code_sha256": block.code_sha256}}
    if s.as_workflow:
        agent_writes.flows_kept(hub, run_, block, s, {ref: [n for _, n in targets(spec["into"])] for ref in changed}, [])
        extra["read_for"] = agent_writes.given_to(hub, run_, block)
    kept = {k: out[k] for k in spec.get("keeps") or () if k in out}
    n = len(changed)
    return {**kept, "summary": f"Wrote into {n} draft{'' if n == 1 else 's'}, not read by anybody yet." if n else "Nothing was written."}, extra
