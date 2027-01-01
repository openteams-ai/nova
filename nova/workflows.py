"""Workflow definitions: how an organization writes down the way it works.

A workflow is a JSON document an administrator can read and edit. It is written as its record's states and the
edges between them (``nova/states.py``): a state is where the record waits, with the work done there; an edge
is a way out of it, with the automations that run on the way. That text is compiled to steps, which are what a run
walks and what the rest of this page describes: the work on a state is a step, and so is each automation of an edge.
A list of ``[[steps]]`` is not a way to write one, and is refused.

Work is done by groups, and a group is held by people, agents or both; the workflow never says which. The groups
that may do the work on a state are the ones that may take the exits out of it (the organization's ``access``: an exit
with no list of its own uses the Move list of the record's type). The kinds of step:

* ``task``: someone in the groups that take its exits does the work and fills in the step's fields. An agent does it with the step's
  ``skill``; a person with a form. Same fields, same validation. A task may name how it can end (``outcomes``, e.g.
  ``["reached", "not-reached"]`` for a call): the answer then carries ``outcome``, one of them, read by later steps as
  ``<step>.outcome``, and a person ends the task with a button per outcome, as a decision is made, but unsigned.
* ``gate``: someone decides, choosing one of the ``outcomes``. A decision is an electronic signature. A gate is
  offered to people only, never to an agent, whatever its ``signer`` or ``agent_criteria`` (older workflows may still
  carry them; they change nothing).
* ``automation``: a deterministic action (send a message, write a record, start another workflow), or a python or
  external block. No model runs in an automation.

Any task or automation may use a **block** (``block = "<id>"``, see ``nova/blocks.py``): a reusable,
parameterised step. ``params`` fill the block's inputs. A prompt block makes a task an injected prompt for an agent;
a python or external block makes an automation run code or another engine.

A step runs when the steps before it have finished (which those are comes from the states and edges: a state's work
follows whatever moves the record there, an edge's automations follow the work that chose the edge), and only if
its ``when`` holds; otherwise it is skipped.

A workflow starts by hand (who may is its Start list, in the organization's ``access``), on an event (``trigger.event``, e.g. ``record.created:Observation``
or one from the organization's event catalogue) when ``trigger.when`` holds, or on a schedule (``trigger.schedule``,
``"hourly"``, ``"every 15m"`` / ``"every 2h"`` (15 minutes to 24 hours), ``"daily 07:00"``, ``"weekdays 07:00"``,
``"weekly mon 08:00"`` / ``"weekly mon,wed,fri 08:00"``, ``"monthly 1 09:00"`` / ``"monthly last 17:00"``; each fires
once per slot), once per record of ``trigger.for_each`` matching ``trigger.where``. Such a workflow that people may
also start by hand is offered, and started, only on a record ``trigger.where`` holds for (``Engine.where_refusal``). A
workflow started by hand alone may say ``trigger.where`` too: it is then offered, and started, only on a record of its own
type where that holds, and so may one that starts on an event: it starts only for a record where that holds. ``where`` reads
``record`` and, for a record of a type keyed from another (``key = { from = ... }``), ``scope``: that other record, as stored
(``scope.review == true``: only for a record whose scope asks for it). ``trigger.ends_when_not = true`` keeps the condition
true for the life of the run: each time the record is saved, a run of the workflow that has not been acted on (no work of it
claimed, finished or held) whose record no longer meets ``trigger.where`` is withdrawn, its open work cancelled, and the
record's History says why (``run.stopped``: "withdrawn: the record no longer meets its start condition"). A run someone
has begun is never withdrawn.
``trigger.where_says`` is the words a start refused by ``where`` gives (the page is not offered either): "publish the page
first". Without it the refusal says only that the workflow is not for the record as it is now.
``trigger.start_guard = "<guard>"`` names a guard in a pack.py's ``GUARDS`` (a pack's or a module's code) that may
refuse a start in its own words: ``Engine.start`` runs it on the start's inputs before anything is written, and a
start it gives problems for is refused with them, so no run is made (a guard that is not loaded refuses every start).
``trigger.offer_by_guard = true`` (with a ``start_guard``) makes a record's page offer the start only where the guard would
let this person start it (``Engine.guard_refusal``): for a start whose condition is in what a record holds in a file, which
``trigger.where`` cannot read.
``trigger.start_check = "<action id>"`` and ``trigger.start_note_check = "<action id>"`` are the same two asked of an action
(``nova/gates.py``).
``trigger.start_note = "<guard>"`` names a guard whose words are shown above the start's form and refuse nothing
(``Engine.start_notes``): what whoever starts it wants to know first. Each is words, or ``{"words", "links": [[address in
Nova, its words]]}``.

A ``[deadline]`` table (``within = "5d"``, ``escalate_to = "<group>"``) gives every run a time to be done by: a run still
open after it is flagged once (``run.deadline_missed``, a notice to that group) and keeps ``deadline_missed_at``.

**A record's own workflow.** Which workflow walks a record is said by the workflow specification of its space
(``nova/specifications.py``); where that names none for the type, by the one the record type may still name (``workflow = "<id>"`` in the type,
see ``nova/schema.py``): creating a record of that type, by any path, starts that workflow about it. The
record's state is where the work is: the workflow's states are the values the record's state field takes, and an
edge moves the record to the state it leads to as its last step (a state the field has no value for is the run's
own to keep: ``run["at"]``). A ``wait`` whose ``until`` reads ``record.<state field>`` goes on when someone moves
the record on its own page. The run keeps one item, moved from step to step: the hand-off of that record. A workflow started on what
its record is about (a subject) makes the record first, from ``[new_record]`` (field = value, placeholders over
``run`` and ``input``); ``run.subject`` is then what it is about and ``run.start_state`` the state it began in.
``trigger.one_open_within = "10m"`` and ``trigger.one_open_same = ["input.<name>", ...]`` narrow one_open_per to
the same submission twice (a double press, two people taking one call): only an open run started that recently,
with the same inputs, counts; any other start is a new piece of work with its own record.
A person's or wait step's ``moves = ["<state>", ...]`` lists the states a person may move the record to on its
page while the step is open; a wait also takes the states its ``until`` waits for. When a type names its workflow,
that workflow alone moves the record's state: see ``Hub.state_move_refusal``.
``trigger.one_open_per = "subject"`` with ``trigger.one_open_while = "<condition over record>"`` keeps one open
run per subject while its record is so. When the run ends with the record in a state only workflows move it out of,
the type's ``lifecycle.abandoned`` says where it goes.

A step's ``context`` names what it reads: ``record:<class>`` is the run's record, whose file it is, and the other
records of that data class about the same subject. ``own_record_only = true`` leaves those others out, for a step
about one record (one statement of many): it reads the run's record and whose file it is, and no more, and still
needs the class to be read.

Steps read the run's context: ``run`` (``run.record`` is the reference of the run's record), ``input``, each finished
step's output by its id, and ``record``, the run's record as it is when the step runs (``record.documents``).

An automation with ``for_each = "{{linked.Parcel.shipment}}"`` goes through the records of that type (and the types under
it) whose reference field ``shipment`` names the run's record, as ``{{record.documents}}`` does through the ones it
lists: ``each`` is each of them, ``each_record`` as it stands. It goes through 500 at most: with more it stops, in
words, and asks a person. A wait may do the same; a task, which is for people, may not.

An automation with ``for_each = "{{record.documents}}"`` runs its action once per item of that list, in order, all or
nothing; ``{{each}}`` is the item (a reference stays a reference) and ``each_record`` the record it points at.
``where = "each_record.status == 'approved'"`` keeps only some items. Its output is ``each`` (one output per item
that ran) and ``passed_over`` (the items ``where`` left out). This is how a workflow acts on linked records,
including records another module owns, without code.

A ``task`` with ``for_each = "{{input.reviewers}}"`` is done once per person of that list (member ids or references to
them): each gets a child item of the run's item, assigned to them when they are in the groups that take the step, and the step is
done when every one of them has done theirs. Its output is ``each``: one answer per person (with ``person``).

A ``wait`` step does nothing until ``until`` holds, checked again whenever a record changes. With ``for_each`` it
waits until ``until`` holds for every item (over ``each`` and ``each_record``), e.g. until every document a change
revised is approved again. Its output is
``waited_for``: the items it waited on. ``timeout = "2d"`` ends a wait on ``until`` anyway after that long; its output's
``timed_out`` says which way it ended (``when = "chase.timed_out"``). A wait may instead wait for a time: ``for = "3d"``,
or ``at = "{{input.appointment}} - 1d"`` (one placeholder giving a date, a wall time or an instant, optionally moved
by ``+``/``-`` a duration); the clock's tick ends it then, in the organization's time zone.

A task or gate may have a deadline (``due = "2d"``, ``"4h"``, ``"30m"``), or be due by a date the record (or the run)
holds, as a wait's ``at`` is written: ``due = "{{record.due}}"`` or ``"{{record.due}} - 2d"`` (a date is due at the
end of that day, in the organization's time zone; worked out as the work is opened, and with no such date the work has no
due time); when it passes, the item is flagged overdue
``gates`` say who may take a task or a decision (``nova/gates.py``): ``a-person`` and ``not-earlier``. The older ``persons_only``
and ``not_by`` say the same, and are read as those gates.
``not_by`` lists earlier steps whose doer may not also do this one, and may name ``run`` (whoever started the run)
and ``record.editors`` (whoever wrote the record as it stands: created it or changed its fields since it was last in
its lifecycle's ``in_use`` state; an author never approves their own revision, and an earlier one does not count).
``record.<field>.editors`` names the same of each record the run's record names in that reference field (a change
order's ``parts``): whoever wrote a part as it now stands does not release it. ``record.<field>`` names whoever a
member field of the run's record names, one or a list (an engagement's ``team``); a field its type does not have, as
a member field, keeps everyone off the step until the workflow is mended.
With ``reassign_by = ["<group>"]`` on a task or decision, only people in one of those groups (and whoever has the work
in hand, who gives it back) move it to someone else: not the escalation group and not every policy owner.
With ``escalate_to = "<group>"``, a notice goes to that group. When an agent's work on a task goes back to people
(its sponsor rejected it, or the agent gave it up), it goes to the person ``assign_to`` names (if an active person who holds
``people_role`` or take the step), else to ``people_role`` (to whoever started the run, if they hold it); with no ``people_role`` and no person who takes the step, to whoever started the run. ``assign_to = "{{run.record.generalPractitioner}}"``
offers the item first to that member (still only if eligibility allows): an agent too, when it takes the step and
could take the work, and the step is not ``persons_only`` or signed by a person. A task with ``assign_to`` is limited as any other is: the person named is given it,
and takes any of its exits, only if they are in the groups that take that exit (its own list, else the Move list of the
record's type). Where no group takes its exits at all, nobody takes it over, it has no ``escalate_to`` or ``people_role``,
and, with nobody to do it, the organization's escalation group is told.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from . import remarks
from . import expr
from .expr import shift_date  # noqa: F401 - date arithmetic in {{...}}, as in conditions
from .fields import check_spec, normalize

RISKS = ("low", "medium", "high")
KINDS = ("task", "gate", "automation", "wait")
ID = re.compile(r"[a-z][a-z0-9\-]*")
# <work>.<field>: field specs the run holds; provider:<name>.<key>: a data provider's, read each time the form is shown
FIELDS_FROM = re.compile(r"(provider:|action:)?[a-z][a-z0-9\-]*(\.[A-Za-z_][A-Za-z0-9_\-]*)+")
RESERVED_IDS = {"new"}
DURATION = re.compile(r"(\d+)([mhdw])")
_HM = r"([01]\d|2[0-3]):([0-5]\d)"
_DAY = r"(?:mon|tue|wed|thu|fri|sat|sun)"
SCHEDULE = re.compile(rf"(hourly|every (\d+)([mh])|daily {_HM}|weekdays {_HM}|weekly ({_DAY}(?:,{_DAY})*) {_HM}"
                      rf"|monthly ([1-9]|1\d|2[0-8]|last) {_HM})")
SCHEDULE_HELP = ("trigger.schedule: say 'hourly', 'every 15m' or 'every 2h' (from 15 minutes to 24 hours), "
                 "'daily 07:00', 'weekdays 07:00', 'weekly mon 08:00' or 'weekly mon,wed,fri 08:00', or "
                 "'monthly 1 09:00' (a day from 1 to 28, or 'last' for the last day of the month)")
# a wait's ``at``: one placeholder giving a date or a time, optionally moved by a duration: "{{input.when}} - 1d"
AT = re.compile(r"\s*(\{\{[^{}]*\}\})\s*(?:([+-])\s*(\d+[mhdw]))?\s*")


def schedule_problem(text) -> str | None:
    """What is wrong with a ``trigger.schedule``, in words; None when it is one the clock knows."""
    m = SCHEDULE.fullmatch(str(text).strip())
    if not m:
        return SCHEDULE_HELP
    if m.group(2):
        minutes = int(m.group(2)) * (60 if m.group(3) == "h" else 1)
        if not 15 <= minutes <= 1440:
            return SCHEDULE_HELP
    return None


def due_from(due) -> re.Match | None:
    """A step's ``due`` that names a date (``"{{record.due}} - 2d"``, as a wait's ``at`` does), else None."""
    m = AT.fullmatch(str(due or ""))
    return m if m and TEMPLATE.fullmatch(m.group(1)) else None


_UNIT_WORDS = {"m": "minute", "h": "hour", "d": "day", "w": "week"}
_DATE_UNIT_WORDS = {"d": "day", "w": "week", "m": "month", "y": "year"}  # a placeholder's own shift: m is a month


def due_words(due, labels: dict | None = None) -> str:
    """A step's ``due`` in the words that follow "due": "in 2 days"; one from a date, "by the date in Due", "2 days
    before the date in Due", "1 day before the date in Given on plus 2 years". ``labels``: the record type's field
    labels by name, to name the field as its form does."""
    def span(d):
        n, u = DURATION.fullmatch(d).groups()
        return f"{int(n)} {_UNIT_WORDS[u]}{'' if int(n) == 1 else 's'}"
    text = str(due or "").strip()
    if DURATION.fullmatch(text):
        return "in " + span(text)
    m = due_from(text)
    if not m:
        return text
    t = TEMPLATE.fullmatch(m.group(1))
    inner = t.group(1)
    name = inner[7:] if re.fullmatch(r"record\.[A-Za-z_][A-Za-z0-9_]*", inner) else None
    what = f"the date in {(labels or {}).get(name) or name.replace('_', ' ').capitalize()}" if name else inner
    if t.group(2):  # {{record.given + 2y}}: the date moved on, as a placeholder may move it
        n = int(t.group(3))
        what += (f" {'plus' if t.group(2) == '+' else 'less'} {n} {_DATE_UNIT_WORDS[t.group(4)]}"
                 f"{'' if n == 1 else 's'}")
    if not m.group(2):
        return f"by {what}"
    return f"{span(m.group(3))} {'before' if m.group(2) == '-' else 'after'} {what}"


def duration_seconds(text: str) -> int | None:
    m = DURATION.fullmatch(str(text).strip())
    if not m:
        return None
    return int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400, "w": 604800}[m.group(2)]


class ParamProblem(str):
    """A problem that is about one parameter of a step's action (``param``), for the editor to lead to its box."""
    param: str

    def __new__(cls, words: str, param: str):
        self = super().__new__(cls, words)
        self.param = param
        return self


