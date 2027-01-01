"""Run a Python block's code: a separate, short-lived, locked-down interpreter.

A Python block is code a person wrote and another person approved and signed (agents may not author it). It defines
``run(input) -> dict``, a pure function from its inputs to its outputs. Anything with an effect (a message, a record)
is done afterwards by an ordinary automation step reading those outputs, so it is checked and audited like any other.

The real control is people: code is written by a person, reviewed in the diff, approved by a different policy owner
and signed, and every run records the code's SHA-256. What this module adds is defence in depth, in three layers,
and only the last one is a security boundary in the strict sense:

* a static check when the code is proposed (``check_code``): it must define ``run``, may import only
  ALLOWED_IMPORTS, may not touch private or dunder attributes, reach modules through other modules, or name builtins
  like ``open``, ``eval`` or ``getattr``; ``type`` is only for asking the class of one value, a class pattern takes a
  value by its place only from a built-in kind (``case int(n)``), and a class does not answer ``isinstance`` itself. This is a lint that catches mistakes and
  the obvious; Python is too dynamic for a static check to be a wall.
* a Python-level guard in the child: the code's builtins hold a ``type`` of one argument, which answers the class of a
  value and refuses a class, so it never gives out Python's own ``type`` or another metaclass (which build classes,
  and a class says which attributes a pattern reads). Every allowed module is imported, and the input read, before an
  audit hook is installed. The hook has no state reachable from Python, so once installed it refuses, for good: opening
  any file, importing anything not already loaded or allowed, compiling or executing new code, the ``os``/``socket``/
  ``subprocess`` families, frames and tracing, and every other audited event not on a short list of harmless ones.
  Audit hooks are not designed as a sandbox (some C functions raise no event), so this narrows, it does not seal.
* the OS boundary: the child runs as ``python -I -S`` with an empty environment and an empty temporary directory,
  under resource limits (CPU seconds, address space, no file writes, no new files or processes), and, where the host
  allows unprivileged user namespaces, inside ``unshare --user --net``: no network at all and no privileges. Run as
  root, the child drops to ``nobody``.

As a Tapas app (``NOVA_AUTH=tapas``) the host may give no such boundary: Tapas runs apps under a restricted pod
security level, where ``unshare`` may not be allowed. Sandboxing is deferred (issue #27): the code then runs with the
limits and the audit hook but without the boundary, as the server's own user, so it could read the server's secrets if it
tried. ``boundary_fact()`` says which it is, and the self-check reports it (``sandbox: boundary no``).

For production, run python blocks on an isolated engine (gVisor, nsjail or a Firecracker VM around this sandbox, or
an external engine block) rather than relying on this process alone. ``os_boundary()`` says what this host provides.
"""

from __future__ import annotations

import ast
import base64
import builtins
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from functools import partial

from . import decimals, protocols

# Modules a block may import. None of them may be reached *through* another module in block code (``re.enum``,
# ``statistics.sys``): check_code refuses attributes of a module that are themselves modules.
ALLOWED_IMPORTS = ("math", "statistics", "datetime", "decimal", "fractions", "re", "json", "itertools", "functools",
                   "collections", "string", "textwrap", "zoneinfo")
FORBIDDEN_NAMES = {"open", "eval", "exec", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr",
                   "delattr", "breakpoint", "memoryview", "help", "exit", "quit", "__builtins__"}
# Attribute or imported names that look things up by string (string.Formatter().get_field("0.sys", ...), and
# functools.wraps(f, assigned=[...]), which copies any attribute it is told the name of).
FORBIDDEN_ATTRS = {"Formatter", "get_field", "get_value", "vformat", "format_field", "convert_field",
                   "wraps", "update_wrapper"}
