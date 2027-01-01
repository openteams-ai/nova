"""Actions: Python that a workflow's step runs, whoever brought it: a module, a connector or the organization itself (#770).

One thing. An action is a definition (``kind`` "action" in ``Hub.KINDS``: what it is called, the type of record it works on, what it reads,
what it may write, what it gives back) and its Python text, ``def run(input) -> dict``. A module brings it as two files, ``actions/<name>.json``
and ``actions/<name>.py``; the organization writes its own in Nova. Once installed both are records of one kind, read, proposed, approved, kept
over an upgrade and set back the same way, in one list that says who brought each. A step names a module's by its id (``tasks.tell-overdue``)
and the organization's own as ``own.<id>`` (:func:`key_of`). A run keeps the version it started with.

    {"id": "flag-overdue", "title": "Flag an overdue story", "record": "Story",
     "params": [{"name": "by", "type": "member", "required": true}],
     "reads": ["due", "priority"],
     "asks": {"Subtask": ["title", "status"]},
     "writes": {"set": ["priority"], "create": ["Subtask"], "comment": true},
     "output": [{"name": "flagged", "type": "boolean"}],
     "code": "def run(input):\\n    return {\\"set\\": {}, \\"comment\\": None}\\n"}

Apart from Nova. The code runs in a process of its own (``nova/sandbox.py``: limits on time and memory), and is given its parameters and the
declared fields of the step's record as data. It has no way to the database: it says what it wants, and Nova checks that and does it, in the
transaction of the step, all of it or none, through the same writing, history and events as anything else.

It may fetch from the places its definition names (``fetches``, ``nova/fetches.py``), once the organization has approved each.

It may ask Nova while it runs. ``def run(input, nova)`` is given a small set of calls (``nova/asks.py``), of the types and fields its
definition names in ``asks`` and its step in ``reads``. A call is a message on the pipe the process has already, answered on Nova's side: from
somebody's click with what they may read, from the clock with what the step names. An action holds no connection, no key and no address, so
sealing its process off further changes nothing in it.

No power of its own. What it reads and writes is what its definition names, which is what its approver signed, and a value goes only where
the people who read it may read (``class_flows``, ``Engine._own_writes_kept``). It moves only the records and into the states its definition names (``writes.move``), as a workflow's own write would, and never signs,
approves or decides.

Only a person proposes one and a different policy owner approves it (``Hub.propose_action``, ``approve_action``); what the approver signs
names the version, the code's hash and the writes it declares. A module's comes with the approval of the module. This module holds what is
checked when one is proposed (``check_definition``); running one is in the engine (``run_sandboxed`` and ``check_writes`` here are the one seam
it goes through, so another runner, sealed further, can stand behind it with no change to an action).
"""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, field

from . import fetches, field_lines, flows as flowsmod, file_forms, office_write, protocols, reach, remarks, sandbox, schema, specifications
from .fields import FieldError, blank, check_output_spec, check_param_spec, check_spec, coerce, normalize, normalize_output
from .people import names_all
from .sandbox import check_code
from .workflows import DefinitionError

ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
BROUGHT = re.compile(r"[a-z][a-z0-9-]*\.[a-z][a-z0-9-]{0,47}")   # the id of one a module or a connector brings: ``<module>.<name>``
PREFIX = "own."
WRITE_KEYS = ("set", "create", "creates", "comment", "notice", "change", "comments", "tells", "move")  # what ``writes`` may say
MAX_SAID = 20   # the comments, the notices and the moves of other records one answer may give, each
MAX_CREATES = 20   # the records one answer may make, of an action that declares no other number (``writes.creates``)
MOST_CREATES = 200   # the most it may declare
MAX_ORGANIZATION = 30   # the organization's settings one action may name
MAX_AGENT_WORKS = 5   # the works of which it may ask whether an agent here can do them (``nova.agent_for``)
MAX_GROUPS = 10   # the groups whose people it may name
MAX_LIMITS_FROM = 10   # the spaces whose limits a space it makes may take
ORGANIZATION_NAME = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")   # ``<group>.<field>`` of a settings form
TEXT_KINDS = {"csv": "text/csv", "md": "text/markdown", "html": "text/html", "json": "application/json"}   # the kind of a file it writes, by its ending
BYTE_KINDS = {**TEXT_KINDS, "docx": office_write.DOCX, "xlsx": office_write.XLSX, "txt": "text/plain", "pdf": "application/pdf",   # and of one written as bytes
              "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
              "dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
              "xltx": "application/vnd.openxmlformats-officedocument.spreadsheetml.template",
              "potx": "application/vnd.openxmlformats-officedocument.presentationml.template", "png": "image/png", "jpg": "image/jpeg"}
MAX_FILE_BYTES = 20 * 1024 * 1024    # of one file an action reads or writes as bytes
MAX_FILES_BYTES = 40 * 1024 * 1024   # of all it reads in one run, and of all it writes
MAX_COMMENT = 4000
OWN_SPACE = "own-space"
ONLY_OWN_SPACE = "of these, only records of the space the work is in"
MAX_LATER = 1440                     # minutes one go of a step may wait for the next (``goes_on``)
MAX_GOES, MAX_GOING_DAYS = 1000, 14  # the goes, and the days from its first, of one step
GOES_ON = f"it may go on by itself, running again at times it chooses until it says it is done: at most {MAX_GOES} times and {MAX_GOING_DAYS} days for one step"
MAX_PIECES, NAMED_BY = 20, {"key", "title"}   # of a notice's words, and how one of them names a record
# how long an action's text and its code may be: checking costs grow with them, and any member may ask for a check
MAX_SOURCE = 256 * 1024
MAX_CODE = 64 * 1024


def key_of(aid: str) -> str:
    """What a workflow step names the action by: a module's by its id, the organization's own by ``own.<id>``."""
    return aid if "." in aid else PREFIX + aid


def id_of(key: str) -> str:
    """The id of the action a step names: :func:`key_of`, the other way round."""
    return key.removeprefix(PREFIX)


LIST = "list"   # ``gives``
LIST_WORDS = "gives a list; changes nothing"
REFUSES_WORDS = "may refuse what it is given, in words of its own, and then writes nothing"
MAX_REFUSAL = 300                    # characters of an action's words when it refuses
LIST_KINDS = ("string", "text", "number", "decimal", "boolean", "date", "datetime", "choice", "reference")
MAX_LIST_COLUMNS = 8


