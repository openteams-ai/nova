"""What a record must have for a block to be used on it: the block's protocol (#597).

A protocol says a type by what a thing has, not by its name: "anything with a title and a due date" fits a task, a document,
or a type nobody has made yet. A Python block says it as a class in its code, and ``run`` says that it takes one::

    class Record(Protocol):
        title: str
        due: date | None

    def run(record: Record, input):
        return {"message": f"{record.title} is due {record.due}"}

The class is read from the text, with ``ast``; the code is never run to find out (:func:`read`). A block with no code (a
prompt, one another engine runs) lists the same fields in its definition, ``record`` beside ``input`` (:func:`listed`).

:func:`lacks` is the one answer to "may this be used on that type, and if not, what is missing": blocks ask it, and whatever
else comes to ask it (a gate, an action) asks it too. Only a field of the same name fits. **Fitting gives no access**: the one
who asks is told of a field they may not read exactly what they are told of one that is not there, and what a block's code is
given is only the fields it names (:func:`values`).
"""

from __future__ import annotations

import ast
import keyword
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from . import decimals, kinds, schema
from .fields import blank, check_spec

# what the code may write without an import, beside the built-in names: the class itself and the kinds a field may be
PROVIDED = ("Protocol", "Literal", "Decimal", "date", "datetime")
TYPING = ("Protocol", "Literal")   # what ``from typing import ...`` may name: Nova provides it, the line does nothing
_TEXT = ("string", "text", "markdown")
# how a class writes a field's kind -> the types of a record's field that are of that kind
TAKES: dict[str, tuple[str, ...]] = {
    "str": (*_TEXT, "choice", "member"), "int": ("number",), "float": ("number",), "bool": ("boolean",),
    "Decimal": ("decimal",), "date": ("date",), "datetime": ("datetime",), "Literal": ("choice",),
}
_SPELLED = {"datetime.date": "date", "datetime.datetime": "datetime", "decimal.Decimal": "Decimal"}
SAID = {"str": "a text", "int": "a whole number", "float": "a number", "bool": "a yes or no", "Decimal": "an amount",
        "date": "a date", "datetime": "a date and time"}
_MAY_WRITE = "str, int, float, bool, Decimal, date, datetime, Literal[\"a\", \"b\"] or list[...] of one, and `| None` if it may be empty"
# the listed form's type -> how a class would write it, and the record's field types it takes
_LISTED = {"string": ("str", _TEXT), "text": ("str", _TEXT), "member": ("str", ("member",)), "number": ("float", ("number",)),
           "decimal": ("Decimal", ("decimal",)), "boolean": ("bool", ("boolean",)), "date": ("date", ("date",)),
           "datetime": ("datetime", ("datetime",)), "choice": ("Literal", ("choice",))}


@dataclass(frozen=True)
class Want:
    """One field a record must have."""
    name: str
    kind: str                         # a key of TAKES
    optional: bool = False            # it may be empty: the code says it is ready for None
    many: bool = False                # it holds several
    choices: tuple[str, ...] = ()     # Literal: the values the block knows
    takes: tuple[str, ...] = ()       # the types of a record's field that fit
    line: int = 0

    @property
    def said(self) -> str:
        one = f"one of {', '.join(self.choices)}" if self.kind == "Literal" else SAID[self.kind]
        return f"a list, each {one}" if self.many else one

    @property
    def written(self) -> str:
        """Its line in a class."""
        return f"{self.name}: {_written(self)}" + (" | None" if self.optional else "")


@dataclass(frozen=True)
class Protocol:
    name: str                         # the class's name ("" in the listed form)
    fields: tuple[Want, ...] = field(default_factory=tuple)
    first: bool = True                # the record is run's first argument
    alone: bool = False               # and its only one: the code takes no input

    @property
    def names(self) -> list[str]:
        return [w.name for w in self.fields]


# ------------------------------------------------------------------------------------------------ read from the code
def bound(tree: ast.Module) -> set[str]:
    """The names the code gives a meaning of its own anywhere, ``from typing import`` aside: Nova provides those."""
    typing = {id(a) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "typing" for a in n.names}
    own: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
            own.add(n.id)
        elif isinstance(n, ast.alias) and id(n) not in typing:
            own.add(n.asname or n.name)
        elif isinstance(n, ast.arg):
            own.add(n.arg)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            own.add(n.name)
    return own


