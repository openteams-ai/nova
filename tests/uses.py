"""Which test uses which code: recorded in a full run, and read by ``pytest --changed``, which runs only the tests that use what a
branch changed.

**Recording** (``pytest --record``, or ``NOVA_TEST_RECORD=1`` for a run in parts). For each test: the functions of this repository it
ran (``sys.monitoring`` tells of each function once a test, which costs little) and the other files it read or listed. An
organization the tests start from is made once and kept (conftest.py), and so is what a fixture of a whole module makes: what
making it used is recorded once and belongs to every test that starts from it. A part of a run writes one file into ``where()``,
a directory every worktree of this computer shares; the parts of one run may come from several computers.

**Choosing.** A file's functions are compared with those of the commit the branch left main at (or, in a copy without git's
history, with those the record was made from), by what they say and not how they are laid out. A test is chosen when

- it ran a function that changed or is gone, or one that uses a changed constant, class or import;
- it ran a function that a new one may now be run in place of, or one that looked for a name that is there now;
- it read a file that changed (a definition, a style sheet, a page of the docs), or listed the directory a new one is in;
- its own file is new or changed, or the record does not know it;
- it started a process that may run this repository's code, and code of Nova changed.

A changed file no test read is said by name to some tests: those run. One that nobody reads or names runs every test, unless it is
only words or pictures (``QUIET``). It can miss something (what a process of its own did, what a cache outside a test kept), so it
is for trying a change, and never decides a merge: ``--critical`` does."""

from __future__ import annotations

import ast
import contextlib
import fnmatch
import functools
import gzip
import hashlib
import itertools
import json
import os
import subprocess
import symtable
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE = ("nova", "modules", "connectors", "overlays", "base", "tests", "scripts")   # where the repository's Python is
COPIED = ("modules", "connectors", "overlays", "base", "packs")   # directories tests make copies of: a file there is known by its name
QUIET = (".md", ".png", ".jpg", ".svg", ".gif", ".mp4", ".webp")   # words and pictures: no test, when none read or named the file
KEEP = 3            # full runs kept
ME = "tests/uses.py"
ALWAYS = "*"        # what ran outside every test
PROCESS = "a process"   # a test that started one: what that process ran is not seen here, so it may be any of Nova's code
GROWS = ("nova/contract.py::=CORE_CONTRACT",)   # a number that only goes up: whatever needs the higher one changed too, and says so
KEPT = (("nova.web_access", "_CHECKED"), ("nova.schema", "_BASES"), ("nova.web.assets", "_VENDOR"),   # what a module keeps for the
        ("conftest", "_WORKSHOP"))                                                                    # whole process: not while recording


def where() -> Path:
    return Path(os.environ.get("NOVA_TEST_USES") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "nova" / "test-uses")


@functools.cache
def _known(name: str) -> str | None:
    """A file's path from the repository's root, also when it is a test's own copy of one; None for any other file."""
    p = os.path.normpath(os.path.join(ROOT, name))
    root = str(ROOT) + os.sep
    if p.startswith(root):
        rel = p[len(root):].replace(os.sep, "/")
        return None if rel.split("/", 1)[0].startswith(".") or "__pycache__" in rel or rel.endswith(".pyc") else rel
    parts = Path(p).parts
    for i in range(len(parts) - 1, 0, -1):
        if parts[i - 1] in COPIED:
            rest = "/".join(parts[i - 1:])
            for rel in (rest, f"tests/{rest}"):
                if (ROOT / rel).exists():
                    return rel
    for i in range(1, len(parts)):   # a copy of the test organization alone (conftest.workshop_overlay)
        rel = "tests/packs/" + "/".join(parts[i:])
        if parts[i] in ("workshop", "neutral") and (ROOT / rel).exists():
            return rel
    return None


def _may_run_nova(program, argv) -> bool:
    """Whether a program that is started may run the repository's code. Python told to find no module but its own (``-I -S``) and
    given its code as a text may not: Nova's sandbox, whose code is seen where Nova names it."""
    argv = [str(a) for a in argv]
    runs = [i for i, a in enumerate(argv) if os.path.basename(a).startswith(("python", "nova"))]
    if not runs:
        return os.path.basename(str(program)).startswith(("python", "nova"))
    flags = list(itertools.takewhile(lambda a: a.startswith("-"), argv[runs[0] + 1:]))
    return not ({"-I", "-S"} <= {*flags} and flags[-1] == "-c")