@dataclass
class Action:
    id: str
    title: str
    record: str
    summary: str = ""
    params: list[dict] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    asks: dict[str, list[str]] = field(default_factory=dict)   # what it may ask Nova for while it runs: record types, and which of their fields
    set: list[str] = field(default_factory=list)
    create: list[str] = field(default_factory=list)
    change: dict[str, list[str]] = field(default_factory=dict)   # the records it may change while it runs, with ``nova.change``, and which of their fields
    fetches: list[dict] = field(default_factory=list)   # the places on the internet it may fetch from (``nova/fetches.py``)
    creates: int = 0   # ``writes.creates``: the records one answer may make; 0: MAX_CREATES
    comment: bool = False
    notice: bool = False   # it may tell whoever has the record
    outside: str = ""   # what its words from outside the organization are and who wrote them, for one that shows a step (``nova/context_actions.py``)
    comments: list[str] = field(default_factory=list)   # the record types it may comment on, besides its own record
    tell_groups: list[str] = field(default_factory=list)   # the groups it may tell (``writes.tells``)
    tell_people: list[str] = field(default_factory=list)   # the person fields whose people it may tell
    move: dict[str, list[str]] = field(default_factory=dict)   # the records it may move, and into which states
    within: str = ""   # "own-space": of what it asks for, it is given only records of the run's own space
    goes_on: bool = False   # its step may stay open and run it again later (``nova.later``)
    refuses: bool = False   # it may answer ``{"refuse": words}``: it writes nothing, and it is no fault (:class:`Refusal`)
    output: list[dict] = field(default_factory=list)
    provider_gives: str = ""   # of a version of a module's data provider: what it gives a step, in its author's words (``nova/provided.py``)
    gives: str = ""   # "list": it only gives rows, which a screen or a view shows (``nova/list_actions.py``); ``output`` says their columns
    agent_reads: str = ""   # the file field of its record it stands for where agents are concerned (``nova/agent_reads.py``)
    settings: list[dict] = field(default_factory=list)   # what it is set to, given to the code in ``input["settings"]``: field specs, each with its ``default``
    organization: list[str] = field(default_factory=list)   # the organization's settings it is given, each ``group.field``, in ``input["organization"]``
    groups: list[str] = field(default_factory=list)   # the groups whose people it may ask the names of (``nova.group``)
    asks_shown: list[str] = field(default_factory=list)   # the works it may ask what their agent was shown (``nova.shown``)
    leaves_out: list[str] = field(default_factory=list)   # of ``asks``, the types whose records it may not be given are left out, unsaid
    asks_agents: list[str] = field(default_factory=list)   # the works it may ask about: can an agent here do them (``nova.agent_for``)
    limits_from: list[str] = field(default_factory=list)   # the spaces, ``Type/id``, whose limits a space it makes may take
    code: str = ""
    source: str = ""

    @property
    def key(self) -> str:
        """What a workflow step names (:func:`key_of`)."""
        return key_of(self.id)

    @property
    def code_sha256(self) -> str:
        return hashlib.sha256(self.code.encode()).hexdigest() if self.code else ""

    def declared_writes(self) -> dict:
        """What it may write, as the approver signs it."""
        return {"set": sorted(self.set), "create": sorted(self.create), "comment": self.comment,
                **({"creates": self.creates} if self.creates else {}),
                **({"notice": True} if self.notice else {}), **({"change": {t: sorted(names) for t, names in sorted(self.change.items())}} if self.change else {}),
                **({"comments": sorted(self.comments)} if self.comments else {}),
                **({"tells": {"groups": sorted(self.tell_groups), "people": sorted(self.tell_people)}} if self.tell_groups or self.tell_people else {}),
                **({"move": {t: sorted(to) for t, to in sorted(self.move.items())}} if self.move else {})}

    def asks_in_words(self, hub) -> str:
        """What it may ask for while it runs, for its approver."""
        said = "; ".join(f"{schema.mid_sentence(rt.plural)}: {', '.join(names) or 'only that they are there, and their state'}"
                         for t, names in sorted(self.asks.items()) if (rt := hub.record_type(t)) is not None)
        left = [schema.mid_sentence(rt.plural) for t in sorted(self.leaves_out) if (rt := hub.record_type(t)) is not None]
        if left:
            said += f"; records of {', '.join(left)} it may not be given are left out, and it isn't told"
        return f"{said}; {ONLY_OWN_SPACE}" if self.within else said

    def groups_in_words(self, hub) -> str:
        """The groups whose people it may name, for its approver."""
        return ", ".join(hub._role_name(g) for g in self.groups)

    def agent_reads_in_words(self, hub) -> str:
        """Which file agents no longer get whole, and by whom it is still opened, for its approver; "" for an action that stands for none."""
        rt = hub.record_type(self.record)
        f = rt.field(self.agent_reads) if rt is not None and self.agent_reads else None
        if f is None:
            return ""
        of = ", ".join(g["label"] for name in self.reads if (g := rt.field(name)) is not None) or "nothing"
        one = schema.mid_sentence(rt.label)
        return (f"every agent that may open {f['label']} of {schema.a_an(one)} gets it no longer whole but as this action answers, and none of it "
                f"where the action fails; the action is given every sheet of each such file and, of its {one}, {of}; people who may open the file "
                f"open it as before, and an agent that may not is given none of it")

    def active_fields(self) -> set[str]:
        """The fields it may ask ``nova.active`` of: those of ``reads`` named in a call written ``nova.active(...)``, every one of ``reads`` where
        such a call works its field out as it runs. What the approver is told (:meth:`active_in_words`) and what is answered (``nova/asks.py``)
        are both this, so code that reaches the call by another name asks nothing."""
        try:
            calls = [n for n in ast.walk(ast.parse(self.code))
                     if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and ast.unparse(n.func) == "nova.active"]
        except (SyntaxError, MemoryError, RecursionError, ValueError):
            return set()
        given = [(n.args or [k.value for k in n.keywords] or [None])[0] for n in calls]
        if any(not isinstance(v, ast.Constant) for v in given):
            return set(self.reads)
        return {v.value for v in given if v.value in self.reads}

    def active_in_words(self, hub) -> str:
        """Of whom it may learn whether they can still take work, for its approver; "" where it asks of nobody."""
        rt = hub.record_type(self.record)
        named = self.active_fields()
        labels = [f["label"] for name in self.reads if name in named and rt is not None and (f := rt.field(name)) is not None and f["type"] == "member"]
        return " and ".join(f"whether the {schema.mid_sentence(x)} it names can still take work" for x in labels)

    def asks_changes(self) -> bool:
        """Whether its code asks ``nova.changes()``, written so: what the approver is told (:data:`CHANGES_IN_WORDS`) and what is answered
        (``nova/asks.py``) go by this one, so code that reaches the call by another name asks nothing."""
        try:
            return any(isinstance(n, ast.Call) and ast.unparse(n.func) == "nova.changes" for n in ast.walk(ast.parse(self.code)))
        except (SyntaxError, MemoryError, RecursionError, ValueError):
            return False

    def agents_in_words(self) -> str:
        """What it may learn of the organization's agents, for its approver."""
        return (f"whether an agent here can do the work {', '.join(self.asks_agents)} of the workflow it runs in, and search the web "
                f"there, and how much text its model holds (never who)")

    def shown_in_words(self) -> str:
        """What it may learn of what an agent was shown, for its approver."""
        return (f"which documents the agent doing the work {', '.join(self.asks_shown)} of the workflow it runs in was shown (their keys, "
                f"never their words; one the action may not be given is only counted)")

    def fetches_in_words(self) -> list[str]:
        """Each place it may fetch from, and why, for its approver."""
        set_to = coerce(self.settings, {}) if self.fetches else {}
        return [f"{p['id']}: {fetches.words(p, set_to)}" for p in self.fetches]

    def organization_in_words(self, hub) -> str:
        """The organization's settings it is given, for its approver."""
        groups = hub.declared_groups()
        said = []
        for name in self.organization:
            group, _, at = name.partition(".")
            f = next((f for f in (groups.get(group) or {}).get("fields", ()) if f["name"] == at), None)
            said.append(f"{f['label']} of {groups[group]['label']} ({name})" if f else name)
        return ", ".join(said)

    def file_fields(self, hub) -> tuple[list[str], list[str]]:
        """The file fields it names, ``(those it may open, those it may put a file in)``, each in words."""
        def files(rt, names):
            return [f["label"] for n in names if rt is not None and (f := rt.field(n)) is not None and f["type"] == "attachment"]
        own = hub.record_type(self.record)
        opens = [f"{x} of the record it works on" for x in files(own, self.reads)]
        puts = [f"{x} of the record it works on" for x in files(own, self.set)]
        for t, names in sorted(self.asks.items()):
            if (rt := hub.record_type(t)) is not None:
                opens += [f"{x} of {schema.mid_sentence(rt.plural)}" for x in files(rt, names)]
        for t, names in sorted(self.change.items()):
            if (rt := hub.record_type(t)) is not None:
                puts += [f"{x} of {schema.mid_sentence(rt.plural)}" for x in files(rt, names)]
        puts += [f"{f['label']} of {schema.a_an(schema.mid_sentence(rt.label))} it makes" for t in self.create
                 if (rt := hub.record_type(t)) is not None for f in rt.fields if f["type"] == "attachment"]
        return opens, puts

    def files_in_words(self, hub) -> str:
        """The files it opens and writes, for its approver."""
        opens, puts = self.file_fields(hub)
        said = []
        if opens and takes_nova(self.code):
            said.append(f"it may open the files in {', '.join(opens)}, each only where whoever set it going may open it")
        if puts:
            said.append(f"it may put a file in {', '.join(puts)}")
        return "; ".join(said)

    def writes_any(self) -> bool:
        """Whether it declares anything it may write, tell or move: what a gate, a check and one that shows a step may not."""
        return any((self.set, self.create, self.change, self.comment, self.notice, self.comments, self.tell_groups, self.tell_people, self.move))

    def writes_in_words(self) -> str:
        said = []
        if self.set:
            said.append("sets " + ", ".join(sorted(self.set)))
        if self.create:
            said.append("creates " + ", ".join(sorted(self.create)))
        if self.creates:
            said.append(f"may make up to {self.creates} records in one run")
        said += [f"changes {', '.join(sorted(names))} of any {t} its step lets it" for t, names in sorted(self.change.items())]
        if self.comment:
            said.append("comments on the record")
        if self.notice:
            said.append("tells whoever has the record")
        said += [f"comments on any {t} its step lets it" for t in sorted(self.comments)]
        if self.tell_groups:
            said.append("tells the people in " + ", ".join(sorted(self.tell_groups)) + " of a record it was given, each who may open it")
        if self.tell_people:
            said.append("tells the people named in " + ", ".join(sorted(self.tell_people)) + " of a record it was given, each who may open it")
        said += [f"moves any {t} its step lets it to {', '.join(sorted(to))}" for t, to in sorted(self.move.items())]
        words = "; ".join(said) or (LIST_WORDS if self.gives else "writes nothing")
        return f"{words}; {REFUSES_WORDS}" if self.refuses else words


