"""Nova's core (``nova/``) and modules (``modules/``) stay generic: nothing about one client is written there, not even in a
comment, docstring, help text, example or changelog line, and a government programme is named only in the module that is
about it (``modules/sbir``). A client's words live only in its overlay (``overlays/``) and that overlay's tests. The office
editor is document control's (``modules/dms/lib``, issue #30): the core names neither it nor its files. This reads files
only (no database)."""
import re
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


# the office editor, its files, its addresses and the server it talks to: names of the document control module, not the core's
EDITOR = re.compile(r"wopi|coedit|coolws|coolpass|office_pages|pptx_blank|filecomments|collabora(?!t)|/cool/|/browser/", re.I)
CONVERTER = "nova/integrations/convert.py"   # turns a file into another format for an agent to read: a service of its own
MAY_NAME = [   # (file, what the line says, why it may)
    (CONVERTER, re.compile("collabora", re.I), "the converter is Collabora's own service, and its settings keep their names"),
    (CONVERTER, re.compile("/cool/convert-to/"), "the address that service answers at"),
    ("nova/hooks.py", re.compile('"NOVA_COLLABORA_CONVERT_URL": "Collabora as the hub reaches it, to read office files for agents'),
     "the converter's setting, listed in the help"),
    ("nova/engine.py", re.compile('"coedit.refused"'), "an action on the signed track: what was written there is never renamed"),
    ("nova/mentions.py", re.compile('"coedit.refused"'), "the same"),
    ("nova/db.py", re.compile(r"in_force past saves save_result conflict words coedit left"),
     "a field of the collection office_drafts, which organizations hold"),
]


def _names_the_editor(name: str, line: str) -> list:
    """The editor's names in ``line`` of the core's file ``name``, but for those ``MAY_NAME`` allows there."""
    for where, says, _ in MAY_NAME:
        if where == name:
            line = says.sub("", line)
    return EDITOR.findall(line)


def _core_lines():
    for path in sorted((ROOT / "nova").rglob("*")):
        if path.is_file() and path.suffix.lower() in TEXT and "__pycache__" not in path.parts:
            for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                yield path.relative_to(ROOT).as_posix(), n, line


def test_the_core_does_not_name_the_office_editor():
    """The core asks whoever edits office files here (``nova/hooks.py``); which module that is, and what it talks to, is not
    its business. A new name goes to the module, or, if the core must hold it, to ``MAY_NAME`` with the reason."""
    assert not [p.name for p in (ROOT / "nova").rglob("*.py") if EDITOR.search(p.name)]
    hits = [f"{name}:{n}: {line.strip()[:120]}" for name, n, line in _core_lines() if _names_the_editor(name, line)]
    assert not hits, "the core names the office editor (it is document control's, modules/dms/lib):\n" + "\n".join(hits)


def test_every_reason_to_name_the_editor_is_still_needed():
    lines = list(_core_lines())
    for where, says, why in MAY_NAME:
        assert why and any(name == where and says.search(line) for name, _, line in lines), (where, says.pattern)


def test_what_the_guard_catches_and_what_it_leaves():
    for line in ("from .integrations import wopi", "self.wopi.commit(ref)", "a Coedit seat", "/cool/browser/x", "Collabora's answer",
                 'env("NOVA_COLLABORA_URL")', "from nova import filecomments", '"coedit.refused"'):
        assert _names_the_editor("nova/hub.py", line), line
    assert _names_the_editor("nova/engine.py", '"coedit.refused"') == [] and _names_the_editor("nova/engine.py", "coedit.step")
    for line in ("a BPMN collaboration", "collaborators", "hub.editor", "the office editor", "office_drafts", "open in the browser"):
        assert not _names_the_editor("nova/hub.py", line), line
