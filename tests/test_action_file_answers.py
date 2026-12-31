"""What an action is told of a file beside its words and its tables (#770): the cells a workbook names (``nova.cells``), how many pages it
comes to (``nova.pages``) and its fields to fill in (``nova.fields``), each only of a file it may be given."""
import io
import zipfile

import pytest

from conftest import M
from nova import actions, asks, filetext, hooks, sandbox
from nova import workflows as wfmod
from test_action_files import copying, world  # noqa: F401  (the fixture)
from test_filetext_office import sheet, workbook
from test_office_comments import _docx

CELLS = sheet('<row r="2"><c r="B2"><v>125.5</v></c><c r="C2" t="inlineStr"><is><t>to be agreed</t></is></c></row>')
NAMES = (f'<definedNames><definedName name="total">Costs!$B$2</definedName><definedName name="note">Costs!$C$2</definedName>'
         '<definedName name="blank">Costs!$D$9</definedName><definedName name="two">Costs!$B$2:$C$2</definedName>'
         '<definedName name="gone">Elsewhere!$A$1</definedName></definedNames>')


def named() -> bytes:
    data = workbook([("Costs", "rId1", "")], {"rId1": ("worksheets/sheet1.xml", CELLS)})
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as was, zipfile.ZipFile(out, "w") as now:
        for n in was.namelist():
            part = was.read(n)
            now.writestr(n, part.replace(b"</sheets>", b"</sheets>" + NAMES.encode()) if n == "xl/workbook.xml" else part)
    return out.getvalue()


def test_a_workbooks_named_cells():
    got = filetext.named_cells(named())
    assert (got["total"]["kind"], got["total"]["value"], got["total"]["cell"]) == ("number", "125.5", "B2")
    assert (got["note"]["kind"], got["note"]["value"]) == ("text", "to be agreed")
    assert got["blank"]["kind"] == "empty"
    assert got["two"] == {"problem": "names more than one cell"} and got["gone"] == {"problem": "names no cell of the workbook"}
    assert filetext.named_cells(b"not a workbook") is None


def asking(hub, who, data=None, name="costs.xlsx"):
    """A filing with a file, and what an action asks of it when ``who`` is looking."""
    scan = hub.add_file(M(hub, "liam"), "Filing", data or named(), name)
    ref = "Filing/" + hub.create_record(M(hub, "liam"), "Filing", {"title": "A", "scan": scan})["id"]
    block = actions.OwnBlock(actions.parse(copying()), 1)
    block.follows = hub.reach(None).follows(ref)
    step = wfmod.Step(id="copy", title="Copy", kind="automation", action="own.copy", reads=["Filing"])
    ask = asks.Asks(hub, block, step, ref, M(hub, who), None)
    return ref, lambda what, field="scan": ask(what, {"ref": ref, "field": field})


def test_the_pages_are_what_the_editor_counts_and_none_where_there_is_none_to_ask(world, monkeypatch):
    seen = []
    monkeypatch.setattr(hooks, "editing", lambda pack: {"pages": lambda data, name: seen.append(name) or 4})
    _, ask = asking(world, "liam")
    assert ask("pages") == 4 and ask("pages") == 4 and seen == ["costs.xlsx"]
    monkeypatch.setattr(hooks, "editing", lambda pack: {})
    _, ask = asking(world, "liam")
    assert ask("pages") is None


def test_the_comments_left_in_a_file_and_who_answers_each_field(world, monkeypatch):
    _, ask = asking(world, "liam", _docx(("Check the rate", [])), "rates.docx")
    assert [(c["text"], c["resolved"], c["reply"]) for c in ask("comments")] == [("Check the rate", False, False)]
    _, ask = asking(world, "liam", b"plain words", "notes.txt")
    assert ask("comments") is None
    monkeypatch.setattr(hooks, "fields_of", lambda hub, data, ext: [{"key": "a", "title": "A", "state": "empty"},
                                                                     {"key": "b", "title": "B", "state": "empty"}])
    monkeypatch.setattr(hooks, "answered_by", lambda hub, ref, keys: {"a": "person"})
    _, ask = asking(world, "liam")
    assert [f["by"] for f in ask("fields")] == ["person", ""]


@pytest.mark.parametrize("what", ["cells", "pages", "fields", "comments"])
def test_nothing_is_told_of_a_file_whoever_is_looking_may_not_be_given(world, monkeypatch, what):
    monkeypatch.setattr(hooks, "editing", lambda pack: {"pages": lambda data, name: 4})
    monkeypatch.setattr(hooks, "fields_of", lambda hub, data, ext: [{"key": "a", "title": "A", "state": "empty"}])
    of = (_docx(("Check", [])), "rates.docx") if what == "comments" else ()
    _, ask = asking(world, "liam", *of)
    assert ask(what) is not None
    real = asks.Asks._read   # the record as somebody who may not read the field is shown it
    monkeypatch.setattr(asks.Asks, "_read", lambda self, member, rt, rid: {k: v for k, v in real(self, member, rt, rid).items() if k != "scan"})
    _, ask = asking(world, "liam", *of)
    assert ask(what) is None


def test_every_thing_an_action_may_ask_is_there_for_its_code():
    """``nova/sandbox.py`` writes out what ``nova`` holds beside ``nova/asks.py``'s list of what is answered: one left out of the first is
    never reached, however well the second answers it."""
    calls = list(asks.CALLS)
    held = ", ".join(f"{name!r}: nova.{name} is not None" for name in calls)
    got = sandbox.run_code("def run(input, nova):\n    return {'output': {" + held + "}}\n", {}, answer=lambda what, given: None)
    assert got["output"]["output"] == {name: True for name in calls}
