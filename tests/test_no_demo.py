"""The demo is gone (issue #83): no ``demo`` install path, flag or hook in the code Nova ships. The core, the modules and the
overlays keep no ``demo(hub)``, ``DEMO_REPLACES``, ``--demo`` flag, ``demo=`` argument, ``is_demo`` or ``as_of``, and an overlay
has no ``scripts/demo.py``. Old changelog lines and the topic stand-in's invented ``DEMO-...`` numbers (kept until SBIR.gov is
read directly) are not code that runs a demo."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = ("nova", "modules", "overlays")
# what a demo path leaves behind in code: a flag, a hook, a method or a script file
PATTERNS = [
    re.compile(r"--demo\b"),
    re.compile(r"\bdemo\s*="),                    # install(..., demo=True), args.demo
    re.compile(r"\bargs\.demo\b"),
    re.compile(r"\bdef\s+demo\s*\("),             # a module's, connector's or overlay's demo(hub)
    re.compile(r"\bDEMO_REPLACES\b"),
    re.compile(r"\b(?:is_demo|run_demo|demo_of|demo_replaces)\b"),
    re.compile(r"\bhub\.as_of\b|\bdef\s+as_of\b"),
]


def _code_files():
    for top in SHIPPED:
        for path in sorted((ROOT / top).rglob("*")):
            if path.is_file() and path.suffix in {".py", ".json"} and "__pycache__" not in path.parts:
                yield path


def _own_text(path: Path) -> str:
    """The file without its changelog lines (``"changes"`` entries of a module.json or pack.json, and the contract's ``# 1.x:``
    notes), which say what was removed."""
    lines = path.read_text().splitlines()
    return "\n".join(line for line in lines if not re.match(r"\s*(?:\"\d+: |# 1\.\d+: )", line))


def test_no_demo_install_path_flag_or_hook_is_left_in_the_code():
    found = [f"{path.relative_to(ROOT)}: {m.group(0)}" for path in _code_files() for pattern in PATTERNS
             for m in pattern.finditer(_own_text(path))]
    assert not found, "the demo is gone, but code still names it:\n" + "\n".join(found)


def test_no_overlay_has_a_demo_script():
    assert not [str(p.relative_to(ROOT)) for p in (ROOT / "overlays").glob("*/scripts/demo*.py")]
    assert not [str(p.relative_to(ROOT)) for p in (ROOT / "overlays").glob("*/scripts/*_demo.py")]


def test_the_cli_has_no_demo_flag():
    from nova import cli
    text = (ROOT / "nova" / "cli.py").read_text()
    assert "--demo" not in text and "args.demo" not in text
    assert not hasattr(cli, "cmd_demo")
