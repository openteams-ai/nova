"""An agent's answer that goes through an action which changes nothing, into a document (#770): ``through`` on the one unread automation of the
way out of an agent's work.

    {"id": "write", "action": "<a part's writing action, listed in UNREAD with through>", "unread": true,
     "through": {"action": "own.work-out", "params": {"body": "{{draft.body}}"}, "reads": ["Document"]},
     "params": {"document": "{{through.document}}", "values": "{{through.values}}"}}

One automation, not two, so that what the action works out is never at rest. It runs in two halves (:func:`prepare`, :func:`write`): the action
runs with no transaction open, as a job of a worker's where there is one, and what it gives stays in memory until the one short transaction that
writes it, which first asks that nothing moved in between (:func:`moved`). No step, field, notice, run page, history, chat or export holds it,
and ``{{through....}}`` means something only in the parameters of the automation that says ``through``.

A writing action may also take the name of a file field of the run's own record (``UNREAD[action]["through"]["own_fields"]``: which
parameter, and whether what it names is written ``instead`` of the action's own target or ``beside`` it). The step says the name as it
stands, never from the answer, and the field is a file field only a workflow writes (:func:`field_problem`). It is then asked and marked
as a document's file is.

The action changes nothing and reaches nothing outside (:func:`not_pure`), asked of its definition when the workflow is checked and again as it
runs, where it is refused what only a call can do too (``Asks.pure``). The write goes only into drafts, is marked as not read by anybody, carries
what the action read only where an action of its own that copied it could (:func:`into_problems`, ``Engine._own_change_kept``), and whatever else
the writing action tries to do on the way is undone with it (:data:`WRITES`)."""

from __future__ import annotations

import dataclasses
import hashlib
import json

from . import actions, agent_writes, field_lines, flows, hooks, keep, limits, schema, visibility, web_access
from .asks import set_going_by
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


# what a file field of the run's record takes, by what is written into it
OWN_KINDS = {"instead": ("docx", "a Word file"), "beside": ("md", "Markdown")}


def own_named(spec: dict, params: dict) -> dict[str, str]:
    """``{parameter: field}``: the file fields of the run's record the step names for the writing action."""
    return {p: str(params[p]) for p in spec.get("own_fields") or {} if (params or {}).get(p) not in (None, "")}


def into_of(spec: dict, step, record: str | None) -> dict:
    """``{type: [field]}``: where the step's write goes: what the action says (``into``), unless the step names a field of the run's
    record to be written instead, and with each field it names."""
    named = own_named(spec, step.params or {})
    into = {} if any(spec["own_fields"][p] == "instead" for p in named) else {t: list(n) for t, n in spec["into"].items()}
    if named and record:
        into[record] = list(dict.fromkeys([*into.get(record, []), *named.values()]))
    return into


def field_problem(rt, name: str, how: str) -> str | None:
    """Why a writing action may not write into the field ``name`` of the run's record (``how``: ``instead`` or ``beside``), or None."""
    f = rt.field(name)
    if f is None:
        return f"{schema.a_an(schema.mid_sentence(rt.label))} has no field called {name}"
    if f["type"] != "attachment" or f.get("list"):
        return f"{f['label']} is not a field that holds one file"
    if f.get("by") != "workflow":
        return f"{f['label']} can be changed by hand: an agent's words go only into a file field that only a workflow writes"
    ext, kind = OWN_KINDS[how]
    if f.get("accept") and ext not in f["accept"]:
        return f"{f['label']} does not take {kind}"
    return None


