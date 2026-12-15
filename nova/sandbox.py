"""Run a Python block's code: a separate, short-lived, locked-down interpreter.

A Python block is code a person wrote and another person approved and signed (agents may not author it). It defines
``run(input) -> dict``, a pure function from its inputs to its outputs. Anything with an effect (a message, a record)
is done afterwards by an ordinary automation step reading those outputs, so it is checked and audited like any other.

The real control is people: code is written by a person, reviewed in the diff, approved by a different policy owner
and signed, and every run records the code's SHA-256. What this module adds is defence in depth, in three layers,
and only the last one is a security boundary in the strict sense:

* a static check when the code is proposed (``check_code``): it must define ``run``, may import only
  ALLOWED_IMPORTS, may not touch private or dunder attributes, reach modules through other modules, or name builtins
  like ``open``, ``eval`` or ``getattr``. This is a lint that catches mistakes and the obvious; Python is too dynamic
  for a static check to be a wall.
* a Python-level guard in the child: every allowed module is imported, and the input read, before an audit hook is
  installed. The hook has no state reachable from Python, so once installed it refuses, for good: opening any file,
  importing anything not already loaded or allowed, compiling or executing new code, the ``os``/``socket``/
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
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types

from . import decimals

# Modules a block may import. None of them may be reached *through* another module in block code (``re.enum``,
# ``statistics.sys``): check_code refuses attributes of a module that are themselves modules.
ALLOWED_IMPORTS = ("math", "statistics", "datetime", "decimal", "fractions", "re", "json", "itertools", "functools",
                   "collections", "string", "textwrap", "zoneinfo")
FORBIDDEN_NAMES = {"open", "eval", "exec", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr",
                   "delattr", "breakpoint", "memoryview", "help", "exit", "quit", "__builtins__"}
# Attribute or imported names that look things up by string (string.Formatter().get_field("0.sys", ...)).
FORBIDDEN_ATTRS = {"Formatter", "get_field", "get_value", "vformat", "format_field", "convert_field"}
TIMEOUT = 5.0         # seconds of wall-clock time
CPU_SECONDS = 2
MEMORY = 512 * 2**20  # bytes of address space
MAX_IO = 2**20        # bytes in and out
NOBODY = 65534


class SandboxError(Exception):
    """The code failed, was refused, or ran too long. The message is for a person; ``log`` is what the code printed and
    ``traceback`` where in its code it stopped (empty when it never ran)."""

    def __init__(self, message: str, log: str = "", traceback: str = ""):
        super().__init__(message)
        self.log, self.traceback = log, traceback


def _module(name: str):
    if name.split(".")[0] not in ALLOWED_IMPORTS or "." in name:
        return None
    try:
        return __import__(name)
    except ImportError:
        return None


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
    for node in ast.walk(tree):  # a name given as text reaches what an attribute may not (a class's ``__match_args__``)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("__"):
            problems.append(f"code: line {node.lineno}: the text {node.value!r} is not allowed (it names a private attribute)")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "type" \
                and len(node.args) == 3:
            problems.append(f"code: line {node.lineno}: `type()` with three arguments builds a class and is not allowed")
    attr_values = set()
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if isinstance(node, ast.ImportFrom):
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
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            problems.append(f"code: line {line}: `global` and `nonlocal` are not allowed; return what you compute")
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            line = node.lineno
            if node.id in FORBIDDEN_NAMES or node.id.startswith("__"):
                problems.append(f"code: line {line}: `{node.id}` is not allowed in {a_what}")
            elif node.id in modules and id(node) not in attr_values:
                problems.append(f"code: line {line}: a module (`{node.id}`) may only be used as `{node.id}.name`")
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
    import decimal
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
    def exact_in(d):                               # {"$decimal": "12.30"}: an exact number (decimals.tag)
        if len(d) == 1 and isinstance(d.get("$decimal"), str):
            return decimal.Decimal(d["$decimal"])
        return d
    def exact_out(o):
        if isinstance(o, decimal.Decimal) and o.is_finite():
            return {"$decimal": format(o, "f")}
        return str(o)
    req = json.loads(sys.stdin.read(), object_hook=exact_in)
    for m in %(allowed)r:
        __import__(m)
    for m in ("_strptime", "heapq", "copy", "weakref", "unicodedata", "warnings", "_statistics", "locale"):
        try:                                       # what allowed modules import lazily, on first use
            __import__(m)
        except ImportError:
            pass
    import datetime, zoneinfo, warnings
    warnings.simplefilter("ignore")                # showing a warning reads source files
    datetime.datetime.strptime("2000-01-02", "%%Y-%%m-%%d")
    zones = []                                     # zoneinfo reads files: load the ones the block may ask for
    for key in req.get("zones", ()):
        try:
            zones.append(zoneinfo.ZoneInfo(key))
        except Exception:
            pass
    write, exit_, dumps = os.write, os._exit, json.dumps
    try:
        code = compile(req["code"], "<block>", "exec")
    except BaseException as exc:
        code = None
        where = getattr(exc, "lineno", None)
        error = "its code does not parse (%%s%%s)" %% (("line %%s: " %% where) if where else "", getattr(exc, "msg", None) or exc)
    lim(resource.RLIMIT_FSIZE, 0)
    lim(resource.RLIMIT_NPROC, 0)
    lim(resource.RLIMIT_NOFILE, 3)
    log = io.StringIO()
    sys.stdout = sys.stderr = log
    ns = {"__name__": "block"}
    sys.addaudithook(hook)
    try:
        if code is None:
            raise Plain(error)
        exec(code, ns)
        result = ns["run"](req["input"])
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
        data = text.encode()
        while data:
            data = data[write(1, data):]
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


def _run_bounded(cmd: list[str], request: str, timeout: float, cwd: str) -> types.SimpleNamespace:
    """Run the child, reading at most MAX_IO bytes of its output (and of its error stream): past that it is killed, so
    code that floods its pipes cannot fill this process's memory. Raises ``subprocess.TimeoutExpired`` or ``_TooMuch``."""
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, env={},
                            close_fds=True, **_as_nobody())
    got: dict[str, bytes] = {}

    def drain(name, pipe):
        got[name] = pipe.read(MAX_IO + 1)
        if len(got[name]) > MAX_IO:
            proc.kill()
        pipe.close()
    feed = threading.Thread(target=lambda: _feed(proc, request.encode()), daemon=True)
    readers = [threading.Thread(target=drain, args=(n, p), daemon=True)
               for n, p in (("out", proc.stdout), ("err", proc.stderr))]
    for t in (feed, *readers):
        t.start()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise
    finally:
        for t in (feed, *readers):
            t.join(5)
    if any(len(v) > MAX_IO for v in got.values()):
        raise _TooMuch()
    return types.SimpleNamespace(returncode=proc.returncode, stdout=got.get("out", b"").decode(errors="replace"),
                                 stderr=got.get("err", b"").decode(errors="replace"))