def _names(value, where: str, problems: list[str]) -> list[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
        problems.append(f"{where}: a list of names")
        return []
    return list(dict.fromkeys(value))


def _by_type(value, where: str, problems: list[str]) -> dict[str, list[str]]:
    if value in (None, ""):
        return {}
    if not isinstance(value, dict) or not all(isinstance(names, list) and all(isinstance(n, str) and n for n in names) for names in value.values()):
        problems.append(where + ': record types, each with a list of its fields: {"Task": ["title", "due"]}')
        return {}
    return {str(t): list(dict.fromkeys(names)) for t, names in value.items()}


def _asks(value, problems: list[str]) -> tuple[dict[str, list[str]], list[str]]:
    """``asks``: ``(its types and their fields, those of them that say ``leaves_out``)``. A type's ask is the list of its fields, or
    ``{"fields": [...], "leaves_out": true}``."""
    if not isinstance(value, dict):
        return _by_type(value, "asks", problems), []
    plain, left = {}, []
    for t, said in value.items():
        if isinstance(said, dict):
            if set(said) - {"fields", "leaves_out"} or not isinstance(said.get("leaves_out", False), bool):
                problems.append(f'asks: {t}: a list of its fields, or {{"fields": [...], "leaves_out": true}}')
            left += [str(t)] if said.get("leaves_out") is True else []
            said = said.get("fields", [])
        plain[t] = said
    return _by_type(plain, "asks", problems), left


def takes_nova(code: str) -> bool:
    """Whether the code's ``run`` is written to ask Nova for things while it runs: ``def run(input, nova):``."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, MemoryError, RecursionError, ValueError):
        return False
    run = next((n for n in reversed(tree.body) if isinstance(n, ast.FunctionDef) and n.name == "run"), None)
    return run is not None and [a.arg for a in [*run.args.posonlyargs, *run.args.args]][1:2] == ["nova"]


def too_long(source: str) -> None:
    """Refuse an action's text that is too long to be read at all. Raises DefinitionError."""
    if len(source) > MAX_SOURCE:
        raise DefinitionError([f"The action is too long: its text is at most {MAX_SOURCE // 1024} KiB"])


def parse(source: str) -> Action:
    """Read an action's text and check it by itself (``check_definition`` also checks it against the organization).
    Raises DefinitionError with every problem."""
    too_long(source)
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"The action is {exc}"]) from None
    problems: list[str] = []
    aid = str(doc.get("id", ""))
    if not (ID.fullmatch(aid) or BROUGHT.fullmatch(aid)) or aid.startswith(PREFIX):
        problems.append("id: give the action an id of lower-case letters, digits and dashes, up to 48 long "
                        "(a workflow step names it own.<id>)")
    if not doc.get("title"):
        problems.append("title: give the action a title")
    if not doc.get("record") or not isinstance(doc.get("record"), str):
        problems.append("record: name the record type the action works on")
    io: dict[str, list] = {}
    for key in ("params", "output", "settings"):
        io[key] = []
        specs = doc.get(key) or []
        if not isinstance(specs, list) or not all(isinstance(s, dict) for s in specs):
            problems.append(f'{key}: a list of tables, each {{"name": ..., "type": ...}}')
            continue
        for spec in specs:
            try:
                # (a version of a module's action takes its parameters as the module declares them, ``nova/replaced.py``)
                checked = check_param_spec if key == "params" and BROUGHT.fullmatch(aid) else check_output_spec if key == "output" else check_spec
                found = checked(spec)
                problems += [f"{key}: {p}" for p in found]
                if isinstance(spec.get("name"), str) and spec["name"] and not (found and spec.get("type") == "table"):
                    io[key].append((normalize_output if key == "output" else normalize)(spec))
            except (TypeError, AttributeError, ValueError, KeyError):
                problems.append(f"{key}: a parameter is not written as one")
    if io["settings"] and not problems:
        try:
            coerce(io["settings"], {})
        except FieldError as exc:   # what one is set to is its ``default``, so it always has a value the code can read
            problems += [f"settings: {p}: give it a default" for p in exc.problems]
    writes = doc.get("writes") or {}
    if not isinstance(writes, dict):
        problems.append('writes: a table of what it may write: {"set": [fields], "create": [types], "comment": true}')
        writes = {}
    for k in writes:
        if k not in WRITE_KEYS:
            problems.append(f"writes.{k}: not something an action may write (one of {', '.join(WRITE_KEYS)})")
    problems += [f"writes.{k}: true or false" for k in ("comment", "notice") if not isinstance(writes.get(k, False), bool)]
    creates = writes.get("creates", 0)
    if "creates" in writes and not (type(creates) is int and 1 <= creates <= MOST_CREATES and writes.get("create")):
        problems.append(f"writes.creates: the most records one run makes, a whole number from 1 to {MOST_CREATES}, for an action with writes.create")
        creates = 0
    tells = writes.get("tells") or {}
    if not isinstance(tells, dict) or set(tells) - {"groups", "people"}:
        problems.append('writes.tells: {"groups": [...], "people": [person fields]}')
        tells = {}
    code = doc.get("code", "")
    if not isinstance(code, str):
        problems.append("code: the action's Python, as text")
        code = ""
    if doc.get("within") not in (None, "", OWN_SPACE):
        problems.append(f'within: "{OWN_SPACE}", or leave it out')
    elif doc.get("within") and not (doc.get("asks") or (doc.get("writes") or {}).get("change")):
        problems.append("within: says which records it is given of what it asks for, and it asks for none (asks, writes.change)")
    if not isinstance(doc.get("goes_on", False), bool):
        problems.append("goes_on: true or false")
    if not isinstance(doc.get("refuses", False), bool):
        problems.append("refuses: true or false")
    outside = doc.get("outside", "")
    if "outside" in doc and not (isinstance(outside, str) and outside.strip() and len(outside) <= 200 and outside.isprintable()):
        problems.append('outside: one line of up to 200 characters that says what its words from outside are and who wrote them')
        outside = ""
    told = doc.get("provider_gives", "")
    if doc.get("provider_gives") not in (None, "") and not (aid.startswith("provider.") and isinstance(told, str) and told.strip() and len(told) <= 500
                                        and told.isprintable()):
        problems.append("provider_gives: one line of up to 500 characters, of a version of a module's provider: what it gives a step")
        told = ""
    asks, leaves_out = _asks(doc.get("asks"), problems)
    a = Action(id=aid, title=str(doc.get("title", "")), record=str(doc.get("record") or ""),
               summary=str(doc.get("summary", "")).strip(), params=io["params"], output=io["output"], settings=io["settings"],
               reads=_names(doc.get("reads"), "reads", problems), asks=asks, leaves_out=leaves_out, set=_names(writes.get("set"), "writes.set", problems),
               fetches=fetches.parse(doc.get("fetches"), io["settings"], problems),
               create=_names(writes.get("create"), "writes.create", problems), comment=writes.get("comment") is True, notice=writes.get("notice") is True, creates=creates,
               change=_by_type(writes.get("change"), "writes.change", problems), organization=_names(doc.get("organization"), "organization", problems),
               groups=_names(doc.get("groups"), "groups", problems),
               asks_agents=_names(doc.get("asks_agents"), "asks_agents", problems),
               asks_shown=_names(doc.get("asks_shown"), "asks_shown", problems), comments=_names(writes.get("comments"), "writes.comments", problems),
               tell_groups=_names(tells.get("groups"), "writes.tells.groups", problems),
               tell_people=_names(tells.get("people"), "writes.tells.people", problems),
               move=_by_type(writes.get("move"), "writes.move", problems), limits_from=_names(doc.get("limits_from"), "limits_from", problems),
               goes_on=doc.get("goes_on") is True, within=OWN_SPACE if doc.get("within") == OWN_SPACE else "",
               refuses=doc.get("refuses") is True,
               outside=str(outside).strip(), provider_gives=str(told).strip(), code=code, source=source,
               gives=LIST if doc.get("gives") == LIST else "",
               agent_reads=str(doc.get("agent_reads") or ""))
    if "agent_reads" in doc and not (isinstance(doc["agent_reads"], str) and doc["agent_reads"]):
        problems.append("agent_reads: the name of one file field of its record")
    elif a.agent_reads:
        problems += [f"agent_reads: it stands for a file where agents are concerned, so it only answers: take out {what}" for what, on in
                     (("writes", a.writes_any()), ("asks", a.asks), ("fetches", a.fetches), ("goes_on", a.goes_on), ("limits_from", a.limits_from),
                      ("groups", a.groups), ("asks_agents", a.asks_agents), ("asks_shown", a.asks_shown), ("gives", a.gives), ("outside", a.outside),
                      ("params", any(p.get("required") and p.get("default") is None for p in a.params))) if on]
        if takes_nova(a.code):
            problems.append("agent_reads: it asks Nova nothing: write `def run(input):`")
    if doc.get("gives") not in (None, "", LIST):
        problems.append(f'gives: "{LIST}", or leave it out')
    elif a.gives:
        problems += _list_problems(a)
    if len(a.limits_from) > MAX_LIMITS_FROM or not all(isinstance(r, str) and r.count("/") == 1 for r in a.limits_from):
        problems.append(f"limits_from: at most {MAX_LIMITS_FROM} spaces, each as \"Type/id\"")
    if len(a.asks_agents) > MAX_AGENT_WORKS:
        problems.append(f"asks_agents: at most {MAX_AGENT_WORKS} works")
    if len(a.asks_shown) > MAX_AGENT_WORKS:
        problems.append(f"asks_shown: at most {MAX_AGENT_WORKS} works")
    if len(a.groups) > MAX_GROUPS:
        problems.append(f"groups: at most {MAX_GROUPS}")
    if len(a.organization) > MAX_ORGANIZATION:
        problems.append(f"organization: at most {MAX_ORGANIZATION} settings")
    problems += [f'organization: {name!r} is not a setting written as "group.field"' for name in a.organization if not ORGANIZATION_NAME.fullmatch(name)]
    if len(a.code) > MAX_CODE:
        problems.append(f"code: the code is at most {MAX_CODE // 1024} KiB")
    else:
        problems += check_code(a.code, "action")
        if any(protocols.read(a.code)):
            problems.append("code: an action is given the record's fields it lists in `reads`, in `input`: write `def run(input):`")
        for where in [w for w, on in (("asks", a.asks), ("writes.change", a.change), ("fetches", a.fetches), ("goes_on", a.goes_on), ("groups", a.groups), ("asks_agents", a.asks_agents), ("asks_shown", a.asks_shown),
                                     ("limits_from", a.limits_from)) if on and not takes_nova(a.code)]:
            problems.append(f"{where}: it asks through the second thing `run` is given: write `def run(input, nova):`")
    if problems:
        raise DefinitionError(problems)
    return a


def _list_problems(a: Action) -> list[str]:
    """Why ``a``, which says it gives a list, is not one that only does: it changes nothing, and its ``output`` says the columns."""
    out = [f"gives: it gives a list, so it changes nothing: take out {what}" for what, on in
           (("writes", a.writes_any()), ("fetches", a.fetches), ("goes_on", a.goes_on), ("limits_from", a.limits_from)) if on]
    out += [f"params: {p['name']} is required, and nothing gives it where a list is shown: give it a default"
            for p in a.params if p.get("required") and p.get("default") is None]
    if not 1 <= len(a.output) <= MAX_LIST_COLUMNS:
        out.append(f"output: the columns of the list, from 1 to {MAX_LIST_COLUMNS} of them")
    for c in a.output:
        if c["type"] not in LIST_KINDS:
            out.append(f"output: {c['name']}: a column of a list is one of {', '.join(LIST_KINDS)}")
        elif c["name"] == "tone":
            out.append("output: tone says how a row is marked, so no column has that name")
        elif c.get("choices_from"):
            out.append(f"output: {c['name']}: a column of a list names its choices")
    names = [c["name"] for c in a.output]
    return out + [f"output: {n!r} is given twice" for n in dict.fromkeys(names) if names.count(n) > 1]


def unsettable(rt) -> dict[str, str]:
    """The fields of a record type no action sets or reads, with why: the lifecycle (only a move changes it), a move's
    stamps, the number and the key code (the hub writes them) and attachments."""
    out: dict[str, str] = {}
    lc = rt.lifecycle or {}
    for f in rt.fields:
        if lc and f["name"] in (lc.get("field"), lc.get("path")):
            out[f["name"]] = "it is the lifecycle: only a move changes it"
        elif f["name"] in schema.stamped(rt):
            out[f["name"]] = "a move stamps it"
        elif rt.number and f["name"] == rt.number.get("field"):
            out[f["name"]] = "it is the record's number, which Nova writes"
        elif f.get("key_code"):
            out[f["name"]] = "it is the code the record's key starts with"
        elif f["type"] == "attachment":
            out[f["name"]] = "it is a file"
    return out


def _one_file(f: dict) -> bool:
    """A field that holds one file: not a list's, nor a table's."""
    return f["type"] == "attachment" and "*" not in f["path"] and not any(part.isdigit() for part in f["path"].split("."))


def _workflow_file(rt, f: dict) -> bool:
    """A field of one file that only a workflow writes: an action sets it on the record it works on, since no person and no tool attaches it."""
    return _one_file(f) and schema.written_by(rt, f) == "workflow"


def unchangeable(hub, rt) -> dict[str, str]:
    """The fields no action changes with ``nova.change``, with why: what one never sets, but for a file (it writes a new one), and what nobody
    changes by hand."""
    out = {name: why for name, why in {**unsettable(rt), **audience_fields(hub, rt)}.items() if rt.field(name)["type"] != "attachment"}
    for f in rt.fields:
        if f.get("by") == "workflow":
            out.setdefault(f["name"], "it changes only through a workflow")
        elif "*" in f["path"] or any(part.isdigit() for part in f["path"].split(".")):
            out.setdefault(f["name"], "it is inside a list or table; an action changes whole fields")
    return {**dict.fromkeys(schema.decided_by_move(rt), "a move gives it"), **out}


def audience_fields(hub, rt) -> dict[str, str]:
    """The fields that decide who reads a record of ``rt`` (or of a type under it), with why: the one that names the scope it
    falls under, its owner, and, on a scope, the members, the groups and whether it is limited to them. An action works on
    a record for the people who read it, so it does not change who they are. (A record an action makes does name them:
    ``Engine._own_scope_kept``.)"""
    from .visibility import fields_at
    out: dict[str, str] = {}
    for t in hub.family(rt.id):
        kind = hub.record_type(t)
        if kind is None:
            continue
        said = [(kind.access, "it says whose record this is, which decides who reads it"),
                ((kind.owner or {}).get("field"), "it is where the record is kept, which decides who reads it")]
        if m := kind.members:
            said += [(name, "it decides who is in it, and who reads what is in it") for name in (m.field, m.restricted, m.roles)]
        for name, why in said:
            f = kind.field(name) if name else None
            for g in fields_at(kind, f["path"]) if f else ():
                out.setdefault(g["name"], why)
    return out