# What ``isinstance`` and ``issubclass`` ask of a class that answers for itself. It is given the class of what is
# tested: for a class, Python's own ``type``.
CLASS_CHECKS = ("__subclasshook__", "__subclasscheck__", "__instancecheck__", "__subclasses__")
# The built-in kinds a class pattern may take a value from by its place (``case int(n)``): each gives the value itself.
# Any other class says itself which attributes the places read (``__match_args__``), private ones included.
VALUE_KINDS = ("int", "str", "float", "bool", "bytes", "bytearray", "list", "tuple", "dict", "set", "frozenset")
TIMEOUT = 5.0         # seconds of wall-clock time
CPU_SECONDS = 2
MEMORY = 512 * 2**20  # bytes of address space
MAX_IO = 2**20        # bytes of one message: what the code is given, each thing it asks, each answer, what it gives back
ANSWERING = 30.0      # seconds Nova spends, all in all, on what one run asks; they are not counted in TIMEOUT
MAX_FETCHED = 16 * 2**20   # bytes of the one answer that may be longer than MAX_IO: a page fetched (``nova/fetches.py``)
NOBODY = 65534
_ticks = time.monotonic   # the clock a run is timed by
# what an action that asks Nova for anything else is told, when it is checked and when it runs
NEVER = "Nova does nothing called %s for an action: one never signs, approves, decides or takes a way out in anybody's name"


class SandboxError(Exception):
    """The code failed, was refused, or ran too long. The message is for a person; ``log`` is what the code printed and
    ``traceback`` where in its code it stopped (empty when it never ran)."""

    def __init__(self, message: str, log: str = "", traceback: str = ""):
        super().__init__(message)
        self.log, self.traceback = log, traceback


class Refused(Exception):
    """What the code asked is refused. The message is the words the code, and whoever reads why it stopped, is told."""


def _module(name: str):
    if name.split(".")[0] not in ALLOWED_IMPORTS or "." in name:
        return None
    try:
        return __import__(name)
    except ImportError:
        return None


def _own_names(tree: ast.AST) -> dict[str, int]:
    """Every name the code gives a meaning of its own, with the first line that does, however it does: assigned, defined,
    a parameter, imported, caught or taken by a pattern."""
    own: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found = None if isinstance(node.ctx, ast.Load) else node.id
        elif isinstance(node, ast.alias):
            found = node.asname or node.name
        elif isinstance(node, ast.arg):
            found = node.arg
        else:  # a function, a class, a type parameter, ``except ... as``, ``case ... as`` and ``case {**rest}``
            found = getattr(node, "name", None) or getattr(node, "rest", None)
        if isinstance(found, str):
            own[found] = min(node.lineno, own.get(found, node.lineno))
    return own