class DefinitionError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


def no_comments(source: str, where: str = "") -> None:
    """Refuse a definition's text that carries a ``#`` comment: ``remark = "..."`` says what a comment would
    (``nova/remarks.py``). A ``DefinitionError`` naming the lines."""
    problems = remarks.comment_problems(source, where)
    if problems:
        raise DefinitionError(problems)


THROUGH_KEYS = {"action", "params", "reads", "as", "tells_agent"}


def _through(raw, step, where: str, problems: list[str]):
    """``through`` of an automation, as the automation it stands for (``nova/through.py``): the same step, with its action and what that is
    given. None when it does not read."""
    words = f"{where}: through is {{action, params}}, with reads, as and tells_agent as an automation takes them"
    lists = [raw.get(k) for k in ("reads", "tells_agent") if isinstance(raw, dict) and k in raw]
    if not (isinstance(raw, dict) and not set(raw) - THROUGH_KEYS and isinstance(raw.get("action"), str) and raw["action"]
            and isinstance(raw.get("params", {}), dict) and all(isinstance(v, list) and all(isinstance(t, str) and t for t in v) for v in lists)
            and raw.get("as", "workflow") == "workflow" and (raw.get("as") == "workflow" or not raw.get("tells_agent"))):
        problems.append(words)
        return None
    return replace(step, action=raw["action"], params=dict(raw.get("params") or {}), reads=list(raw.get("reads") or []), writes=[],
                   as_workflow=raw.get("as") == "workflow", tells_agent=list(raw.get("tells_agent") or []), unread=False, block=None,
                   answers=None, through=None)


def acting(wf) -> list:
    """Every step of ``wf`` that names an action: its own, its cancel's, and what an automation goes ``through``."""
    steps = [*wf.steps, *(getattr(wf, "on_cancel", None) or [])]
    return [*steps, *(t for s in steps if (t := getattr(s, "through", None)) is not None)]


def _step_sources(raw: dict, kind: str, step, where: str) -> tuple[list[dict], list[str]]:
    """A step's ``sources``: the documents its agent may search and read (``nova/sources.py`` ``parse_source``: ``type:Type``,
    ``tree:Type/id``, ``record:Type/id``, each of which may end ``@in_use``), checked in form only; that the types are
    there is checked where the workflow is loaded (``Hub.check_workflow``)."""
    if "sources" not in raw:
        return [], []
    from . import sources as srcs
    got = raw["sources"]
    if not isinstance(got, list) or not got:
        return [], [f"{where}: sources is the list of documents an agent doing the step may search and read, as "
                    f"\"type:Document@in_use\" (a type's records in force), \"tree:Type/id\" or \"record:Type/id\""]
    out, problems = [], []
    for r in got:
        try:
            spec = srcs.parse_source(r)
        except srcs.SourceError as exc:
            problems.append(f"{where}: sources: {exc}")
            continue
        if spec not in out:
            out.append(spec)
    if len(out) > srcs.MAX_SOURCES:
        problems.append(f"{where}: a step has at most {srcs.MAX_SOURCES} sources")
    if out and (kind != "task" or raw.get("block")):
        problems.append(f"{where}: sources is for a plain skill task an agent does, never a decision, a block or an "
                        f"automation")
    return out, problems


def _step_scratch(raw: dict, kind: str, where: str) -> tuple[dict | None, list[str]]:
    """A step's ``scratch``: ``true``, or ``{"expected": n}`` (how many sections the agent is to write, for the progress the
    work shows); the agent doing the step is given the scratchpad's three tools (``nova/scratch.py``)."""
    if "scratch" not in raw:
        return None, []
    from . import scratch as pad
    got = raw["scratch"]
    if got is True:
        got = {}
    ok = isinstance(got, dict) and set(got) <= {"expected"} and (
        "expected" not in got or (isinstance(got["expected"], int) and not isinstance(got["expected"], bool)
                                  and 1 <= got["expected"] <= pad.MAX_SECTIONS))
    if not ok:
        return None, [f"{where}: scratch is true (the agent keeps a scratchpad for the work), or {{\"expected\": n}} with the "
                      f"number of sections it will write, 1 to {pad.MAX_SECTIONS}"]
    if kind != "task" or raw.get("block"):
        return None, [f"{where}: scratch is for a plain skill task an agent does, never a decision, a block or an automation"]
    return dict(got), []


PARTS_DEFAULTS = {"calls": 12, "prompts": 3, "chars": 20000, "web_chars": 24000, "max": 50}   # web_chars: ``web_access.MAX_TOTAL``
PARTS_CAPS = {"calls": (1, 100), "prompts": (1, 10), "chars": (500, 100000), "web_chars": (1000, 200000), "max": (1, 100)}   # each budget: its least and most


def parts_entry(over: str, context) -> tuple[str, str | None] | None:
    """``in_parts.over`` as ``(the context entry, the field of it that holds the list or None)``: the entry is the longest one the
    step reads that ``over`` is, or is that and one field after a dot. None when it is neither."""
    for c in sorted(context, key=len, reverse=True):
        if over == c:
            return c, None
        if over.startswith(c + ".") and over[len(c) + 1:] and "." not in over[len(c) + 1:]:
            return c, over[len(c) + 1:]
    return None


def parts_list(data: dict, in_parts: dict):
    """The list ``in_parts.over`` names, in what a step reads (``data``: its context entries by name): the entry's value, or its field's.
    A list as the step reads it, or None when it is not there or is not a list."""
    at = parts_entry(in_parts["over"], list(data))
    if at is None:
        return None
    value = data[at[0]]
    if at[1] is not None:
        value = value.get(at[1]) if isinstance(value, dict) else None
    return value if isinstance(value, list) else None


def names_for(data: dict, over: str) -> list[str]:
    """The names a field's ``lines_for`` asks a line for each of: the list ``over`` names in what the step reads, each once and in its order;
    [] when there is none, or what is there is no list of names."""
    got = parts_list(data, {"over": over}) or []
    return list(dict.fromkeys(got)) if all(isinstance(n, str) and n.strip() for n in got) else []