def _asker() -> str:
    """The file whose code opens or lists something, past pathlib's."""
    f = sys._getframe(2)
    while f.f_back and "pathlib" in f.f_code.co_filename:
        f = f.f_back
    return f.f_code.co_filename


# -------------------------------------------------------------------------------------------------------------- recording
class Recorder:
    TOOL = 4   # (a number of its own among sys.monitoring's: 0 to 3 are a debugger's, a coverage tool's, a profiler's)

    def __init__(self, part: str):
        self.part = part
        self.tests: dict[str, set] = {}     # test -> what it used: "path::function", "path", "path/" (listed), "@key" (made before it)
        self.made: dict[str, set] = {}      # an organization's key, or a fixture's -> what making it used
        self.now = self.made[ALWAYS] = set()
        self.loaded, self.caches = 0, []
        self.loading = ""                   # the test file being loaded
        self.imports = threading.local()    # the files each thread is importing

    def start(self) -> None:
        mon = sys.monitoring
        mon.use_tool_id(self.TOOL, "nova-uses")
        mon.register_callback(self.TOOL, mon.events.PY_START, self._ran)
        mon.register_callback(self.TOOL, mon.events.PY_RETURN, self._imported)
        mon.register_callback(self.TOOL, mon.events.PY_UNWIND, self._imported)
        mon.set_events(self.TOOL, mon.events.PY_START | mon.events.PY_UNWIND)   # (an import that fails is over too)
        sys.addaudithook(self._told)

    def _ran(self, code, offset):
        rel = _known(code.co_filename) if code.co_filename[:1] != "<" else None
        if rel is not None and code.co_name == "<module>" and rel != self.loading:
            # What a file runs while it is imported is done once, for whoever asks first. Every test may depend on it; on what a
            # helper of the tests runs then, those that use the helper (``Record.users``).
            self.imports.under_way = (*self._importing(), (code, f"import {rel}" if rel.startswith("tests/") else ALWAYS))
            sys.monitoring.set_local_events(self.TOOL, code, sys.monitoring.events.PY_RETURN)
            sys.monitoring.restart_events()
            return None
        if rel is not None:
            unit = code.co_qualname.split(".<locals>", 1)[0]
            if not unit.startswith("<") and rel != ME:
                self._add(f"{rel}::{unit}")
        return sys.monitoring.DISABLE   # not again until the next test

    def _imported(self, code, offset, value):
        if code.co_name == "<module>" and (under_way := self._importing()) and under_way[-1][0] is code:
            self.imports.under_way = under_way[:-1]
            sys.monitoring.restart_events()

    def _importing(self) -> tuple:
        return getattr(self.imports, "under_way", ())

    def _add(self, used: str) -> None:
        under_way = self._importing()
        (self.made.setdefault(under_way[-1][1], set()) if under_way else self.now).add(used)

    def _told(self, event, args) -> None:
        if event == "open" and isinstance(args[0], (str, os.PathLike)):
            name = os.fspath(args[0])
            if isinstance(name, str) and not name.endswith(".pyc") and (rel := _known(name)) is not None:
                asks = _asker()
                if not (rel.endswith(".py") and (asks.startswith("<frozen importlib") or asks.endswith("/assertion/rewrite.py"))):
                    self._add(rel)   # (to import a file is not to read it)
        elif event == "os.fork" or event == "subprocess.Popen" and _may_run_nova(args[0], args[1]):
            self._add(PROCESS)
        elif event in ("os.listdir", "os.scandir") and isinstance(args[0], (str, os.PathLike)):
            name = os.fspath(args[0])
            asks = _asker()
            if isinstance(name, str) and (rel := _known(name)) is not None and "/_pytest/" not in asks and not asks.startswith("<frozen"):
                self._add(rel + "/")

    @contextlib.contextmanager
    def _into(self, held: dict, key: str):
        was, self.now = (self.now, self._importing()), held.setdefault(key, set())
        self.imports.under_way = ()
        sys.monitoring.restart_events()
        try:
            yield
        finally:
            self.now, self.imports.under_way = was
            sys.monitoring.restart_events()   # what ran in between is told of again

    def test(self, item):
        for name, defs in item._fixtureinfo.name2fixturedefs.items():
            if defs[-1].scope != "function":
                self.tests.setdefault(item.nodeid, set()).add("@" + fixture_key(defs[-1]))
        self.tests.setdefault(item.nodeid, set()).add("@loading " + item.nodeid.split("::", 1)[0])
        self.forget()
        return self._into(self.tests, item.nodeid)

    @contextlib.contextmanager
    def file(self, path: str):
        """While a test file is loaded: what it runs for its tests' parameters belongs to its tests."""
        self.loading = path
        with self._into(self.made, "loading " + path):
            yield
        self.loading = ""

    def making(self, key: str):
        return self._into(self.made, key)

    def aside(self):
        """What the tests' own bookkeeping does belongs to no test."""
        return self._into({}, "")

    def prepared(self, key: str) -> None:
        self.now.add("@" + key)

    def forget(self) -> None:
        """Empty what the code keeps for the whole process (``functools.cache``), or only the first test would be seen to use it."""
        if len(sys.modules) != self.loaded:
            self.loaded = len(sys.modules)
            self.caches = [v for m in list(sys.modules.values()) if (f := getattr(m, "__file__", None)) and _known(f)
                           and m.__name__ != __name__ for v in list(vars(m).values()) if hasattr(v, "cache_clear")]
        for c in self.caches:
            c.cache_clear()
        for module, name in KEPT:
            kept = getattr(sys.modules.get(module), name, None)
            if isinstance(kept, dict) and name != "_BASES":
                kept.clear()
            elif kept is not None:
                setattr(sys.modules[module], name, None)

    def write(self) -> Path:
        """This part's file: each thing used with the tests that used it, as the bits of one number."""
        self.now = set()   # what this reads belongs to no test
        for key, used in self.made.items():
            if key.startswith("loading "):   # also those another file of this process had imported before
                used |= {f"@import {f}" for f in _helpers(key.partition(" ")[2])}
        names = sorted(self.tests)
        used: dict[str, int] = {}
        for i, t in enumerate(names):
            for u in self.tests[t]:
                used[u] = used.get(u, 0) | 1 << i
        out = {"part": self.part, "tests": names, "used": {u: f"{bits:x}" for u, bits in used.items()},
               "made": {k: sorted(v) for k, v in self.made.items()}, "code": all_units()}
        d = where() / f"{_run_name()}-{self.part.partition('/')[2]}"   # (the same code in other parts is another run)
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{self.part.replace('/', '-of-')}.json.gz"
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        with gzip.open(tmp, "wt", compresslevel=6) as f:
            json.dump(out, f)
        tmp.replace(path)
        for old in sorted((p for p in where().iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[:-KEEP]:
            for f in old.iterdir():
                f.unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                old.rmdir()
        return path


def begin() -> "Recorder | None":
    """A recorder, when this run is asked to record: called before Nova is imported, as what runs then counts too."""
    if "--record" not in sys.argv and os.environ.get("NOVA_TEST_RECORD") != "1":
        return None
    got = Recorder(os.environ.get("NOVA_SHARD") or "0/1")
    got.start()
    return got


@functools.cache
def _helpers(path: str) -> frozenset:
    """The files of tests/ that ``path`` imports when it is loaded, and those they import."""
    out, todo = set(), [path]
    while todo:
        body = list(ast.parse((ROOT / todo.pop()).read_text()).body)
        for node in body:
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or "", *[f"{node.module or ''}.{a.name}" for a in node.names]] if isinstance(node, ast.ImportFrom) else []
            for n in names:
                f = f"tests/{n.removeprefix('tests.').replace('.', '/')}.py"
                if n and f not in out and f != "tests/conftest.py" and (ROOT / f).is_file():
                    out.add(f)
                    todo.append(f)
            if isinstance(node, (ast.If, ast.Try, ast.With)):
                body += node.body
    return frozenset(out)


def fixture_key(fixturedef) -> str:
    return f"fixture {fixturedef.baseid}::{fixturedef.argname}"


def _run_name() -> str:
    """One name for all the parts of a run, wherever they ran: what the code said."""
    return hashlib.sha256(json.dumps(all_units(), sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------------------------------- what a file says
def _says(node) -> str:
    return hashlib.sha256(ast.dump(node).encode()).hexdigest()[:12]


def _binds(node) -> list[str]:
    """The names a statement gives a value to."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [(a.asname or a.name).split(".")[0] for a in node.names]
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            out.append(n.id)
        elif isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and isinstance(n.value, ast.Name):
            out.append(n.value.id)   # OPS["x"] = ... changes OPS
        elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store):
            out.append(n.attr)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.append(n.name)
    return out


def units(source: str) -> dict[str, str]:
    """What a Python file is made of: ``{"f" or "C.f": the function's hash, "=NAME" or "C=NAME": what gives the name its value,
    "C:": the class's decorators and options, then the names of its bases, "!n": a statement that names nothing}``."""
    out: dict[str, str] = {}

    def put(k, h):
        out[k] = hashlib.sha256((out[k] + h).encode()).hexdigest()[:12] if k in out else h

    def read(body, of: str):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                put(f"{of}{node.name}", _says(node))
            elif isinstance(node, ast.ClassDef):
                plain = all(isinstance(b, ast.Name) for b in node.bases)
                put(f"{of}{node.name}:", " ".join([_says(ast.Tuple([*([] if plain else node.bases), *[k.value for k in node.keywords],
                                                                    *node.decorator_list])), *[b.id for b in node.bases if plain]]))
                read(node.body, f"{of}{node.name}.")
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                continue   # a docstring
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:   # each name by itself: another one taken from the same place changes nothing for it
                    put(f"{of}={(a.asname or a.name).split('.')[0]}",
                        _says(ast.Import([a]) if isinstance(node, ast.Import) else ast.ImportFrom(node.module, [a], node.level)))
            else:
                named = _binds(node)
                for n in named or [f"!{hashlib.sha256(ast.dump(node).encode()).hexdigest()[:6]}"]:
                    put(f"{of}={n}" if named else f"{of}{n}", _says(node))
    read(ast.parse(source).body, "")
    return out


def _tracked() -> list[str]:
    got = _git("ls-files", "-co", "--exclude-standard")
    return sorted({f for f in (got or "").splitlines() if f and (ROOT / f).is_file()})


@functools.cache
def all_units() -> dict:
    """Of every file of the repository: a Python file's units, any other's hash."""
    out = {}
    for f in _tracked():
        data = (ROOT / f).read_bytes()
        try:
            out[f] = units(data.decode()) if f.endswith(".py") and f.split("/", 1)[0] in CODE else hashlib.sha256(data).hexdigest()[:12]
        except (SyntaxError, UnicodeDecodeError):
            out[f] = hashlib.sha256(data).hexdigest()[:12]
    return out


def _outer_names(table) -> dict:
    """For each function of a file, by its name and line, the names it says that are not its own variables: the module's and Python's."""
    out: dict[tuple, set] = {}

    def said(t) -> set:
        names = {x.get_name() for x in t.get_symbols() if x.is_global()}
        for c in t.get_children():
            names |= said(c)
        if t.get_type() == "function":
            out[t.get_name(), t.get_lineno()] = names
        return names
    said(table)
    return out


def _modules(body: list, path: str) -> dict[str, str]:
    """The names a file imports modules under, each with the module's file; "" for what comes from outside the repository."""
    out, others = {}, set()
    for node in body:
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname or "." not in a.name:
                    out[a.asname or a.name] = _file_of(a.name)
        elif isinstance(node, ast.ImportFrom):
            at = path.split("/")[:-node.level] if node.level else []
            for a in node.names:
                name = ".".join([*at, *filter(None, [node.module]), a.name])
                if (f := _file_of(name)) or not _file_of(name.rpartition(".")[0]):
                    out[a.asname or a.name] = f
        else:
            others |= {*_binds(node)}
    return {k: v for k, v in out.items() if k not in others}


@functools.cache
def _file_of(name: str) -> str:
    """The file of the module ``name``, or "" when it is none of the repository's."""
    at = name.replace(".", "/")
    return next((f for f in (f"{at}.py", f"{at}/__init__.py", f"tests/{at}.py", f"tests/{at}/__init__.py", f"scripts/{at}.py")
                 if at and (ROOT / f).is_file()), "")


class Says:
    """Who says which name, over the repository's Python as it is now: a function as ``path::f``, a constant as ``path::=NAME``."""

    def __init__(self):
        self.names: dict[tuple, set] = {}     # (path, name) -> said there as a plain name
        self.attrs: dict[str, set] = {}       # name -> said as an attribute (self.NAME, x.NAME)
        self.through: dict[tuple, set] = {}   # (path, name) -> said as an attribute of that module (schema.NAME); "": of one from elsewhere
        self.texts: dict[str, set] = {}       # name -> said as a text (getattr, a table of handlers)
        self.guards: dict[str, set] = {}      # name -> who asks by it (``getattr(x, "name", None)``)
        self.asks: set = set()                # who asks by names it has from somewhere (``getattr(x, name)``), and the files where that is done
        self.imports: dict[str, set] = {}     # name -> the files that import it by name
        self.bases: dict[str, set] = {}       # class -> the names of its bases
        self.sets: dict[str, set] = {}        # class -> the names it gives a value to
        self.methods: dict[str, set] = {}     # function's name -> (its class, ``path::Class.function``) of each there is
        for f in _tracked():
            if f.endswith(".py") and f.split("/", 1)[0] in CODE:
                with contextlib.suppress(SyntaxError, UnicodeDecodeError):
                    text = (ROOT / f).read_text()
                    self._outer, tree = _outer_names(symtable.symtable(text, f, "exec")), ast.parse(text)
                    self._modules = _modules(tree.body, f)
                    self._read(tree.body, f, "")

    def _note(self, tree, path: str, unit: str) -> None:
        inner = self._outer.get((getattr(tree, "name", ""), getattr(tree, "lineno", 0)))   # (for a function: not its own variables,
        if inner is not None:                                                              #  but what its decorators and defaults say)
            before = [*tree.decorator_list, *tree.args.defaults, *filter(None, tree.args.kw_defaults)]
            inner = inner | {n.id for d in before for n in ast.walk(d) if isinstance(n, ast.Name)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Name):
                if inner is not None and n.id not in inner:
                    continue
                self.names.setdefault((path, n.id), set()).add(unit)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("getattr", "hasattr", "vars", "globals", "dir"):
                if len(n.args) > 1 and isinstance(n.args[1], ast.Constant):
                    self.guards.setdefault(str(n.args[1].value), set()).add(unit)
                else:
                    self.asks |= {unit, path}
            elif isinstance(n, ast.Attribute):
                of = n.value.id if isinstance(n.value, ast.Name) else None
                if of in self._modules and (inner is None or of in inner):   # (not a variable of that name)
                    self.through.setdefault((self._modules[of], n.attr), set()).add(unit)
                else:
                    self.attrs.setdefault(n.attr, set()).add(unit)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier():
                self.texts.setdefault(n.value, set()).add(unit)
            elif isinstance(n, ast.ImportFrom):
                for a in n.names:
                    self.imports.setdefault(a.name, set()).add(path)

    def _read(self, body, path: str, of: str) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._note(node, path, f"{path}::{of}{node.name}")
                cls = of.rstrip(".").rpartition(".")[2]
                self.methods.setdefault(node.name, set()).add((cls, f"{path}::{of}{node.name}"))
            elif isinstance(node, ast.ClassDef):
                for b in node.bases:
                    self._note(b, path, f"{path}::{of}{node.name}:")
                self.bases.setdefault(node.name, set()).update(
                    b.id if isinstance(b, ast.Name) else b.attr for b in node.bases if isinstance(b, (ast.Name, ast.Attribute)))
                self._read(node.body, path, f"{of}{node.name}.")
            else:
                for n in _binds(node) or ["!"]:
                    self._note(node, path, f"{path}::{of}={n}")
                    self.sets.setdefault(of.rstrip(".").rpartition(".")[2], set()).add(n)

    def who(self, path: str, name: str) -> set:
        """Everything that says ``name`` of the file ``path``: there, where it is imported by name, and as an attribute."""
        out = set(self.attrs.get(name, ())) | self.names.get((path, name), set()) | self.through.get((path, name), set())
        for f in self.imports.get(name, ()):   # (another module may hand it on)
            out |= self.names.get((f, name), set()) | self.through.get((f, name), set())
        return out

    def asked(self, name: str) -> set:
        """Who may have asked for ``name`` before it was there, by its name as a text: in a ``getattr``, or in a list of names near one."""
        return self.guards.get(name, set()) | {k for k in self.texts.get(name, ()) if k in self.asks or "=" in k.partition("::")[2] and k.partition("::")[0] in self.asks}

    def kin(self, cls: str) -> set:
        """The classes whose functions one named like theirs in ``cls`` may be run in place of: all that some class is made from
        together with ``cls``."""
        def up(todo):
            seen = set()
            while todo:
                if (c := todo.pop()) not in seen:
                    seen.add(c)
                    todo += self.bases.get(c, ())
            return seen
        return set().union(*(all_ for c in {cls, *self.bases} if cls in (all_ := up([c]))))

    def brought(self, cls: str) -> tuple[set, set] | None:
        """The functions, and the names given a value, that the class ``cls`` brings to a class made from it. None: not known."""
        functions, names, todo, seen = set(), set(), [cls], set()
        while todo:
            if (c := todo.pop()) in seen or c == "object":
                continue
            if c not in self.bases:   # a class of somewhere else
                return None
            seen.add(c)
            todo += self.bases[c]
            functions |= {n for n, of in self.methods.items() if any(cls == c for cls, _ in of)}
            names |= self.sets.get(c, set())
        return (functions, names) if not any(n.startswith("__") or n == "!" for n in functions | names) else None

    def alike(self, cls: str, name: str) -> list[str]:
        """The functions ``name`` that a new one of the class ``cls`` may be run in place of."""
        kin = self.kin(cls)
        return [unit for c, unit in self.methods.get(name, ()) if c in kin]


# ------------------------------------------------------------------------------------------------------------ what changed
def _git(*args) -> str | None:
    done = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    return done.stdout if done.returncode == 0 else None


def base_of(ref: str | None) -> str | None:
    """The commit ``ref``, else the one this branch left main at, as far as this copy knows; None without a history to look in."""
    if ref:
        if got := _git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"):
            return got.strip()
        raise ValueError(f"--since {ref}: there is no such commit here")
    for r in ("github/main", "origin/main", "main"):
        if got := _git("merge-base", "HEAD", r):
            return got.strip()
    return None


def critical(ref: str | None) -> tuple[set[str], str]:
    """The test files ``pytest --critical`` runs, and the line that says how many of each: those tests/critical.txt names (one a
    line, ``#`` headings between), and those this branch added or changed since ``base_of(ref)``. ValueError names a line with no
    such file, or a file named twice."""
    lines = (ROOT / "tests" / "critical.txt").read_text(encoding="utf-8").splitlines()
    named = [x.strip() for x in lines if x.strip() and not x.startswith("#")]
    if missing := [f for f in named if not (ROOT / f).is_file()]:
        raise ValueError(f"tests/critical.txt names files that are not there: {', '.join(missing)}")
    if twice := sorted({f for f in named if named.count(f) > 1}):
        raise ValueError(f"tests/critical.txt names a file twice: {', '.join(twice)}")
    said = f"--critical: {len(named)} test files of tests/critical.txt"
    if (base := base_of(ref)) is None:
        return set(named), f"{said}, alone: with no git history, what the branch changed isn't known"
    names = (_git("diff", "--name-only", "--no-renames", base, "--", "tests") or "").splitlines()
    names += (_git("ls-files", "-o", "--exclude-standard", "--", "tests") or "").splitlines()
    new = {f for f in names if fnmatch.fnmatch(Path(f).name, "test_*.py") and (ROOT / f).is_file()} - set(named)
    return set(named) | new, f"{said} and {len(new)} more that the branch added or changed"


def changes(base: str | None, recorded: dict) -> dict:
    """``{file: (what it was, what it is)}``, each a Python file's units, a hash, or None where there is no such file."""
    now = all_units()
    if base is None:
        return {f: (recorded.get(f), now.get(f)) for f in sorted(set(recorded) | set(now)) if recorded.get(f) != now.get(f)}
    names = set((_git("diff", "--name-only", "--no-renames", base) or "").splitlines())
    names |= set((_git("ls-files", "-o", "--exclude-standard") or "").splitlines())
    out = {}
    for f in sorted(names):
        was = _git("show", f"{base}:{f}")
        if was is not None:
            try:
                was = units(was) if isinstance(now.get(f), dict) or (f.endswith(".py") and f.split("/", 1)[0] in CODE) else "other"
            except SyntaxError:
                was = "other"
        if was != now.get(f):
            out[f] = (was, now.get(f))
    return out


class Record:
    """What a full run recorded, all its parts together."""

    def __init__(self, directory: Path):
        self.tests: list[str] = []
        self.used: dict[str, int] = {}
        self.made: dict[str, set] = {}
        self.code: dict = {}
        self.parts, self.of = set(), 0
        for path in sorted(directory.glob("*.json.gz")):
            with gzip.open(path, "rt") as f:
                got = json.load(f)
            i, _, n = got["part"].partition("/")
            self.parts.add(i)
            self.of, self.code = max(self.of, int(n or 1)), self.code or got["code"]
            at = len(self.tests)
            self.tests += got["tests"]
            for u, bits in got["used"].items():
                self.used[u] = self.used.get(u, 0) | int(bits, 16) << at
            for k, v in got["made"].items():
                self.made.setdefault(k, set()).update(v)
        self.files: dict[str, list] = {}    # file -> what was used of it
        self.at = {t: i for i, t in enumerate(self.tests)}
        self.from_: dict[str, set] = {}     # what making something used -> the things made
        for k, v in self.made.items():
            for u in v:
                self.from_.setdefault(u, set()).add(k)

    @classmethod
    def newest(cls) -> "Record | None":
        runs = sorted((p for p in where().glob("*") if any(p.glob("*.json.gz"))), key=lambda p: p.stat().st_mtime) if where().is_dir() else []
        return cls(runs[-1]) if runs else None

    def users(self, used: str, seen=None) -> int:
        """The tests that used this, themselves or through what was made for them."""
        seen = set() if seen is None else seen
        bits = self.used.get(used, 0)
        if used.startswith("@import ") and used not in seen:   # whoever runs a function of the helper uses what its import did
            seen.add(used)
            bits |= self.of_file(used.partition(" ")[2], seen)
        for k in self.from_.get(used, ()):
            if k == ALWAYS:
                return (1 << len(self.tests)) - 1
            if k not in seen:
                seen.add(k)
                bits |= self.users("@" + k, seen)
        return bits

    def of_file(self, path: str, seen=None) -> int:
        """The tests that used any function of a file."""
        if not self.files:
            for u in {*self.used, *self.from_}:
                self.files.setdefault(u.partition("::")[0], []).append(u)
        bits = 0
        for u in self.files.get(path, ()):
            if "::" in u:
                bits |= self.users(u, set() if seen is None else seen)
        return bits


class Choice:
    """The tests to run for what changed, with why."""

    def __init__(self, record: Record, changed: dict):
        self.record, self.why = record, []    # why: [(what changed, how many tests for it)]
        self.bits, self.everything, self.files = 0, "", set()
        self.says = Says() if any(isinstance(b, dict) for _, b in changed.values()) else None
        for f, (was, now) in changed.items():
            if f.startswith("tests/test_") and f.endswith(".py"):
                self.files.add(f)
            bits = record.users(f)                 # the tests that read the file itself
            if was is None or now is None:
                bits |= record.users(f.rpartition("/")[0] + "/")
            if isinstance(was, dict) and isinstance(now, dict):
                bits |= self._code(f, was, now)
            elif isinstance(was, dict) and now is None:
                bits |= record.of_file(f)
            elif not f.endswith(".py") and not bits:
                bits = self._unread(f)
            if f.endswith(".py") and f.startswith(("nova/", "modules/")):
                bits |= record.users(PROCESS)
            self.bits |= bits
            self.why.append((f, bits.bit_count()))

    def _unread(self, f: str) -> int:
        """A file the record saw no test read: the test files that name it, else every test (none, for words and pictures)."""
        name, bits = f.rpartition("/")[2], 0
        for path in ROOT.glob("tests/*.py"):
            if name in path.read_text():
                rel = path.relative_to(ROOT).as_posix()
                bits |= self._of_test_file(rel) if path.name.startswith("test_") else self.record.of_file(rel)
        if not bits and not name.endswith(QUIET):
            self.everything = self.everything or f
        return bits

    def _of_test_file(self, f: str) -> int:
        return sum(1 << i for i, t in enumerate(self.record.tests) if t.startswith(f + "::"))

    def _code(self, f: str, was: dict, now: dict) -> int:
        record, says, bits = self.record, self.says, 0
        todo, seen = [], set()             # (file, name): what a name stands for is another
        for u in {u for u in {*was, *now} if was.get(u) != now.get(u)}:
            of, _, last = u.rpartition(".")
            if f"{f}::{u}" in GROWS and u in was and u in now:
                bits |= functools.reduce(int.__or__, (record.users(k) for k in says.who(f, last[1:]) if k.startswith("tests/")), 0)
            elif last.startswith("=") and not of and u not in was:   # a new name of a module: before it, nobody could ask the module for it
                name = last[1:]
                for k in says.names.get((f, name), set()) | says.asked(name):
                    bits |= record.users(k)
                    todo += [(f, k.rpartition("=")[2])] if k.startswith(f"{f}::=") else []
            elif "=" in last:
                todo.append((f, last[last.index("=") + 1:]))
            elif last.startswith("!"):     # a statement with no name of its own: whatever it did, it did to this file
                bits |= record.of_file(f)
            elif last.endswith(":") and (more := self._more_bases(f, u[:-1], was.get(u), now.get(u))) is not None:
                bits |= more
            elif last.endswith(":"):       # a class made from others
                todo.append((f, last[:-1]))
                for k in {*was, *now}:
                    if k.startswith(u[:-1] + "."):
                        bits |= record.users(f"{f}::{k}")
            elif u in was:
                bits |= record.users(f"{f}::{u}")
                todo += self._stands_for(f, last)
            else:                          # a new function: run in place of an inherited one, or found by its name
                for k in {*says.asked(last), *(says.alike(of.rpartition(".")[2], last) if of else says.names.get((f, last), ()))}:
                    bits |= record.users(k)
        while todo:
            at = todo.pop()
            if at in seen:
                continue
            seen.add(at)
            for k in says.who(*at):
                path, _, unit = k.partition("::")
                last = unit.rpartition(".")[2]
                if "=" in last:
                    todo.append((path, last[last.index("=") + 1:]))
                elif last.endswith(":"):
                    todo.append((path, last[:-1]))
                else:
                    bits |= record.users(k)
        return bits

    def _more_bases(self, f: str, name: str, was: str | None, now: str | None) -> int | None:
        """The tests for a class that is made from more classes than before: those that use what the new ones bring under a name
        that was somewhere already. None: it changed in another way."""
        (rest, *old), (rest_now, *new) = (was or "- -").split(" "), (now or "").split(" ")
        added = [b for b in new if b not in old]
        if rest != rest_now or [b for b in new if b in old] != old or None in (brought := [self.says.brought(b) for b in added]):
            return None
        record, says, bits = self.record, self.says, 0
        cls = name.rpartition(".")[2]
        for base, (functions, names) in zip(added, brought):
            for k in {*says.who(f, base), *(k for n in functions for k in says.alike(cls, n)), *(k for n in functions | names for k in says.asked(n)),
                      *(k for n in names for k in says.attrs.get(n, ()))}:   # (who says the base's name: isinstance)
                bits |= record.users(k)
        return bits

    def _stands_for(self, f: str, name: str) -> list:
        """The constants worked out with the function ``name`` when its file, or another, is imported."""
        out = []
        for k in self.says.who(f, name):
            path, _, unit = k.partition("::")
            last = unit.rpartition(".")[2]
            if "=" in last and not last.endswith("=!"):
                out.append((path, last[last.index("=") + 1:]))
        return out

    # -------------------------------------------------------------------------------------------------- the choice itself
    def takes(self, nodeid: str) -> bool:
        i = self.record.at.get(nodeid)
        return bool(self.everything) or i is None or bool(self.bits >> i & 1) or nodeid.split("::", 1)[0] in self.files

    def of_files(self, files: dict) -> dict:
        """``{file: how many of its tests run}``, before any file is loaded, of ``files`` (``{file: tests written in it}``)."""
        known: dict[str, list] = {}
        for t in self.record.tests:
            known.setdefault(t.split("::", 1)[0], []).append(t)
        out = {}
        for f, written in files.items():
            tests = known.get(f)
            n = written if tests is None or f in self.files else sum(map(self.takes, tests))
            if n:
                out[f] = n
        return out

    def said(self, ran: int, of: int) -> list[str]:
        out = [f"--changed: {ran} of {of} tests, for what differs from {self.base[:9] if self.base else 'the recorded run'}"]
        if self.everything:
            out.append(f"  every test: none is known to read {self.everything}, and none names it")
        out += [f"  {n:6d}  {f}" for f, n in sorted(self.why, key=lambda w: -w[1])[:12]]
        if self.record.of > len(self.record.parts):
            out.append(f"  the record has only {len(self.record.parts)} of its run's {self.record.of} parts: a test of the others counts as new")
        return out

    base: str | None = None


def choice(ref: str | None) -> Choice:
    record = Record.newest()
    if record is None:
        raise ValueError(f"--changed: no full run has recorded which test uses which code (there is nothing in {where()}). "
                         "Run the whole suite once with --record")
    base = base_of(ref)
    got = Choice(record, changes(base, record.code))
    got.base = base
    return got