def _const_key(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _answers(tree) -> list[ast.Dict]:
    """The tables ``run`` returns as written: after ``return``, or given to a name it returns. A table inside one (a new
    record's fields) or used for something else is not an answer, whatever its keys are called."""
    runs = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == "run"]
    nodes = [n for f in runs for n in ast.walk(f)]
    given = [n.value for n in nodes if isinstance(n, ast.Return)]
    names = {v.id for v in given if isinstance(v, ast.Name)}
    given += [n.value for n in nodes if isinstance(n, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id in names for t in n.targets)]
    return [v for v in given if isinstance(v, ast.Dict)]


def undeclared_access(a: Action) -> list[str]:
    """What the code reads or writes that the action did not declare, as ``code: line N: ...`` problems. Nothing runs:
    the code is read as text. A read is a field named in ``input["record"]["fields"]`` (also through a name it was
    assigned to, with ``[...]`` or ``.get``); a write is a key of a ``set`` table, a ``type`` of a ``create`` item or a
    ``comment`` in what ``run`` returns (``_answers``). Only literal names are seen: ``check_writes`` still refuses the rest when it runs."""
    try:
        tree = ast.parse(a.code)
    except (SyntaxError, MemoryError, RecursionError, ValueError):
        return []  # ``check_code`` says what is wrong
    kinds: dict[str, str] = {}  # a name -> what it holds: "input", "record" or "fields"
    step = {("input", "record"): "record", ("record", "fields"): "fields"}

    def kind(node):
        if isinstance(node, ast.Name):
            return "input" if node.id == "input" and "input" not in kinds else kinds.get(node.id)
        key, base = None, None
        if isinstance(node, ast.Subscript):
            key, base = _const_key(node.slice), node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                and node.args:
            key, base = _const_key(node.args[0]), node.func.value
        return step.get((kind(base), key)) if key is not None and base is not None else None

    for _ in range(3):  # a name may be made from another: ``rec = input["record"]``, then ``f = rec["fields"]``
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                k = kind(n.value)
                if k:
                    kinds[n.targets[0].id] = k
    problems, seen = [], set()

    def say(line, text):
        if (line, text) not in seen:
            seen.add((line, text))
            problems.append(f"code: line {line}: {text}")

    for n in ast.walk(tree):
        key, base = None, None
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load):
            key, base = _const_key(n.slice), n.value
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args:
            key, base = _const_key(n.args[0]), n.func.value
        if key is not None and base is not None and kind(base) == "fields" and key not in a.reads:
            say(n.lineno, f"it reads {key}, which is not in reads (add it to reads)")
    for answer in _answers(tree):
        for k, v in zip(answer.keys, answer.values):
            name = _const_key(k)
            if name == "set" and isinstance(v, ast.Dict):
                for sk in v.keys:
                    field_ = _const_key(sk)
                    if field_ is not None and field_ not in a.set:
                        say(sk.lineno, f"it sets {field_}, which is not in writes.set (add it to writes.set)")
            elif name == "create" and isinstance(v, (ast.List, ast.Tuple)):
                for item in v.elts:
                    for ik, iv in zip(item.keys, item.values) if isinstance(item, ast.Dict) else ():
                        t = _const_key(iv) if _const_key(ik) == "type" else None
                        if t is not None and t not in a.create:
                            say(iv.lineno, f"it creates {t}, which is not in writes.create (add it to writes.create)")
            elif name == "comment" and not a.comment and not (isinstance(v, ast.Constant) and not v.value):
                say(v.lineno, "it writes a comment, which writes.comment does not allow (set it to true)")
            elif name == "notice" and not a.notice and not (isinstance(v, ast.Constant) and not v.value):
                say(v.lineno, "it tells whoever has the record, which writes.notice does not allow (set it to true)")
            elif (key_ := {"comments": "comments", "notices": "tells", "moves": "move"}.get(name)) and not (
                    a.tell_groups or a.tell_people if name == "notices" else a.comments if name == "comments" else a.move) \
                    and not (isinstance(v, (ast.List, ast.Tuple)) and not v.elts):
                say(v.lineno, f"it answers with {name}, which writes.{key_} does not allow (name what there)")
    return problems


CHANGES_IN_WORDS = ("how many tracked changes are open in the files of the record it is shown on and of what that record holds, and the "
                    "name each file gives their author, of the files the person looking may open")

CALLED = {"nova.records.one": ("ref",), "nova.records.find": ("type", "where"), "nova.text": ("ref", "field"), "nova.blocks": ("ref", "field"),   # what a call is given, in its order
          "nova.change": ("ref", "values"), "nova.keep": (), "nova.kept": (), "nova.fetch": ("id",), "nova.file": ("ref", "field"), "nova.table": ("ref", "field", "n", "start", "count"), "nova.cells": ("ref", "field"), "nova.pages": ("ref", "field"), "nova.fields": ("ref", "field"), "nova.changes": (), "nova.comments": ("ref", "field"), "nova.later": (), "nova.group": ("id",), "nova.active": ("field",), "nova.agent_for": ("work",), "nova.shown": ("work",), "nova.limited": ("ref",)}


def wrong_files(a: Action) -> list[str]:
    """What is wrong with a file the code writes out by its blocks or rows (``nova/file_forms.py``), said before it runs."""
    try:
        tree = ast.parse(a.code)
    except (SyntaxError, MemoryError, RecursionError, ValueError):
        return []
    return [f"code: line {line}: {why}" for line, why in file_forms.written(tree)]


def undeclared_asks(hub, a: Action) -> list[str]:
    """What the code asks Nova for that ``asks`` (``writes.change``, for a change) does not name, said as :func:`undeclared_access` says it: a type written out in a call
    (:data:`CALLED`), and a field written out in what it looks for or whose file it reads. ``nova/asks.py`` refuses the rest when it runs."""
    problems, asks = [], takes_nova(a.code)
    for n in ast.walk(ast.parse(a.code)):
        if asks and isinstance(n, ast.Attribute) and ast.unparse(n.value) in ("nova", "nova.records") \
                and not any(f"{call}.".startswith(f"{ast.unparse(n)}.") for call in CALLED):
            problems.append(f"code: line {n.lineno}: {sandbox.NEVER % n.attr}")
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and (takes := CALLED.get(ast.unparse(n.func)))):
            continue
        given = {**dict(zip(takes, n.args)), **{k.arg: k.value for k in n.keywords}}
        if n.func.attr == "agent_for":
            if isinstance(named := given.get("work"), ast.Constant) and named.value not in a.asks_agents:
                problems.append(f"code: line {n.lineno}: it asks whether an agent can do {named.value!r}, which is not in asks_agents")
            continue
        if n.func.attr == "shown":
            if isinstance(named := given.get("work"), ast.Constant) and named.value not in a.asks_shown:
                problems.append(f"code: line {n.lineno}: it asks what was shown at {named.value!r}, which is not in asks_shown")
            continue
        if n.func.attr == "active":
            if isinstance(named := given.get("field"), ast.Constant) and named.value not in a.reads:
                problems.append(f"code: line {n.lineno}: it asks whether the member in {named.value!r} can still take work, which is not in reads")
            continue
        if n.func.attr == "group":
            if isinstance(named := given.get("id"), ast.Constant) and named.value not in a.groups:
                problems.append(f"code: line {n.lineno}: it asks who is in the group {named.value!r}, which is not in groups")
            continue
        if n.func.attr == "fetch":
            pid = _const_key(n.args[0]) if n.args else None
            if pid is not None and pid not in {p["id"] for p in a.fetches}:
                problems.append(f"code: line {n.lineno}: it fetches {pid}, which is not in fetches (add it to fetches)")
            continue
        t = (_const_key(given.get("ref")) or "").partition("/")[0] or _const_key(given.get("type"))
        if t is None or n.func.attr in ("file", "table", "cells", "pages", "fields", "comments", "blocks") and _const_key(given.get("field")) in a.reads and hub.is_a(t, a.record):   # (its own record's)
            continue
        if n.func.attr == "change":
            may = next((names for x, names in a.change.items() if hub.is_a(t, x)), None)
            if may is None:
                problems.append(f"code: line {n.lineno}: it changes {t}, which is not in writes.change (add it to writes.change)")
            problems += [f"code: line {k.lineno}: it changes {name} of {t}, which is not in writes.change (add it to writes.change)"
                         for k in (given["values"].keys if may is not None and isinstance(given.get("values"), ast.Dict) else ())
                         if (name := _const_key(k)) is not None and name not in may]
            continue
        named = next((x for x in a.asks if hub.is_a(t, x)), None)
        if named is None:
            problems.append(f"code: line {n.lineno}: it asks for {t}, which is not in asks (add it to asks)")
            continue
        if (name := _const_key(given.get("field"))) is not None and name not in a.asks[named]:
            problems.append(f"code: line {n.lineno}: it asks for the file in {name} of {t}, which is not in asks (add it to asks)")
        rt, by = hub.record_type(t), given.get("where")
        for k in by.keys if isinstance(by, ast.Dict) else ():
            name = _const_key(k)
            f = rt.field(name) if rt is not None and name else None
            if name is not None and name not in a.asks[named] and not (f and rt.lifecycle and f["path"] == rt.lifecycle.get("path")):
                later = (f". {t} has a {name} only once a workflow it names is in force: where that is coming, put the type and the workflow "
                         f"in force first" if name == schema.STATE_KEY and rt is not None and not rt.lifecycle else "")
                problems.append(f"code: line {k.lineno}: it looks through {t} by {name}, which is not in asks (add it to asks){later}")
    return problems


