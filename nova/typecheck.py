"""The types in a block's code, checked before anybody approves it (#597): a text added to a number, a field the record does not
have, an output left out, a value used without asking whether it is empty.

mypy reads the code, in a process of its own, against its protocol (``nova/protocols.py``) and the types Nova writes for its
inputs and outputs. **The code is never run**, nothing in its text sets mypy up (no plugin, no option, no ``# type: ignore``),
and the process has a limit on its time, its memory and the length of the code. mypy is the server's own dependency, at a
pinned version; where it is not installed, or stops, :func:`check` says so in words and nothing is held up.

What is reported is what would go wrong when the code runs. What mypy says of style, or of a dict or a list it took to hold one
kind of value because the first one was, Python runs without trouble, and is left out (:func:`_told`).
"""

from __future__ import annotations

import ast
import functools
import importlib.util
import io
import re
import subprocess
import sys
import tempfile
import threading
import tokenize
from dataclasses import dataclass
from pathlib import Path

from . import protocols

TIMEOUT = 20.0              # seconds of wall-clock time
MEMORY = 1024 * 2**20       # bytes of address space
MAX_CODE = 64 * 1024        # characters of code
AT_ONCE = 2                 # checks at the same time: any member may ask for one, and each takes about 100 MB
SHOWN = 20                  # problems told of one block, at most


@dataclass(frozen=True)
class Found:
    """What a check came to. ``problems``: ``(line, words)`` each; ``unchecked``: why nothing was checked, in words."""
    problems: tuple[tuple[int, str], ...] = ()
    unchecked: str = ""

    @property
    def said(self) -> list[str]:
        """The problems as every check of code says one (``sandbox.check_code``), which the editor puts on its line."""
        return [f"code: line {n}: {words}" for n, words in self.problems]


# ------------------------------------------------------------------------------------------------ what Nova writes
# Every name of Nova's own is one no code holds (``sandbox.check_code`` refuses it), so nothing in the code changes what it means
_N = {n: f"__nova_{n}__" for n in ("input", "output", "Any", "Literal", "NotRequired", "TypedDict", "Decimal", "date", "datetime")}
_IN, _OUT = _N["input"], _N["output"]
# what the code is given for each type of input (``fields.coerce``, as JSON brings it), and what an output takes. A number is
# written ``int`` where it is given: it may be either, and Python takes a whole one in every place
_GIVEN = {**dict.fromkeys(("string", "text", "markdown", "member", "date", "datetime", "choice", "reference"), "str"),
          "number": "int", "decimal": "{Decimal}", "boolean": "bool", "list": "list[str]"}
_PLAIN = "str | float | {Decimal} | {date}"
_TAKES = {**dict.fromkeys(("string", "member", "choice", "markdown"), _PLAIN), "text": _PLAIN + " | dict[str, {Any}]",
          "number": "float | {Decimal}", "decimal": "float | {Decimal} | str", "boolean": "bool | None", "date": "str | {date}",
          "datetime": "str | {date}", "list": "list[{Any}] | tuple[{Any}, ...] | str", "reference": "str"}
# a dict, a list or a set written as a value and kept: mypy would hold it to the kind of what is in it first
_LOOSE = {ast.Dict: ("__nova_dict__", "dict[{Any}, {Any}]"), ast.List: ("__nova_list__", "list[{Any}]"), ast.Set: ("__nova_set__", "set[{Any}]")}


def _shape(name: str, specs, table: dict, given: bool) -> str:
    keys = []
    for f in specs:
        typ = f.get("type", "string")
        needed = bool(f.get("required")) and f.get("default") is None
        kind = table.get(typ, "{Any}").format(**_N)
        if not f.get("required") and f.get("default") is None and typ not in ("boolean", "list"):
            kind += " | None"
        keys.append(f"{f['name']!r}: " + (kind if given or needed else f"{_N['NotRequired']}[{kind}]"))
    return f"{name} = {_N['TypedDict']}({name!r}, {{{', '.join(keys)}}})"


def _field(w: protocols.Want) -> str:
    """The kind of a field the protocol names."""
    one = f"{_N['Literal']}[{', '.join(map(repr, w.choices))}]" if w.kind == "Literal" else _N.get(w.kind, w.kind)
    return (f"list[{one}]" if w.many else one) + (" | None" if w.optional else "")