def provided(code: str) -> list[str]:
    """The names of ``PROVIDED`` the code is given, beside Python's own (so one it gives a meaning of its own is its own): none
    unless it writes a protocol or imports from ``typing``, so other code runs as it always did."""
    if (tree := _tree(code)) is None:
        return []
    asks = any(isinstance(n, ast.ImportFrom) and n.module == "typing" for n in ast.walk(tree)) or (
        "Protocol" not in bound(tree) and any(isinstance(n, ast.ClassDef) and _is_protocol(n) for n in ast.walk(tree)))
    return list(PROVIDED) if asks else []


def _tree(code: str) -> ast.Module | None:
    try:
        return ast.parse(code)
    except (SyntaxError, MemoryError, RecursionError, ValueError):
        return None   # ``sandbox.check_code`` says what is wrong with it


def _is_protocol(cls: ast.ClassDef) -> bool:
    return any(isinstance(b, ast.Name) and b.id == "Protocol" for b in cls.bases)


def _kind(node: ast.expr) -> tuple[str, bool, bool, tuple[str, ...]] | None:
    """An annotation as ``(kind, optional, many, choices)``, or None when it is none a record's field may be."""
    parts, todo = [], [node]
    while todo:
        n = todo.pop()
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
            todo += [n.right, n.left]
        else:
            parts.append(n)
    real = [p for p in parts if not (isinstance(p, ast.Constant) and p.value is None)]
    if len(real) != 1:
        return None
    one, optional = real[0], len(real) < len(parts)
    if isinstance(one, ast.Subscript) and isinstance(one.value, ast.Name):
        if one.value.id == "list":
            inner = _kind(one.slice)
            return None if inner is None or inner[1] or inner[2] else (inner[0], optional, True, inner[3])
        if one.value.id == "Literal":
            items = one.slice.elts if isinstance(one.slice, ast.Tuple) else [one.slice]
            if items and all(isinstance(i, ast.Constant) and isinstance(i.value, str) for i in items):
                return "Literal", optional, False, tuple(dict.fromkeys(i.value for i in items))
        return None
    spelled = ast.unparse(one) if isinstance(one, ast.Attribute) else one.id if isinstance(one, ast.Name) else ""
    kind = _SPELLED.get(spelled, spelled)
    return (kind, optional, False, ()) if kind in TAKES and kind != "Literal" else None


def read(code: str) -> tuple[Protocol | None, list[str]]:
    """The protocol a block's code says its record must have, and what is wrong with how it is written, in words with the
    line. ``(None, [])``: ``run`` takes no record, as every block written before. The text is read, never run."""
    if (tree := _tree(code)) is None:
        return None, []
    run = next((n for n in reversed(tree.body) if isinstance(n, ast.FunctionDef) and n.name == "run"), None)
    if run is None or "Protocol" in bound(tree):   # a class called Protocol of its own is not this one
        return None, []
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    args = [*run.args.posonlyargs, *run.args.args]
    takes = [a for a in args if isinstance(a.annotation, ast.Name) and a.annotation.id in classes
             and _is_protocol(classes[a.annotation.id])]
    if not takes:
        return None, []
    problems = []
    if len(takes) > 1:
        problems.append(f"code: line {run.lineno}: `run` takes one record, and {' and '.join(a.arg for a in takes)} are two")
    if len(args) > 2 or run.args.vararg or run.args.kwarg or run.args.kwonlyargs:
        problems.append(f"code: line {run.lineno}: `run` takes a record and the input: `def run({takes[0].arg}: "
                        f"{takes[0].annotation.id}, input):`")
    cls = classes[takes[0].annotation.id]
    if len(cls.bases) != 1 or cls.keywords or cls.decorator_list or getattr(cls, "type_params", None):
        problems.append(f"code: line {cls.lineno}: write `class {cls.name}(Protocol):` with the fields it needs, and nothing else")
    wants, seen = [], set()
    for n in cls.body:
        if isinstance(n, ast.Pass) or (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)):
            continue
        if not (isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)):
            problems.append(f"code: line {n.lineno}: {cls.name} holds only the fields it needs, one to a line, as in `due: date | None`")
            continue
        name = n.target.id
        if n.value is not None:
            problems.append(f"code: line {n.lineno}: `{name}` is given a value; a record's field has the record's own, and "
                            f"`| None` says it may be empty")
        if name in seen:
            problems.append(f"code: line {n.lineno}: `{name}` is written twice")
        seen.add(name)
        got = _kind(n.annotation)
        if got is None:
            problems.append(f"code: line {n.lineno}: `{name}: {ast.unparse(n.annotation)}` is no kind a record's field has here: "
                            f"write {_MAY_WRITE}")
            continue
        kind, optional, many, choices = got
        wants.append(Want(name, kind, optional, many, choices, TAKES[kind], n.lineno))
    if not wants and not problems:
        problems.append(f"code: line {cls.lineno}: {cls.name} names no field: write what the record must have, as in `title: str`")
    if problems:
        return None, problems
    return Protocol(cls.name, tuple(wants), first=args[0] is takes[0], alone=len(args) == 1), []