def check_definition(hub, source: str, *, brought: bool = False) -> Action:
    """Parse an action and check it against this organization: its record type, the fields it reads and sets, the types
    it creates, a ``by`` parameter if it comments, and how data flows between access schemes. Raises DefinitionError
    with every problem. ``brought``: a module (or a connector) brings it now, so its id may be one that is not here yet."""
    from . import replaced
    a = parse(source)
    problems: list[str] = []
    if "." in a.id and not brought and not hub.action_versions(a.id) and replaced.of_module(hub, a.id) is None:
        problems.append(f"id: an id with a dot in it is a module's, and no module brought {a.id}: give yours one of lower-case letters, "
                        f"digits and dashes")
    if not brought and replaced.aside(hub, a.id):
        raise DefinitionError([f"id: its module took this action away; the organization's version of {a.id} comes back with it"])
    rt = hub.record_type(a.record)
    if rt is None:
        raise DefinitionError([f"record: there is no record type {a.record!r}. {schema.TYPE_FIRST}"])
    if rt.abstract and not names_all(rt):
        problems.append(f"record: {rt.label} is a base type with no records of its own; name a type under it")
    problems += [f"{where}: no action works on definitions ({t}): they change only by a proposal that a second policy owner approves"
                 for where, t in [("record", a.record), *(("writes.create", t) for t in a.create)] if t in hub.types_not_automated()]
    banned, decides = unsettable(rt), audience_fields(hub, rt) if a.set else {}
    for name in a.reads:
        f = rt.field(name)
        if f is None:
            problems.append(f"reads: {rt.label} has no field {name!r}")
        elif name in banned and not _one_file(f):   # (a file's name, kind and size; its bytes by ``nova.file``)
            problems.append(f"reads: {name} is not offered to an action: {banned[name]}")
    for name in a.set:
        f = rt.field(name)
        if f is None:
            problems.append(f"writes.set: {rt.label} has no field {name!r}")
        elif name in banned and not _workflow_file(rt, f):
            problems.append(f"writes.set: {name} cannot be set by an action: {banned[name]}")
        elif name in decides:
            problems.append(f"writes.set: {name} cannot be set by an action: {decides[name]}")
        elif "*" in f["path"] or any(part.isdigit() for part in f["path"].split(".")):
            problems.append(f"writes.set: {name} is inside a list or table; an action sets whole fields")
    for t in a.create:
        ct = hub.record_type(t)
        if ct is None:
            problems.append(f"writes.create: there is no record type {t!r}. {schema.TYPE_FIRST}")
        elif ct.abstract:
            problems.append(f"writes.create: {ct.label} is a base type with no records of its own")
    for where, t, wants in [*(("asks", *x) for x in a.asks.items()), *(("writes.change", *x) for x in a.change.items())]:
        at = hub.record_type(t)
        if at is None:
            problems.append(f"{where}: there is no record type {t!r}. {schema.TYPE_FIRST}")
            continue
        if t in hub.types_not_automated():
            problems.append(f"{where}: no action {'reads' if where == 'asks' else 'changes'} definitions ({t})")
        if at.abstract:
            problems.append(f"{where}: {at.label} is a base type with no records of its own; name the types under it")
        kept = unsettable(at) if where == "asks" else unchangeable(hub, at)
        for name in wants:
            if at.field(name) is None:
                problems.append(f"{where}: {at.label} has no field {name!r}")
            elif name in kept and at.field(name)["type"] != "attachment":   # (a file: its words, ``nova.text``, and a new one)
                problems.append(f"{where}: {name} of {schema.a_an(at.label)} is not {'offered to' if where == 'asks' else 'changed by'} an action: {kept[name]}")
        if where != "asks" and not wants:
            problems.append(f"{where}: name the fields of {at.label} it changes")
    for where, t in [*(("writes.comments", t) for t in a.comments), *(("writes.move", t) for t in a.move)]:
        at = hub.record_type(t)
        if at is None:
            problems.append(f"{where}: there is no record type {t!r}. {schema.TYPE_FIRST}")
        elif t in hub.types_not_automated():
            problems.append(f"{where}: no action {'comments on' if where == 'writes.comments' else 'moves'} definitions ({t})")
        elif where == "writes.move":
            if not a.move[t]:
                problems.append(f"{where}: name the states {schema.a_an(at.label)} is moved to")
            for state in a.move[t]:
                ways = [x for x in (at.lifecycle or {}).get("transition", ()) if x["to"] == state]
                if state not in (at.states() if at.lifecycle else ()):
                    problems.append(f"{where}: {at.label} has no state {state!r}")
                elif ways and all(x.get("sign") for x in ways):
                    problems.append(f"{where}: a person signs for {schema.a_an(at.label)} to be {schema.mid_sentence(at.state_label(state))}: no action moves it there")
    there_are = {r["id"] for r in hub.roles()} if a.tell_groups else set()
    problems += [f"writes.tells: there is no group {g!r}" for g in a.tell_groups if g not in there_are]
    for name in a.tell_people:
        named = [(rt, a.reads), *((hub.record_type(t), names) for t, names in a.asks.items())]
        if not any(at is not None and name in names and (f := at.field(name)) is not None and f["type"] == "member" for at, names in named):
            problems.append(f"writes.tells: {name!r} is no person field it reads: name one of the record it works on (in reads) or of a type it asks for (in asks)")
    if a.comment and not any(p["name"] == "by" and p["type"] == "member" for p in a.params):
        problems.append("writes.comment: a comment is written by someone: add a parameter named by of type member")
    problems += [*undeclared_access(a), *undeclared_asks(hub, a), *wrong_files(a)]
    for key, specs in (("params", a.params), ("settings", a.settings)):
        names = [p["name"] for p in specs]
        problems += [f"{key}: {n!r} is given twice" for n in dict.fromkeys(names) if names.count(n) > 1]
    problems += [f"organization: {why}" for name in a.organization if (why := unnameable(hub, name))]
    if a.agent_reads:
        problems += _agent_reads_problems(hub, a, rt)
    there = {r["id"] for r in hub.roles()} if a.groups else set()
    problems += [f"groups: there is no group {g!r}" for g in a.groups if g not in there]
    flows = class_flows(hub, a, rt)
    problems += flows["refused"]
    if not brought:
        problems += replaced.problems(hub, a)
    if problems:
        raise DefinitionError(problems)
    return a


def _agent_reads_problems(hub, a: Action, rt) -> list[str]:
    """Why ``a`` cannot stand for the file field it names where agents are concerned."""
    from . import agent_reads
    f = rt.field(a.agent_reads)
    if f is None or f["type"] != "attachment":
        return [f"agent_reads: {rt.label} has no file field {a.agent_reads!r}"]
    out = [f"agent_reads: the words of {f['label']} are written into {g['label']} (from_file), where an agent reads them whole"
           for g in rt.fields if g.get("from_file") == f["name"]]
    return out + [f"agent_reads: “{other.title if other else aid}” already stands for {f['label']} of {rt.label}: one action for a type and a field"
                  for aid, record, field, other, _ in agent_reads.own_rules(hub)
                  # (one of the organization's own and one a module brought both hold, each keeping back more)
                  if aid != a.id and ("." in aid) == ("." in a.id) and field == f["name"] and (hub.is_a(a.record, record) or hub.is_a(record, a.record))]


def unnameable(hub, name: str) -> str | None:
    """Why no action is given the organization's setting ``name`` (``group.field``), or None. Only a field a settings form declares is given, the
    ones everybody here reads under Settings, and not one its form marks ``secret``."""
    group, _, at = name.partition(".")
    g = hub.declared_groups().get(group)
    f = next((f for f in g["fields"] if f["name"] == at), None) if g else None
    if f is None:
        return f"{name} is no field of a settings form here: an action is given only what a settings form declares"
    if f.get("secret"):
        return f"{name} holds a key, a password or a token (its settings form marks it secret): no action is given it"
    return None


def organization_values(hub, a: Action) -> dict:
    """``input["organization"]``: the settings the definition names and no other, as ``{group: {field: value}}``. Asked again at each run, so a form
    that came to mark one secret, or dropped it, stops the next run."""
    out: dict = {}
    for name in a.organization:
        if why := unnameable(hub, name):
            raise ActionRefused(f"{a.title} is not run: {why}")
        group, _, at = name.partition(".")
        out.setdefault(group, {})[at] = hub.group_values(group).get(at)
    return out


def worked_on(hub, rt) -> list:
    """The types of the records an action on ``rt`` may work on: ``rt`` and each type under it that has records of its own."""
    found = (rt if t == rt.id else hub.record_type_for_reading(t) for t in hub.family(rt.id))
    return [x for x in found if x is not None and not x.abstract]


def _under(rt, at) -> str:
    """What begins a sentence about ``at``, a type under ``rt``."""
    return "" if at.id == rt.id else f"on {schema.mid_sentence(at.plural)}, "


def class_flows(hub, a: Action, rt=None) -> dict:
    """How the action moves data between access schemes, as ``{"refused": [...], "listed": [...]}``, on a record of ``rt`` and of every
    type under it (:func:`worked_on`).

    A scheme guards a value (a field's own, else its record type's: ``rt.field_class``). What the action may write is
    each field it sets, each type it creates (in that type's scheme), its comment and its declared output (the run's
    context, read by later steps and its page: in the record's scheme). Reading a value in one scheme and writing outside
    that scheme is refused (and a value kept apart from its record is never put in a record made, whatever its scheme): it would carry the value to people who may not read it. The one flow allowed is a value
    from the record's own scheme into a field the record type keeps in a scheme of its own (a narrower audience): it is
    listed, recorded on the approval and part of what the approver signs. A value a workflow step passes the action is
    judged by the same rule (``param_flows``). Where two types have one class, the lines of the specifications still say who reads
    each (``flows.closer``)."""
    rt = rt or hub.record_type(a.record)
    if rt is None:
        return {"refused": [], "listed": [], "carried": []}
    word = _scheme_words(hub)
    kept, listed, carried = {}, {}, {}   # each sentence, with what it begins with
    for at in worked_on(hub, rt):
        on, judged = _under(rt, at), set()
        refused, narrowed = _flows(at, _sources(hub, a, at), _targets(hub, a, at), word)
        for said, source, (stype, name), (ttype, into) in refused:
            judged.add((stype.id, name, ttype.id))
            if not (stype.abstract or ttype.abstract) and flowsmod.given_nobody(hub, stype):   # (nobody is told of yet: the write asks)
                carried[flowsmod.not_said(stype, ttype)] = None
            elif flowsmod.between(hub, stype, [name] if name else [], ttype, into):   # (who may read the target may read the source)
                carried[flowsmod.in_words(stype, ttype)] = None
            else:
                kept.setdefault(f"it {said}: a value kept in scheme {word(source)} goes only to {word(source)}", on)
        for stype, name, ttype, into, one in _pairs_on(hub, a, at):
            if one or stype is None or ttype is None or (stype.id, name, ttype.id) in judged:
                continue
            if not flowsmod.closer(hub, stype, [name] if name else [], ttype, into):
                continue
            if flowsmod.given_nobody(hub, stype):
                carried[flowsmod.not_said(stype, ttype)] = None
            else:
                kept.setdefault(f"what it is given of {schema.a_an(schema.mid_sentence(stype.label))} would go into {schema.a_an(schema.mid_sentence(ttype.label))}, "
                                f"which more people may read", on)
        for said, *_ in narrowed:
            listed.setdefault(f"it {said}", on)
    pairs = [(s, t) for s, _, t, *_ in flow_pairs(hub, a, rt) if not (s.abstract or t.abstract) and s.id != t.id]
    if len({there for pair in pairs for x in pair for there in flowsmod.places(hub, x)}) > 1:
        listed_too = [ASKED_AT_EACH_WRITE]
    else:
        listed_too = []
    return {"refused": [f"reads/writes: {on}{said}" for said, on in kept.items()],
            "listed": [f"{on}{said}" for said, on in listed.items()] + list(carried) + listed_too + _out_of_scope(hub, a, rt),
            "carried": list(carried)}


