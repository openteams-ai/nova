"""``nova.blocks`` (#770): an action reads a file's words with their heading levels, by the rules ``nova.text`` has."""
import io
import zipfile

import pytest

from conftest import M
from nova import filetext, sandbox
from test_action_files import copying, filing, run_it, world  # noqa: F401
from test_own_actions import approved, problems

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CODE = """def run(input, nova):
    got = nova.blocks(input['record']['ref'], 'scan')
    return {'output': {'said': 'nothing' if got is None else str([(b['level'], b['text']) for b in got['blocks']] + [got['cut']])}}
"""


def docx(*paragraphs):
    body = "".join(f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>' for style, text in paragraphs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
    return out.getvalue()


def said(hub, ref):
    run, st = run_it(hub, ref)
    assert st["state"] == "done", st
    return run["ctx"]["copy"]["said"]


def test_the_words_come_with_their_heading_levels(world):
    approved(world, copying(code=CODE))
    ref = filing(world, docx(("Heading1", "Plan"), ("Normal", "Lay the floor."), ("Heading2", "Paint")))
    assert said(world, ref) == "[(1, 'Plan'), (0, 'Lay the floor.'), (2, 'Paint'), False]"


def test_a_long_file_is_cut_and_said_to_be(world, monkeypatch):
    approved(world, copying(code=CODE))
    monkeypatch.setattr(filetext, "MAX_TEXT", 10)
    ref = filing(world, docx(("Heading1", "Plan"), ("Normal", "Lay the floor.")))
    assert said(world, ref) == "[(1, 'Plan'), True]"


def test_only_a_field_the_definition_names_is_read(world):
    found = problems(world, copying(code="def run(input, nova):\n    nova.blocks('Filing/x', 'signed')\n    return {}\n"))
    assert any("signed" in p and "not in asks" in p for p in found), found
