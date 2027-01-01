"""A record's table field written into its Word file as a table with a drop-down of people, and the choices read back
(``sbir.write-table`` and ``sbir.read-assignees``, modules/sbir/lib/tables.py, over the Word
primitives of the dms module). The record and the people are invented and held by a small stand-in for the hub; the files are built in code."""
import importlib.util
import io
import re
import types
import zipfile
from pathlib import Path

import pytest

from nova import hooks, pack as packmod

ROOT = Path(__file__).resolve().parents[1]
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_spec = importlib.util.spec_from_file_location("sbir_tables_under_test", ROOT / "modules" / "sbir" / "lib" / "tables.py")
T = importlib.util.module_from_spec(_spec)   # the file as the module runs it, apart from its other files (it uses none)
_spec.loader.exec_module(T)
ACTIONS = {"sbir.write-table": T.act_write_table, "sbir.read-assignees": T.act_read_table_choices}
DMS = {}   # the dms module's lib, set by the ``lib`` fixture: what the stand-in hub's ``pack`` hands the script


@pytest.fixture(scope="module")
def lib():
    DMS["lib"] = packmod._load_module(ROOT / "modules" / "dms", "dms").lib
    DMS["editor"] = packmod.load_module(str(ROOT / "connectors" / "collabora"))   # what edits the files, asked through the core
    return DMS["lib"]