ASKED_AT_EACH_WRITE = ("Where what it reads is under another permission specification than what it writes, it writes only where everybody who "
                       "may read what is written may read that too: asked at each write")


def _reads(hub, a: Action, rt) -> list[tuple]:
    """What the action reads of the record it works on, as ``(said, class, apart, type, field)``."""
    return [(f"reads {n}", c, c != rt.scheme, rt, n) for n in a.reads if (f := rt.field(n)) for c in sorted(field_lines.guards(hub, rt, f))]


def _sources(hub, a: Action, rt) -> list[tuple]:
    """What the action reads, of the record it works on and of those it asks for, as :func:`_reads` says it."""
    return [*_reads(hub, a, rt), *_asked(hub, a)]


OTHER_RECORDS = ("create ", "change ", "comment on ", "move ")   # the targets (:func:`_targets`) that are not the record it works on


def flow_pairs(hub, a: Action, rt) -> list[tuple]:
    """Every way the action may carry something, as ``(source type, field or "", target type, fields, one record)``, on a record of ``rt``
    and of every type under it. One record: from the record it works on into that same record."""
    out = {}
    for at in worked_on(hub, rt):
        out.update({(getattr(s, "id", None), name, getattr(t, "id", None), into, one): (s, name, t, into, one)
                    for s, name, t, into, one in _pairs_on(hub, a, at)})
    return list(out.values())


def _pairs_on(hub, a: Action, rt) -> list[tuple]:
    """:func:`flow_pairs` on a record of ``rt`` alone."""
    out = {}
    for sources, own in ((_reads(hub, a, rt), True), (_asked(hub, a), False)):
        for *_, stype, name in sources:
            for what, (*_, ttype, into) in _targets(hub, a, rt).items():
                one = own and not what.startswith(OTHER_RECORDS)
                out[getattr(stype, "id", None), name, getattr(ttype, "id", None), tuple(into), one] = (stype, name, ttype, tuple(into), one)
    return list(out.values())


def beyond_schemes(hub, a: Action) -> bool:
    """Whether the action carries a value out of its access scheme at all, so that each of its writes has to ask who may read what (``flows.lets``)."""
    said = class_flows(hub, a)
    return bool(said["carried"] or said["refused"])


def _asked(hub, a: Action) -> list[tuple]:
    """What it asks for while it runs, for :func:`_flows`: each type, and those under it, by its own scheme, and each field by the one it is kept in
    when that is another."""
    out = []
    for t, names in a.asks.items():
        for at in filter(None, (hub.record_type_for_reading(x) for x in hub.family(t))):
            said = f"asks for {schema.mid_sentence(at.plural)}"
            out.append((said, at.scheme, False, at, ""))
            out += [(f"{said}: {n}", c, True, at, n) for n in names if (f := at.field(n)) for c in sorted(field_lines.guards(hub, at, f) - {at.scheme})]
    return list({(s[0], s[1]): s for s in out}.values())


def asked_schemes(hub, a: Action) -> set[str]:
    """The schemes of everything the action may be given when it asks."""
    return {s[1] for s in _asked(hub, a)}


def _out_of_scope(hub, a: Action, rt) -> list[str]:
    """For the approver: the records it may make where people read them who do not read the record it works on. Which scope a
    new record is in is known only when it is made; out of a limited one it is then refused (``Engine._own_scope_kept``)."""
    if not a.create:
        return []
    plan = reach.plan_of(hub)
    kept = [t for t in hub.family(rt.id) if t in plan.scoped]
    if not kept:
        return []
    label = plan.labels[kept[0]]
    return [f"it may make {schema.a_an(ct.label)} outside the {label} of the record it works on (not where that {label} is "
            f"limited to some people)" for t in a.create if (ct := hub.record_type(t)) is not None]


def param_flows(hub, a: Action, wf, step, rt) -> list[str]:
    """What is wrong with what a workflow step passes the action, by the rule for what the action reads itself
    (``class_flows``): a parameter filled from a value of one scheme, given to an action that would write it outside that
    scheme. ``rt``: the type of the workflow's record; each type under it is asked too. A value of the record's own scheme that would go into
    a field kept in a narrower one is allowed, and not said."""
    out = {}
    for at in worked_on(hub, rt) or [rt]:
        for said in _param_flows_on(hub, a, wf, step, at):
            out.setdefault(said, _under(rt, at))
    return [f"{on}{said}" for said, on in out.items()]


def _param_flows_on(hub, a: Action, wf, step, rt) -> list[str]:
    from . import visibility
    reads, unknown = visibility.param_reads(wf, step, rt, visibility.input_classes(hub, wf), hub)
    problems = [f"{{{{{p}}}}} names no field of {schema.a_an(rt.label)}: name the field the action is to be given"
                for p in dict.fromkeys(unknown)]
    targets = _targets(hub, a, rt)
    refused, _ = _flows(rt, [(f"is given {name} from {{{{{path}}}}}", c, None, rt, "") for name, path, classes in reads
                             for c in sorted(classes)], targets, _scheme_words(hub))
    word = _scheme_words(hub)
    problems += [f"it {said}: a value kept in scheme {word(source)} goes only to {word(source)}" for said, source, *_ in refused]
    judged = {said for said, *_ in refused}
    for name, path, _ in reads:
        head, _, rest = path.partition(".")
        if head != "record" or any(x.startswith(f"is given {name} from {{{{{path}}}}}") for x in judged):
            continue
        fields = [f["name"] for f in rt.fields if f["path"].split(".")[0] == rest.split(".")[0] and f["type"] not in ("reference", "member")]
        if not fields:   # (an address or a person says nothing of the record)
            continue
        problems += [f"it is given {name} from {{{{{path}}}}} and would put it into {schema.a_an(schema.mid_sentence(t.label))}, which more "
                     f"people may read than {schema.a_an(schema.mid_sentence(rt.label))}"
                     for *_, t, into in targets.values() if flowsmod.closer(hub, rt, fields, t, into)]
    return list(dict.fromkeys(problems))


def carries_closer(hub, a: Action, rt, words: list[tuple]) -> bool:
    """Whether the lines keep something of ``words`` (``(record type, field names)``), which parameters give the action, from somebody who may
    read what it writes on a record of ``rt``: each write asks then (``flows.lets``)."""
    return any(flowsmod.closer(hub, at, names, t, into) for *_, t, into in _targets(hub, a, rt).values() for at, names in words)


def _scheme_words(hub):
    """An access class as a refusal names it: a scheme by its id, a field's own by the field."""
    return lambda c: field_lines.label(hub, c) if c.startswith(field_lines.PREFIX) else c


def _targets(hub, a: Action, rt) -> dict:
    """Where the action may write, as ``{what: (the classes it is kept in, is it a field, is it a record made, the type, the fields)}``."""
    targets = {f"set {n}": (field_lines.guards(hub, rt, f), True, False, rt, [n]) for n in a.set if (f := rt.field(n))}
    for t in a.create:
        ct = hub.record_type(t)
        if ct is not None:
            targets[f"create {ct.label}"] = ({ct.scheme}, False, True, ct, [])
    for t, names in a.change.items():   # another record's readers may not be this one's, so a value kept apart goes in none of its fields
        for at in filter(None, (hub.record_type_for_reading(x) for x in hub.family(t))):
            targets |= {f"change {n} of {schema.a_an(schema.mid_sentence(at.label))}": (field_lines.guards(hub, at, f), False, True, at, [n]) for n in names if (f := at.field(n))}
    if a.comment:
        targets["comment"] = ({rt.scheme}, False, False, rt, [])
    for t in a.comments:
        for at in filter(None, (hub.record_type_for_reading(x) for x in hub.family(t))):
            targets[f"comment on {schema.a_an(schema.mid_sentence(at.label))}"] = ({at.scheme}, False, True, at, [])
    for t in a.move:
        for at in filter(None, (hub.record_type_for_reading(x) for x in hub.family(t))):
            targets[f"move {schema.a_an(schema.mid_sentence(at.label))}"] = ({at.scheme}, False, True, at, [])
    if a.tell_groups or a.tell_people:
        targets["tell people"] = ({rt.scheme}, False, True, rt, [])
    if a.goes_on:
        targets["say how far it is"] = ({rt.scheme}, False, False, rt, [])
    if a.notice:
        targets["tell whoever has the record"] = ({rt.scheme}, False, False, rt, [])
    if a.output and not a.gives:   # (a list is shown to whoever asked for it, who read all it was made of, and is kept nowhere)
        targets["output"] = ({rt.scheme}, False, False, rt, [])
    return targets


def _flows(rt, sources: list[tuple], targets: dict, word=str) -> tuple[list, list]:
    """The flows from each source (``(what it is said as, its scheme)``, and whether that is another than its record's, where the record is not
    the one the action works on) to each target: those refused and those listed for the approver, each ``(in words, the source's scheme)``."""
    refused, listed = [], []
    for name, source, own, stype, sname in sources:
        apart = source != rt.scheme if own is None else own
        for what, (schemes, is_field, makes, ttype, into) in targets.items():
            # a record made from a value kept apart from its own record is read by all of its scheme, including people
            # who may not read the record the value is kept on: refused even in the value's own scheme
            if source in schemes and not (makes and apart):
                continue
            said = f"{name} (scheme {word(source)}) and would {what} (scheme {' and '.join(sorted(map(word, schemes)))})"
            # into a field kept apart: a narrower audience than the record's
            (listed if is_field and source == rt.scheme else refused).append((said, source, (stype, sname), (ttype, into)))
    return refused, listed


# ------------------------------------------------------------------------------------------------------ running
WRITE_WORDS = ("set", "create", "comment", "notice", "output", "comments", "notices", "moves")  # what the code may return: a closed set, grown by adding keys
RUNNERS = ("local",)


class ActionRefused(ValueError):
    """An action did not run, or what it answered was refused. The message is plain words; ``details`` is what the
    track keeps of the run (the version, the code's hash, the sandbox's log and traceback)."""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.details = dict(details or {})


class Refusal(ActionRefused):
    """An action answered ``{"refuse": words}``: it wrote nothing, and it is no fault. The message is its words, plain text of at most
    :data:`MAX_REFUSAL`. ``outside``: it read outside words, so these are kept as its other words are."""

    outside = False


class KeptApart(ValueError):
    """What an action would write may not go where it would: said in words that quote nothing it was given."""


