"""The overlay's scripts use no underscore name of Nova or of a module: the overlay is kept outside this repository, where
nothing runs its tests when Nova changes, so it relies only on what is public (docs/overlays.md, "What an overlay may rely
on"). A script may use an underscore name of another of the overlay's own scripts, reached through ``_lb()``."""
import ast
from pathlib import Path

from test_openteams_sbir import firm  # noqa: F401 - firm is a fixture

SCRIPTS = Path(__file__).resolve().parents[1] / "overlays" / "openteams" / "scripts"


def private_uses(sources: dict[str, str]) -> list[str]:
    """``["<file>:<line> <what>"]`` for each underscore name a script takes from anything but the overlay's own scripts.
    ``sources``: script name (``sbir_x``) -> its text."""
    trees = {name: ast.parse(text) for name, text in sources.items()}
    own = {name.removeprefix("sbir_"): {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
           | {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
           for name, tree in trees.items()}

    def sibling(expr) -> str | None:   # "_lb().pages" -> "pages"
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Call) and getattr(expr.value.func, "id", "") == "_lb":
            return expr.attr if expr.attr in own else None
        return None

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


def test_no_script_uses_an_underscore_name_of_nova_or_a_module():
    sources = {p.stem: p.read_text(encoding="utf-8") for p in sorted(SCRIPTS.glob("*.py"))}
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
              "    lib.templates._mine()\n")
    found = private_uses({"sbir_a": script, "sbir_templates": "def _mine():\n    return __name__.__len__()\n"})
    assert sorted(f.split(" ", 1)[1] for f in found) == sorted(["_quiet", "lib._file", "lib.folders._may_read", "engine._skill",
                                                               "getattr(lib, '_body')", "t._missing", "lib.templates._mine"])


def test_everything_its_workflows_name_is_given(firm):
    """Installed on this Nova, the overlay names no action, data provider or guard that nothing gives."""
    assert firm.names_not_given() == []