def own_problems(hub, wf, step) -> list[str]:
    """What is wrong with the fields of the run's record the step names for its writing action."""
    spec = spec_of(hub.pack, step.action)
    named = own_named(spec or {}, step.params or {}) if spec else {}
    where = f"step {step.id}"
    if not named:
        return []
    if not step.through:
        return [f"{where}: {' and '.join(named)} goes with through: it is for what an action that changes nothing worked out"]
    rt = hub.record_type(wf.record) if wf.record else None
    out = [f"{where}: {p} is the name of a field, written as it stands: never from an answer" for p, v in named.items() if "{{" in v]
    if rt is None:
        return [*out, f"{where}: {' and '.join(named)} names a field of the run's record, and this workflow is about none"]
    out += [f"{where}: {p}: {why}" for p, v in named.items() if "{{" not in v and (why := field_problem(rt, v, spec["own_fields"][p]))]
    if len(set(named.values())) < len(named):
        out.append(f"{where}: {' and '.join(named)} name one field: each is written into its own")
    if any(spec["own_fields"][p] == "instead" for p in named) and any((step.params or {}).get(k) for k in spec.get("target", ())):
        out.append(f"{where}: what is written into a field of the run's record is not also given a {' or '.join(spec['target'])}")
    return out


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
    out = known_problems(hub, wf, step, spec)
    if why := not_pure(a):
        out.append(f"{where}: {a.title} is between the agent's answer and the document only if it changes nothing and reaches nothing outside, "
                   f"and it {why}")
        return out
    given = {f["name"] for f in a.output}
    out += [f"{where}: {a.title} gives back no {n!r}" for n in dict.fromkeys(outputs_named(step)) if n not in given]
    if wf.record and (rt := hub.record_type(wf.record)) is not None and not own_problems(hub, wf, step):
        into = into_of(spec, step, wf.record)
        eff = as_writer(a, into)
        out += [f"{where}: {a.title}: {p}" for p in [*actions.class_flows(hub, eff)["refused"], *answer_problems(hub, wf, s, rt, into)]]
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


def known_field(hub, record: str | None, name) -> dict | None:
    """The field ``known_in`` may name: a file field of the run's record type that only a workflow writes; None for any other."""
    rt = hub.record_type(record) if record else None
    f = rt.field(name) if rt is not None and isinstance(name, str) else None
    return f if f and f.get("type") == "attachment" and f.get("by") == "workflow" else None


def known_problems(hub, wf, step, spec: dict) -> list[str]:
    """What is wrong with the parameter that names a file whose addresses count as opened (``through.known``): it is literal, so that no
    answer chooses it, and names a file field of the run's record that only a workflow writes."""
    name = (step.params or {}).get(spec.get("known")) if spec.get("known") else None
    if name in (None, "") or "{{" not in str(name) and known_field(hub, wf.record, name):
        return []
    return [f"step {step.id}: {spec['known']} is the name, written out, of a file field of the run's record that only a workflow writes "
            f"(\"by\": \"workflow\")"]