class OwnBlock:
    """An own action as the job queue sees a block: what it is called, its code and which version this run pinned."""
    runtime = "action"

    def __init__(self, action: Action, version: int):
        self.action, self.version, self.params = action, version, {}
        self.follows: str | None = None  # the permission specification that held for that record then
        self.limits: set[str] = set()  # the records whose limits on seeing held for it then
        self.given: list[str] = []  # the other records whose words its parameters may hold, and the limits that held for them then
        self.given_limits: set[str] = set()
        self.given_under: dict[str, str] = {}   # the permission specification that held for each of those then
        self.asks = None  # what answers it while it runs (``asks.Asks``)
        self.from_run = True  # whether a parameter takes anything from the run but who set it going (``Asks.given_nothing``)
        self.quoted: dict[str, set[str]] = {}   # what the steps it quotes read that not everybody reads who reads the run's record
        self.beyond = False  # it carries a value out of its access scheme: each write asks who may read what (``flows.lets``)
        self.said: list[str] = []   # the fields of the run's record whose words its parameters give it
        self.files = 0    # the bytes of files that may pass between it and Nova, for one that names a file field
        self.id, self.code, self.code_sha256 = action.key, action.code, action.code_sha256

    def when_read(self, own: str) -> dict:
        """What held when the records it was given were read (``flows.lets``): the limits, and the specification each followed."""
        asks = self.asks
        then = {**({own: self.follows} if own and self.follows else {}), **self.given_under, **(asks.followed if asks else {})}
        return {"held": {*self.limits, *self.given_limits, *(asks.limits if asks else ())}, "then": then}


NOT_SAID = "the action stopped, and why is not kept here: it was given what a record says that not everybody may read who reads this one"


def details_of(block: OwnBlock, **more) -> dict:
    return {"action_version": block.version, "code_sha256": block.code_sha256, **more}


def run_sandboxed(code: str, inputs: dict, *, runner: str = "local", answer=None, files: int = 0, timeout: float = sandbox.TIMEOUT) -> dict:
    """The one seam every own action's code goes through: ``{"output": what run() returned, "log": text}``. ``answer``: what it may ask while
    it runs, for code that takes ``nova`` (``nova/asks.py``). The only
    runner is ``local`` (``nova/sandbox.py``, a fresh child process with limits, and the OS boundary where the host gives
    one); another runner, isolated further, stands behind the same call. Raises ``ActionRefused``."""
    if runner not in RUNNERS:
        raise ActionRefused(f"there is no runner {runner!r} for actions")
    try:
        return sandbox.run_code(code, inputs, files=files, timeout=timeout, **({"answer": answer} if answer is not None and takes_nova(code) else {}))
    except sandbox.SandboxError as exc:
        # the sandbox runs blocks too, and calls what it ran "the block": here it is an action
        raise ActionRefused(re.sub(r"^the block\b", "the action", str(exc)),
                            {"log": exc.log, "traceback": exc.traceback}) from None


class OwnEngine:
    """The ``local`` engine for an own action (``nova/backends.py`` has the others, for blocks)."""
    name = "local"

    @staticmethod
    def run(block: OwnBlock, inputs: dict, meta: dict) -> dict:
        try:
            return run_sandboxed(block.code, inputs, answer=block.asks, files=block.files)
        except ActionRefused as exc:
            if block.asks is not None and not block.asks.kept():
                if not block.asks.given_nothing():
                    raise ActionRefused(NOT_SAID, details_of(block)) from None
                raise ActionRefused(str(exc), details_of(block)) from None   # (its words alone: not what it printed)
            raise ActionRefused(str(exc), {**details_of(block), **exc.details}) from None


def with_made(value, made: list[str]):
    """``value`` with each ``{"reference": "$2"}`` in it as the record the third item of ``create`` made (``made``: those made so far)."""
    if isinstance(value, list):
        return [with_made(v, made) for v in value]
    if not isinstance(value, dict):
        return value
    named = value.get("reference")
    if isinstance(named, str) and named.startswith("$"):
        if not named[1:].isdecimal() or int(named[1:]) >= len(made):
            raise ValueError(f"the action named {named!r}, which is not a record it made before this one")
        return {**value, "reference": made[int(named[1:])]}
    return {k: with_made(v, made) for k, v in value.items()}


def names_made(value) -> bool:
    """Whether ``value`` holds ``{"reference": "$..."}``: a record the same answer makes."""
    if isinstance(value, list):
        return any(map(names_made, value))
    if not isinstance(value, dict):
        return False
    named = value.get("reference")
    return named.startswith("$") if isinstance(named, str) else any(map(names_made, value.values()))


def _placed(hub, f: dict, value, types: list[str], name: str):
    """``value``, a value of ``set`` that names records the answer makes (``types``: theirs, in order), with each as a stand-in of its
    type, so that the whole is checked before anything is written. Raises ValueError where ``$n`` is no record of this answer or the
    field (or the column of a table) does not take one of its type."""
    if not names_made(value):
        return value
    if f.get("list") and isinstance(value, list):
        return [_placed(hub, {**f, "list": False}, v, types, name) for v in value]
    if f["type"] == "table" and isinstance(value, list) and all(isinstance(row, dict) for row in value):
        columns = {c["name"]: c for c in f.get("columns") or ()}
        return [{k: _placed(hub, columns.get(k) or {"type": ""}, v, types, f"{name}.{k}") for k, v in row.items()} for row in value]
    named = value.get("reference") if f["type"] == "reference" and isinstance(value, dict) and set(value) == {"reference"} else None
    if not isinstance(named, str):
        raise ValueError(f"{name} to a record the answer makes, which it does not take")
    if not (named[1:].isdecimal() and int(named[1:]) < len(types)):
        raise ValueError(f"{name} to {named!r}, which is not a record the answer makes")
    made = types[int(named[1:])]
    if (targets := f.get("target")) and not any(hub.is_a(made, t) for t in targets):
        raise ValueError(f"{name} to {named!r}, a record of a type it does not take")
    return {"reference": f"{made}/made"}


def sandbox_input(hub, a: Action, ref: str, rec: dict, params: dict, today: str, now: str) -> dict:
    """All the code is given, as data: its parameters, what it is set to, the declared fields of the run's record, and the day and time."""
    rt = hub.record_type(ref.split("/", 1)[0]) if rec is not None else None
    return {"params": params, "settings": coerce(a.settings, {}), "today": today, "now": now, "record": given_as(hub, rt, ref, rec, a.reads) if rec is not None else None,
            **({"organization": organization_values(hub, a)} if a.organization else {})}


def given_as(hub, rt, ref: str, rec: dict, fields: list[str]) -> dict:
    """A record as an action's code has it: its address and key, its type, the state it is in and these fields."""
    own = hub.type_for(rt, rec) if rt else None   # (its states may be those of the workflow it follows)
    state = own.state_of(rec) if own is not None and own.lifecycle else None
    return {"ref": ref, "key": hub.key_of(ref), "type": ref.partition("/")[0], "state": state,
            "finished": own is not None and own.is_marked(state, "finished"),
            "fields": {name: _plain(f, schema.first(rec, f["path"])) for name in fields if rt is not None and (f := rt.field(name)) is not None}}


def _plain(f: dict, value):
    """A field's value as an action has it: a file by its name, kind and size, never by what names its bytes."""
    if f["type"] == "attachment" and isinstance(value, dict):
        return {k: value.get(k) for k in ("name", "contentType", "size")}
    return value


def held_value(f: dict, value):
    """A value an action gives the field ``f``, as the field holds it; a file as it writes one, ``{"name": "list.csv", "text": "..."}`` or
    ``{"name": "report.docx", "bytes": b"..."}``. One described by its blocks or rows (``nova/file_forms.py``) is built here, and goes on as its bytes.
    Raises ValueError, which names the field."""
    if f["type"] == "attachment":
        if isinstance(value, dict) and (kind := next((k for k in file_forms.KINDS if set(value) == {"name", k}), None)):
            if why := file_forms.problem(value["name"], kind, value[kind]):
                raise ValueError(f"{f['name']} to a file that cannot be made: {why}")
            value = {"name": value["name"], "bytes": file_forms.build(kind, value[kind])}
        said = f'{f["name"]} to something that is not a file: one is written {{"name": "list.csv", "text": "..."}} or {{"name": "report.docx", "bytes": ...}}'
        if not isinstance(value, dict) or set(value) not in ({"name", "text"}, {"name", "bytes"}) or not (isinstance(value["name"], str) and value["name"].strip()):
            raise ValueError(said)
        if "text" in value:
            if not isinstance(value["text"], str) or not value["text"].strip():
                raise ValueError(said)
        elif not isinstance(value["bytes"], (bytes, bytearray)) or not value["bytes"]:
            raise ValueError(said)
        elif len(value["bytes"]) > MAX_FILE_BYTES:
            raise ValueError(f"{f['name']} to a file over {MAX_FILE_BYTES // 2**20} MB, which an action does not write")
        return dict(value)
    if has_bytes(value):
        raise ValueError(f"{f['name']} to a file's bytes, which only a file field takes")
    if f.get("list") and isinstance(value, list):
        return [held_value({**f, "list": False}, v) for v in value]
    if f["type"] == "table":  # a record's rows, of any kind of column, are checked as the record is written (``coerce``'s
        return None if blank(value) else value   # table is an action's output: plain cells only)
    refers = f["type"] == "reference"
    spec = {k: v for k, v in f.items() if v is not None and k != "required"}   # (a record type's field says None for a limit it hasn't)
    try:
        got = coerce([spec], {f["name"]: value.get("reference") if refers and isinstance(value, dict) else value})[f["name"]]
    except FieldError as exc:
        raise ValueError(f"{f['name']} to a value it cannot hold: {'; '.join(exc.problems)}") from None
    return {"reference": got} if refers and got else got


def has_bytes(value) -> bool:
    """Whether a file's bytes are anywhere in ``value``."""
    if isinstance(value, dict):
        return any(map(has_bytes, value.values()))
    if isinstance(value, (list, tuple)):
        return any(map(has_bytes, value))
    return isinstance(value, (bytes, bytearray))


def bytes_of(written: dict) -> bytes:
    return bytes(written["bytes"]) if "bytes" in written else written["text"].encode()


def too_much_written(total: int) -> str | None:
    return f"an action writes at most {MAX_FILES_BYTES // 2**20} MB of files in one run" if total > MAX_FILES_BYTES else None


def file_of(written: dict) -> dict:
    """What a file an action writes is, before its bytes are kept."""
    ext = written["name"].rpartition(".")[2].lower()
    kind = BYTE_KINDS.get(ext, "application/octet-stream") if "bytes" in written else TEXT_KINDS.get(ext, "text/plain")
    return {"name": written["name"], "contentType": kind, "size": len(bytes_of(written))}


def kept_value(hub, actor: dict, rt, f: dict, value):
    """A checked value (:func:`held_value`) as it is stored: a file is kept as one a person adds is (``Hub.add_file``)."""
    if f["type"] != "attachment":
        return value
    return hub.add_file(actor, rt.id, bytes_of(value), value["name"], file_of(value)["contentType"])