def listed(specs) -> tuple[Protocol | None, list[str]]:
    """The protocol of a block with no code: its definition's ``record``, a list of fields written as its inputs are (a field
    not ``required`` may be empty)."""
    if specs in (None, []):
        return None, []
    if not isinstance(specs, list) or not all(isinstance(s, dict) for s in specs):
        return None, ['record: list the fields the record must have, as in [{"name": "due", "type": "date"}]']
    problems, wants = [], []
    for s in specs:
        name, typ = str(s.get("name")), s.get("type", "string")
        problems += [f"record: {p}" for p in check_spec(s)]
        extra = sorted(set(s) - {"name", "type", "required", "choices", "scale", "help", "label"})
        if extra:
            problems.append(f"record: field {name!r}: {', '.join(extra)} is not for a field the record must have")
        if typ not in _LISTED and typ != "list":
            problems.append(f"record: field {name!r}: a block can't ask a record for {schema.a_an(str(typ))}")
        elif name in [w.name for w in wants]:
            problems.append(f"record: field {name!r} is written twice")
        else:
            kind, takes = _LISTED.get(typ, ("str", TAKES["str"]))
            wants.append(Want(name, kind, not s.get("required"), typ == "list", tuple(map(str, s.get("choices") or ())), takes))
    return (None, problems) if problems else (Protocol("", tuple(wants)), [])


# ------------------------------------------------------------------------------------------------ written into the code
def offered(f: dict) -> Want | None:
    """What a class would ask to take the field ``f`` of a record type, as the type has it; None for one no class may name (a
    reference, a file, a table, a name Python has a use for)."""
    name, typ, many = f["name"], f["type"], bool(f.get("list")) or "*" in f["path"] or f["type"] == "list"
    kind = "str" if typ == "list" else next((k for k in ("float", "Literal", *TAKES) if typ in TAKES[k]), None)
    if kind is None or not name.isidentifier() or keyword.iskeyword(name) or name.startswith("__"):
        return None
    choices = tuple(str(c) for c in f.get("choices") or ()) if kind == "Literal" else ()
    if kind == "Literal" and (many or not choices or len("".join(choices)) > 60):   # (a long list says nothing on its line)
        kind, choices = "str", ()
    return Want(name, kind, not f.get("required") and not many and kind != "bool", many, choices, TAKES[kind])


def with_field(code: str, want: Want) -> tuple[str, int]:
    """The code with ``want``'s line in the class its ``run`` takes, and which line that is. Code that takes no record is given
    the class, and ``run`` takes it first. The rest of the text stays as it is. ValueError, in words, where that can't be."""
    code = re.sub(r"\r\n?", "\n", code)
    if (tree := _tree(code)) is None:
        raise ValueError("the code does not parse: Check says where")
    run = next((n for n in reversed(tree.body) if isinstance(n, ast.FunctionDef) and n.name == "run"), None)
    if run is None:
        raise ValueError("the code has no `def run(input):` yet")
    args = [*run.args.posonlyargs, *run.args.args]
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef) and _is_protocol(n)}
    lines, own = code.split("\n"), bound(tree)
    cls = next((classes[a.annotation.id] for a in args if isinstance(a.annotation, ast.Name) and a.annotation.id in classes), None)
    if cls is None:
        if len(args) != 1 or {"Record", "record", "Protocol"} & own:
            raise ValueError("write the class yourself: `run` takes the input alone where Nova writes it, and nothing else is "
                             "called Record, record or Protocol")
        at = args[0].lineno - 1
        head = lines[at].encode()
        lines[at] = (head[:args[0].col_offset] + b"record: Record, " + head[args[0].col_offset:]).decode()
        first = min([run.lineno, *(d.lineno for d in run.decorator_list)]) - 1
        lines[first:first] = ["class Record(Protocol):", f"    {want.written}", "", ""]
        return "\n".join(lines), first + 2
    for n in cls.body:
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == want.name:
            raise ValueError(f"{cls.name} names {want.name!r} already, on line {n.lineno}")
    if cls.body[0].lineno == cls.lineno:
        raise ValueError(f"write {cls.name} with a line for each field, so that one can be added")
    last = cls.body[-1].end_lineno
    lines[last:last] = [" " * cls.body[0].col_offset + want.written]
    return "\n".join(lines), last + 1