def known_lines(hub, wf, step, spec: dict) -> list[str]:
    name = (step.params or {}).get(spec.get("known")) if spec.get("known") else None
    if not (f := known_field(hub, wf.record, name)):
        return []
    return [f"workflow {wf.id}: {step.title}: addresses that stand in its {schema.field_words(f['label'])} count as opened"]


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
    into_all = into_of(spec, step, wf.record)
    said_of = lambda pairs: ", ".join(f"the {schema.field_words(f['label']) if (f := rt.field(n)) else n} of {rt.plural.lower()}"   # noqa: E731
                                      for t, n in pairs if (rt := hub.record_type(t)) is not None)
    named = own_named(spec, step.params or {})
    instead = [(wf.record, v) for p, v in named.items() if spec["own_fields"][p] == "instead"]
    beside = [(wf.record, v) for p, v in named.items() if spec["own_fields"][p] == "beside"]
    into = said_of(targets(spec["into"]))
    sources = agent_writes._sources(hub, a, s, wf.record)
    types: dict[str, list[str]] = {}
    for t, n in sources:
        types.setdefault(t, []).extend([n] if n else [])
    reads = "; ".join(f"{agent_writes._said(hub, t)} ({', '.join(names) or 'that they are there'})" for t, names in types.items())
    chosen = [str(v) for k, v in (step.params or {}).items() if k in spec.get("target", ())]
    where = (f"into {into} of the document the writing action itself picks" if not chosen else
             f"into whichever draft documents {a.title} names, chosen from the agent's answer: {into}" if any("{{" in v for v in chosen) else
             f"into {into} the step names")
    if instead:
        where = f"into {said_of(instead)}, as a Word file"
    if beside:
        where += f", and the same words into {said_of(beside)}, as Markdown"
    out = [f"workflow {wf.id}: {step.title}: {' and '.join(answers) or 'what the step is given'} goes through {a.title}, which changes "
           f"nothing, {where}, only while each is a draft, and each then says that nobody has read it yet, until a person has",
           f"workflow {wf.id}: {step.title}: what {a.title} reads may go into that too: {reads or 'nothing but what it is given'}; only "
           f"where everybody who may read the document may read it, asked at each write"]
    if s.as_workflow:
        flows = agent_writes._pairs(hub, sources, targets(into_all))
        for pair in sorted({*flows, *agent_writes._named(s)}):
            who = flows.get(pair)
            out.append(f"workflow {wf.id}: {step.title} " + (agent_writes._flow_words(hub, pair, who) if who else
                       f"may write what is read from {agent_writes._said(hub, pair[0])} into {agent_writes._said(hub, pair[1])}"))
    return out + known_lines(hub, wf, step, spec)


# ------------------------------------------------------------------------------------------------------ running
NOT_THERE = "there is no document there for this to write: nothing was written"
NOT_DRAFT = "the document is not a draft: only a draft is filled, and nothing was written"
MOVED = "what it was given changed while what goes into the document was being worked out, twice over: nothing was written. Try it again"
# what says that a record a call was given is not as it was
CHANGES = ("record.created", "record.updated", "record.deleted", "record.restored", "record.moved", "file.added", "file.commented")


@dataclasses.dataclass
class Writing:
    """The one write under way: which records the writing action has said it writes, and what each is marked with."""
    engine: object
    run_id: str
    step: str
    by: str | None
    outside: bool
    members: tuple = ()   # who chose what is written where: each must be able to open a record it goes into
    around: str = ""   # as the workflow (``as``): only the record the run works on, those it belongs to and those belonging to it, instead
    agent: bool = True   # an agent answered, or nobody is known to have: what only a person answers is not written
    handed: str = ""   # people, where only their words are written into a record that holds ``by``'s words nobody has read
    written: dict = dataclasses.field(default_factory=dict)   # ref -> (the limits that held before, the unread mark it had)
    saved: set = dataclasses.field(default_factory=set)   # the track's events of what people had open, saved before the write

    def about_to(self, ref: str, save_open: bool = False, fields=()) -> None:
        hub = self.engine.hub
        if ref in self.written:
            return
        kind, _, rid = str(ref).partition("/")
        rec = hub.records.read(kind, rid) if rid and hub.record_type_for_reading(kind) is not None else None
        # (one kept from whoever answered is refused in the words of one that is not there: the answer chose it)
        if rec is None or hub.is_gone(rec) or not self._may_choose(ref):
            raise actions.KeptApart(NOT_THERE)
        if agent_writes.not_a_draft(hub, rec):
            raise actions.KeptApart(NOT_DRAFT)
        if save_open:   # (people's words, kept as theirs: before the mark, and no part of what this write does)
            head = hub.track.head()["_id"]
            hooks.save_open(hub, ref)
            self.saved |= {ev["_id"] for ev in hub.db.events.find({"_id": {"$gt": head}})}
        self.written[ref] = (limits.holding(hub, ref), agent_writes.mark_of(rec))
        if self.by:   # before the write, so that nothing the write sets going finds it unmarked
            agent_writes.mark(hub, ref, by=self.by, step=self.step, run=self.run_id, fields=list(fields), words=True)
        if self.outside:
            keep.mark_kept(hub, ref, by=self.by or self.step, outside=True)


    def _may_choose(self, ref: str) -> bool:
        """As own actions are: set going by an agent's work or a person, only what that one may open; as the workflow, after an agent's answer,
        only the run's record, those it belongs to and those belonging to it (``Asks._not_named``)."""
        hub = self.engine.hub
        if self.around:
            return ref == self.around or agent_writes.related(hub, ref, self.around)
        return all(agent_writes._opens(hub, m, ref) for m in self.members)