def _colon(code: str, run: ast.FunctionDef) -> tuple[int, int]:
    """Where the header of ``run`` ends: its line, and the column in bytes."""
    depth, seen = 0, False
    for t in tokenize.generate_tokens(io.StringIO(code).readline):
        if t.start[0] < run.lineno or (not seen and t.string != "def"):
            continue
        seen = True
        depth += (t.string in "([{") - (t.string in ")]}") if t.type == tokenize.OP else 0
        if t.type == tokenize.OP and t.string == ":" and depth == 0:
            return t.start[0], len(t.line[:t.start[1]].encode())
    raise ValueError("the header of run has no end")


def _written(code: str, inputs, outputs) -> tuple[str, int]:
    """The text mypy reads: the names Nova provides and the types of the input and the output, then the code with those types
    on ``run``, every line where it was. Returns it with how many lines come first."""
    code = re.sub(r"\r\n?", "\n", code)
    tree = ast.parse(code)
    protocol, _ = protocols.read(code)
    named = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    own = {n.name for n in tree.body if isinstance(n, named)}
    own |= protocols.bound(ast.Module([n for n in tree.body if not isinstance(n, named)], []))
    lent = [n for n in protocols.provided(code) if n not in own]
    head = [f"from {where} import {', '.join(f'{n} as {_N[n]}' for n in names)}" for where, names in (
        ("typing", ("Any", "Literal", "NotRequired", "TypedDict")), ("decimal", ("Decimal",)), ("datetime", ("date", "datetime")))]
    head += [f"from {'typing' if n in protocols.TYPING else 'decimal' if n == 'Decimal' else 'datetime'} import {n}" for n in lent]
    head += [f"def {name}(x: object, /) -> {kind.format(**_N)}: ..." for name, kind in _LOOSE.values()]
    head += [_shape(_IN, inputs, _GIVEN, True), _shape(_OUT, outputs, _TAKES, False)]
    run = next(n for n in reversed(tree.body) if isinstance(n, ast.FunctionDef) and n.name == "run")
    args = [*run.args.posonlyargs, *run.args.args]
    data = args if protocol is None else [] if protocol.alone else [args[1] if protocol.first else args[0]]
    edits = []   # (from line, column in bytes, to line, column, what is written there, and after the lines it took)
    if (back := run.returns) is not None:
        edits.append((back.lineno, back.col_offset, back.end_lineno, back.end_col_offset, f"({_OUT}", ")"))
    else:
        at = _colon(code, run)
        edits.append((*at, *at, f" -> {_OUT}", ""))
    edits += [(a.lineno, a.col_offset, a.end_lineno, a.end_col_offset, f"{a.arg}: {_IN}", "") for a in data[:1]]
    if protocol is not None:   # its fields as Nova read them, whatever the names in their annotations mean elsewhere
        cls = next(n for n in reversed(tree.body) if isinstance(n, ast.ClassDef) and n.name == protocol.name)
        kinds = {w.name: _field(w) for w in protocol.fields}
        edits += [(t.lineno, t.col_offset, t.end_lineno, t.end_col_offset, f"({kinds[n.target.id]}", ")") for n in cls.body
                  if isinstance(n, ast.AnnAssign) and (t := n.annotation)]
    for n in ast.walk(tree):   # one that is kept and filled later holds whatever is put in it
        if isinstance(n, ast.Assign) and (loose := _LOOSE.get(type(n.value))):
            v = n.value
            edits += [(v.lineno, v.col_offset, v.lineno, v.col_offset, f"{loose[0]}(", ""),
                      (v.end_lineno, v.end_col_offset, v.end_lineno, v.end_col_offset, ")", "")]
    lines = [x.encode() for x in code.split("\n")]
    for l1, c1, l2, c2, first, last in sorted(edits, reverse=True):   # from the end to the start, so no place moves
        rest = lines[l2 - 1][c2:]
        lines[l1 - 1] = lines[l1 - 1][:c1] + first.encode()
        lines[l1:l2] = [b""] * (l2 - l1)   # every line stays where it was
        lines[l2 - 1] += last.encode() + rest
    text = b"\n".join(lines).decode()
    # nothing the code says sets the check up: what mypy reads out of a comment is a comment here
    text = re.sub(r"#(\s*)(mypy|type)(\s*):", r"#\1\2\3 ", text)
    return "\n".join(head) + "\n" + text + "\n", len(head)


