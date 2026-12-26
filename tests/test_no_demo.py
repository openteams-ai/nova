"""The demo is gone (issue #83), and stays gone: no ``demo`` install path, flag, setting or hook in what Nova ships, and nothing
that says there is one. The core, the modules and the overlays keep no ``demo(hub)``, ``DEMO_REPLACES``, ``--demo`` flag,
``demo=`` argument, ``is_demo``, ``as_of`` or ``back_dated`` (history written with a date of someone's choosing), and an overlay has
no ``scripts/demo.py``. The scripts, the image, the chart, the guides and the skills name no demo either: showing Nova is a
saved organization, loaded (README, "Showing Nova").

Left out: old changelog lines, which say what was removed; ``docs/plans``, which keep what was planned at the time; and an
overlay's invented stand-in numbers (``DEMO-...``), which are not code that runs a demo."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = ("nova", "modules", "overlays")
# what goes with it: how it is started, deployed and explained
AROUND = ("scripts", "deploy", "docs", ".claude/skills", ".github", "Dockerfile", "pixi.toml", "README.md", "AGENTS.md")
TEXT = {".py", ".json", ".sh", ".js", ".md", ".toml", ".yaml", ".yml", ".tpl", ".example", ""}
# what a demo path leaves behind: a flag, a setting, a hook, a method or a script file
PATTERNS = [
    re.compile(r"--demo\b"),
    re.compile(r"\bdemo\s*="),                    # install(..., demo=True), args.demo
    re.compile(r"\bargs\.demo\b"),
    re.compile(r"\bdef\s+demo\s*\("),             # a module's, connector's or overlay's demo(hub)
    re.compile(r"\bDEMO_REPLACES\b"),
    re.compile(r"\bNOVA_DEMO\w*"),                # NOVA_DEMO, NOVA_DEMO_PICKER
    re.compile(r"\b(?:is_demo|run_demo|demo_of|demo_replaces|demo_pick|demo_people|set_demo_\w+)\b"),
    re.compile(r"\bhub\.as_of\b|\bdef\s+as_of\b|\bback_dated\b"),
]
# the word itself, where a person or an agent reads it; what may still be said is that there is none, and that the old
# picker's events stay on the track
WORD = re.compile(r"\b[Dd]emos?\b")
SAID = re.compile(r"\b[Nn]o demo\b|\bdemo\.picked events\b")
WORDS_IN = ("nova", "modules/dms", *AROUND)


def _files(*tops):
    for top in tops:
        at = ROOT / top
        for path in [at] if at.is_file() else sorted(at.rglob("*")):
            parts = path.relative_to(ROOT).parts
            if path.is_file() and path.suffix in TEXT and not {"__pycache__", "vendor", "node_modules"} & set(parts) \
                    and parts[:2] != ("docs", "plans"):
                yield path


def _own_text(path: Path) -> str:
    """The file without its changelog lines (``"changes"`` entries of a module.json or pack.json, and the contract's ``# 1.x:``
    notes), which say what was removed."""
    lines = path.read_text().splitlines()
    return "\n".join(line for line in lines if not re.match(r"\s*(?:\"\d+: |# 1\.\d+: )", line))


def test_every_place_the_guard_reads_is_there():
    """A folder that is moved must not leave the guard reading nothing (``overlays`` may go: an overlay can live elsewhere)."""
    for top in {*SHIPPED, *AROUND, *WORDS_IN} - {"overlays"}:
        assert any(True for _ in _files(top)), top


@pytest.mark.parametrize("top", (*SHIPPED, *AROUND))
def test_no_demo_install_path_flag_setting_or_hook_is_left(top):
    found = [f"{path.relative_to(ROOT)}: {m.group(0)}" for path in _files(top) for pattern in PATTERNS
             for m in pattern.finditer(_own_text(path))]
    assert not found, "the demo is gone, but this still names it:\n" + "\n".join(found)


def test_nothing_a_person_or_an_agent_reads_speaks_of_a_demo():
    found = [f"{path.relative_to(ROOT)}: {line.strip()[:160]}" for path in _files(*WORDS_IN)
             for line in _own_text(path).splitlines() if WORD.search(SAID.sub("", line))]
    assert not found, "Nova has no demo (README, \"Showing Nova\"), but this speaks of one:\n" + "\n".join(found)


def test_no_overlay_has_a_demo_script():
    assert not [str(p.relative_to(ROOT)) for p in (ROOT / "overlays").glob("*/scripts/demo*.py")]
    assert not [str(p.relative_to(ROOT)) for p in (ROOT / "overlays").glob("*/scripts/*_demo.py")]


@pytest.mark.parametrize("command", (["init", "--overlay", "."], ["module", "install", "dms", "--as", "rana"]))
def test_the_cli_has_no_demo_flag(command, capsys):
    """Asked of the parser itself: it refuses the flag before anything is read or written."""
    from nova import cli
    with pytest.raises(SystemExit) as exc:
        cli.main([*command, "--demo"])
    assert exc.value.code == 2 and "unrecognized arguments: --demo" in capsys.readouterr().err
    assert not hasattr(cli, "cmd_demo")