@dataclasses.dataclass
class Prepared:
    """What the first half made, in memory only."""
    block: object
    inputs: dict
    meta: dict
    head: int          # the track's last event when the action was given what it was given
    answered: str      # a digest of the answers it quotes
    again: bool = False


def _heads(s) -> list[str]:
    return list(dict.fromkeys(m.group(1).split(".")[0] for v in s.params.values() for m in TEMPLATE.finditer(str(v))))


def _answers(run_: dict, s) -> list[dict]:
    return [got for sid in _heads(s) if isinstance(got := (run_.get("ctx") or {}).get(sid), dict) and sid in (run_.get("steps") or {})]


def _digest(run_: dict, s) -> str:
    return hashlib.sha256(json.dumps(_answers(run_, s), sort_keys=True, default=str).encode()).hexdigest()


def _pure_now(hub, s, block) -> None:
    now = hub.written_action(s.action)
    for a in (block.action, now or block.action):
        if why := not_pure(a):
            raise actions.KeptApart(f"{a.title} is between the agent's answer and the document only while it changes nothing and reaches "
                                    f"nothing outside, and it now {why}: nothing was written")


def not_worked_out(block) -> actions.KeptApart:
    """(its error's words may quote the agent's answer or what was read, and a step's error is shown further)"""
    title = block.action.title if block is not None else "the action it goes through"
    return actions.KeptApart(f"{title} could not work out what goes into the document, and nothing was written. Why is not said: it may "
                             f"quote the agent's answer")


def prepare(engine, run_: dict, wf, step, live: dict, cause) -> Prepared:
    """The first half: what the action is given. It reads, and writes nothing; the action has not run yet (:func:`call`)."""
    hub, s = engine.hub, step.through
    if spec_of(hub.pack, step.action) is None:
        raise actions.KeptApart(f"{step.action} no longer writes what another action works out: nothing was written")
    head = hub.track.head()["_id"]
    block = None
    try:
        _pure_now(hub, s, engine._own_block(run_, s))
        block, _, inputs, meta = engine._own_call(run_, s, engine._render(s.params, live), cause)
    except actions.KeptApart:
        raise
    except Exception:  # noqa: BLE001
        raise not_worked_out(block) from None
    block.asks.pure = True
    # (what is recorded of the call is the placeholders, never what they stood for)
    return Prepared(block, inputs, {**meta, "params": dict(s.params)}, head, _digest(run_, s))


def call(prepared: Prepared, runner) -> dict:
    """Run the action. No transaction is needed: this is the part that takes time."""
    try:
        return runner.run(prepared.block, prepared.inputs, prepared.meta)
    except Exception:  # noqa: BLE001
        raise not_worked_out(prepared.block) from None


def moved(engine, run_: dict, step, p: Prepared) -> bool:
    """Whether something the action was given is not as it was: the answer, the run's record, or a record it named or asked for."""
    hub = engine.hub
    refs = [r for r in (str(run_.get("record") or ""), *p.block.given, *p.block.asks.read_for) if r]
    return _digest(run_, step.through) != p.answered or bool(refs) and hub.db.events.exists(
        {"_id": {"$gt": p.head}, "subject": {"$in": refs}, "action": {"$in": list(CHANGES)}})