# ------------------------------------------------------------------------------------------------ does a type fit
def lacks(protocol: Protocol, rt, *, sees=None) -> list[str]:
    """What the record type ``rt`` lacks to be used where ``protocol`` is asked for, each in words; [] when it fits.

    ``sees(field)``: whether the one who asks may read that field of the type. A field they may not is said to be missing, in
    the words used for one that is not there, so the answer tells nobody of a field that is kept from them. None: Nova itself
    asks, and sees them all."""
    a_type = schema.a_an(schema.mid_sentence(rt.label))
    out = []
    for w in protocol.fields:
        f = rt.field(w.name)
        if f is None or (sees is not None and not sees(f)):
            out.append(f"{a_type} has no field {w.name!r}" + (" that you may read" if sees is not None else ""))
            continue
        typ, many = ("string", True) if f["type"] == "list" else (f["type"], bool(f.get("list")) or "*" in f["path"])
        if typ not in w.takes or many != w.many:
            holds = "a list" if many and not w.many else kinds.SAID.get(typ, typ)
            out.append(f"{w.name!r} is {holds} on {a_type}, and the block takes {w.said}")
            continue
        if w.kind == "Literal":
            allowed = [str(c) for c in f.get("choices") or ()]
            if missing := [c for c in w.choices if c not in allowed]:
                out.append(f"{w.name!r} is never {' or '.join(missing)} on {a_type} (it is one of {', '.join(allowed) or 'none'})")
        # (an empty list is a list, and a yes or no that is not given is no: neither is ever missing)
        if not f.get("required") and not w.optional and not w.many and w.kind != "bool":
            out.append(f"{w.name!r} may be empty on {a_type}: say so in the block"
                       + (f" (`{w.name}: {_written(w)} | None`)" if protocol.name else " (not required)") + ", or make it required there")
    return out


def _written(w: Want) -> str:
    one = f"Literal[{', '.join(map(repr, w.choices))}]" if w.kind == "Literal" else w.kind
    return f"list[{one}]" if w.many else one


def values(protocol: Protocol, rt, rec: dict) -> dict:
    """What the block is given of the record: the fields its protocol names and nothing else (:func:`held`). Raises
    ValueError, in words that quote no value, where this record does not hold what the type promised (one filed before the
    field was required, a choice the block does not know)."""
    out, problems = held(protocol, rt, rec)
    if problems:
        raise ValueError(f"it can't be used on this record: {'; '.join(problems)}")
    return out


def held(protocol: Protocol, rt, rec: dict) -> tuple[dict, list[str]]:
    """The fields the protocol names as this record holds them, each of the kind it says, dates as their ISO text
    (``{name: value}``), and what keeps the block from being used on it, in words that quote no value."""
    if missing := lacks(protocol, rt):   # the type changed since the workflow was approved, or the record is of another
        return {}, missing
    out, problems = {}, []
    for w in protocol.fields:
        f = rt.field(w.name)
        found = schema.get(rec, f["path"])
        if w.many:   # (a list kept whole at its path, or one value at each of its places)
            got = found[0] if len(found) == 1 and isinstance(found[0], list) else found
            got = [v for v in got if not blank(v)]
        else:
            got = found[0] if found and not blank(found[0]) else None
            if got is None and w.kind == "bool" and not w.optional:
                got = False
            if got is None:
                if not w.optional:
                    problems.append(f"{w.name!r} is empty, and the block says it never is")
                out[w.name] = None
                continue
        try:
            out[w.name] = [_as(w, v) for v in got] if w.many else _as(w, got)
        except (TypeError, ValueError):
            problems.append(f"{w.name!r} is not {w.said}")
    return out, problems


def _as(w: Want, v):
    """One value as the kind it is asked for (a date and a time as their ISO text); ValueError when it is not one."""
    if w.kind == "int" or w.kind == "float":
        if isinstance(v, bool):
            raise ValueError
        n = float(v)
        if w.kind == "float":
            return n
        if not n.is_integer():
            raise ValueError
        return int(n)
    if w.kind == "bool":
        if not isinstance(v, bool):
            raise ValueError
        return v
    if w.kind == "Decimal":
        return decimals.to_decimal(v)
    if w.kind == "date":
        return date.fromisoformat(str(v)[:10]).isoformat()
    if w.kind == "datetime":
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).isoformat()
    if isinstance(v, (dict, list)) or (w.kind == "Literal" and str(v) not in w.choices):   # (a list may hold parts, not texts)
        raise ValueError
    return str(v)