# ------------------------------------------------------------------------------------------------ what mypy says
_LINE = re.compile(r"^block\.py:(\d+): error: (.*)  \[([a-z-]+)\]$")
# sets the limits, then runs mypy as its own program does; nothing of the server's environment reaches it (``-I``, an empty one)
_START = ("import resource, runpy, sys\n"
          f"for kind, n in ((resource.RLIMIT_AS, {MEMORY}), (resource.RLIMIT_CPU, {int(TIMEOUT)}), (resource.RLIMIT_CORE, 0)):\n"
          "    resource.setrlimit(kind, (n, n))\n"
          "sys.argv = ['mypy', *sys.argv[1:]]\n"
          "runpy.run_module('mypy', run_name='__main__', alter_sys=True)\n")
_ASK = ("--config-file=", "--cache-dir=/dev/null", "--no-site-packages", "--no-error-summary", "--hide-error-context", "--no-color-output",
        "--show-error-codes", "--no-pretty", "--allow-redefinition", "block.py")
_turn = threading.BoundedSemaphore(AT_ONCE)


class _Stopped(Exception):
    """Nothing came of it: why, in words."""


def installed() -> bool:
    return importlib.util.find_spec("mypy") is not None


def _run(folder: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", "-c", _START, *_ASK], cwd=folder, env={}, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=TIMEOUT, text=True, errors="replace")


@functools.lru_cache(maxsize=64)   # (the same code is checked as it is written, proposed, read and approved)
def _asked(text: str) -> tuple[tuple[int, str, str], ...]:
    """What mypy says of the text: ``(line, message, code)`` each."""
    if not _turn.acquire(timeout=TIMEOUT):
        raise _Stopped("other blocks are being checked; try again in a moment")
    try:
        with tempfile.TemporaryDirectory(prefix="nova-types-") as folder:
            (Path(folder) / "block.py").write_text(text, encoding="utf-8")
            ran = _run(folder)
    except subprocess.TimeoutExpired:
        raise _Stopped(f"the checker took more than {TIMEOUT:g} seconds") from None
    except OSError:
        raise _Stopped("the checker did not start") from None
    finally:
        _turn.release()
    said = tuple((int(m[1]), m[2], m[3]) for line in ran.stdout.splitlines() if (m := _LINE.match(line)))
    # out of memory or time, or it could not read the text. Python ends with 1 as well, which is mypy's own for "I found some"
    if ran.returncode != (1 if said else 0):
        raise _Stopped("the checker stopped before it was done")
    return said


def check(code: str, inputs=(), outputs=()) -> Found:
    """What is wrong with the types in a block's code, by line. ``code``: one that ``sandbox.check_code`` and
    ``protocols.read`` have nothing against; ``inputs``, ``outputs``: the block's fields, as its definition lists them."""
    why = "the checker (mypy) is not installed on this server" if not installed() else \
        f"the code is longer than {MAX_CODE // 1024} KiB" if len(code) > MAX_CODE else ""
    if not why:
        text, before = _written(code, inputs, outputs)
        try:
            said = _asked(text)
        except _Stopped as exc:
            why = str(exc)
    if why:
        return Found(unchecked=f"The types in the code were not checked: {why}.")
    protocol, _ = protocols.read(code)
    known, classes = {f["name"] for f in inputs}, {protocol.name} if protocol else set()
    told = {(line - before, words) for line, message, kind in said if line > before and (words := _told(message, kind, known, classes))}
    return Found(tuple(sorted(told)[:SHOWN]))


# ------------------------------------------------------------------------------------------------ in words
_CALLED = {"str": "a text", "int": "a whole number", "float": "a number", "bool": "a yes or no", "Decimal": "an amount", "date": "a date",
           "datetime": "a date and time", "None": "nothing", _IN: "the input", _OUT: "the output"}
_MAY_BE_EMPTY = "a value here may be empty: check that first, as in `if x is not None`"
# a dict or a list Nova let hold anything can't be held to the one kind mypy took it for
_HELD = re.compile(r'to "\w+" of "(?:list|dict|set|deque|defaultdict|Counter|OrderedDict)"|"object"|\(got "dict\[|"Callable\[|"Supports')


def _type(said: str) -> str:
    """A type as mypy names it, in words."""
    parts = [p.strip() for p in said.split(" | ")] if "[" not in said else [said]
    words = [_CALLED.get(p) or ("a list" if p.startswith(("list[", "tuple[")) else "a dict" if p.startswith("dict[") else f"`{p}`") for p in parts]
    if {"float", "Decimal", "date", "str"} <= set(parts):   # what a text output takes
        words = ["a text"] + (["nothing"] if "None" in parts else [])
    return " or ".join(dict.fromkeys(words))


def _told(message: str, kind: str, inputs=(), classes=()) -> str | None:
    """A message of mypy's in Nova's words; None for one that is not told: it would not stop the code. ``inputs``: the names of the
    block's; ``classes``: its protocol's."""
    def m(pattern):
        return re.search(pattern, message)
    if _HELD.search(message):
        return None
    if kind == "operator":
        if m(r'"None"'):
            return _MAY_BE_EMPTY
        if got := m(r'operand types for (\S+) \("(.+)" and "(.+)"\)'):
            return f"`{got[1]}` can't take {_type(got[2])} and {_type(got[3])}"
    if got := m(r'^Item "None" of ".*" has no attribute "(\w+)"'):
        return f"this may be empty, and then it has no `{got[1]}`: check that first, as in `if x is not None`"
    if got := m(r'^(?:Item )?"(.+?)"(?: of ".*")? has no attribute "(\w+)"(?:; maybe (.+)\?)?'):
        near = f" (did you mean {got[3].replace(chr(34), '`')}?)" if got[3] else ""
        if got[1] in classes:
            return f"`{got[1]}` has no field `{got[2]}`: the block is given only the fields the class names"
        return f"{_type(got[1])} has no `{got[2]}`{near}"
    if got := m(rf'^TypedDict "{_IN}" has no key "(.+)"'):
        return f"the block has no input `{got[1]}`"
    if got := m(rf'^Missing keys? (.+) for TypedDict "{_OUT}"'):
        return f"the answer lacks the output {_names(got[1])}"
    if got := m(rf'^Extra keys? (.+) for TypedDict "{_OUT}"'):
        extra = [n for n in re.findall(r'"([^"]+)"', got[1]) if n not in inputs]   # (``{**input, ...}`` carries those along)
        return f"the block has no output {_names(got[1])}" if extra else None
    if got := m(r'\(expression has type "(.+)", TypedDict item "(.+)" has type "(.+)"\)'):
        return f"the output `{got[2]}` is {_type(got[3])}, and this is {_type(got[1])}"
    if kind == "return":
        return "`run` can end without an answer: return the outputs on every way through"
    if kind == "return-value":
        got = m(r'\(got "(.+?)"')
        return "return the outputs, as a dict" + (f", not {_type(got[1])}" if got and _OUT not in got[1] else "")
    if got := m(r'^Name "(\w+)" is not defined'):
        return f"`{got[1]}` is not defined"
    if got := m(r'^Argument (\S+) to "(.+?)"(?: of ".+?")? has incompatible type "(.+?)"; expected "(.+)"'):
        return _MAY_BE_EMPTY if "None" in got[3] and "None" not in got[4] else f"`{got[2]}` takes {_type(got[4])}, and this is {_type(got[3])}"
    if kind == "index" and m(r'"None"|\| None"'):
        return _MAY_BE_EMPTY
    if kind == "call-overload" and m(r'argument types?.*(?:"None"|\| None")'):
        return _MAY_BE_EMPTY
    if kind == "call-arg":
        return message.replace('"', "`")
    return None


def _names(said: str) -> str:
    names = re.findall(r'"([^"]+)"', said)
    return ", ".join(f"`{n}`" for n in names[:-1]) + (" and " if len(names) > 1 else "") + f"`{names[-1]}`"
