"""Which kind of value fits which input: one table, asked for a block's inputs and an action's parameters alike.

A workflow step gives a block (or an action) its inputs in ``params``. A value written there as it is, is judged by
``nova/fields.py``. One read from the run (``{{record.due}}``) is known only when the step runs, but its *kind* is known when
the workflow is written: the record type, the start form and the earlier work say what they hold. So a title given to a
number is refused when the workflow is proposed, not when it runs (#597).

What can't be told (what an action answers, a list gone through one by one) is not judged: it passes, as before. Nothing
here reads a record or the database; the caller gives the record type and what each step answers.
"""

from __future__ import annotations

import json

from . import expr
from .fields import given_problem
from .person_paths import BY_NAME, reaches
from .workflows import TEMPLATE

WORDS = "words"   # a text written around one or more placeholders ("Order/{{input.id}}")
REF = "ref"       # a record's address, Type/id

_TEXTS = frozenset({"string", "text", "markdown"})
_NUMBERS = frozenset({"number", "decimal"})
_DAYS = frozenset({"date", "datetime"})
_RECORDS = frozenset({"reference", REF})
# the input's type -> the kinds of value it takes. What always reads as text is a text; a text is never a number, a date, a
# person or one of a list, for only some texts are. Text around a placeholder may build an address, a day or a person's id.
FITS: dict[str, frozenset[str]] = {
    "string": _TEXTS | _NUMBERS | _DAYS | _RECORDS | {"choice", "member", WORDS},
    "text": _TEXTS | _NUMBERS | _DAYS | _RECORDS | {"choice", "member", "object", WORDS},   # (an object is kept as its JSON)
    "number": _NUMBERS,
    "decimal": _NUMBERS,
    "boolean": frozenset({"boolean"}),
    "date": _DAYS | {WORDS},
    "datetime": _DAYS | {WORDS},
    "choice": frozenset({"choice", WORDS}),
    "member": frozenset({"member", WORDS}),
    "reference": _RECORDS | {WORDS},
    REF: _RECORDS | {"string", WORDS},
    "list": frozenset({"list", "text", "markdown"}),   # a long text is one item to a line, as typed in a form
    "object": frozenset({"object", "json"}),
}
# every kind a value may be; ``json`` is any value, so it is judged when the step runs
VALUES = _TEXTS | _NUMBERS | _DAYS | _RECORDS | {"boolean", "choice", "member", "list", "object", "table", "attachment", "json",
                                                 WORDS}
SAID = {"string": "a short text", "text": "a long text", "markdown": "a formatted text", "number": "a number",
        "decimal": "an amount", "boolean": "a yes or no", "date": "a date", "datetime": "a date and time",
        "choice": "one of a list", "member": "a person", "reference": "a record", REF: "a record", "list": "a list",
        "object": "a table of values", "table": "a table of rows", "attachment": "a file", "json": "structured data",
        WORDS: "a text"}


def fits(value: str, wanted: str) -> bool:
    """Whether a value of kind ``value`` may be given to an input of type ``wanted``. A type or kind this table does not know
    is not judged, nor is structured data (``json``), which may be anything."""
    return wanted not in FITS or value not in VALUES or value == "json" or value in FITS[wanted]


def _kind(spec: dict) -> dict:
    """A field spec as the kind of value it holds: a field that holds several is a list."""
    several = (bool(spec.get("list")) or "*" in str(spec.get("path") or "")) and spec.get("type") != "list"
    return {"type": "list" if several else spec.get("type", "string"),
            "choices": None if spec.get("choices_from") else spec.get("choices"),
            # (a yes or no that is not given is no: never empty)
            "empty": not spec.get("required") and spec.get("default") is None and spec.get("type") != "boolean"}


def read(path: str, *, inputs: list[dict], rt=None, answers: dict[str, list[dict] | None] | None = None) -> dict | None:
    """What ``{{path}}`` holds: ``{"type", "choices", "empty"}`` (``empty``: it may be), or None where that can't be told.
    ``inputs``: the workflow's; ``rt``: its record type; ``answers``: each earlier step's answer fields (None: not known)."""
    head, _, rest = path.partition(".")
    sure = {"choices": None, "empty": False}
    if head == "run":
        known = {"record": REF, "started_by": "member", "today": "date"}.get(rest)
        if known:
            return {"type": known, **sure}
        if not rest.startswith("before."):
            return None
        head, rest = "record", rest[7:]   # the fields a change altered, as they were
    if head == "input":
        spec = next((f for f in inputs if f["name"] == rest), None)
        if spec is None:
            return None
        out = _kind(spec)
        if TEMPLATE.search(str(spec.get("default") or "")) and not spec.get("required"):
            out["empty"] = True   # it starts as what the record holds, which may be nothing
        return out
    if head == "record":
        if rest in ("id", "resourceType"):
            return {"type": "string", **sure}
        spec = next((f for f in (rt.fields if rt is not None else ()) if rest in (f["name"], f.get("path"))), None)
        if spec is None and rest in BY_NAME and rt is not None and reaches(rt, rest):   # whom every record names
            return {"type": "member", **sure}
        return _kind(spec) if spec else None
    fields = (answers or {}).get(head)
    if fields is None:
        return None
    if rest in ("by", "approved_by"):
        return {"type": "member", **sure}
    spec = next((f for f in fields if f["name"] == rest), None)
    if spec is None:
        return None
    out = _kind(spec)
    if spec.get("outcomes") is not None:   # asked only when the work ends some ways: the way that leads here is not judged
        out["empty"] = False
    return out