def _step_in_parts(raw: dict, kind: str, step, where: str) -> tuple[dict | None, list[str]]:
    """A step's ``in_parts`` (``nova/agents/runner.py``, ``AgentRunner._parts``): the agent works through a list the step reads one
    element at a time. ``over`` names a context entry holding the list (or ``<entry>.<field>`` when the entry is a table holding it);
    ``key`` is the field of each element that names it (the name of its scratchpad section); ``notes`` are the parts of that section
    each element is to get; ``calls`` (reading calls), ``prompts``, ``chars`` (the element's own limit), ``web_chars`` (characters
    of web results one element may read, held by the hub: ``Engine._internet_keep``) and ``max`` (elements worked at most) are the budgets for each element, with their defaults.
    ``settle`` (optional) names the note that holds the element's research list (``nova/settle.py``): while a question on it is open and
    prompts are left, the agent is asked to carry on. Returns the step's setting with every default filled in."""
    if "in_parts" not in raw:
        return None, []
    from . import scratch as pad
    got = raw["in_parts"]
    allowed = {"over", "key", "notes", "settle", *PARTS_DEFAULTS}
    if not isinstance(got, dict) or set(got) - allowed:
        return None, [f"{where}: in_parts is a table of over, key, notes, settle and the budgets calls, prompts, chars, web_chars and max"]
    problems = []
    over, key = got.get("over"), got.get("key")
    if kind != "task" or raw.get("block"):
        problems.append(f"{where}: in_parts is for a plain skill task an agent does, never a decision, a block or an automation")
    if raw.get("for_each"):
        problems.append(f"{where}: in_parts works through a list inside one visit, and for_each makes one visit for each: use one of them")
    if not isinstance(over, str) or not over.strip():
        problems.append(f"{where}: in_parts.over names the context entry that holds the list")
    else:
        if parts_entry(over, step.context) is None:
            problems.append(f"{where}: in_parts.over {over!r} is not one of the step's context entries "
                            f"({', '.join(step.context) or 'it has none'}), nor one field of one")
    if not isinstance(key, str) or not key.strip():
        problems.append(f"{where}: in_parts.key names the field of each element that names it")
    notes = got.get("notes")
    if isinstance(notes, str):   # a list of lines under ``notes`` is read as the prose it is, joined by newlines (``remarks.PROSE``)
        notes = notes.split("\n") if notes else []
    if not isinstance(notes, list) or not notes:
        problems.append(f"{where}: in_parts.notes lists the parts each element's section is to hold")
    else:
        bad = [pad.name_problem(n, "note", pad.MAX_PART_NAME) for n in notes]
        if any(bad):
            problems.append(f"{where}: in_parts.notes: {next(b for b in bad if b)}")
        elif len(set(notes)) != len(notes):
            problems.append(f"{where}: in_parts.notes names a part twice")
        elif len(notes) > pad.MAX_PARTS:
            problems.append(f"{where}: in_parts.notes names {len(notes)} parts and a section holds at most {pad.MAX_PARTS}")
    out = {"over": over, "key": key, "notes": list(notes) if isinstance(notes, list) else []}
    if "settle" in got:
        if not isinstance(got["settle"], str) or got["settle"] not in out["notes"]:
            problems.append(f"{where}: in_parts.settle names one of its notes: the one that holds the element's research list")
        out["settle"] = got["settle"]
    for name, default in PARTS_DEFAULTS.items():
        v = got.get(name, default)
        low, high = PARTS_CAPS[name]
        if not isinstance(v, int) or isinstance(v, bool) or not low <= v <= high:
            problems.append(f"{where}: in_parts.{name} is a whole number from {low} to {high}")
        out[name] = v
    return (None if problems else out), problems


def _requires_links(raw, where: str) -> tuple[list[dict], list[str]]:
    """``requires_links = ["results", { rel = "encounter", from = "Observation", min = 2 }]``: the run's record must
    have, before the step is done, at least ``min`` (1) links of each rel: from it (a link it allows, or a reference
    field's), or with ``from``, to it from records of that type (a lab result naming this visit). On a gate,
    ``outcomes`` limits it to those decisions (a referral is sent only with its letter; it is cancelled without one)."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], [f"{where}: requires_links is a list of rels, or of tables {{rel, from, min}}"]
    out, problems = [], []
    for x in raw:
        x = {"rel": x} if isinstance(x, str) else x
        if not isinstance(x, dict) or not isinstance(x.get("rel"), str) or not x["rel"]:
            problems.append(f"{where}: requires_links: each is a rel, or a table with one")
            continue
        bad = set(x) - {"rel", "from", "min", "outcomes"}
        if bad:
            problems.append(f"{where}: requires_links {x['rel']!r}: unknown key {', '.join(sorted(bad))}")
        n = x.get("min", 1)
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            problems.append(f"{where}: requires_links {x['rel']!r}: min is a whole number, 1 or more")
            n = 1
        if "from" in x and not (isinstance(x["from"], str) and x["from"]):
            problems.append(f"{where}: requires_links {x['rel']!r}: from is the record type the links come from")
        outs = x.get("outcomes")
        if outs is not None and not (isinstance(outs, list) and all(isinstance(o, str) for o in outs)):
            problems.append(f"{where}: requires_links {x['rel']!r}: outcomes is a list of the gate's outcomes")
            outs = None
        out.append({"rel": x["rel"], "from": x.get("from") or None, "min": n, "outcomes": outs})
    return out, problems


MAX_WARN = 5  # the providers one step's ``warn`` may name


@dataclass
class Step:
    id: str
    title: str
    kind: str
    after: list[str] = field(default_factory=list)
    when: str | None = None
    risk: str = "low"
    skill: str | None = None
    instructions: str = ""
    context: list[str] = field(default_factory=list)
    own_record_only: bool = False  # record:<class> gives the run's record and its subject only, not the others
    # a person's step: the short line its "What this step reads" box says in place of the earlier work's answers it
    # reads (that work is the record's own file, say); the rest of what it reads, and any outside-words callout, stay
    context_note: str = ""
    fields: list[dict] = field(default_factory=list)
    review_of: str | None = None
    not_by: list[str] = field(default_factory=list)
    outcomes: list[str] = field(default_factory=list)
    signer: str = "any"
    meaning: str = ""
    meanings: dict = field(default_factory=dict)   # outcome -> what signing that outcome says
    meanings_if_did: dict = field(default_factory=dict)  # earlier step -> what signing says when its doer signs
    checked: bool = False            # a gate: its skill's guard checks the decision before it is signed (the answer is {outcome, comment})
    say_why: list = field(default_factory=list)    # the gate's outcomes whose decision needs a comment (a send-back, a withdrawal)
    why_words: dict = field(default_factory=dict)  # outcome of say_why -> what its comment is for, when it is not why ("give the receipt")
    # the gate's outcomes decided without a signature (a decline: a send-back, a return): recorded, by whom and with the
    # comment, in the history, but no passphrase is asked and no signature is made; every other outcome is signed
    unsigned: list = field(default_factory=list)
    agent_criteria: str | None = None
    action: str | None = None
    params: dict = field(default_factory=dict)
    reads: list[str] = field(default_factory=list)   # an automation's action that asks Nova while it runs: the record types it may ask for here
    writes: list[str] = field(default_factory=list)   # and those it may change here, besides what it sets on its own record
    # after an agent's step: the action reads and changes what it and the step both name, as the workflow (``nova/agent_writes.py``), and
    # ``tells_agent`` names each flow from what the agent may not read to what it may (``Batch -> Submission.summary``)
    as_workflow: bool = False
    tells_agent: list[str] = field(default_factory=list)
    # the action an agent's answer goes through before this automation writes what it gave back (``nova/through.py``): an automation of
    # its own that runs nowhere but inside this one
    through: "Step | None" = None
    persons_only: bool = False
    # a person's step: who may take it, as gates (``nova/gates.py``), whichever words its workflow says it in; the two facts
    # above, ``persons_only`` and ``not_by``, are what they come to. ``own_gates``: those it is written with
    gates: list[dict] = field(default_factory=list)
    own_gates: list[dict] = field(default_factory=list)
    from_their_chat: bool = False    # work given to whoever has the record alone: a chat acting for that very person may do it for them (``acting._their_own``)
    block: str | None = None
    due: str | None = None
    escalate_to: str | None = None
    # a person's step whose work only these roles reassign (besides whoever has it): not the step's escalation role and
    # not every policy owner. Empty: as before (the escalation roles and policy owners)
    reassign_by: list[str] = field(default_factory=list)
    priority: str = "normal"         # "urgent" puts the work at the top of every queue, marked as urgent
    assign_to: str | None = None
    default_to: list[str] = field(default_factory=list)   # who the dialog offers first and the work goes to when no move picked: "mover", or a placeholder naming a member
    people_role: str | None = None   # who gets an agent's work here when it goes back to people (rejected, given up)
    for_each: str | None = None      # an automation runs its action once per item of this list
    where: str | None = None         # ... for the items where this holds (over ``each`` and ``each_record``)
    until: str | None = None         # a wait step: done when this holds (for every item of for_each, if given)
    wait_for: str | None = None      # a wait step: done after this long (``for = "3d"``)
    at: str | None = None            # a wait step: done at this moment (``at = "{{input.appointment}} - 1d"``)
    timeout: str | None = None       # a wait with until: done anyway, as timed out, after this long
    state: str | None = None         # the lifecycle state the run's record moves to when this step is done
    moves: list = field(default_factory=list)  # states a person may move the record to on its page meanwhile
    # links the run's record must have before a person's step is done: [{rel, from, min}] (``requires_links``)
    requires_links: list[dict] = field(default_factory=list)
    # written as states and edges (``nova/states.py``): the steps a skip carries over from (None: ``after``),
    # the edge an automation runs on, the state a person's work is done in, and its outcomes' conditions and words
    needs: list | None = None
    on_edge: str | None = None
    edge_label: str | None = None    # the words of the one edge a task with one way on does: its button says them
    at_state: str | None = None
    held: bool = False               # the task's move is kept when asked for, and made once its way's automations have run
    exits: list = field(default_factory=list)   # the edges out of its state (``access`` may list who takes each one)
    workflow: str = ""               # the id of the workflow it is a step of, set when the workflow is read
    outcome_when: dict = field(default_factory=dict)
    outcome_labels: dict = field(default_factory=dict)
    route: list = field(default_factory=list)  # an automated state's choice of edge: [[edge, when]], the first that holds
    # what an agent that reads outside words may read of the web in this step: "search", "fetch", "mcp:<server id>"
    # (``nova/web_access.py``); and, on an edge's automation, that it sends the agent's words unread (the workflow's
    # check, ``web_access.work_problems``, says where that may be)
    internet: list = field(default_factory=list)
    # beside ``internet``: the step can be done without the web. While the server's internet access is off an agent takes it with no
    # internet tool, and is told so, as is whoever reads what it wrote; without it such a step waits for a person
    internet_optional: bool = False
    unread: bool = False
    refuses: bool = False        # on an edge's automation: when it fails, the answer that took the edge is refused in its words
    subtasks: str | None = None  # a task done as sub-tasks, one after the other: the provider that lists what is left
    answers: str | None = None   # on the script that keeps a task's answer in its state (``save``): that task
    follows: list = field(default_factory=list)   # work done in order: the piece before it in its state, and the script that keeps its answer
    # the organization's own documents an agent doing this step may search and read (``nova/sources.py``: a list of
    # ``{kind, ref | type, in_use?}``), and whom it searches for (``sources_for``: a member, a template as ``assign_to``)
    sources: list = field(default_factory=list)
    sources_for: str | None = None
    # a scratchpad for the agent doing this step (``nova/scratch.py``): ``{}``, or ``{"expected": n}`` when the number of
    # sections it will hold is known; None: the step gives none
    scratch: dict | None = None
    # the agent works through a list the step reads one element at a time, with budgets for each (``_step_in_parts``); None: it does not
    in_parts: dict | None = None
    # a task whose answer is asked field by field from a list of field specs the run holds (``fields_from``:
    # ``<work>.<field>``, what an earlier step or action wrote: a document's own fill-in fields), else as written
    fields_from: str | None = None
    # what a person is warned of before doing a task or deciding (``warn``: a data provider's name, or a list of them; their
    # words are shown in the step's dialog, in that order, and never refuse it)
    warn: str | list | None = None
    # the screen of its record that whoever ends the work fills in, whichever way it ends (its name on the record: ``Hub.screen_for``);
    # a way out may give one of its own (``screen`` on the edge)
    screen: str | list | None = None   # (or a list of {"when", "screen"}: ``states.screen_name``)
    # who takes the step's work is not written on it: it is the groups that take the exits out of its state, which the
    # organization's ``access`` lists and a person may change. A step read by a hub is given that hub's way of finding
    # them (``Hub.work_takers``), a step read from files the pack's (``Pack.step_takers``); read alone, it has none.
    _resolve: object = field(default=None, repr=False, compare=False)
    _waits: object = field(default=None, repr=False, compare=False)   # which of them the work waits for (``Hub.waits_under``)
    # whether the step reads what an action that fetches from the internet answered, as the hub that read it says now
    _fetched: object = field(default=None, repr=False, compare=False)
    # the permission specification of the space that the record of the run is in, where the workflow is read for a run (``Hub.placed``)
    under: str | None = field(default=None, repr=False, compare=False)
    # the scheme the type its workflow is about was given for its own, and the schemes that one was copied from
    # (``Hub.own_scheme``): a step read by a hub that names one of those goes on reading that type's records
    _own: object = field(default=None, repr=False, compare=False)

    def warns(self) -> list[str]:
        """The data providers ``warn`` names, in the order their words are said."""
        return [self.warn] if isinstance(self.warn, str) else list(self.warn or [])

    def gives(self, scheme: str) -> set[str]:
        """The schemes whose records ``record:<scheme>`` in this step's context gives: that one, and the own one of the type
        its workflow is about when it is a copy of that one."""
        own, copied = self._own() if self._own is not None else ("", ())
        return {scheme, own} if scheme in copied else {scheme}

    @property
    def schemes(self) -> set[str]:
        """Every scheme whose records the step's context reads (``record:<scheme>``): whoever does the step may view each."""
        return {x for c in self.context if c.startswith("record:") for x in self.gives(c[7:])}

    @property
    def reads_fetched(self) -> bool:
        return bool(self._fetched(self)) if self._fetched is not None else False

    @property
    def takers(self) -> list[str]:
        """The groups that take this step's work, as the hub or pack that read it says now, in order."""
        return list(self._resolve(self)) if self._resolve is not None else []

    @property
    def role(self) -> str | None:
        """The group the work waits for (the first that takes it and can do it), to name and to hold the item; None when no group
        takes it, or when it is taken by everyone alone (``everyone`` is every person, not a group that holds work: given to one
        person by name, it is that person's own)."""
        if self._waits is not None:
            return self._waits(self)
        return next((g for g in self.takers if g != "everyone"), None)

    @property
    def agents_may(self) -> bool:
        """A task an agent may do. A decision (a gate) is a signature, and is offered to people only."""
        return not self.persons_only and self.kind != "gate"

    def signs(self, outcome) -> bool:
        """Whether deciding this outcome is a signature: every outcome of a gate is, but those it lists as unsigned
        (a decline, recorded in the history with its comment and no signature)."""
        return self.kind == "gate" and outcome not in self.unsigned