def xml_of(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")


def template(with_place: bool = True) -> bytes:
    from test_dms_templates import docx, para, sdt_block
    return docx(para("Plan"), *([sdt_block(2, "items", "Items", "The items go here")] if with_place else []), para("Signed"))


PEOPLE = {"ana": ("Ana Ito", "active", "person"), "bo": ("Bo Day", "active", "person"), "cy": ("Cy Eng", "inactive", "person"),
          "dee": ("Dee Fox", "active", "person"), "ed": ("Ed Gum", "active", "person"), "ana2": ("Ana Ito", "active", "person")}
HOLDERS = {"maker": ["ana", "bo", "ana2"]}   # who holds the role "maker"; dee and ed hold nothing, cy is switched off
ROLE_NAMES = {"maker": "Line maker"}   # the role's name, which a refusal says (not its id)


class Stub:
    """Just the parts of the hub the two actions use: one record with a Word file and a table field, some members, roles."""

    def __init__(self, data: bytes | None, rows: list[dict], name: str = "plan.docx"):
        self.files, self.writes = {}, []
        self.rec = {"resourceType": "Plan", "id": "p1", "title": "A plan", "items": rows,
                    "file": self._keep(data, name) if data is not None else None}
        self.pack = types.SimpleNamespace(modules=[types.SimpleNamespace(id="dms", module=types.SimpleNamespace(lib=DMS["lib"]))],
                                          editing=DMS["editor"].editing)
        self.records = types.SimpleNamespace(read=lambda t, i: self.rec if (t, i) == ("Plan", "p1") else None)
        self.db = types.SimpleNamespace(get_file=lambda b: (self.files[b], {}) if b in self.files else None,
                                        __getitem__=None)
        self.db = _Db(self)
        self.spec = {"name": "items", "type": "table", "label": "Items", "columns": [
            {"name": "code", "label": "Code", "type": "string"}, {"name": "title", "label": "Title", "type": "string"},
            {"name": "state", "label": "State", "type": "choice"}, {"name": "ok", "label": "Done", "type": "boolean"},
            {"name": "maker", "label": "Maker", "type": "member"}, {"name": "ref", "label": "Ref", "type": "reference"}]}

    def _keep(self, data, name):
        blob = f"blob{len(self.files)}"
        self.files[blob] = data
        return {"blob": blob, "name": name}

    def add_file(self, actor, rtype, data, name, ctype):
        return self._keep(data, name)

    def update_record(self, actor, ref, data, run_id=None, comment=""):
        self.rec.update(data)
        self.writes.append((ref, sorted(data), comment))
        return self.rec

    def record_type(self, rtype):
        return rtype

    def type_for(self, rt, rec):
        spec = self.spec
        return types.SimpleNamespace(id="Plan", label="Plan", field=lambda n: spec if n == "items" else None)

    def member(self, mid):
        if mid not in PEOPLE:
            raise KeyError(mid)
        name, status, kind = PEOPLE[mid]
        return {"id": mid, "name": name, "status": status, "kind": kind}

    def members(self, kind=None):
        return [self.member(m) for m in PEOPLE]

    def active_holders(self, role, persons_only=False):
        return [m for m in map(self.member, HOLDERS.get(role, [])) if m["status"] == "active"]

    def role(self, rid):
        if rid not in ROLE_NAMES:
            raise KeyError(rid)
        return {"id": rid, "name": ROLE_NAMES[rid]}

    def key_of(self, ref):
        return "PLAN-1" if ref == "Plan/p1" else None

    def pick(self, key: str, who: str, lib_):
        """A person's choice in the Word file: the drop-down of the row ``key`` set to ``who``'s value."""
        data = self.files[self.rec["file"]["blob"]]
        self.rec["file"] = self._keep(T.choose(lib_, data, f"maker:{key}", who), "plan.docx")


class _Db:
    def __init__(self, stub):
        self.stub = stub

    def get_file(self, blob):
        return (self.stub.files[blob], {}) if blob in self.stub.files else None

    def __getitem__(self, name):
        return types.SimpleNamespace(find=lambda *a, **k: [])


ROWS = [{"code": "A-1", "title": "First", "state": "open"}, {"code": "A-2", "title": "Second", "state": "closed", "ok": True},
        {"code": "A-3", "title": "Third"}]
COLUMNS = [{"label": "Code", "field": "code", "link": "url"}, {"label": "Title", "field": "title"}, {"label": "State", "field": "state"},
           {"label": "Done", "field": "ok"}, {"label": "Maker", "field": "maker", "group": "maker", "weight": 12}]
WRITE = {"field": "items", "place": "items", "heading": "Items", "key": "code", "size": 8, "columns": COLUMNS}
READ = {"field": "items", "column": "maker", "group": "maker", "key": "code", "title": "title"}


def run(stub, lib_, action, params):
    run_ = {"id": "r1", "record": "Plan/p1"}
    return ACTIONS[action](types.SimpleNamespace(hub=stub), run_, None, params, {"id": "x"})


def words(data: bytes) -> str:
    return " ".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", xml_of(data)))


# ------------------------------------------------------------------------------------------------ the Word helpers
def test_a_drop_down_is_read_by_the_words_it_shows_and_chosen_by_a_value(lib):
    """dropdowns / choose and fields / choose: an empty choice first, the value of the choice shown."""
    rows = [{"cells": [{"text": "A-1", "tag": "code:A-1"}, {"choose": {"tag": "maker:A-1", "items": [("None", ""), ("Ana", "ana"), ("Bo", "bo")], "value": ""}}]}]
    data = DMS["lib"].tables.put_table(lib, template(), "items", ["Code", "Maker"], rows)
    got = [f for f in T.fields(lib, data) if f["kind"] == "drop-down-list"]
    assert got == [{"tag": "maker:A-1", "kind": "drop-down-list", "words": "None", "items": [("None", ""), ("Ana", "ana"), ("Bo", "bo")], "value": ""}]
    chosen = T.choose(lib, data, "maker:A-1", "bo")
    again = [f for f in T.fields(lib, chosen) if f["kind"] == "drop-down-list"][0]
    assert again["words"] == "Bo" and again["value"] == "bo" and 'w:lastValue="bo"' in xml_of(chosen)
    with pytest.raises(lib.office_flip.OfficeError, match="no choice"):
        T.choose(lib, data, "maker:A-1", "nobody")


def test_two_choices_that_show_the_same_words_are_told_apart_by_the_value_word_keeps(lib):
    wc = lib.word_controls
    xml = ('<w:sdt><w:sdtPr><w:tag w:val="t"/><w:dropDownList w:lastValue="two"><w:listItem w:displayText="Same" w:value="one"/>'
           '<w:listItem w:displayText="Same" w:value="two"/></w:dropDownList></w:sdtPr><w:sdtContent><w:r><w:t>Same</w:t></w:r></w:sdtContent></w:sdt>')
    assert DMS["lib"].tables.dropdowns(wc, xml)[0]["value"] == "two"
    assert DMS["lib"].tables.dropdowns(wc, xml.replace(' w:lastValue="two"', ""))[0]["value"] is None
    assert DMS["lib"].tables.dropdowns(wc, xml.replace("<w:t>Same</w:t>", "<w:t>Other</w:t>"))[0]["value"] is None


def test_a_table_goes_in_the_place_or_at_the_end_under_a_heading_and_the_rest_of_the_file_stays(lib):
    rows = [{"cells": [{"text": "A-1", "link": "https://example.org/a", "tag": "code:A-1"}, {"text": "First\nline two"}]}]
    placed = DMS["lib"].tables.put_table(lib, template(), "items", ["Code", "Title"], rows, heading="Items")
    x = xml_of(placed)
    assert "<w:tbl>" in x and "The items go here" not in x and x.count("<w:tbl>") == 1 and "Items</w:t>" not in x
    assert x.index("Plan") < x.index("<w:tbl>") < x.index("Signed") and 'w:val="items"' in x
    assert "https://example.org/a" in zipfile.ZipFile(io.BytesIO(placed)).read("word/_rels/document.xml.rels").decode()
    ended = DMS["lib"].tables.put_table(lib, template(False), "items", ["Code", "Title"], rows, heading="Items")
    y = xml_of(ended)
    assert y.index("Signed") < y.index("Items</w:t>") < y.index("<w:tbl>") and y.rstrip().endswith("</w:document>")
    plain = xml_of(DMS["lib"].tables.put_table(lib, lib.word_write.document("# T\n\nBody"), "", ["Code", "Title"], rows, heading="Items"))
    assert plain.index("Body") < plain.index("Items</w:t>") < plain.index("<w:tbl>") < plain.rindex("<w:sectPr")   # before the page's own setup
    assert "First" in words(placed) and "line two" in words(placed)


def test_a_cell_is_set_in_the_row_its_field_marks_by_the_column_head_wherever_the_column_is(lib):
    rows = [{"cells": [{"text": "A-1", "tag": "code:A-1"}, {"text": ""}, {"text": ""}]},
            {"cells": [{"text": "A-2", "tag": "code:A-2"}, {"text": ""}, {"text": "kept"}]}]
    data = DMS["lib"].tables.put_table(lib, template(), "items", ["Code", "Title", "Note"], rows)
    made = DMS["lib"].tables.set_row_cells(lib, data, "code:A-2", {"note": "Two\nlines", "TITLE": "Second"})
    x = xml_of(made)
    row = lambda k: re.findall(r"<w:tr[\s>].*?</w:tr>", x, re.S)[k]
    assert "Second" in row(2) and "Two" in row(2) and "Second" not in row(1) and "Two" not in row(1) and "kept" not in row(2)
    with pytest.raises(lib.office_flip.OfficeError, match='no column headed "nope"'):
        DMS["lib"].tables.set_row_cells(lib, data, "code:A-1", {"nope": "x"})
    with pytest.raises(lib.office_flip.OfficeError, match='no row marked "code:Z"'):
        DMS["lib"].tables.set_row_cells(lib, data, "code:Z", {"title": "x"})


# ----------------------------------------------------------------------------------------------- sbir.write-table
def test_a_table_field_is_written_as_a_table_with_a_drop_down_of_the_people_who_hold_the_role(lib):
    h = Stub(template(), [dict(r, url="https://example.org/" + r["code"]) for r in ROWS])
    out = run(h, lib, "sbir.write-table", WRITE)
    assert out["written"] is True and h.writes[-1][1] == ["file"]
    data = h.files[h.rec["file"]["blob"]]
    lists = [f for f in T.fields(lib, data) if f["kind"] == "drop-down-list"]
    assert [f["tag"] for f in lists] == ["maker:A-1", "maker:A-2", "maker:A-3"]
    # shown by name, valued by member id, an empty choice first; two people of one name told apart by their ids
    assert lists[0]["items"] == [("Not assigned", ""), ("Ana Ito (ana)", "ana"), ("Ana Ito (ana2)", "ana2"), ("Bo Day", "bo")]
    assert all(f["words"] == "Not assigned" and f["value"] == "" for f in lists)
    t = words(data)
    assert "Code Title State Done Maker" in t and "Closed" in t and "Yes" in t and "Third" in t   # a choice capitalised, a flag as Yes
    assert [f["tag"] for f in T.fields(lib, data) if f["tag"].startswith("code:")] == ["code:A-1", "code:A-2", "code:A-3"]
    assert h.rec["file"]["name"] == "plan.docx"


def test_a_file_with_no_place_gets_the_table_at_its_end_and_a_record_with_no_file_is_said_not_failed(lib):
    h = Stub(template(False), ROWS)
    assert run(h, lib, "sbir.write-table", WRITE)["written"] is True
    x = xml_of(h.files[h.rec["file"]["blob"]])
    assert x.index("Signed") < x.index("Items</w:t>") < x.index("<w:tbl>")
    none = Stub(None, ROWS)
    out = run(none, lib, "sbir.write-table", WRITE)
    assert out["written"] is False and "no Word file" in out["summary"] and none.writes == []
    empty = Stub(template(), [])
    assert run(empty, lib, "sbir.write-table", WRITE)["written"] is False and empty.writes == []


def test_called_again_it_updates_the_table_in_place_by_row_key_and_never_clears_a_choice(lib):
    h = Stub(template(), ROWS)
    run(h, lib, "sbir.write-table", WRITE)
    h.pick("A-2", "bo", lib)                                      # a person's choice in the Word file
    h.rec["items"] = [{**r} for r in h.rec["items"]]
    h.rec["items"][1].update(state="open", title="Second, renamed")
    h.rec["items"][2].update(maker="ana")                         # a value in the record for a row nobody chose in
    before_tables = xml_of(h.files[h.rec["file"]["blob"]]).count("<w:tbl>")
    out = run(h, lib, "sbir.write-table", WRITE)
    data = h.files[h.rec["file"]["blob"]]
    assert out["written"] is True and "Updated 3 row(s)" in out["summary"] and xml_of(data).count("<w:tbl>") == before_tables == 1
    by = {f["tag"]: f["value"] for f in T.fields(lib, data) if f["kind"] == "drop-down-list"}
    assert by == {"maker:A-1": "", "maker:A-2": "bo", "maker:A-3": "ana"}   # the pick stays over an empty value; a value is chosen
    assert "Second, renamed" in words(data) and "Closed" not in words(data)


def test_only_the_columns_a_call_lists_are_updated_and_make_false_never_makes_a_table(lib):
    h = Stub(template(), ROWS)
    assert run(h, lib, "sbir.write-table", {**WRITE, "make": False})["written"] is False and h.writes == []
    run(h, lib, "sbir.write-table", WRITE)
    h.rec["items"] = [{**r, "title": "CHANGED", "state": "done"} for r in h.rec["items"]]
    run(h, lib, "sbir.write-table", {**WRITE, "columns": [COLUMNS[2]], "make": False})
    t = words(h.files[h.rec["file"]["blob"]])
    assert "Done" in t and "CHANGED" not in t and "First" in t


def test_two_rows_with_the_same_key_are_named_by_the_field_that_tells_them_apart(lib):
    rows = [{"code": "A-1", "title": "One", "grp": "g1"}, {"code": "A-1", "title": "Two", "grp": "g2"}, {"code": "B", "grp": "g1"}]
    assert DMS["lib"].tables.keys_of(rows, "code", "grp") == ["g1/A-1", "g2/A-1", "B"]
    h = Stub(template(), rows)
    run(h, lib, "sbir.write-table", {**WRITE, "key_extra": "grp"})
    tags = [f["tag"] for f in T.fields(lib, h.files[h.rec["file"]["blob"]]) if f["kind"] == "drop-down-list"]
    assert tags == ["maker:g1/A-1", "maker:g2/A-1", "maker:B"]


# ------------------------------------------------------------------------------------- sbir.read-assignees
def test_the_choices_are_read_back_into_the_rows_by_key_and_not_assigned_empties_a_row(lib):
    h = Stub(template(), [{**r} for r in ROWS])
    run(h, lib, "sbir.write-table", WRITE)
    h.pick("A-3", "bo", lib)
    h.pick("A-1", "ana2", lib)
    h.rec["items"][1]["maker"] = "ana"                            # chosen once, then "Not assigned" in the file
    out = run(h, lib, "sbir.read-assignees", READ)
    assert out["chosen"] == ["A-1", "A-3"]
    assert [r.get("maker") for r in h.rec["items"]] == ["ana2", None, "bo"] and h.writes[-1][1] == ["items"]


def test_a_choice_that_is_wrong_is_refused_in_words_naming_the_row_and_nothing_is_written(lib, monkeypatch):
    h = Stub(template(), [{**r} for r in ROWS])
    monkeypatch.setitem(PEOPLE, "cy", ("Cy Eng", "active", "person"))                    # all of them could be chosen when it was written
    monkeypatch.setitem(HOLDERS, "maker", ["ana", "bo", "ana2", "dee", "cy", "ed"])
    run(h, lib, "sbir.write-table", WRITE)
    monkeypatch.setitem(PEOPLE, "cy", ("Cy Eng", "inactive", "person"))                  # since then: one is switched off,
    monkeypatch.setitem(HOLDERS, "maker", ["ana", "bo", "ana2", "cy"])                   # two hold the role no longer
    wrote = len(h.writes)

    def refused(params=READ):
        with pytest.raises(ValueError) as e:
            run(h, lib, "sbir.read-assignees", params)
        assert len(h.writes) == wrote
        return str(e.value)
    assert refused({**READ, "none": "Nobody is chosen yet.", "refusal": "Not done."}) == "Not done. Nobody is chosen yet."
    h.pick("A-2", "dee", lib)       # holds nothing
    assert refused({**READ, "refusal": "Not done."}) == ("Not done. Dee Fox (Maker for A-2, Second) is not in the Line maker group: choose "
                                                          "someone who is. Correct the choices in the Word document, then try again.")
    h.pick("A-2", "cy", lib)        # switched off (a choice made while they were active)
    assert "Cy Eng (Maker for A-2, Second) is not an active person of the organization" in refused()
    h.pick("A-2", "bo", lib)
    h.pick("A-1", "ed", lib)        # held nothing too: both are named
    assert "Ed Gum (Maker for A-1, First) is not in the Line maker group" in refused()
    h.pick("A-1", "ana", lib)
    assert run(h, lib, "sbir.read-assignees", READ)["chosen"] == ["A-1", "A-2"]


def test_a_column_and_a_call_may_still_say_role_as_the_older_name_of_group(lib, monkeypatch):
    older_columns = [{k: v for k, v in c.items() if k != "group"} | ({"role": c["group"]} if "group" in c else {}) for c in COLUMNS]
    older_read = {k: v for k, v in READ.items() if k != "group"} | {"role": READ["group"]}
    h = Stub(template(), [{**r} for r in ROWS])
    monkeypatch.setitem(HOLDERS, "maker", ["ana", "bo", "ana2", "dee"])
    run(h, lib, "sbir.write-table", {**WRITE, "columns": older_columns})
    monkeypatch.setitem(HOLDERS, "maker", ["ana", "bo", "ana2"])   # since then dee is in the group no longer
    h.pick("A-1", "ana", lib)
    h.pick("A-2", "dee", lib)
    with pytest.raises(ValueError) as e:
        run(h, lib, "sbir.read-assignees", older_read)
    assert "Dee Fox (Maker for A-2, Second) is not in the Line maker group" in str(e.value)
    h.pick("A-2", "bo", lib)
    assert run(h, lib, "sbir.read-assignees", older_read)["chosen"] == ["A-1", "A-2"]


def test_a_file_with_no_drop_downs_or_a_drop_down_of_no_row_is_refused_in_the_workflow_s_words(lib):
    plain = Stub(template(), ROWS)
    run(plain, lib, "sbir.write-table", {**WRITE, "columns": COLUMNS[:4]})
    with pytest.raises(ValueError, match="made before the table"):
        run(plain, lib, "sbir.read-assignees", {**READ, "missing": "The file was made before the table."})
    with pytest.raises(ValueError, match="has no drop-down lists for Maker"):
        run(plain, lib, "sbir.read-assignees", READ)
    h = Stub(template(), ROWS)
    run(h, lib, "sbir.write-table", WRITE)
    h.rec["items"] = h.rec["items"][:2]                           # a row gone from the record: its drop-down is nobody's
    with pytest.raises(ValueError, match="for A-3, which is not a row of the table"):
        run(h, lib, "sbir.read-assignees", READ)
    gone = Stub(None, ROWS)
    with pytest.raises(ValueError, match="no Word file"):
        run(gone, lib, "sbir.read-assignees", READ)


# ------------------------------------------------------------------------------------------- where the actions are
def test_the_table_actions_are_the_module_s_and_document_control_writes_only_its_own_record(lib):
    """The sbir module registers both and declares their parameters (a table field and, to read, the row field of the drop-downs, are
    required). Document control has the writing alone (``dms.write-table``), which names no record: it writes the run's own."""
    from nova import web_access
    mod = packmod._load_module(ROOT / "modules" / "dms", "dms")
    assert [a for a in [*mod.ACTIONS, *mod.ACTION_PARAMS] if "table" in a] == ["dms.write-table"] * 2
    assert "record" not in {p["name"] for p in mod.ACTION_PARAMS["dms.write-table"]}
    module = (ROOT / "modules" / "sbir" / "pack.py").read_bytes()
    declared, built = web_access.read_action_params({"pack.py": module})
    assert not built
    need = lambda action: {p["name"] for p in declared[action] if p.get("required")}   # noqa: E731
    assert need("sbir.write-table") == {"field", "columns"}
    assert need("sbir.read-assignees") == {"field", "column", "key"}
    for action in ACTIONS:
        assert f'"{action}": _act("tables"' in module.decode()


# ------------------------------------------------------------------------------------- the file as people have it now
def test_the_current_file_is_the_copy_open_in_the_editor_until_it_is_a_version(lib):
    """``current_file``: what has been written in the office editor and not saved yet, else the record's file."""
    h = Stub(template(), [])
    saved = h.files[h.rec["file"]["blob"]]
    assert T.current_file(h, "Plan/p1", h.rec, "file") == saved
    working = h._keep(b"being written", "plan.docx")["blob"]
    asked = []

    class Drafts:
        def find(self, query):
            asked.append(query)
            return [{"working": None}, {"working": working}]
    h.db.__class__ = type("WithDrafts", (_Db,), {"__getitem__": lambda self, name: Drafts()})
    assert T.current_file(h, "Plan/p1", h.rec, "file") == b"being written"
    assert asked == [{"ref": "Plan/p1", "field": "file", "base": h.rec["file"]["blob"]}]   # only a copy of this version
    assert T.current_file(h, "Plan/p1", {"file": None}, "file") is None


def test_a_reference_in_a_cell_is_said_by_its_key_else_its_id(lib):
    h = Stub(None, [])
    said = lambda v: T.shown(h, {"type": "reference"}, v)
    assert said({"reference": "Plan/p1"}) == "PLAN-1" and said("Plan/p2") == "p2" and said("in words") == "in words"


def test_a_row_with_two_drop_downs_or_one_that_cannot_be_read_is_refused_and_named(lib):
    h = Stub(template(), [{**r} for r in ROWS[:2]])
    cell = lambda code, value: {"choose": {"tag": f"maker:{code}", "items": [("Not assigned", ""), ("Bo Day", "bo")], "value": value}}
    rows = [{"cells": [{"text": "A-1"}, cell("A-1", "")]}, {"cells": [{"text": "A-1 again"}, cell("A-1", "bo")]},
            {"cells": [{"text": "A-2"}, cell("A-2", "bo")]}]
    data = DMS["lib"].tables.put_table(lib, template(), "items", ["Code", "Maker"], rows)
    broken = xml_of(data)
    head, _, tail = broken.rpartition('w:tag w:val="maker:A-2"')     # A-2's words are no longer one of its choices
    tail = re.sub(r' w:lastValue="bo"', "", tail, count=1).replace(">Bo Day</w:t>", ">Someone</w:t>", 1)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            raw = src.read(info)
            dst.writestr(info, (head + 'w:tag w:val="maker:A-2"' + tail).encode() if info.filename == "word/document.xml" else raw)
    h.rec["file"] = h._keep(out.getvalue(), "plan.docx")
    with pytest.raises(ValueError) as e:
        run(h, lib, "sbir.read-assignees", READ)
    assert "A-1 has two drop-downs for Maker in the Word document: keep one." in str(e.value)
    assert "The Maker choice for A-2, Second cannot be read: choose again from the list." in str(e.value)
    assert h.writes == []


def test_what_people_are_writing_is_saved_as_the_last_of_them_before_the_workflow_writes(lib, monkeypatch):
    """``hooks.save_open``, which the table's write and read come to first: each open copy with words of its own is committed as its last editor, while they are active; one
    that cannot be saved is left for the editor, and the write goes on."""
    from nova.hub import HubError
    saved = []

    class Editor:
        def __init__(self, hub, app):
            pass

        def commit(self, member, sess, reason):
            if sess["working"] == "w3":
                raise HubError("cannot be saved here")
            saved.append((member["id"], sess["working"], reason))

    monkeypatch.setattr(DMS["editor"].module.lib.wopi, "Wopi", Editor)
    h = Stub(template(), [])
    sessions = [{"working": "w1", "editors": ["ana", "bo"]}, {"working": "w2", "joined": ["cy"]},   # cy is switched off
                {"working": "w3", "editors": ["ana"]}, {"working": "w4"}, {"working": "w5", "joined": ["dee"]}]
    h.db.__class__ = type("WithDrafts", (_Db,), {"__getitem__": lambda self, name: types.SimpleNamespace(find=lambda q: sessions)})
    hooks.save_open(h, "Plan/p1")
    assert saved == [("bo", "w1", "before the workflow's write"), ("dee", "w5", "before the workflow's write")]