def given(value, **known) -> dict | None:
    """The kind of a value a step gives, when it is read from the run: None for one written as it is, and for what can't be
    told. ``known``: as :func:`read` takes it."""
    if "{{" not in str(value):
        return None
    if not isinstance(value, str):   # written as a list or a table, with placeholders inside
        kind = "list" if isinstance(value, list) else "reference" if "reference" in value else "object"
        return {"type": kind, "choices": None, "empty": False}
    alone = TEMPLATE.fullmatch(value.strip())
    if alone:
        return read(alone.group(1), **known)
    return {"type": WORDS, "choices": None, "empty": False} if TEMPLATE.search(value) else None


def problem(spec: dict, value, got: dict | None, *, checked: bool = True, when: str | None = None) -> str | None:
    """Why the input ``spec`` can't take ``value``, of kind ``got`` (:func:`given`), in words; None when it can, or when that
    can't be told. ``checked``: the run refuses an empty value for a required input (a block's, an own action's), so one that
    may be empty is refused here; ``when``: the step's own condition: a value it asks about is there when the step runs."""
    if got is None:
        return None
    name, wanted = spec["name"], spec.get("type", "string")
    if wanted == "record":   # an action's parameter that is one record takes what it took as a ref, or as a short text
        wanted = REF if spec.get("exact") else "string"
    elif wanted == "rows":
        wanted = "object"
    value = value.strip() if isinstance(value, str) else json.dumps(value, default=str)[:80]
    if not fits(got["type"], wanted):
        return f"{name} takes {SAID.get(wanted, wanted)}, and {value} is {SAID.get(got['type'], got['type'])}"
    takes, may = spec.get("choices"), got["choices"]
    if wanted == "choice" and takes and may:
        extra = [str(c) for c in may if str(c) not in [str(t) for t in takes]]
        if extra:
            return (f"{name} takes one of {', '.join(map(str, takes))}, and {value} may also be "
                    f"{' or '.join(extra)}")
    if checked and got["empty"] and spec.get("required") and spec.get("default") is None and wanted != "boolean":
        path = TEMPLATE.fullmatch(value).group(1)
        if path not in _asked(when):
            return (f"{name} is required, and {value} may be empty: make it required where it comes from, or run "
                    f"this step only when it is there (when: {path} != null)")
    return None


def _asked(when: str | None) -> set[str]:
    try:
        return set(expr.paths(when)) if when else set()
    except Exception:  # noqa: BLE001 - a condition that does not read is said where conditions are checked
        return set()


def answers(wf, *, block_of, skills: dict) -> dict[str, list[dict] | None]:
    """What each step of a workflow answers, as field specs, by step id; None where the definition does not say (an action's
    output, an answer asked from what the run holds, a step done once for each of a list)."""
    out: dict[str, list[dict] | None] = {}
    for s in wf.steps:
        fields: list[dict] | None = None
        if s.for_each or s.fields_from:
            pass
        elif s.kind == "gate":
            fields = [{"name": "comment", "type": "text"}]
        elif s.fields:
            fields = list(s.fields)
        elif s.block:
            block = block_of(s.block)
            fields = list(block.outputs) if block and block.outputs else None
        elif s.skill:
            fields = list(skills[s.skill].output) if s.skill in skills else None
        elif s.kind == "task":
            fields = []
        if fields is not None and s.outcomes:
            fields = [{"name": "outcome", "type": "choice", "choices": list(s.outcomes), "required": True}, *fields]
        out[s.id] = fields
    return out


def problems(wf, *, rt, skills: dict, block_of, params_of, written=lambda name: str(name).startswith("own.")) -> list[str]:
    """What the steps of a workflow give their blocks and actions that is of the wrong kind for the input it goes to; or, for
    a block or an action that is a record (``written``), whose inputs the run checks, a value that may be empty for one it needs. A literal is judged
    here for a block, as the run judges it; an action's is, where its parameters are (``Pack._param_problems``).

    ``rt``: the type of the workflow's record; ``block_of(id)`` and ``params_of(action)``: the block, and the parameters the
    action declares (None: not there, none declared)."""
    out, known = [], None
    for s in [*wf.steps, *(getattr(wf, "on_cancel", None) or [])]:
        if s.block:
            block = block_of(s.block)
            specs = block.inputs if block else []
        else:
            specs = (params_of(s.action) if s.action else None) or []
        by_name = {f["name"]: f for f in specs}
        for name, value in (s.params or {}).items():
            spec = by_name.get(name)
            if spec is None:
                continue
            if known is None:
                known = {"inputs": wf.inputs, "rt": rt, "answers": answers(wf, block_of=block_of, skills=skills)}
            why = problem(spec, value, given(value, **known), when=s.when,
                          checked=bool(s.block) or written(s.action))
            why = why or (given_problem(spec, value) if s.block else None)
            if why:
                out.append(f"step {s.id}: {f'the block {s.block!r}' if s.block else s.action}: {why}")
    return out
