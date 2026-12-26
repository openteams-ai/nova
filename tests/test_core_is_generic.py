"""Nova's core (``nova/``) and modules (``modules/``) stay generic: nothing about one client is written there, not even in a
comment, docstring, help text, example or changelog line, and a government programme is named only in the module that is
about it (``modules/sbir``). A client's words live only in its overlay (``overlays/``) and that overlay's tests. This reads files
only (no database)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT = {".py", ".json", ".js", ".css", ".html", ".md", ".toml", ".txt"}
FORBIDDEN = {"openteams": (), "sbir": ("modules/sbir/",)}   # a word no file may say, and where it may stand all the same


def _words_in(name: str, line: str) -> list:
    """The words ``line`` of the file ``name`` says and may not."""
    return [w for w, places in FORBIDDEN.items() if w in line.lower() and not name.startswith(places)]


def test_core_and_modules_name_no_client_or_programme():
    hits = []
    for top in ("nova", "modules"):
        for path in sorted((ROOT / top).rglob("*")):
            if not path.is_file() or path.suffix.lower() not in TEXT or "__pycache__" in path.parts:
                continue
            name = path.relative_to(ROOT).as_posix()
            for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if _words_in(name, line):
                    hits.append(f"{name}:{n}: {line.strip()[:120]}")
    assert not hits, "client or programme words in the core or a module (use a neutral example):\n" + "\n".join(hits)


def test_a_programme_is_named_in_its_own_module_only_and_a_client_in_none():
    assert _words_in("modules/sbir/lib/config.py", "What the SBIR work is called") == []
    assert _words_in("modules/dms/lib/pages.py", "the SBIR spaces") == ["sbir"] and _words_in("nova/hub.py", "an sbir batch") == ["sbir"]
    assert _words_in("modules/sbir/module.json", "OpenTeams' own SBIR work") == ["openteams"]