@dataclass
class Workflow:
    id: str
    title: str
    summary: str
    record: str | None
    event: str | None
    inputs: list[dict]
    steps: list[Step]
    source: str = ""
    when: str | None = None          # trigger.when: a condition over ``event`` (and ``record`` for record events)
    schedule: str | None = None
    for_each: str | None = None      # a record type: one run per matching record when the schedule fires
    in_spaces: bool = False          # trigger.in_spaces: the schedule starts one run in each space that uses it (nova/space_starts.py)
    where: str | None = None         # trigger.where: a condition over ``record`` (and ``scope``) for for_each, or an event
    ends_when_not: bool = False      # trigger.ends_when_not: an untouched run is withdrawn once its record leaves ``where``
    where_says: str | None = None    # trigger.where_says: the words a start refused by ``where`` gives
    start_guard: str | None = None   # trigger.start_guard: the guard (GUARDS) that may refuse a start in its own words
    offer_by_guard: bool = False     # trigger.offer_by_guard: the guard also decides whether a record's page offers the start
    start_note: str | None = None    # trigger.start_note: the guard (GUARDS) that says something above the start's form
    start_check: str | None = None   # trigger.start_check: the action that may refuse a start in its own words (nova/gates.py)
    start_note_check: str | None = None   # trigger.start_note_check: the action whose words are shown above the start's form
    deadline: str | None = None      # [deadline] within: a run still open this long after it started is late
    deadline_escalate_to: str | None = None  # [deadline] escalate_to: the group told when it is
    one_open_per: str | None = None  # trigger.one_open_per: "record" or "input.<name>": one open run per value
    allow_duplicate: bool = False    # trigger.allow_duplicate: the starter may confirm another one anyway
    one_open_while: str | None = None  # trigger.one_open_while: ...only while the open run's record is so
    new_record: dict = field(default_factory=dict)  # [new_record]: started on its subject, the record it makes
    one_open_within: str | None = None  # trigger.one_open_within: ...only an open run started this recently
    one_open_same: list = field(default_factory=list)  # trigger.one_open_same: ...and with these same inputs
    on_cancel: list = field(default_factory=list)  # [[on_cancel]]: actions run in the transaction that cancels a run
    cancel_by: list = field(default_factory=list)  # cancel_by: roles that take cancelling over once their step is claimed
    shape: dict = field(default_factory=dict)  # written as states and edges: {start, states, edges} (states.py)
    usual: bool = False   # usual: the one a new record of ``record`` follows, where its type's text names none (nova/workflow_says.py)
    begins: dict = field(default_factory=dict)  # start.when, start.again: which records start a run
    only_makes: dict = field(default_factory=dict)  # only_makes: {type id: words}: records nobody makes but this (nova/workflow_says.py)
    change_kind_by: dict = field(default_factory=dict)  # change_kind_by: {type id: {"fields", "roles"}}: who changes a record's kind
    agent_drafts: bool | dict | None = None  # agent_drafts: may an agent be asked to write beside whoever has a record (workflow_says)
    stands_in: dict = field(default_factory=dict)  # stands_in: {type id: workflow id}: this runs for its records in that one's place
    under: str | None = field(default=None, repr=False, compare=False)   # as its steps' (``Step.under``)

    @property
    def makes(self) -> str | None:
        """The start automation that makes the run's record when it is started with none (``start.makes``), or None."""
        return ((self.shape or {}).get("start") or {}).get("makes")

    def moves_order(self) -> tuple:
        """Which pieces of work move the record as they end, and which keep their move for later: one text compiles to different
        steps in the two orders (``moves_after``), so whatever is kept by the text is kept by this too."""
        return tuple((s.id, s.held) for s in self.steps if s.state and s.at_state)

    def step(self, sid: str) -> Step:
        for s in self.steps:
            if s.id == sid:
                return s
        raise KeyError(sid)


# not_by names, besides earlier steps: whoever started the run, and whoever created or changed the run's record
NOT_BY_PEOPLE = ("run", "record.editors")
NAMED_EDITORS = re.compile(r"record\.([A-Za-z_][A-Za-z0-9_]*)\.editors")  # whoever wrote the records a field names
NAMED_MEMBERS = re.compile(r"record\.([A-Za-z_][A-Za-z0-9_]*)")  # whoever a member field of the record names


def not_by_people(name: str) -> bool:
    """Whether a not_by name is people, not an earlier step: ``run``, ``record.editors``, ``record.<field>.editors``,
    ``record.<field>``."""
    return name in NOT_BY_PEOPLE or bool(NAMED_EDITORS.fullmatch(name) or NAMED_MEMBERS.fullmatch(name))


def moves_after(row: dict) -> bool:
    """Whether a version row's workflow moves the record after a way's automations. A version that was never in force is
    read so; one that was keeps the order it came into force with (``moves_after``, set then: nova/hub.py)."""
    return row.get("status") not in ("active", "retired") or row.get("moves_after") is True