def _notice_text(text) -> bool:
    """Whether a notice's words are written as they may be: a text, or pieces, each a text or a record by its key or its title."""
    pieces = text if isinstance(text, list) else [text]
    return 0 < len(pieces) <= MAX_PIECES and all(isinstance(p, str) or isinstance(p, dict) and len(p) == 1 and NAMED_BY & p.keys() and all(isinstance(r, str) for r in p.values())
                                                 for p in pieces) and any(p if isinstance(p, dict) else p.strip() for p in pieces)


def _refusal(a: Action, answer: dict) -> ValueError:
    """What an answer with ``refuse`` in it raises: a :class:`Refusal`, or why it is not one."""
    if not a.refuses:
        return ValueError('the action refused, which its definition does not say it may ("refuses": true)')
    words = answer["refuse"]
    if set(answer) != {"refuse"} or not isinstance(words, str) or not words.strip():
        return ValueError('refuse: words, with nothing else beside it')
    words = " ".join(words.split())
    return Refusal(words if len(words) <= MAX_REFUSAL else words[:MAX_REFUSAL - 1] + "\u2026")


def check_writes(hub, a: Action, answer: dict, written: int = 0) -> dict:
    """What an action's code returned, checked against what it declared. Raises ValueError (in words) at the first thing
    it may not do: a key that is not one of ``set``, ``create``, ``comment``, ``notice`` and ``output``, a field it did not declare, a
    type it may not create, a comment or a notice it did not declare. Returns ``{"set": {path: value}, "create": [{type, data}],
    "comment": text or None, "notice": {"text", "urgent"} or None, "output": {...}}`` with ``set`` and ``output`` coerced against their field specs.
    ``written``: the bytes of the files it put in records while it ran, which count with those of the records it makes."""
    if not isinstance(answer, dict):
        raise ValueError("the action answered with something that is not an object")
    if "refuse" in answer:
        raise _refusal(a, answer)
    unknown = sorted(k for k in answer if k not in WRITE_WORDS)
    if unknown:
        raise ValueError(f"the action wrote {', '.join(unknown)}, which an action may not (it may return "
                         f"{', '.join(WRITE_WORDS)})")
    rt = hub.record_type(a.record)
    sets = answer.get("set") or {}
    if not isinstance(sets, dict):
        raise ValueError("set: a table of field = value")
    decides = audience_fields(hub, rt) if sets else {}  # a version approved before this was checked declares them still
    out_set, later = {}, {}   # ``later``: by path, the fields whose values name a record this answer makes, held once it has
    for name, value in sets.items():
        if name not in a.set:
            raise ValueError(f"the action set {name}, which it did not declare (it declares: "
                             f"{', '.join(a.set) or 'no field'})")
        if name in decides:
            raise ValueError(f"the action set {name}, which it may not: {decides[name]}")
        spec = rt.field(name)
        if spec["type"] != "attachment" and names_made(value):
            out_set[spec["path"]], later[spec["path"]] = value, spec
            continue
        try:
            out_set[spec["path"]] = held_value(spec, value)
        except ValueError as exc:
            raise ValueError(f"the action set {exc}") from None
    creates = answer.get("create") or []
    if not isinstance(creates, list):
        raise ValueError("create: a list of {type, data}")
    if len(creates) > (most := a.creates or MAX_CREATES):
        raise ValueError(f"the action asked for {len(creates)} records to be made; at most {most}")
    out_create, files = [], written + sum(len(bytes_of(v)) for p, v in out_set.items() if p not in later and isinstance(v, dict) and "name" in v
                                          and ("bytes" in v or "text" in v))
    for item in creates:
        if not isinstance(item, dict) or set(item) - {"type", "data", "limits_from"} or not isinstance(item.get("data", {}), dict):
            raise ValueError("create: each is {type, data}, and for a space limits_from")
        if item.get("type") not in a.create:
            raise ValueError(f"the action made {item.get('type')!r}, which it did not declare (it declares: "
                             f"{', '.join(a.create) or 'no type'})")
        data = item.get("data") or {}
        with_made(data, [""] * len(out_create))   # (``$n``: only a record made before this one)
        ct = hub.record_type(item["type"])
        rest = data
        for name, why in unsettable(ct).items():  # made as a person's form would: at its first state, with no stamp
            f = ct.field(name)
            if f and f["type"] == "attachment" and isinstance(written := schema.first(data, f["path"]), dict):
                try:
                    data = schema.put(data, f["path"], file := held_value(f, written))
                except ValueError as exc:
                    raise ValueError(f"the action gave {exc}") from None
                files += len(bytes_of(file)) if "bytes" in file else 0
                rest = schema.put(rest, f["path"], None)
            elif f and schema.get(data, f["path"]):
                raise ValueError(f"the action gave {name} for the {ct.label} it made, which it may not: {why}")
        if has_bytes(rest):
            raise ValueError(f"the action gave a file's bytes to a field of the {ct.label} it made that holds no file")
        if (source := item.get("limits_from")) not in (None, ""):
            owner = (data.get("owned_by") or {}) if isinstance(data.get("owned_by"), dict) else {}
            if item["type"] not in hub.space_types():
                raise ValueError(f"the action gave limits_from for {schema.a_an(ct.label)}, which is not a space")
            if not isinstance(source, str) or source != owner.get("reference") and source not in a.limits_from:
                raise ValueError("the action gave limits_from a space its definition does not name (limits_from) and that it does not make the new one in")
        if item["type"] in hub.space_types():   # as a person's form would: the organization's specifications, where it names none
            data = data if specifications.OLD_FIELD in data else {**hub.space_defaults(item["type"], data), **data}
        out_create.append({"type": item["type"], "data": data, **({"limits_from": source} if source else {})})
    if why := too_much_written(files):
        raise ValueError(why)
    if has_bytes([answer.get("comment"), answer.get("notice"), answer.get("output"), answer.get("comments"), answer.get("notices"), answer.get("moves")]):
        raise ValueError("the action gave a file's bytes where words go: a file is written in a file field")
    comment = answer.get("comment")
    if comment not in (None, "") and not isinstance(comment, str):
        raise ValueError("comment: text")
    if comment and not a.comment:
        raise ValueError("the action commented, which it did not declare")
    if comment and len(comment) > MAX_COMMENT:
        raise ValueError(f"the action's comment is longer than {MAX_COMMENT} characters")
    notice = answer.get("notice")
    if isinstance(notice, str):
        notice = {"text": notice}
    if notice and not a.notice:
        raise ValueError("the action would tell whoever has the record, which it did not declare")
    if notice and (not isinstance(notice, dict) or set(notice) - {"text", "urgent"} or not _notice_text(notice.get("text")) or not isinstance(notice.get("urgent", False), bool)):
        raise ValueError('notice: its words, or {"text": its words, "urgent": true}; its words are a text, or a list of texts and records by name: [{"key": "Task/task-12"}, " is late"]')
    if answer.get("output") and not a.output:
        raise ValueError("the action returned output, which it did not declare")
    try:
        output = coerce(a.output, answer.get("output") or {}) if a.output else {}
    except FieldError as exc:
        raise ValueError(f"the action's output has problems: {'; '.join(exc.problems)}") from None
    for path, spec in later.items():
        try:
            held_value(spec, _placed(hub, spec, out_set[path], [m["type"] for m in out_create], spec["name"]))
        except ValueError as exc:
            raise ValueError(f"the action set {exc}") from None
    return {"later": later, "set": out_set, "create": out_create, "comment": comment or None, "notice": notice or None, "output": output,
            "comments": _comments(hub, a, answer), "notices": _notices(a, answer), "moves": _moves(hub, a, answer)}


def _listed(a: Action, answer: dict, key: str, shape: tuple, declared, how: str) -> list[dict]:
    """``answer[key]``: at most :data:`MAX_SAID` tables, each of exactly the keys ``shape``."""
    got = answer.get(key) or []
    if not isinstance(got, list) or not all(isinstance(x, dict) and set(x) == set(shape) for x in got):
        raise ValueError(f"{key}: a list, each {how}")
    if got and not declared:
        raise ValueError(f"the action answered with {key}, which it did not declare")
    if len(got) > MAX_SAID:
        raise ValueError(f"the action gave {len(got)} {key}; at most {MAX_SAID}")
    return got


def _named_type(hub, types, ref, doing: str) -> str:
    """The type of ``types`` the record ``ref`` is one of, or ValueError."""
    t = ref.partition("/")[0] if isinstance(ref, str) and "/" in ref else ""
    if named := next((x for x in types if t and hub.record_type(t) is not None and hub.is_a(t, x)), None):
        return named
    raise ValueError(f"the action would {doing} a record of a type it did not declare")


def _comments(hub, a: Action, answer: dict) -> list[dict]:
    got = _listed(a, answer, "comments", ("ref", "body"), a.comments, '{"ref": "Type/id", "body": words}')
    for c in got:
        _named_type(hub, a.comments, c["ref"], "comment on")
        if not isinstance(c["body"], str) or not c["body"].strip() or len(c["body"]) > MAX_COMMENT:
            raise ValueError(f"comments: a body is 1 to {MAX_COMMENT} characters of text")
    return got


def _notices(a: Action, answer: dict) -> list[dict]:
    got = _listed(a, answer, "notices", ("to", "text", "ref"), a.tell_groups or a.tell_people, '{"to": {"group": id} or {"person": id}, "text": words, "ref": "Type/id"}')
    for n in got:
        to = n["to"]
        if not (isinstance(to, dict) and len(to) == 1 and set(to) <= {"group", "person"} and all(isinstance(v, str) and v for v in to.values())):
            raise ValueError('notices: "to" is {"group": id} or {"person": id}')
        if "group" in to and to["group"] not in a.tell_groups:
            raise ValueError("the action would tell a group it did not declare (writes.tells.groups)")
        if "person" in to and not a.tell_people:
            raise ValueError("the action would tell a person, and names no person field (writes.tells.people)")
        if not _notice_text(n["text"]) or not isinstance(n["ref"], str) or "/" not in n["ref"]:
            raise ValueError('notices: "text" is words, or a list of words and records by name, and "ref" a record')
    return got


def _moves(hub, a: Action, answer: dict) -> list[dict]:
    got = _listed(a, answer, "moves", ("ref", "to"), a.move, '{"ref": "Type/id", "to": state}')
    for m in got:
        if m["to"] not in a.move[_named_type(hub, a.move, m["ref"], "move")]:
            raise ValueError("the action would move a record to a state it did not declare (writes.move)")
    if len({m["ref"] for m in got}) != len(got):
        raise ValueError("moves: a record is moved once in an answer")
    return got