def _feed(proc, data: bytes) -> None:
    try:
        proc.stdin.write(data)
        proc.stdin.close()
    except OSError:  # the child stopped before reading it all
        pass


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


def run_code(code: str, inputs: dict, *, timeout: float = TIMEOUT) -> dict:
    """Run ``run(inputs)`` in a sandboxed interpreter. Returns ``{"output": dict, "log": str}`` or raises
    SandboxError."""
    problems = check_code(code)
    if problems:
        raise SandboxError("; ".join(problems))
    request = json.dumps({"code": code, "input": decimals.tag(inputs), "zones": _zones(code, inputs)}, default=str)
    if len(request) > MAX_IO:
        raise SandboxError("the block's input is too large")
    child = _CHILD % {"cpu": CPU_SECONDS, "mem": MEMORY, "allowed": ALLOWED_IMPORTS}
    boundary = os_boundary()
    with tempfile.TemporaryDirectory(prefix="nova-block-") as tmp:
        os.chmod(tmp, 0o555)
        try:
            proc = _run_bounded([*boundary["prefix"], sys.executable, "-I", "-S", "-B", "-c", child], request,
                                timeout, tmp)
        except subprocess.TimeoutExpired:
            raise SandboxError(f"the block ran longer than {timeout:g} seconds and was stopped") from None
        except _TooMuch:
            raise SandboxError("the block's output is too large") from None
        finally:
            os.chmod(tmp, 0o700)
    try:
        payload = json.loads(proc.stdout)
        if not isinstance(payload, dict):
            raise ValueError
    except ValueError:
        why = "it used more than its CPU or memory allowance" if proc.returncode and proc.returncode < 0 else \
            (proc.stderr.strip().splitlines() or ["no output"])[-1][:300]
        raise SandboxError(f"the block stopped without an answer: {why}") from None
    if not payload.get("ok"):
        raise SandboxError(str(payload.get("error") or "the block failed"), str(payload.get("log", "")),
                           _traceback(code, payload.get("traceback")))
    if not isinstance(payload.get("output"), dict):
        raise SandboxError("the block's answer is not an object")
    return {"output": decimals.untag(payload["output"]), "log": str(payload.get("log", ""))}