def parse(source: str, catalog=None, after: bool = True) -> Workflow:
    """Parse and validate a workflow. ``catalog`` (a Pack) checks roles, skills, actions and record types. Every
    version is read by the same rules, whenever it was approved: one in force that a newer rule refuses is not read
    (``Hub.workflows`` leaves it out and says why) until a version that passes is approved."""
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"The workflow is {exc}"]) from None
    problems: list[str] = []
    wid = str(doc.get("id", ""))
    if not ID.fullmatch(wid) or wid in RESERVED_IDS:
        problems.append("id: give the workflow an id of lower-case letters, digits and dashes (not 'new')")
    if not doc.get("title"):
        problems.append("title: give the workflow a title")
    from .states import placed, screen_name, unknown
    problems += unknown("workflow", doc, "workflow", ("steps",))  # steps: refused below, in words of its own
    trig = doc.get("trigger", {}) or {}
    if not isinstance(trig, dict):
        problems.append("trigger: a table ([trigger]) saying who may start it, and on what event or schedule")
        trig = {}
    problems += unknown("trigger", trig, "trigger")
    for key in ("when", "where"):
        if trig.get(key):
            try:
                expr.check(trig[key])
            except expr.ExprError as exc:
                problems.append(f"trigger.{key}: {exc}")
    if trig.get("schedule") and schedule_problem(trig["schedule"]):
        problems.append(schedule_problem(trig["schedule"]))
    deadline = doc.get("deadline") or {}
    if not isinstance(deadline, dict):
        problems.append("deadline: a table with within = \"5d\" and, if you like, escalate_to = \"<group>\"")
        deadline = {}
    if deadline:
        if set(deadline) - {"within", "escalate_to"}:
            problems.append("deadline: takes within (how long a run may take) and escalate_to (the group told when "
                            "it takes longer)")
        if duration_seconds(deadline.get("within", "")) is None:
            problems.append("deadline: within is how long a run may take, a duration like '4h', '5d' or '2w'")
    one = trig.get("one_open_per")
    if one is not None and not (isinstance(one, str) and (one in ("record", "subject") or one.startswith("input."))):
        problems.append("trigger.one_open_per: \"record\", \"subject\" or \"input.<name>\", the value only one "
                        "open run may have at a time")
        one = None
    while_ = trig.get("one_open_while")
    if while_ is not None:
        if not one or not isinstance(while_, str):
            problems.append("trigger.one_open_while: a condition over record (the open run's record), with "
                            "one_open_per")
            while_ = None
        else:
            try:
                expr.check(while_)
            except expr.ExprError as exc:
                problems.append(f"trigger.one_open_while: {exc}")
    within = trig.get("one_open_within")
    if within is not None and (not one or duration_seconds(str(within)) is None):
        problems.append("trigger.one_open_within: a duration like '10m', with one_open_per: only a run started "
                        "that recently counts (the same submission twice, not a new concern)")
        within = None
    same = trig.get("one_open_same") or []
    names = {str(i.get("name")) for i in doc.get("input", []) or []}
    if not isinstance(same, list) or not one or not all(
            isinstance(x, str) and x.startswith("input.") and x[6:] in names for x in same):
        if same:
            problems.append("trigger.one_open_same: a list of the workflow's inputs (\"input.<name>\"), with "
                            "one_open_per: only an open run with the same values counts")
        same = []
    new_record = doc.get("new_record") or {}
    if not isinstance(new_record, dict) or not all(isinstance(k, str) for k in new_record):
        problems.append("new_record: a table of field = value (placeholders over run and input), the record a run "
                        "started on its subject makes")
        new_record = {}
    if new_record and not doc.get("record"):
        problems.append("new_record: the workflow is about a record; say which type (record = ...)")
    if one == "record" and not doc.get("record"):
        problems.append("trigger.one_open_per: \"record\" needs a record the workflow is about")
    if one and one.startswith("input.") and one[6:] not in {str(i.get("name")) for i in doc.get("input", []) or []}:
        problems.append(f"trigger.one_open_per: {one[6:]!r} is not one of the workflow's inputs")
    if "allow_duplicate" in trig and not isinstance(trig["allow_duplicate"], bool):
        problems.append("trigger.allow_duplicate: true or false")
    if trig.get("allow_duplicate") is True and not one:
        problems.append("trigger.allow_duplicate: lets a starter start another run anyway; it needs one_open_per")
    if "in_spaces" in trig and not isinstance(trig["in_spaces"], bool):
        problems.append("trigger.in_spaces: true or false")
    elif trig.get("in_spaces"):
        made = isinstance(doc.get("start"), dict) and doc["start"].get("makes")
        if not (trig.get("schedule") and doc.get("record") and made):
            problems.append("trigger.in_spaces: the clock starts it in each space that uses it, so it needs a schedule, a record, and a start "
                            "that makes that record (\"makes\")")
        if trig.get("for_each"):
            problems.append("trigger.in_spaces: for_each starts one run for each record, in_spaces one for each space: keep one of them")
        if trig.get("event"):
            problems.append("trigger.in_spaces: an event names no space to start in: keep the event or in_spaces")
    if trig.get("for_each") and not trig.get("schedule"):
        problems.append("trigger.for_each: needs a schedule (one run per record each time it fires)")
    if trig.get("where") and not trig.get("for_each") and not (doc.get("record") and not trig.get("schedule")):
        problems.append("trigger.where: says which records of for_each get a run, or which records of its own type "
                        "a workflow started by hand or on an event is for; add for_each, or a record and no schedule")
    if "ends_when_not" in trig and not isinstance(trig["ends_when_not"], bool):
        problems.append("trigger.ends_when_not: true or false")
    elif trig.get("ends_when_not") is True and not (trig.get("where") and doc.get("record")):
        problems.append("trigger.ends_when_not: withdraws a run whose record no longer meets trigger.where; it needs "
                        "a where and a record the workflow is about")
    says = trig.get("where_says")
    if says is not None and not (isinstance(says, str) and says.strip() and trig.get("where")):
        problems.append("trigger.where_says: the words a start is refused in when trigger.where does not hold, e.g. "
                        "\"publish the page first\"; it needs a where")
        says = None
    start_guard = trig.get("start_guard")
    if start_guard is not None and not (isinstance(start_guard, str) and start_guard.strip()):
        problems.append("trigger.start_guard: the name of a guard (in a pack.py's GUARDS) that may refuse a start in "
                        "its own words")
        start_guard = None
    start_note = trig.get("start_note")
    if start_note is not None and not (isinstance(start_note, str) and start_note.strip()):
        problems.append("trigger.start_note: the name of a guard (in a pack.py's GUARDS) that says something above the start's form")
        start_note = None
    checks = {}
    for key, does in (("start_check", "may refuse a start"), ("start_note_check", "says something above the start's form")):
        named = trig.get(key)
        if named is not None and not (isinstance(named, str) and named.strip() and not named.startswith("own.")):
            problems.append(f"trigger.{key}: the id of the action that {does}")
            named = None
        checks[key] = named or None
    if trig.get("offer_by_guard") not in (None, True, False):
        problems.append("trigger.offer_by_guard: true or false")
    elif trig.get("offer_by_guard") is True and not start_guard:
        problems.append("trigger.offer_by_guard: the guard that decides whether a page offers the start is the trigger's "
                        "start_guard; it needs one")
    inputs = []
    for spec in doc.get("input", []) or []:
        since = len(problems)
        problems += check_spec(spec)
        placed(problems, since, "input")
        if spec.get("name"):
            inputs.append(normalize(spec))
    if "steps" in doc:  # the form workflows were once written in: its steps are what the states and edges compile to
        raise DefinitionError(problems + [
            "steps: a workflow is written as its record's states and the edges between them ([start], [[state]], "
            "[[edge]]), not as a list of [[steps]]. See \"States and edges\" in docs/workflows.md."])
    from .states import compile_states
    doc["steps"], shape = compile_states(doc, problems, after)
    if not doc["steps"] and not problems:
        problems.append("state: a workflow written as states and edges needs at least one state with its work")
    steps: list[Step] = []
    seen = set()
    for i, raw in enumerate(doc.get("steps", []) or []):
        since = len(problems)
        sid = str(raw.get("id", ""))
        where = f"step {sid or i + 1}"
        if not ID.fullmatch(sid):
            problems.append(f"{where}: an id is lower-case letters, digits and dashes")
        if sid in seen:
            problems.append(f"{where}: two steps share this id")
        if sid in ("run", "input", "record", "each", "each_record"):
            problems.append(f"{where}: run, input, record, each and each_record are reserved names")
        seen.add(sid)
        kind = raw.get("kind", "task")
        if kind not in KINDS:
            problems.append(f"{where}: kind is one of {', '.join(KINDS)}")
            placed(problems, since, *raw["place"])
            continue
        flds = []
        for spec in raw.get("fields", []) or []:
            problems += [f"{where}: {p}" for p in check_spec(spec)]
            if spec.get("name"):
                flds.append(normalize(spec))
        step = Step(
            id=sid, title=str(raw.get("title") or sid), kind=kind,
            after=list(raw.get("after", []) or []), when=raw.get("when"), risk=raw.get("risk", "low"),
            skill=raw.get("skill"), instructions=str(raw.get("instructions", "")).strip(),
            context=list(raw.get("context", []) or []), own_record_only=bool(raw.get("own_record_only", False)),
            context_note=raw["context_note"].strip() if isinstance(raw.get("context_note"), str) else "",
            fields=flds, review_of=raw.get("review_of"),
            not_by=list(raw.get("not_by", []) or []), outcomes=list(raw.get("outcomes", []) or []),
            signer=raw.get("signer", "any"), meaning=str(raw.get("meaning", "")).strip(),
            meanings={str(k): str(v).strip() for k, v in (raw.get("meanings") or {}).items()} if isinstance(raw.get("meanings"), dict) else {},
            meanings_if_did={str(k): str(v).strip() for k, v in (raw.get("meanings_if_did") or {}).items()}
            if isinstance(raw.get("meanings_if_did"), dict) else {},
            checked=raw.get("checked") is True,
            say_why=[str(o) for o in raw["say_why"]] if isinstance(raw.get("say_why"), list) else [],
            why_words={str(k): str(v).strip() for k, v in raw["why_words"].items()} if isinstance(raw.get("why_words"), dict) else {},
            unsigned=[str(o) for o in raw["unsigned"]] if isinstance(raw.get("unsigned"), list) else [],
            agent_criteria=raw.get("agent_criteria"), action=raw.get("action"), params=dict(raw.get("params", {}) or {}),
            persons_only=bool(raw.get("persons_only", False)), from_their_chat=raw.get("from_their_chat") is True, gates=raw.get("gates") or [], own_gates=raw.get("own_gates") or [], block=raw.get("block") or None,
            due=raw.get("due"), escalate_to=raw.get("escalate_to"), priority=raw.get("priority", "normal"), assign_to=raw.get("assign_to"),
            default_to=([raw["default_to"]] if isinstance(raw.get("default_to"), str) else [str(x) for x in raw["default_to"]]
                        if isinstance(raw.get("default_to"), list) else []),
            reassign_by=[str(r) for r in raw["reassign_by"]] if isinstance(raw.get("reassign_by"), list) else [],
            people_role=raw.get("people_role") or None, for_each=raw.get("for_each") or None, where=raw.get("where") or None,
            until=raw.get("until") or None, wait_for=raw.get("for") or None, at=raw.get("at") or None,
            timeout=raw.get("timeout") or None, state=raw.get("state") or None,
            moves=list(raw.get("moves") or []) if isinstance(raw.get("moves") or [], list) else [None],
            needs=raw.get("needs"), on_edge=raw.get("on_edge"), edge_label=raw.get("edge_label") or None, at_state=raw.get("at_state"), held=raw.get("held") is True,
            exits=[str(x) for x in raw.get("exits") or []] if isinstance(raw.get("exits") or [], list) else [],
            outcome_when=dict(raw.get("outcome_when") or {}), outcome_labels=dict(raw.get("outcome_labels") or {}),
            route=[list(r) for r in raw.get("route") or []] if isinstance(raw.get("route") or [], list) else [],
            internet=list(raw.get("internet") or []) if isinstance(raw.get("internet") or [], list) else [None],
            internet_optional=raw.get("internet_optional") is True, unread=raw.get("unread") is True, refuses=raw.get("refuses") is True, answers=raw.get("answers") or None,
            reads=[str(t) for t in raw["reads"]] if isinstance(raw.get("reads"), list) else [],
            writes=[str(t) for t in raw["writes"]] if isinstance(raw.get("writes"), list) else [],
            as_workflow=raw.get("as") == "workflow",
            tells_agent=[str(t) for t in raw["tells_agent"]] if isinstance(raw.get("tells_agent"), list) else [],
            subtasks=raw.get("subtasks") or None, follows=[str(x) for x in raw.get("follows") or []])
        step.sources, more = _step_sources(raw, kind, step, where)
        problems += more
        step.scratch, more = _step_scratch(raw, kind, where)
        problems += more
        step.in_parts, more = _step_in_parts(raw, kind, step, where)
        problems += more
        if step.in_parts and step.scratch is None:   # working in parts keeps each element's conclusions in the scratchpad
            step.scratch = {}
        if "fields_from" in raw:
            ff = raw["fields_from"]
            if not (isinstance(ff, str) and FIELDS_FROM.fullmatch(ff.strip())):
                problems.append(f"{where}: fields_from names where the run holds the task's field specs, as "
                                f"<work>.<field> (\"fields.form\") provider:<name>.<key> or action:<id>.form, not a template")
            elif kind != "task" or raw.get("block"):
                problems.append(f"{where}: fields_from is for a task a person or an agent answers, not a decision, "
                                f"a block or an automation")
            else:
                step.fields_from = ff.strip()
        if "warn" in raw:
            names = raw["warn"] if isinstance(raw["warn"], list) else [raw["warn"]]
            if not (1 <= len(names) <= MAX_WARN and all(isinstance(n, str) and re.fullmatch(r"(action:)?[a-z][a-z0-9_.\-]*", n.strip()) for n in names)):
                problems.append(f"{where}: warn names a data provider whose words warn whoever does the step, or a list of at most {MAX_WARN} of them")
            elif kind not in ("task", "gate"):
                problems.append(f"{where}: warn is for a person's step (a task or a decision)")
            else:
                names = list(dict.fromkeys(n.strip() for n in names))
                step.warn = names if isinstance(raw["warn"], list) else names[0]
        if (screen := screen_name(raw, where, problems)) is not None:
            if kind == "gate":
                problems.append(f"{where}: screen: a decision signs the record as it was read: ask the screen on the work before it, or on a "
                                f"way out that is not signed (unsigned)")
            elif kind != "task":
                problems.append(f"{where}: screen is for a task: nobody fills one in here")
            elif raw.get("for_each") or raw.get("subtasks"):
                problems.append(f"{where}: screen: the work is done more than once (for_each, subtasks), and a record has one value for "
                                f"each of its fields")
            else:
                step.screen = screen
        step.sources_for = str(raw["sources_for"]).strip() or None if isinstance(raw.get("sources_for"), str) else None
        if "sources_for" in raw and (not step.sources_for or not step.sources):
            problems.append(f"{where}: sources_for is the member the sources are searched for, as a template "
                            f"({{{{record.keeper}}}}), on a step that names sources")
        if "internet" in raw and not (isinstance(raw["internet"], list) and raw["internet"]
                                      and all(isinstance(n, str) and (n in ("search", "fetch") or re.fullmatch(
                                          r"mcp:[a-z][a-z0-9_-]{0,31}", n)) for n in raw["internet"])):
            problems.append(f"{where}: internet is the list of what the step may read of the web: \"search\", "
                            f"\"fetch\" and \"mcp:<server id>\" (not true: the step names each)")
            step.internet = []
        if step.internet and (kind != "task" or step.block):
            problems.append(f"{where}: internet is for a plain skill task an agent does, never a decision, a block or "
                            f"an automation")
        if "internet_optional" in raw and (raw["internet_optional"] is not True or not step.internet):
            problems.append(f"{where}: internet_optional is true, beside internet (the step can be done without the web, "
                            f"so an agent takes it while the server's internet access is off), or left out")
            step.internet_optional = False
        if "unread" in raw and (raw["unread"] is not True or kind != "automation"):
            problems.append(f"{where}: unread is true, on an automation of an edge (it sends an agent's words as they "
                            f"are, and says so)")
        if "reads" in raw and (kind != "automation" or not step.action or not isinstance(raw["reads"], list) or not all(isinstance(t, str) and t for t in raw["reads"])):
            problems.append(f"{where}: reads is the list of the record types its action may ask Nova for while it runs, on an automation with an action")
        if "writes" in raw and (kind != "automation" or not step.action or not isinstance(raw["writes"], list) or not all(isinstance(t, str) and t for t in raw["writes"])):
            problems.append(f"{where}: writes is the list of the record types its action may change while it runs, on an automation with an action")
        shown_by_own = kind == "task" and any(str(c).startswith("action:") for c in step.context)   # (``nova/context_actions.py``)
        if "as" in raw and (not shown_by_own and (kind != "automation" or not step.action) or raw["as"] != "workflow"):
            problems.append(f"{where}: as is \"workflow\", on an automation with an action of the organization's own (it reads and changes "
                            f"what the action and the step name, after an agent's step), or on a task whose context names one")
        if "tells_agent" in raw and (not step.as_workflow or not isinstance(raw["tells_agent"], list) or not all(isinstance(t, str) for t in raw["tells_agent"])):
            problems.append(f"{where}: tells_agent is beside as: workflow, the list of flows such as \"Batch -> Submission.summary\" (on a task, "
                            f"of what an agent is given, such as \"Batch.note\")")
        if "through" in raw:
            step.through = _through(raw["through"], step, where, problems) if raw.get("unread") is True and kind == "automation" else None
            if step.through is None and not (raw.get("unread") is True and kind == "automation"):
                problems.append(f"{where}: through goes with unread = true: it is for writing what an agent answered before anybody has read it")
        step.requires_links, more = _requires_links(raw.get("requires_links"), where)
        problems += more
        for need in step.requires_links:
            if need["outcomes"] is not None and (kind != "gate" or set(need["outcomes"]) - set(step.outcomes)):
                problems.append(f"{where}: requires_links {need['rel']!r}: outcomes names the gate's own outcomes "
                                f"({', '.join(step.outcomes) or 'none'})")
        if step.requires_links and (kind not in ("task", "gate") or not doc.get("record")):
            problems.append(f"{where}: requires_links is for a person's step (a task or a gate) of a workflow about "
                            f"a record")
        if not all(isinstance(m, str) and m for m in step.moves):
            problems.append(f"{where}: moves lists the lifecycle states a person may move the record to while this "
                            f"step is open, e.g. moves = [\"on-hold\"]")
            step.moves = []
        if step.moves and (kind not in ("task", "gate", "wait") or not doc.get("record")):
            problems.append(f"{where}: moves is for a person's step or a wait of a workflow about a record")
        if step.state is not None and not isinstance(step.state, str):
            problems.append(f"{where}: state is the lifecycle state the record moves to when the step is done")
        if step.state and not doc.get("record"):
            problems.append(f"{where}: state moves the run's record; the workflow is about none")
        hidden = sorted(set(step.params) & {"when", "after", "until", "due", "escalate_to", "timeout", "for_each"})
        if hidden:  # written after its params table in TOML, a step setting silently becomes a parameter
            problems.append(f"{where}: {', '.join(hidden)} is a step setting, not a parameter: put it above its "
                            f"params table, with its other settings")
        if step.for_each and kind not in ("automation", "wait", "task"):
            problems.append(f"{where}: for_each is for automations, waits and tasks (a task once per person)")
        if step.where and kind != "automation":
            problems.append(f"{where}: where is for automations")
        timed = [k for k, v in (("until", step.until), ("for", step.wait_for), ("at", step.at)) if v]
        if kind == "wait" and not timed:
            problems.append(f"{where}: a wait needs until, the condition it waits for, e.g. "
                            f"\"each_record.status == 'approved'\"; or for, how long it waits, e.g. \"3d\"; or at, "
                            f"when it ends, e.g. \"{{{{input.starts}}}} - 1d\"")
        if len(timed) > 1:
            problems.append(f"{where}: a wait waits for one of until, for or at; it has {' and '.join(timed)}")
        for k, v in (("until", step.until), ("for", step.wait_for), ("at", step.at), ("timeout", step.timeout)):
            if v and kind != "wait":
                problems.append(f"{where}: {k} is for wait steps")
        if kind == "wait" and step.wait_for and duration_seconds(step.wait_for) is None:
            problems.append(f"{where}: for is how long it waits, a duration like '30m', '4h', '3d' or '1w'")
        if kind == "wait" and step.timeout:
            if duration_seconds(step.timeout) is None:
                problems.append(f"{where}: timeout is how long it waits at most, a duration like '4h', '2d' or '1w'")
            if not step.until:
                problems.append(f"{where}: timeout ends a wait on until that takes too long; a wait with for or at "
                                f"already ends on time")
        if kind == "wait" and step.at:
            m = AT.fullmatch(str(step.at))
            if not m or not TEMPLATE.fullmatch(m.group(1)):
                problems.append(f"{where}: at is one placeholder giving a date or a time, optionally moved by a "
                                f"duration, e.g. \"{{{{input.starts}}}} - 1d\" or \"{{{{record.due}}}} + 2h\"")
        if kind == "wait" and step.for_each and not step.until:
            problems.append(f"{where}: for_each is for a wait on until (over each item)")
        if kind == "wait" and (step.action or step.block or step.fields or step.skill):
            problems.append(f"{where}: a wait does nothing but wait; it takes after, when, until (with timeout), for "
                            f"or at, and for_each")
        if step.for_each and not TEMPLATE.fullmatch(str(step.for_each).strip()):
            problems.append(f"{where}: for_each is one placeholder naming a list, e.g. '{{{{record.documents}}}}'")
        if step.for_each and linked_each(step.for_each) and kind == "task":
            problems.append(f"{where}: for_each over linked records is for automations and waits; a task is done "
                            f"once per person")
        if step.where and not step.for_each:
            problems.append(f"{where}: where filters the items of for_each; add for_each")
        for op in ("increment", "decrement"):
            inc = (step.params or {}).get(op) if kind == "automation" else None
            if inc is None or (op == "increment" and isinstance(inc, list)
                               and all(isinstance(x, str) and x for x in inc)):
                continue
            if not isinstance(inc, dict) or not inc or not all(
                    k and ((isinstance(v, (int, float)) and not isinstance(v, bool))
                           or (isinstance(v, str) and TEMPLATE.fullmatch(v.strip()))) for k, v in inc.items()):
                problems.append(f"{where}: {op} is a list of field names, like [\"revision\"] (by one), or a table of "
                                f"field = amount, the amount a number or one placeholder, like "
                                f"{{on_hand = \"{{{{record.quantity}}}}\"}}")
        add = (step.params or {}).get("append") if kind == "automation" else None
        if add is not None and (not isinstance(add, dict) or not add or not all(k for k in add)):
            problems.append(f"{where}: append is a table of list field = entry, each entry added to the end of that "
                            f"list, like {{actions = \"{{{{run.today}}}}: {{{{act.plan}}}}\"}}")
        if step.for_each and step.block:
            problems.append(f"{where}: for_each runs an action; a block step runs once")
        if step.due and duration_seconds(step.due) is None and not due_from(step.due):
            problems.append(f"{where}: due is a duration like '30m', '4h', '2d' or '1w', or one placeholder giving a "
                            f"date or a time, optionally moved by a duration, e.g. \"{{{{record.due}}}} - 2d\"")
        if (step.due or step.escalate_to or step.assign_to) and kind in ("automation", "wait"):
            problems.append(f"{where}: due, escalate_to and assign_to are for tasks and decisions")
        if "context_note" in raw and (not step.context_note or "\n" in step.context_note):
            problems.append(f"{where}: context_note is one short line of words")
        elif step.context_note and (kind == "automation" or not step.context):
            problems.append(f"{where}: context_note is said on a person's step in place of the earlier work it reads; "
                            f"this step " + ("is an automation" if kind == "automation" else "reads none"))
        if step.own_record_only and not any(c.startswith("record:") for c in step.context):
            problems.append(f"{where}: own_record_only is about a step's record: context, and it has none")
        if raw.get("default_to") is not None:
            dt = raw["default_to"]
            if not (isinstance(dt, (str, list)) and step.default_to and all(
                    isinstance(x, str) and (x == "mover" or x.startswith("{{")) for x in ([dt] if isinstance(dt, str) else dt))):
                problems.append(f"{where}: default_to is \"mover\" or a placeholder naming a member (\"{{{{record.keeper}}}}\"), "
                                f"or a list of them, tried in order")
            elif kind not in ("task", "gate") or step.assign_to or step.for_each:
                problems.append(f"{where}: default_to is for a task or decision given to the groups that take its exits, "
                                f"picked in the dialog (it has no assign_to or for_each)")
        if step.people_role and kind != "task":
            problems.append(f"{where}: people_role is for tasks an agent may do")
        if step.priority not in ("normal", "urgent"):
            problems.append(f"{where}: priority is normal or urgent")
        if step.priority == "urgent" and (kind not in ("task", "gate") or not step.due):
            problems.append(f"{where}: an urgent step is a task or decision with a due time")
        if step.escalate_to and not step.due:
            problems.append(f"{where}: escalate_to needs a due time")
        if raw.get("reassign_by") is not None:
            if not (isinstance(raw["reassign_by"], list) and raw["reassign_by"]
                    and all(isinstance(r, str) and r for r in raw["reassign_by"])):
                problems.append(f"{where}: reassign_by is the list of groups whose people reassign this step's work")
            elif kind not in ("task", "gate"):
                problems.append(f"{where}: reassign_by is for tasks and decisions")
        if step.risk not in RISKS:
            problems.append(f"{where}: risk is one of {', '.join(RISKS)}")
        if kind == "gate":
            if len(step.outcomes) < 2:
                problems.append(f"{where}: a gate needs at least two outcomes to choose from")
            if step.signer not in ("person", "any"):
                problems.append(f"{where}: signer is 'person' or 'any'")
            if not step.meaning:
                problems.append(f"{where}: a gate needs the meaning of its signature, e.g. 'I approve this renewal'")
            if raw.get("meanings") is not None and not isinstance(raw.get("meanings"), dict):
                problems.append(f"{where}: meanings is a table of outcome = \"what signing it says\"")
            if "checked" in raw and (raw["checked"] is not True or not step.skill):
                problems.append(f"{where}: checked is true, on a decision that names a skill (its guard checks the decision before it is signed)")
            if raw.get("say_why") is not None and not (isinstance(raw.get("say_why"), list) and all(o in step.outcomes for o in step.say_why)):
                problems.append(f"{where}: say_why is the list of the gate's own outcomes whose decision needs a comment")
            if raw.get("why_words") is not None and not (isinstance(raw.get("why_words"), dict) and all(
                    k in step.say_why and isinstance(v, str) and v.strip() for k, v in raw["why_words"].items())):
                problems.append(f"{where}: why_words is a table of outcome = \"what its comment is for\" (give the receipt), "
                                f"for outcomes that are in say_why")
            if raw.get("unsigned") is not None:
                if not (isinstance(raw.get("unsigned"), list) and all(isinstance(o, str) for o in raw["unsigned"])):
                    problems.append(f"{where}: unsigned is the list of the gate's own outcomes decided without a "
                                    f"signature (a decline: a send-back, a return)")
                else:
                    for o in step.unsigned:
                        if o not in step.outcomes:
                            problems.append(f"{where}: unsigned names {o!r}, which is not one of its outcomes")
                    if step.outcomes and all(o in step.unsigned for o in step.outcomes):
                        problems.append(f"{where}: unsigned names every outcome: a decision nobody signs is a task")
            for o, text in step.meanings.items():
                if o not in step.outcomes:
                    problems.append(f"{where}: meanings names {o!r}, which is not one of its outcomes")
                elif o in step.unsigned:
                    problems.append(f"{where}: meanings names {o!r}, which is unsigned: deciding it signs nothing")
                elif not text:
                    problems.append(f"{where}: the meaning for {o!r} is empty")
            if raw.get("meanings_if_did") is not None and not isinstance(raw.get("meanings_if_did"), dict):
                problems.append(f"{where}: meanings_if_did is a table of earlier step = \"what signing says when "
                                f"whoever did that step signs\"")
            for o, text in step.meanings_if_did.items():
                if not text:
                    problems.append(f"{where}: the meaning for whoever did {o!r} is empty")
            if step.agent_criteria and step.signer == "person":
                problems.append(f"{where}: agent_criteria has no effect when only a person may sign")
        elif raw.get("unsigned") is not None:
            problems.append(f"{where}: unsigned is for a decision (a gate): only a decision is signed")
        if not isinstance(raw.get("from_their_chat", False), bool):
            problems.append(f"{where}: from_their_chat is true or false")
        elif step.from_their_chat and (kind != "task" or step.signer == "person" or step.persons_only or step.risk == "high"
                                       or not goes_with_the_record(step)):
            problems.append(f"{where}: from_their_chat is for plain work given to whoever has the record (\"assign_to\": "
                            f"\"{{{{record.meta.assignee}}}}\"): never a decision, signed or high-risk work, or work for people only")
        if step.block:
            if kind == "gate":
                problems.append(f"{where}: a decision cannot use a block; a block is a task or an automation")
            if step.action:
                problems.append(f"{where}: use an action or a block, not both")
            if step.skill:
                problems.append(f"{where}: a block step takes its skill from the block; remove skill")
        if step.route and (kind != "automation" or step.action or step.block or step.state or not all(
                len(r) == 2 and isinstance(r[0], str) for r in step.route)):
            problems.append(f"{where}: route is an automated state's choice of edge, worked out from its edges")
        if kind == "automation" and not step.action and not step.block and not step.state and not step.route:
            problems.append(f"{where}: an automation names its action or block")
        if kind == "task" and not step.fields and not step.fields_from and not step.skill and not step.block \
                and not step.outcomes and not step.screen and not (step.on_edge and step.persons_only) \
                and not any(e.get("screen") for e in (shape or {}).get("edges") or [] if e["from"] == step.at_state):
            # (a person's move of the record asks for nothing; a screen of the record, on the work or on its one way out, is what it asks)
            problems.append(f"{where}: a task needs fields (what it produces), outcomes, a skill, or a prompt block (a state's only "
                            f"work with one way on may do without, when only people do it: \"gates\": [{{\"gate\": \"a-person\"}}])")
        if kind == "task" and step.outcomes:
            if len(step.outcomes) < 2 or len(set(step.outcomes)) != len(step.outcomes):
                problems.append(f"{where}: a task's outcomes are at least two different ways it can end")
            if any(f["name"] == "outcome" for f in step.fields):
                problems.append(f"{where}: a task with outcomes keeps its outcome in 'outcome'; name the field otherwise")
        for f in step.fields:
            if isinstance(f.get("lines_for"), str) and f["lines_for"] and (kind != "task" or parts_entry(f["lines_for"], step.context) is None):
                problems.append(f"{where}: field {f['name']}: lines_for {f['lines_for']!r} is not one of the context entries of its task "
                                f"({', '.join(step.context) or 'it has none'}), or one and a field of it that holds the list")
        for f in step.fields:  # a field asked only for some of the ways its task ends names its own
            if f.get("outcomes") is not None and (kind != "task" or set(f["outcomes"]) - set(step.outcomes)):
                problems.append(f"{where}: field {f['name']!r}: outcomes names the ways this task ends that ask it "
                                f"({', '.join(step.outcomes) or 'it has none: one edge out, or none'})")
        if kind == "automation" and step.outcomes:
            problems.append(f"{where}: an automation has no outcomes to choose from")
        for cond, label in ((step.when, "when"), (step.agent_criteria, "agent_criteria"), (step.where, "where"),
                            (step.until, "until"), *((c, f"edge {o}: when") for o, c in step.outcome_when.items()),
                            *((r[1], f"edge {r[0]}: when") for r in step.route if len(r) == 2)):
            if cond:
                try:
                    expr.check(cond)
                except expr.ExprError as exc:
                    problems.append(f"{where}: {label}: {exc}")
        placed(problems, since, *raw["place"])
        steps.append(step)
    ids = {s.id for s in steps}
    for s in steps:
        for a in s.after + [n for n in s.not_by if not not_by_people(n)] + ([s.review_of] if s.review_of else []):
            if a not in ids:
                problems.append(f"step {s.id}: refers to a step {a!r} that does not exist")
        for cond in (s.when, s.agent_criteria):
            if cond:
                try:
                    for p in expr.paths(cond):
                        head = p.split(".")[0]
                        if p == "me":  # said already, by check
                            continue
                        if head not in ids and head not in ("run", "input", "record"):
                            problems.append(f"step {s.id}: the condition reads {p!r}, but there is no step {head!r}")
                except expr.ExprError:
                    pass
    by_id = {s.id: s for s in steps}
    on_cancel = _on_cancel(doc.get("on_cancel"), ids, problems)
    cancel_by = doc.get("cancel_by") or []
    if not isinstance(cancel_by, list) or not all(isinstance(r, str) and r for r in cancel_by):
        problems.append("cancel_by: a list of groups, e.g. [\"supervisor\"]: once a step is claimed, "
                        "only those groups or a policy owner may cancel the run")
        cancel_by = []
    usual = doc.get("usual", False)
    if not isinstance(usual, bool) or usual and not doc.get("record"):
        problems.append("usual: true or false, whether this is the workflow that records of the type it is about follow (it says "
                        "which type: \"record\")")
        usual = False
    begins = {k: doc["start"][k] for k in ("when", "again") if isinstance(doc.get("start"), dict) and doc["start"].get(k) is not None}
    for k, cond in list(begins.items()):
        try:
            if not isinstance(cond, str) or not cond.strip():
                raise expr.ExprError("a condition over record, e.g. \"record.status == 'requested'\"")
            expr.check(cond)
        except expr.ExprError as exc:
            problems.append(f"start.{k}: {exc}")
            del begins[k]
    only_makes = doc.get("only_makes") or {}
    if not isinstance(only_makes, dict) or not all(isinstance(v, str) and v.strip() for v in only_makes.values()):
        problems.append("only_makes: the record types whose records only this workflow makes, each with what to tell a person, e.g. "
                        "{\"Count\": \"the monthly count makes each one\"}")
        only_makes = {}
    stands_in = doc.get("stands_in") or {}
    if not isinstance(stands_in, dict) or not all(isinstance(v, str) and v for v in stands_in.values()):
        problems.append("stands_in: record types, each with the workflow this one runs in place of for its records, e.g. "
                        "{\"Bylaw\": \"notice-changed\"}")
        stands_in = {}

    change_kind_by = doc.get("change_kind_by") or {}
    if not isinstance(change_kind_by, dict) or not all(isinstance(v, dict) for v in change_kind_by.values()):
        problems.append("change_kind_by: record types, each with who changes the kind of its records, e.g. "
                        "{\"Document\": {\"fields\": [\"keeper\"], \"roles\": [\"controller\"]}}")
        change_kind_by = {}

    agent_drafts = doc.get("agent_drafts")
    if not (agent_drafts is None or isinstance(agent_drafts, bool)
            or isinstance(agent_drafts, dict) and set(agent_drafts) == {"states"} and isinstance(agent_drafts["states"], list)
            and all(isinstance(x, str) and x for x in agent_drafts["states"])):
        problems.append('agent_drafts: true, false, or {"states": [...]}, the states in which an agent may be asked for a draft')
        agent_drafts = None

    def before(sid: str) -> set:
        """Every step a step waits on, directly or through others."""
        out, todo = set(), list(by_id[sid].after) if sid in by_id else []
        while todo:
            a = todo.pop()
            if a not in out and a in by_id:
                out.add(a)
                todo += by_id[a].after
        return out

    for s in steps:
        if s.meanings_if_did and s.kind != "gate":
            problems.append(f"step {s.id}: meanings_if_did is for a gate's signature")
        for o in s.meanings_if_did:
            if o not in ids:
                problems.append(f"step {s.id}: meanings_if_did names a step {o!r} that does not exist")
            elif o not in before(s.id):
                problems.append(f"step {s.id}: meanings_if_did names {o!r}, which does not come before it")
    if not problems:
        # cycles
        state: dict[str, int] = {}

        def walk(sid, trail):
            if state.get(sid) == 1:
                problems.append(f"steps {' -> '.join(trail + [sid])} wait on each other in a loop")
                return
            if state.get(sid) == 2:
                return
            state[sid] = 1
            for a in by_id[sid].after:
                walk(a, trail + [sid])
            state[sid] = 2

        for s in steps:
            walk(s.id, [])
    wf = Workflow(id=wid, title=str(doc.get("title", "")), summary=str(doc.get("summary", "")).strip(),
                  record=doc.get("record"), event=trig.get("event"),
                  inputs=inputs, steps=steps, source=source, when=trig.get("when"), schedule=trig.get("schedule"),
                  in_spaces=trig.get("in_spaces") is True, for_each=trig.get("for_each"), where=trig.get("where"),
                  ends_when_not=trig.get("ends_when_not") is True, start_guard=start_guard or None,
                  offer_by_guard=trig.get("offer_by_guard") is True, start_note=start_note or None,
                  start_check=checks["start_check"], start_note_check=checks["start_note_check"],
                  where_says=says.strip() if says else None,
                  deadline=deadline.get("within") or None, deadline_escalate_to=deadline.get("escalate_to") or None,
                  one_open_per=one or None, allow_duplicate=trig.get("allow_duplicate") is True,
                  one_open_while=while_ or None, new_record=dict(new_record),
                  one_open_within=str(within) if within else None, one_open_same=list(same),
                  on_cancel=on_cancel, cancel_by=list(cancel_by), shape=shape,
                  usual=usual, begins=begins,
                  only_makes={t: w.strip() for t, w in only_makes.items()},
                  stands_in=dict(stands_in), change_kind_by=dict(change_kind_by), agent_drafts=agent_drafts)
    for s in steps:
        s.workflow = wid
    if catalog is not None:  # report every problem at once, so an author fixes them in one go
        try:
            problems += [p for p in catalog.check_workflow(wf) if p not in problems]
        except Exception:  # noqa: BLE001 - a malformed workflow may trip a catalog check; its own problems say why
            pass
    if problems:
        raise DefinitionError(problems)
    return wf