def check_code(code: str, what: str = "block") -> list[str]:
    """Problems with a block's (or, as ``what``, an action's) code, in words. An empty list means it may be proposed."""
    if not code.strip():
        return ["code: write a function `def run(input):` that returns a dict"]
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f"code: line {exc.lineno}: {exc.msg}"]
    except (MemoryError, RecursionError, ValueError):  # the parser's own limits
        return ["code: it cannot be read: it is nested too deeply, or holds a character Python does not take"]
    a_what = "an action" if what == "action" else f"a {what}"
    problems = []
    if not any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body):
        problems.append("code: define a top-level function `def run(input):` that returns a dict")
    allowed = ", ".join(ALLOWED_IMPORTS)
    modules: dict[str, types.ModuleType] = {}   # local name -> the module it is bound to
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mod = _module(a.name)
                if mod is None:
                    problems.append(f"code: line {node.lineno}: `import {a.name}` is not allowed (allowed: {allowed})")
                else:
                    modules[a.asname or a.name] = mod
    own = _own_names(tree)
    problems += [f"code: line {own[n]}: `{n}` is not allowed in {a_what}: a class may not answer `isinstance` or "
                 f"`issubclass` for itself" for n in CLASS_CHECKS if n in own]
    classes = {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
    classes |= {n for n in vars(builtins) if n not in own and isinstance(getattr(builtins, n), type)}
    asked = set()   # each ``type`` that is called as it may be, or already has a problem of its own
    for node in ast.walk(tree):  # a name given as text reaches what an attribute may not (a class's ``__match_args__``)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("__"):
            problems.append(f"code: line {node.lineno}: the text {node.value!r} is not allowed (it names a private attribute)")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "type":
            if len(node.args) == 3:
                asked.add(id(node.func))
                problems.append(f"code: line {node.lineno}: `type()` with three arguments builds a class and is not "
                                f"allowed; write the class with `class`")
            elif len(node.args) == 1 and not node.keywords and not isinstance(node.args[0], ast.Starred):
                asked.add(id(node.func))
                if isinstance(node.args[0], ast.Name) and node.args[0].id in classes:
                    problems.append(f"code: line {node.lineno}: `type({node.args[0].id})` asks the class of a class and "
                                    f"is not allowed; ask it of a value, as in `type(x)`")
    attr_values = set()
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if isinstance(node, ast.ImportFrom):
            if node.module == "typing" and not node.level:   # what Nova provides anyway: the line does nothing
                for a in node.names:
                    if a.name not in protocols.TYPING or a.asname:
                        problems.append(f"code: line {line}: `from typing import {a.name}{f' as {a.asname}' if a.asname else ''}` is not "
                                        f"allowed: only {' and '.join(protocols.TYPING)}, by their own names, and Nova provides both "
                                        f"without it")
                continue
            mod = None if node.level else _module(node.module or "")
            if mod is None:
                problems.append(f"code: line {line}: `from {node.module} import ...` is not allowed "
                                f"(allowed: {allowed})")
                continue
            for a in node.names:
                if a.name == "*" or a.name.startswith("_") or a.name in FORBIDDEN_ATTRS \
                        or isinstance(getattr(mod, a.name, None), types.ModuleType):
                    problems.append(f"code: line {line}: `from {node.module} import {a.name}` is not allowed")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                problems.append(f"code: line {line}: `.{node.attr}`: private and dunder attributes are not allowed")
            elif node.attr in FORBIDDEN_ATTRS:
                attr_values.add(id(node.value))   # said once: the module before it is not a problem of its own
                problems.append(f"code: line {line}: `.{node.attr}` is not allowed in {a_what}")
            elif isinstance(node.value, ast.Name) and node.value.id in modules:
                attr_values.add(id(node.value))
                if isinstance(getattr(modules[node.value.id], node.attr, None), types.ModuleType):
                    problems.append(f"code: line {line}: `{node.value.id}.{node.attr}`: reaching a module through "
                                    f"another module is not allowed; import what you need")
        elif isinstance(node, ast.MatchClass):  # ``case C(attr=x)`` looks attr up by name, with no Attribute node
            for attr in node.kwd_attrs:
                if attr.startswith("_") or attr in FORBIDDEN_ATTRS:
                    problems.append(f"code: line {line}: `{attr}` is not allowed as a name in a class pattern")
            named = node.cls.id if isinstance(node.cls, ast.Name) else node.cls.attr
            if node.patterns and not (isinstance(node.cls, ast.Name) and named in VALUE_KINDS and named not in own):
                problems.append(f"code: line {line}: `case {named}(...)` takes a value by its place, which only Python's "
                                f"own {', '.join(VALUE_KINDS)} allow; name the attribute, as in `case {named}(name=x)`")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            problems.append(f"code: line {line}: `global` and `nonlocal` are not allowed; return what you compute")
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            line = node.lineno
            if node.id in FORBIDDEN_NAMES or node.id.startswith("__"):
                problems.append(f"code: line {line}: `{node.id}` is not allowed in {a_what}")
            elif node.id in modules and id(node) not in attr_values:
                problems.append(f"code: line {line}: a module (`{node.id}`) may only be used as `{node.id}.name`")
            elif node.id == "type" and id(node) not in asked:
                problems.append(f"code: line {line}: " + (
                    "`type` is Python's own name; give yours another, such as `kind`" if "type" in own else
                    "`type` may only be called, with one value: write `type(x)` where you need a value's class. It may "
                    "not be given another name, passed on, used as a base class or tested for with `isinstance`"))
    return problems


# The child interpreter. Everything it needs is loaded before the audit hook goes in; the hook itself uses only
# literal constants (no globals, no closures, no defaults), so nothing the block can reach changes what it allows.
# The rest runs inside main(), whose locals the block cannot reach, and ends with os._exit so that no Python code
# (a __del__, say) runs at interpreter shutdown, when CPython clears audit hooks.
_CHILD = r"""
import sys, json, io, os, resource
def lim(kind, n):
    try:
        resource.setrlimit(kind, (n, n))
    except (ValueError, OSError):
        pass
lim(resource.RLIMIT_CPU, %(cpu)d)
lim(resource.RLIMIT_AS, %(mem)d)
lim(resource.RLIMIT_CORE, 0)

def hook(event, args):
    if event == "import":
        if args[0].partition(".")[0] in %(allowed)r:
            return
        raise RuntimeError("import of %%s is not allowed in a block" %% (args[0],))
    if event == "exec":
        if args[0].co_filename == "<block>":
            return
        raise RuntimeError("running new code is not allowed in a block")
    if event in ("builtins.id", "re.compile", "time.sleep", "sys._getframemodulename", "object.__delattr__"):
        return
    if event == "object.__setattr__" and args[1] not in ("__code__", "__defaults__", "__kwdefaults__"):
        return
    raise RuntimeError("%%s is not allowed in a block" %% (event,))

class Plain(Exception):                            # a refusal already in words: said as it is
    pass

def main():
    import binascii, builtins, decimal
    def kind_of(value, /):                         # the code's `type`: the class of a value, never of a class
        kind = ().__class__.__class__              # Python's own type, from a literal: nothing here to read or change
        found = kind(value)                        # (the true class, whatever the value says its __class__ is)
        if kind.__subclasscheck__(kind, found):
            raise TypeError("type() answers the class of a value, and it was given a class")
        return found
    # no closure, no defaults, and globals of its own that hold one name; no line numbers, for they are not the code's
    kind_of = type(main)(kind_of.__code__.replace(co_name="type", co_qualname="type", co_linetable=b""),
                         {"__builtins__": {"TypeError": TypeError}})
    def plain(exc):                                # what stopped the block, in words, by the kind of error
        kind, said = type(exc), str(exc)
        more = (" (%%s)" %% said) if said else ""
        if issubclass(kind, (Plain, RuntimeError)):
            return said or "it was refused"
        if issubclass(kind, KeyError):
            return "it looked for %%s, which isn't there" %% (exc.args[0] if exc.args else "a value")
        if issubclass(kind, ZeroDivisionError):
            return "it divided by zero"
        if issubclass(kind, NameError):
            return "it used %%s, which is not defined" %% (getattr(exc, "name", None) or "a name")
        if issubclass(kind, AttributeError):
            return "it asked for %%s, which isn't there" %% (getattr(exc, "name", None) or "a property")
        if issubclass(kind, IndexError):
            return "it looked past the end of a list" + more
        if issubclass(kind, TypeError):
            return "it used a value of the wrong kind" + more
        if issubclass(kind, ValueError):
            return "it was given a value it cannot use" + more
        return "it hit an error it has no plain words for (%%s%%s)" %% (kind.__name__, (": " + said) if said else "")
    def trace(exc):                                # where it stopped: the line of each frame, named by the parent
        lines, tb = [], exc.__traceback__
        while tb is not None:
            lines.append(tb.tb_lineno)
            tb = tb.tb_next
        return {"lines": lines[1:], "what": type(exc).__name__ + ((": " + str(exc)) if str(exc) else "")}
    def given(record):                             # the record's fields, each as the block's class says it: [kind, value]
        made = {"date": datetime.date.fromisoformat, "datetime": datetime.datetime.fromisoformat}
        def one(kind, v):
            return made[kind](v) if kind in made and v is not None else v
        # (a plain holder of names with no function of its own, so nothing on it leads anywhere)
        return types.SimpleNamespace(**{name: [one(kind, x) for x in v] if isinstance(v, list) else one(kind, v)
                                        for name, (kind, v) in record.items()})
    files = []                                     # whether a file's bytes pass, as {"$bytes": base64}: for an action that names a file field
    def exact_in(d):                               # {"$decimal": "12.30"}: an exact number (decimals.tag)
        if files and len(d) == 1 and isinstance(d.get("$bytes"), str):
            return binascii.a2b_base64(d["$bytes"])
        if len(d) == 1 and isinstance(d.get("$decimal"), str):
            return decimal.Decimal(d["$decimal"])
        return d
    def exact_out(o):
        if files and isinstance(o, (bytes, bytearray)):
            return {"$bytes": binascii.b2a_base64(o, newline=False).decode()}
        if isinstance(o, decimal.Decimal) and o.is_finite():
            return {"$decimal": format(o, "f")}
        return str(o)
    read, write, exit_, dumps, loads = os.read, os.write, os._exit, json.dumps, json.loads
    def receive():                                 # a message: its length in digits, a new line, its text
        size = b""
        while not size.endswith(b"\n"):
            one = read(0, 1)
            if not one:
                raise EOFError("Nova is not there")
            size += one
        left, parts = int(size), []
        while left:
            part = read(0, left)
            if not part:
                raise EOFError("Nova is not there")
            parts.append(part)
            left -= len(part)
        return loads(b"".join(parts), object_hook=exact_in)
    def send(data):
        data = b"%%d\n%%b" %% (len(data), data)
        while data:
            data = data[write(1, data):]
    def ask(what, **given):                        # what an action asks of Nova while it runs: answered, or refused in words
        send(dumps({"ask": what, "given": given}, default=exact_out).encode())
        got = receive()
        if "refused" in got:
            raise Plain(got["refused"])
        return got["answer"]
    req = receive()
    if req.get("files"):
        files.append(True)
    for m in %(allowed)r:
        __import__(m)
    for m in ("_strptime", "heapq", "copy", "weakref", "unicodedata", "warnings", "_statistics", "locale"):
        try:                                       # what allowed modules import lazily, on first use
            __import__(m)
        except ImportError:
            pass
    import datetime, types, zoneinfo, warnings
    warnings.simplefilter("ignore")                # showing a warning reads source files
    datetime.datetime.strptime("2000-01-02", "%%Y-%%m-%%d")
    zones = []                                     # zoneinfo reads files: load the ones the block may ask for
    for key in req.get("zones", ()):
        try:
            zones.append(zoneinfo.ZoneInfo(key))
        except Exception:
            pass
    lent = {}                                      # what code that writes a protocol uses without importing it
    try:
        if req.get("lent"):
            import ast, __future__
            class Protocol:                        # a plain class: nothing is asked of it when the code runs
                pass
            lent = {"Protocol": Protocol, "Literal": list, "Decimal": decimal.Decimal, "date": datetime.date,
                    "datetime": datetime.datetime}
            lent = {name: lent[name] for name in req["lent"]}
            tree = ast.parse(req["code"], "<block>")
            class NoTyping(ast.NodeTransformer):   # `from typing import Protocol` is a line that does nothing
                def visit_ImportFrom(self, node):
                    return ast.copy_location(ast.Pass(), node) if node.module == "typing" else node
            # the annotations stay text: they say what the record must have, and nothing runs them
            code = compile(NoTyping().visit(tree), "<block>", "exec", __future__.annotations.compiler_flag)
        else:
            code = compile(req["code"], "<block>", "exec")
        args = [req["input"]]
        if req.get("record") is not None:
            args = [given(req["record"])] + ([] if req["alone"] else args)
            args = args if req["first"] else args[::-1]
        if req.get("asks"):
            def one(ref):
                return ask("records.one", ref=ref)
            def find(type, where=None, sort=None, limit=50, whole=False):
                return ask("records.find", type=type, where=where, sort=sort, limit=limit, **({"whole": True} if whole else {}))
            def text(ref, field):
                return ask("text", ref=ref, field=field)
            def blocks(ref, field):
                return ask("blocks", ref=ref, field=field)
            def change(ref, values):
                return ask("change", ref=ref, values=values)
            def keep(value):
                return ask("keep", value=value)
            def kept():
                return ask("kept")
            def fetch(id, /, **values):
                return ask("fetch", id=id, values=values)
            def file(ref, field):
                return ask("file", ref=ref, field=field)
            def table(ref, field, n=1, start=0, count=None):
                return ask("table", ref=ref, field=field, n=n, start=start, count=count)
            def limited(ref):
                return ask("limited", ref=ref)
            def cells(ref, field):
                return ask("cells", ref=ref, field=field)
            def pages(ref, field):
                return ask("pages", ref=ref, field=field)
            def fields(ref, field):
                return ask("fields", ref=ref, field=field)
            def comments(ref, field):
                return ask("comments", ref=ref, field=field)
            def changes():
                return ask("changes")
            def group(id):
                return ask("group", id=id)
            def active(field):
                return ask("active", field=field)
            def agent_for(work):
                return ask("agent_for", work=work)

            def shown(work):
                return ask("shown", work=work)
            def later(minutes, words):
                return ask("later", minutes=minutes, words=words)
            class Nova(types.SimpleNamespace):
                def __getattr__(self, name):
                    raise Plain(%(never)r %% name)
            args.append(Nova(records=Nova(one=one, find=find), text=text, blocks=blocks, change=change, keep=keep, kept=kept, fetch=fetch, file=file, table=table, cells=cells, pages=pages, fields=fields, comments=comments, changes=changes, later=later, group=group, active=active, agent_for=agent_for, shown=shown, limited=limited))
    except BaseException as exc:
        code = None
        where = getattr(exc, "lineno", None)
        error = "its code does not parse (%%s%%s)" %% (("line %%s: " %% where) if where else "", getattr(exc, "msg", None) or exc)
    lim(resource.RLIMIT_FSIZE, 0)
    lim(resource.RLIMIT_NPROC, 0)
    lim(resource.RLIMIT_NOFILE, 3)
    log = io.StringIO()
    sys.stdout = sys.stderr = log
    ns = {"__name__": "block", "__builtins__": {**vars(builtins), **lent, "type": kind_of}}
    sys.addaudithook(hook)
    try:
        if code is None:
            raise Plain(error)
        exec(code, ns)
        result = ns["run"](*args)
        if not isinstance(result, dict):
            raise Plain("run() returned %%s, not a dict" %% type(result).__name__)
        payload = {"ok": True, "output": result}
    except BaseException as exc:
        try:
            payload = {"ok": False, "error": ("the block stopped: %%s" %% plain(exc)).rstrip(": ")}
        except BaseException:
            payload = {"ok": False, "error": "the block failed"}
        try:
            payload["traceback"] = trace(exc)
        except BaseException:
            pass
    try:
        payload["log"] = log.getvalue()[-2000:]
        try:
            text = dumps(payload, default=exact_out)
        except (TypeError, ValueError) as exc:
            text = dumps({"ok": False, "error": "the output is not JSON: %%s" %% exc, "log": payload["log"]})
        send(text.encode())
    finally:
        exit_(0)

main()
"""

_boundary: dict | None = None
_boundary_lock = threading.Lock()


def _as_nobody() -> dict:
    return {"user": NOBODY, "group": NOBODY, "extra_groups": []} if os.geteuid() == 0 else {}


def os_boundary() -> dict:
    """What this host gives the child beyond resource limits: ``{"prefix": [...], "network": bool, "user": str}``.
    Detected once and cached. ``network`` is False when the child runs with no network."""
    global _boundary
    with _boundary_lock:
        if _boundary is None:
            prefix: list[str] = []
            unshare = shutil.which("unshare")
            if unshare:
                cmd = [unshare, "--user", "--net", sys.executable, "-I", "-S", "-c", "pass"]
                try:
                    ok = subprocess.run(cmd, capture_output=True, timeout=10, env={}, cwd=tempfile.gettempdir(),
                                        **_as_nobody()).returncode == 0
                except (OSError, subprocess.SubprocessError):
                    ok = False
                if ok:
                    prefix = [unshare, "--user", "--net"]
            _boundary = {"prefix": prefix, "network": not prefix,
                         "user": "nobody" if os.geteuid() == 0 else "the server's user"}
        return _boundary


def boundary_fact() -> dict:
    """What this host gives the child, as a fact for the self-check to report: ``{"boundary": bool, "network": bool,
    "user": str}``. ``boundary`` is whether the child runs inside ``unshare --user --net`` (no network, no privileges).
    Where it is False (Tapas runs apps under a restricted pod security level) the child still has a fresh process, an
    empty environment, the time, CPU, memory and size limits and the audit hook, which guard against runaway code but not
    hostile code: it runs as the server's own user. That is accepted while the pod holds nothing worth protecting
    (sandboxing is deferred: issue #27)."""
    b = os_boundary()
    return {"boundary": bool(b["prefix"]), "network": b["network"], "user": b["user"]}


_ZONE = re.compile(r"^(UTC|[A-Z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){1,2})$")


def _zones(code: str, inputs) -> list[str]:
    """Strings in the code or the inputs that look like time-zone keys, so the child can load them in advance."""
    found = {"UTC"}
    try:
        found |= {n.value for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    except SyntaxError:
        pass
    stack = [inputs]
    while stack and len(found) < 200:
        v = stack.pop()
        if isinstance(v, str):
            found.add(v)
        elif isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, (list, tuple)):
            stack.extend(v)
    return sorted(k for k in found if len(k) < 64 and _ZONE.match(k))[:32]


class _TooMuch(Exception):
    """The child wrote more than MAX_IO bytes."""


def _encoded(size: int) -> int:
    return MAX_IO + size * 4 // 3


def _bytes_in(d: dict):
    """A file's bytes as the child writes them, ``{"$bytes": base64}``, back again."""
    if len(d) == 1 and isinstance(d.get("$bytes"), str):
        try:
            return base64.b64decode(d["$bytes"], validate=True)
        except ValueError:
            return d
    return d


def _bytes_out(o):
    return {"$bytes": base64.b64encode(o).decode()} if isinstance(o, (bytes, bytearray)) else str(o)


def _heard(pipe, heard: queue.Queue, most: int = MAX_IO) -> None:
    """The child's messages, each as it comes, then None: it ended. ``_TooMuch``: one is longer than ``most``, or what it writes is no
    message at all, so code that floods its pipe cannot fill this process's memory."""
    while size := pipe.readline(20).strip():
        if not size.isdigit() or int(size) > most:
            heard.put(_TooMuch())
            break
        text = pipe.read(int(size))
        if len(text) < int(size):
            break
        heard.put(text)
    heard.put(None)


def _said(pipe, saying: queue.Queue) -> None:
    """Send the child what is in ``saying``, until None. Apart from the thread that listens: a child that does not read is stopped by the clock."""
    try:
        while (text := saying.get()) is not None:
            pipe.write(b"%d\n%b" % (len(text), text))
            pipe.flush()
        pipe.close()
    except OSError:  # the child stopped before reading it all
        pass


def _answered(answer, message: dict, files: int = 0) -> bytes:
    """What Nova says to something the code asked, as the child reads it: ``{"answer": ...}``, or ``{"refused": words}``."""
    try:
        said = {"answer": decimals.tag(answer(str(message["ask"]), decimals.untag(message.get("given") or {})))}
    except Refused as exc:
        said = {"refused": str(exc)}
    text = json.dumps(said, default=_bytes_out if files else str, ensure_ascii=False).encode(errors="surrogatepass")
    if len(text) > (MAX_FETCHED if message["ask"] in ("fetch", "table") else _encoded(files // 2) if files and message["ask"] == "file" else MAX_IO):
        text = json.dumps({"refused": "what it asked for is too much to be given at once: ask for less"}).encode()
    return text


def _converse(cmd: list[str], request: bytes, timeout: float, cwd: str, answer, files: int = 0) -> types.SimpleNamespace:
    """Run the child: give it the request, answer what it asks (``answer``, in this thread: it may be in a transaction), and return its last
    message (None: it ended with none), how it ended and what it said on its error stream. Raises ``subprocess.TimeoutExpired``, ``_TooMuch``,
    or whatever ``answer`` raises that is not ``Refused``: the child is stopped then."""
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, env={},
                            close_fds=True, **_as_nobody())
    heard, saying, err = queue.Queue(), queue.Queue(), []

    def complaints():
        err.append(proc.stderr.read(MAX_IO))
        while proc.stderr.read(MAX_IO):
            pass
    threads = [threading.Thread(target=_heard, args=(proc.stdout, heard, _encoded(files) if files else MAX_IO), daemon=True),
               threading.Thread(target=_said, args=(proc.stdin, saying), daemon=True),
               threading.Thread(target=complaints, daemon=True)]
    for t in threads:
        t.start()
    saying.put(request)
    left, answering, last = timeout, ANSWERING, None
    read = partial(json.loads, object_hook=_bytes_in) if files else json.loads
    try:
        while True:
            began = _ticks()
            try:
                text = heard.get(timeout=max(left, 0.001))
            except queue.Empty:
                raise subprocess.TimeoutExpired(cmd, timeout) from None
            left -= _ticks() - began
            if isinstance(text, _TooMuch):
                raise text
            if text is None:
                break
            try:
                last = read(text)
            except ValueError:
                last = None
            if answer is None or not isinstance(last, dict) or "ask" not in last:
                break
            if answering <= 0:
                raise SandboxError(f"the block asked for more than Nova answers in {ANSWERING:g} seconds, and was stopped")
            began, last, waited = _ticks(), None, getattr(answer, "waited", 0.0)
            saying.put(_answered(answer, read(text), files))
            # waiting for the network has a limit of its own (``answer.waited``, ``nova/fetches.py``) and is not Nova's answering
            answering -= _ticks() - began - (getattr(answer, "waited", 0.0) - waited)
        saying.put(None)
        proc.wait(timeout=max(left, 0.001))
    finally:
        saying.put(None)
        proc.kill()
        proc.wait()
        for t in threads:
            t.join(5)
        for pipe in (proc.stdout, proc.stderr):
            pipe.close()
    return types.SimpleNamespace(returncode=proc.returncode, last=last, stderr=b"".join(err).decode(errors="replace"))


def _traceback(code: str, found) -> str:
    """The child's report of where it stopped (the line of each frame, its own code only) as text, each line named by
    the function that holds it in ``code`` (worked out here, not in the child)."""
    if not isinstance(found, dict):
        return ""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return str(found.get("what") or "")
    defs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def holder(line: int) -> str:
        inside = [d for d in defs if d.lineno <= line <= (d.end_lineno or d.lineno)]
        return max(inside, key=lambda d: d.lineno).name if inside else "<module>"
    rows = [f"  line {n}, in {holder(n)}" for n in found.get("lines") or [] if isinstance(n, int)]
    return ("Traceback (most recent call last):\n" + "\n".join(rows) + "\n" if rows else "") + str(found.get("what") or "")


def _record(code: str, record: dict | None) -> dict:
    """What the child is told of the record a block takes (``protocols.values``): each field the block's class names with
    the kind it says it is, and where ``run`` takes it. The class is read here again, so what the code is given is what it
    names, whoever calls."""
    protocol, _ = protocols.read(code)
    if protocol is None:
        return {}
    if record is None:
        raise SandboxError("the block takes a record, and was given none")
    return {"record": {w.name: [w.kind, decimals.tag(record.get(w.name))] for w in protocol.fields}, "first": protocol.first,
            "alone": protocol.alone}


def run_code(code: str, inputs: dict, *, record: dict | None = None, timeout: float = TIMEOUT, answer=None, files: int = 0) -> dict:
    """Run ``run(inputs)`` in a sandboxed interpreter, or ``run(record, inputs)`` when the code's ``run`` takes a record by a
    protocol (``record``: the values of the fields it names). ``answer``: ``run(inputs, nova)``, whose ``nova`` asks this process while it
    runs: ``answer(what, given)`` is called here, in this thread, and what it returns is given to the code (``Refused``: its words are).
    ``files``: how many bytes of files may pass between them (0: none do): what it asks, is answered and gives back then carries bytes, and
    may be that much longer.
    Returns ``{"output": dict, "log": str}`` or raises SandboxError."""
    problems = check_code(code)
    if problems:
        raise SandboxError("; ".join(problems))
    request = json.dumps({"code": code, "input": decimals.tag(inputs), "zones": _zones(code, inputs),
                          "lent": protocols.provided(code), "asks": answer is not None, **({"files": True} if files else {}),
                          **_record(code, record)}, default=str).encode()
    if len(request) > MAX_IO:
        raise SandboxError("the block's input is too large")
    child = _CHILD % {"cpu": CPU_SECONDS, "mem": MEMORY, "allowed": ALLOWED_IMPORTS, "never": NEVER}
    boundary = os_boundary()
    with tempfile.TemporaryDirectory(prefix="nova-block-") as tmp:
        os.chmod(tmp, 0o555)
        try:
            proc = _converse([*boundary["prefix"], sys.executable, "-I", "-S", "-B", "-c", child], request, timeout, tmp, answer, files)
        except subprocess.TimeoutExpired:
            raise SandboxError(f"the block ran longer than {timeout:g} seconds and was stopped") from None
        except _TooMuch:
            raise SandboxError("the block's output is too large") from None
        finally:
            os.chmod(tmp, 0o700)
    payload = proc.last
    if not isinstance(payload, dict):
        why = "it used more than its CPU or memory allowance" if proc.returncode and proc.returncode < 0 else \
            (proc.stderr.strip().splitlines() or ["no output"])[-1][:300]
        raise SandboxError(f"the block stopped without an answer: {why}")
    if not payload.get("ok"):
        raise SandboxError(str(payload.get("error") or "the block failed"), str(payload.get("log", "")),
                           _traceback(code, payload.get("traceback")))
    if not isinstance(payload.get("output"), dict):
        raise SandboxError("the block's answer is not an object")
    return {"output": decimals.untag(payload["output"]), "log": str(payload.get("log", ""))}