def write(engine, run_: dict, wf, step, live: dict, p: Prepared, res: dict, actor: dict, cause) -> tuple[dict, dict]:
    """The second half, in one transaction (the step's savepoint): what the action gave is checked and written. ``(the step's output, what
    the track keeps)``."""
    hub, s, block = engine.hub, step.through, p.block
    spec = spec_of(hub.pack, step.action)
    title = step.title or step.id
    if spec is None:
        raise actions.KeptApart(f"{step.action} no longer writes what another action works out: nothing was written")
    _pure_now(hub, s, block)
    try:
        answer = actions.check_writes(hub, block.action, (res or {}).get("output"), 0)
    except Exception:  # noqa: BLE001
        raise not_worked_out(block) from None
    block.beyond = True   # every write is asked who may read the document against who may read what it was made of
    own = by = agent_writes.author(engine, run_, s, cause)
    taken = agent_writes.given_to(hub, run_, block)
    if found := agent_writes.carried(hub, taken):
        by = by or found["by"]
    quoted = agent_writes.of_an_agent(engine, run_, s)
    answered = _answers(run_, s)
    params = engine._render(step.params, {**live, HEAD: answer["output"]})
    if name := spec.get("answered_by"):   # (who answered is Nova's to say, never the action's: what an agent may not do hangs on it)
        params[name] = quoted[1] if quoted else next((got["by"] for got in answered if got.get("by")), "")
    outside = block.asks.outside or bool(quoted and quoted[2]) or any(isinstance(got.get("outside"), dict) and got["outside"].get("kind") for got in answered)
    going = set_going_by(hub, cause)
    choosers = {got.get("by") for got in answered} | ({going["actor"]} if going else set())
    who = [got.get("by") for got in answered]
    # every answer a person's and nothing of an agent's quoted: where the record already holds an agent's words, who handed these in is said too
    people = [m for c in who if (m := hub.db.members.get(c or "")) and m.get("kind") == "person"]
    handed = ", ".join(dict.fromkeys(m.get("name") or m["id"] for m in people)) if by and not own and who and len(people) == len(who) else ""
    writing = Writing(engine, run_["id"], title, by, outside, tuple(m for c in choosers if c and (m := hub.db.members.get(c))),
                      str(run_.get("record") or "") if s.as_workflow else "",
                      agent=bool(quoted) or not who or len(people) != len(who), handed=handed)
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
    record = str(run_.get("record") or "")
    named = own_named(spec, step.params or {})
    static = {} if any(spec["own_fields"][p] == "instead" for p in named) else spec["into"]

    def fields_of(ref: str) -> list[str]:
        own = list(named.values()) if ref == record else []
        return list(dict.fromkeys([*(n for t, names in static.items() if hub.is_a(ref.partition("/")[0], t) for n in names), *own]))
    changed = set()
    for ev in hub.db.events.find({"_id": {"$gt": head}}, sort=[("_id", 1)]):
        if ev["_id"] in writing.saved:
            continue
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
        engine._own_change_kept(run_, block, ref, held, "fill", fields=fields_of(ref))
    extra: dict = {"through": {"action": s.action, "action_version": block.version, "code_sha256": block.code_sha256}}
    if s.as_workflow:
        agent_writes.flows_kept(hub, run_, block, s, {ref: fields_of(ref) for ref in changed}, [])
        extra["read_for"] = agent_writes.given_to(hub, run_, block)
    kept = {k: out[k] for k in spec.get("keeps") or () if k in out}
    n = len(changed)
    said = f"Wrote into {n} draft{'' if n == 1 else 's'}, not read by anybody yet." if n else "Nothing was written."
    if left := kept.get("for_a_person"):   # (how many, never which: who reads the run may not read the document)
        said += f" {left} field{'' if left == 1 else 's'} left for a person."
    if kept.get("already"):
        said = "What was to be added is in the draft already: nothing was written."
    if gone := kept.get("addresses_removed"):
        said += f" {gone} address(es) that had not been opened were taken out."
    if lost := kept.get("links_removed"):
        said += f" {lost} link(s) to a document that had not been shown were left as words."
    return {**kept, "summary": said}, extra
