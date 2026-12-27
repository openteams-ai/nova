"""The module's code uses no underscore name of Nova or of another module: it relies only on what is public (docs/overlays.md,
"What an overlay may rely on"), so a change inside Nova or document control does not break it unseen. A file may use an
underscore name of another of the module's own files, reached through ``lib`` or ``_lb()``."""
import ast
from pathlib import Path

from test_sbir import firm  # noqa: F401 - firm is a fixture

MODULE = Path(__file__).resolve().parents[1] / "modules" / "sbir"


def private_uses(sources: dict[str, str]) -> list[str]:
    """``["<file>:<line> <what>"]`` for each underscore name a file takes from anything but the module's own files.
    ``sources``: file name (``pages``) -> its text."""
    trees = {name: ast.parse(text) for name, text in sources.items()}
    own = {name: {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
           | {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
           for name, tree in trees.items()}

    def lib_is_theirs(tree) -> set:
        """The nodes in a function where ``lib`` is a name of the function's own (document control's lib, there)."""
        found = set()
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.Lambda)) and (
                    "lib" in {a.arg for a in [*fn.args.args, *fn.args.kwonlyargs]}
                    or any(isinstance(n, ast.Name) and n.id == "lib" and isinstance(n.ctx, ast.Store) for n in ast.walk(fn))):
                found |= {id(n) for n in ast.walk(fn)}
        return found
    theirs = set().union(*map(lib_is_theirs, trees.values()))

    def sibling(expr) -> str | None:   # "_lb().pages" and the module's own "lib.pages" -> "pages"
        if not isinstance(expr, ast.Attribute) or expr.attr not in own:
            return None
        by_call = isinstance(expr.value, ast.Call) and getattr(expr.value.func, "id", "") == "_lb"
        by_name = isinstance(expr.value, ast.Name) and expr.value.id == "lib" and id(expr) not in theirs
        return expr.attr if by_call or by_name else None

    out = []
    for name, tree in trees.items():
        aliases = {}
        for n in ast.walk(tree):
            if not isinstance(n, ast.Assign):
                continue
            for target in n.targets:
                pairs = zip(target.elts, n.value.elts) if isinstance(target, ast.Tuple) and isinstance(n.value, ast.Tuple) else [(target, n.value)]
                aliases.update({t.id: sibling(v) for t, v in pairs if isinstance(t, ast.Name) and sibling(v)})
        for n in ast.walk(tree):
            found = []
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                words = (getattr(n, "module", None) or "").split(".") + [w for a in n.names for w in a.name.split(".")]
                found = [w for w in words if w.startswith("_") and not w.startswith("__")]
            elif isinstance(n, ast.Attribute) and n.attr.startswith("_") and not n.attr.startswith("__"):
                stem = sibling(n.value) or (aliases.get(n.value.id) if isinstance(n.value, ast.Name) else None)
                found = [] if stem and n.attr in own[stem] else [ast.unparse(n)]
            elif (isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("getattr", "setattr") and len(n.args) > 1
                  and isinstance(n.args[1], ast.Constant) and str(n.args[1].value).startswith("_")):
                found = [ast.unparse(n)]
            out += [f"{name}:{n.lineno} {w}" for w in found]
    return sorted(out)


def test_no_file_uses_an_underscore_name_of_nova_or_another_module():
    sources = {p.stem: p.read_text(encoding="utf-8") for p in [MODULE / "pack.py", *sorted((MODULE / "lib").glob("*.py"))]}
    assert len(sources) > 10 and private_uses(sources) == []


def test_the_check_sees_each_way_of_taking_a_private_name():
    script = ("from nova.hub import _quiet\n"
              "def f(lib, engine, hub):\n"
              "    lib._file(hub)\n"
              "    lib.folders._may_read(hub)\n"
              "    engine._skill()\n"
              "    getattr(lib, '_body')\n"
              "    t = _lb().templates\n"
              "    t._missing()\n"
              "    t._mine(), _lb().templates._mine()\n"
              "    lib.templates._mine()\n"
              "def g(hub):\n"
              "    lib.templates._mine(), lib.other._mine()\n")
    found = private_uses({"a": script, "templates": "def _mine():\n    return __name__.__len__()\n"})
    assert sorted(f.split(" ", 1)[1] for f in found) == sorted(["_quiet", "lib._file", "lib.folders._may_read", "engine._skill",
                                                               "getattr(lib, '_body')", "t._missing", "lib.templates._mine", "lib.other._mine"])


def test_everything_its_workflows_name_is_given(firm):
    """Installed on this Nova, the module names no action, data provider or guard that nothing gives."""
    assert firm.names_not_given() == []