def _on_cancel(raw, ids: set, problems: list) -> list[Step]:
    """``[[on_cancel]]``: what happens when a run is cancelled, in the same transaction (a cancelled renewal tells
    the client and the manager). Each is an action with its params, as an automation step's, and an optional
    ``when``; placeholders read the run, the record and ``cancel`` (``cancel.reason``, ``cancel.by``). An action that
    fails refuses the cancel, so nobody is left untold."""
    out: list[Step] = []
    if raw is None:
        return out
    if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
        problems.append("on_cancel: a list of [[on_cancel]] tables, each an action with its params")
        return out
    for i, r in enumerate(raw):
        sid = str(r.get("id") or f"on-cancel-{i + 1}")
        where = f"on_cancel {sid}"
        extra = sorted(set(r) - {"id", "title", "action", "params", "when"})
        if extra:
            problems.append(f"{where}: takes id, title, action, params and when, not {', '.join(extra)}")
        if not ID.fullmatch(sid) or sid in ids or any(s.id == sid for s in out):
            problems.append(f"{where}: an id is lower-case letters, digits and dashes, and not a step's id")
        if not isinstance(r.get("action"), str) or not r.get("action"):
            problems.append(f"{where}: name the action it runs, e.g. action = \"message.send\"")
        if not isinstance(r.get("params", {}), dict):
            problems.append(f"{where}: params is a table of the action's parameters")
        when = r.get("when")
        if when is not None:
            try:
                expr.check(str(when))
            except expr.ExprError as exc:
                problems.append(f"{where}: when: {exc}")
        out.append(Step(id=sid, title=str(r.get("title") or sid), kind="automation", action=r.get("action") or None,
                        params=dict(r.get("params") or {}) if isinstance(r.get("params", {}), dict) else {},
                        when=str(when) if when is not None else None))
    return out


TEMPLATE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_\-\.]*)\s*(?:([+-])\s*(\d{1,4})\s*([dwmy]))?\s*\}\}")


LINKED_EACH = re.compile(r"\{\{\s*linked\.([A-Za-z][A-Za-z0-9_\-]*)\.([A-Za-z_][A-Za-z0-9_\-]*)\s*\}\}")
MAX_EACH = 500  # the records a step's for_each over linked records goes through at most


def linked_each(text) -> tuple[str, str] | None:
    """``{{linked.Parcel.shipment}}`` as ``("Parcel", "shipment")``: a ``for_each`` over the records of a type whose
    reference field names the run's record; None for any other placeholder."""
    m = LINKED_EACH.fullmatch(str(text or "").strip())
    return (m.group(1), m.group(2)) if m else None


def _fill(m, ctx: dict):
    v = expr.lookup(ctx, m.group(1))
    if m.group(2):  # {{run.today + 1y}}: date arithmetic, in days (d), weeks (w), months (m) or years (y)
        v = shift_date(v, m.group(2), int(m.group(3)), m.group(4))
    return v


def goes_with_the_record(step) -> bool:
    """Whether a step's work is given to whoever has the record (``"assign_to": "{{record.meta.assignee}}"``), so it is theirs who has
    it at any time: who may say who has the record says whose work it is (``Engine.may_reassign``)."""
    return re.sub(r"\s+", "", str(getattr(step, "assign_to", None) or "")) in ("{{record.meta.assignee}}", "{{run.record.meta.assignee}}")


def acts_only_source(wid: str, title: str, summary: str, step: str, step_title: str) -> str:
    """The source of one of the hub's own workflows: the home of its notices (an event no workflow took, an emergency
    access, a member's account, a change waiting for approval, a mention). Nobody wrote it and nothing starts it: it
    is about no record type, so it has no states, and is written as a workflow that only acts, with the one step its
    notices are about. A run of it is made already ended (``engine.home_run``), the step passed over."""
    import json
    q = json.dumps  # a TOML basic string is written as a JSON one
    return (f'id = {q(wid)}\ntitle = {q(title)}\nsummary = {q(summary)}\n\n[start]\nlabel = "Told"\n\n'
            f'[[start.do]]\nid = {q(step)}\ntitle = {q(step_title)}\naction = "context.set"\n')


def render(value, ctx: dict, names=None):
    """Fill {{path}} placeholders from the run context. A string that is exactly one placeholder keeps the value's
    type (a list stays a list). ``{{run.today + 1y}}`` is a date moved on: ``+``/``-`` a number of days, weeks,
    months or years (``30d``, ``2w``, ``6m``, ``1y``).

    ``names`` (a member's id to their name): who did a step (``{{review.by}}``) written inside a sentence is named
    the way a reader knows them ("2026-11-30, Jane Smith: …"). Where it is the value itself, alone, beside only
    other placeholders or in a reference (``Practitioner/{{sign.by}}``), it stays the member's id."""
    if isinstance(value, str):
        m = TEMPLATE.fullmatch(value.strip())
        if m:
            return _fill(m, ctx)
        prose = names is not None and bool(TEMPLATE.sub("", value).strip())

        def fill(mm):
            v = _fill(mm, ctx)
            if prose and v and isinstance(v, str) and _who_did(mm, value):
                return names(v)
            return _text(v)
        return TEMPLATE.sub(fill, value)
    if isinstance(value, dict):
        return {k: render(v, ctx, names) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, ctx, names) for v in value]
    return value


def answering_work(text, wf) -> str:
    """The work of ``wf`` whose doer ``text`` names, ``{{<work>.by}}`` and nothing else; "" for anything else. Only of work somebody
    does (a task or a decision): an automation's ``by`` is whatever its action gave back."""
    m = TEMPLATE.fullmatch(text.strip()) if isinstance(text, str) else None
    if not m or m.group(2):
        return ""
    sid, _, rest = m.group(1).partition(".")
    return sid if rest == "by" and any(s.id == sid and s.kind in ("task", "gate") for s in wf.steps) else ""


def _who_did(m, text: str) -> bool:
    """The placeholder is who did a step (``{{<step>.by}}``), not part of a reference (``Type/{{x.by}}``)."""
    return m.group(1).rsplit(".", 1)[-1] == "by" and not m.group(2) and not text[:m.start()].endswith("/")


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return ", ".join(map(str, v))
    return str(v)
