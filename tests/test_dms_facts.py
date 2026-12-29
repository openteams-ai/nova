"""Facts a package's fields are filled from when it is made (dms 67, ``modules/dms/lib/facts.py``): the organization names a
facts workbook (a released Document, by title), each of its sheets is a table, and a field whose definition's Source reads
``<Sheet> / <Row>`` is filled from that row as the package is made. The reader of a workbook's tables is
``lib/xlsx_write.read_tables``. Everything is invented and every workbook is built in code."""
import io
import re
import zipfile
from pathlib import Path

import pytest

from conftest import M, tree_org
from dmstree import MIME, decide, doc, read, ref, release, space, template
from test_dms_required_fields import DEF_HEAD, dlib, docs_of, file_of, word_field
from test_dms_templates import document_xml, docx, dotx, para, sdt
from test_dms_xlsx_fill import S1, book, cell, part
from nova import pack as packmod
from nova.hub import Invalid  # noqa: F401 - Invalid: the refusals the module's own tests name

ROOT = Path(__file__).resolve().parents[1]
TITLE = "Company facts (invented)"
PROFILE = [["Registration number", "REG-0042 (invented)", "2026-11-01", ""], ["Legal name", "", "2026-11-01", "to confirm"],
           ["Founded", "1999", "2026-11-01", ""]]
PROFILE_HEAD = ["Field", "Value", "Last verified", "Notes"]
COMPLIANCE = [["Insurance", "Yes", "certificate on file"], ["Export licence", "No", "not held"]]
CONTACTS = [["Lead contact", "ignore this note", "Sam Doe (invented)"]]


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def tabs_book(lib, tabs: list[tuple[str, list[str], list[list]]]) -> bytes:
    """A workbook of several sheets, each made by the repo's writer (``xlsx_write.workbook``) and put side by side: ``tabs`` is
    ``(sheet name, headers, rows)`` for each."""
    parts = [lib.xlsx_write.workbook([{"header": h} for h in heads], rows, sheet=name) for name, heads, rows in tabs]
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(parts[0])) as first, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in first.namelist():
            raw = first.read(name).decode()
            if name == "xl/workbook.xml":
                more = "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, _, _) in enumerate(tabs[1:], start=2))
                raw = raw.replace("</sheets>", more + "</sheets>")
            elif name == "xl/_rels/workbook.xml.rels":
                more = "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                               f'worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(2, len(tabs) + 1))
                raw = raw.replace("</Relationships>", more + "</Relationships>")
            elif name == "[Content_Types].xml":
                more = "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-'
                               'officedocument.spreadsheetml.worksheet+xml"/>' % i for i in range(2, len(tabs) + 1))
                raw = raw.replace("</Types>", more + "</Types>")
            zf.writestr(name, raw)
        for i, part in enumerate(parts[1:], start=2):
            with zipfile.ZipFile(io.BytesIO(part)) as z:
                zf.writestr(f"xl/worksheets/sheet{i}.xml", z.read("xl/worksheets/sheet1.xml"))
    return out.getvalue()


def facts_book(lib, profile=None) -> bytes:
    return tabs_book(lib, [("Company Profile", PROFILE_HEAD, PROFILE if profile is None else profile),
                           ("Compliance", ["Item", "Status", "Detail"], COMPLIANCE),
                           ("Contacts", ["Field", "Notes", "Value"], CONTACTS)])


def facts_doc(h, lib, data: bytes | None = None, title: str = TITLE, name_it: bool = True) -> str:
    """The facts workbook as a released Document of the organization; the setting names it unless ``name_it`` is False."""
    d = ref(doc(h, "sam", title, space(h, "Facts"), ("Company facts.xlsx", data or facts_book(lib)), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert read(h, d)["status"] == "released"
    if name_it:
        name(h, title)
    return d


def name(h, title) -> None:
    local = h.db.get_setting("organization_local", {}) or {}
    h.db.set_setting("organization_local", {**local, "dms": {"facts_workbook": title}} if title else {k: v for k, v in local.items() if k != "dms"})


def revise_to(h, d: str, data: bytes, release_it: bool = True) -> None:
    """Revise the workbook Document (back to a draft) with another file, and release it again."""
    sam = M(h, "sam")
    h.update_record(sam, d, {"status": "draft", "revision_reason": "Facts changed"})
    h.update_record(sam, d, {"file": h.add_file(sam, "Document", data, "Company facts.xlsx", MIME["xlsx"])})
    if release_it:
        h.update_record(sam, d, {"status": "review"})
        decide(h, d, "approve", "amara", workflow="dms-document")


ROWS = [  # tag, title, what, example, kind, limit, choices, required, by, source
    ["reg_number", "Registration number", "The registration number.", None, "short text", None, None, "yes", "agent", "Company Profile / Registration number"],
    ["insured", "Insured", "Whether the company is insured.", None, "short text", None, None, "yes", "agent", "compliance / INSURANCE"],
    ["lead", "Lead contact", "The lead.", None, "short text", None, None, "yes", "agent", "Contacts / Lead contact"],
    ["legal_name", "Legal name", "The name.", None, "short text", None, None, "yes", "agent", "Company Profile / Legal name"],
    ["head_office", "Head office", "Where.", None, "short text", None, None, "yes", "agent", "Company Profile / Head office"],
    ["theme", "Theme", "The theme.", None, "short text", None, None, "yes", "agent", "the brief / company documents"],
    ["client", "Client", "The client.", None, "short text", None, None, "yes", "agent", "Company Profile / Registration number"],
]


def pack_template(h, rows=None, title: str = "Registration pack") -> str:
    """A released template: a Word template with six fields, and a workbook template with one (client), whose definitions
    workbook is ``rows`` under the usual header."""
    t = template(h, "sam", title, space(h, "Templates"))
    sam = M(h, "sam")
    defs = dlib(h).xlsx_write.workbook([{"header": c} for c in DEF_HEAD], ROWS if rows is None else rows)
    h.update_record(sam, ref(t), {"field_definitions": h.add_file(sam, "Template", defs, "definitions.xlsx", MIME["xlsx"])})
    named = (("reg_number", "Registration number"), ("insured", "Insured"), ("lead", "Lead contact"), ("legal_name", "Legal name"),
             ("head_office", "Head office"), ("theme", "Theme"), ("founded", "Founded"))
    doc(h, "sam", "Registration form", t, ("Form.dotx", dotx(*[para(f"{a}: ", sdt(i, x, a)) for i, (x, a) in enumerate(named, start=1)])))
    doc(h, "sam", "Costs", t, ("Costs.xltx", book([("fill_client", "Inputs!$B$2")], template=True)))
    release(h, ref(t))
    return ref(t)


def make(h, tpl: str, title: str = "Acme registration (invented)", who: str = "sam") -> dict:
    run = {"id": f"run-{title}", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": tpl, "started_by": who}
    params = {"template": tpl, "where": ref(space(h, f"Work {title}")), "keeper": who, "title": title}
    return dlib(h).folders.act_use_template(h.engine, run, None, params, h.engine.automation_actor(run))


def states(h, pkg: str, title: str) -> dict:
    r, d = docs_of(h, pkg)[title]
    return {f["key"]: f["state"] for f in dlib(h).package_fields.document_fields(h, d)}


def history(h, r: str) -> str:
    return " ".join(str(e.get("data")) for e in h.db.events.find({"subject": r}))


# ------------------------------------------------------------------------------------------------ a field filled from its row
def test_a_field_is_filled_from_the_row_its_definition_names_and_the_history_names_the_workbook_and_its_revision(dms, lib):
    h = dms
    d = facts_doc(h, lib)
    out = make(h, pack_template(h))
    pkg = out["package"]
    form, cost = docs_of(h, pkg)["Registration form"], docs_of(h, pkg)["Costs"]
    xml = document_xml(file_of(h, form[0]))
    assert "REG-0042 (invented)" in word_field(xml, "reg_number") and "showingPlcHdr" not in word_field(xml, "reg_number")
    assert "Yes" in word_field(xml, "insured")                                  # the sheet and the row are read in any case and spacing
    assert "Sam Doe (invented)" in word_field(xml, "lead") and "ignore this note" not in word_field(xml, "lead")   # the column headed Value
    assert "REG-0042 (invented)" in part(file_of(h, cost[0]), "xl/sharedStrings.xml") + cell(file_of(h, cost[0]), S1, "B2")
    assert states(h, pkg, "Costs") == {"client": "filled"} and out["facts"] == 4
    key = h.key_of(d)
    assert f"Filled by Nova from {key} revision 1: Registration number, Insured, Lead contact." in history(h, form[0])
    assert f"Filled 4 field(s) from {key} revision 1." in out["summary"]
    assert dlib(h).package_fields.still_filled(h, form[0], read(h, form[0])) == {
        k: {"from": f"{key} revision 1", "by": "Nova"} for k in ("reg_number", "insured", "lead")}


def test_a_row_that_is_absent_and_a_value_that_is_empty_are_left_for_a_person_and_so_is_a_source_that_is_words(dms, lib):
    h = dms
    facts_doc(h, lib)
    out = make(h, pack_template(h))
    got = states(h, out["package"], "Registration form")
    assert got["legal_name"] == "guidance" and got["head_office"] == "guidance" and got["theme"] == "guidance"   # the row is empty, absent, words
    assert got["reg_number"] == "filled"
    assert "legal_name" not in history(h, docs_of(h, out["package"])["Registration form"][0])


def test_two_rows_of_one_key_with_different_values_are_left_and_a_value_the_definition_refuses_is_left(dms, lib):
    h = dms
    twice = [["Registration number", "REG-1", "", ""], ["registration  NUMBER", "REG-2", "", ""], ["Legal name", "Acme", "", ""],
             ["Founded", "not a year", "", ""], ["Head office", "", "", ""], ["Head office", "1 Dock Road (invented)", "", ""]]
    facts_doc(h, lib, facts_book(lib, twice))
    rows = [ROWS[0], ROWS[3], ROWS[4], ["founded", "Founded", "The year.", None, "number", "1000 to 3000", None, "yes", "agent", "Company Profile / Founded"]]
    out = make(h, pack_template(h, rows))
    got = states(h, out["package"], "Registration form")
    assert got["reg_number"] == "guidance"                    # REG-1 and REG-2: either could be wrong
    assert got["legal_name"] == "filled" and got["head_office"] == "filled"   # an empty row beside the one that holds the value
    assert got["founded"] == "guidance"                       # "not a year" is no number from 1000 to 3000
    xml = document_xml(file_of(h, docs_of(h, out["package"])["Registration form"][0]))
    assert "1 Dock Road (invented)" in word_field(xml, "head_office")
    assert out["facts"] == 2


def test_one_row_of_the_second_column_is_the_value_when_no_column_is_headed_value(dms, lib):
    h = dms
    facts_doc(h, lib)
    out = make(h, pack_template(h))
    assert "Yes" in word_field(document_xml(file_of(h, docs_of(h, out["package"])["Registration form"][0])), "insured")


# ------------------------------------------------------------------------------------------------ revisions of the workbook
def test_a_workbook_a_template_holds_is_never_read_for_the_company_s_facts(dms, lib):
    """A template's documents are released one by one (dms 100), and one of them may carry the facts workbook's title: it is a form."""
    h = dms
    holder = template(h, "sam", "A new company's file", space(h, "Forms"))
    doc(h, "sam", TITLE, holder, ("Company facts.xlsx", facts_book(lib)))
    release(h, ref(holder))
    assert dlib(h).facts.released(h, TITLE) is None
    d = facts_doc(h, lib)
    assert dlib(h).facts.released(h, TITLE)["ref"] == d


def test_a_workbook_revised_after_a_package_was_made_reaches_the_next_package_and_never_the_first(dms, lib):
    h = dms
    d = facts_doc(h, lib)
    tpl = pack_template(h)
    first = make(h, tpl, "First registration")["package"]
    revise_to(h, d, facts_book(lib, [["Registration number", "REG-0099 (invented)", "", ""]]), release_it=False)
    draft = make(h, tpl, "Second registration")["package"]       # the revision is a draft: it is not in force yet
    revise_to(h, d, facts_book(lib, [["Registration number", "REG-0099 (invented)", "", ""]]), release_it=False)
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert read(h, d)["revision"] == 2
    third = make(h, tpl, "Third registration")
    xml = lambda pkg: document_xml(file_of(h, docs_of(h, pkg)["Registration form"][0]))   # noqa: E731
    assert "REG-0042" in word_field(xml(first), "reg_number") and "REG-0099" not in word_field(xml(first), "reg_number")
    assert "REG-0042" in word_field(xml(draft), "reg_number")
    assert "REG-0099 (invented)" in word_field(xml(third["package"]), "reg_number")
    key = h.key_of(d)
    assert f"from {key} revision 2" in history(h, docs_of(h, third["package"])["Registration form"][0])
    assert f"from {key} revision 1" in history(h, docs_of(h, first)["Registration form"][0])
    assert "REG-0042" in word_field(xml(first), "reg_number")      # still, once the third was made


# ------------------------------------------------------------------------------------------------ nothing filled
def test_without_the_setting_or_a_released_workbook_nothing_is_filled(dms, lib):
    h = dms
    d = facts_doc(h, lib, name_it=False)                          # a released workbook, and the organization names none
    tpl = pack_template(h)
    out = make(h, tpl, "Not named")
    assert out["facts"] == 0 and "from" not in out["summary"].split("made from")[-1] and states(h, out["package"], "Registration form")["reg_number"] == "guidance"
    name(h, "No such workbook")                                   # one named that nobody keeps
    assert make(h, tpl, "Not kept")["facts"] == 0
    name(h, "Draft facts (invented)")                             # one that was never released
    draft = ref(doc(h, "sam", "Draft facts (invented)", space(h, "Facts"), ("Facts.xlsx", facts_book(lib)), keeper="sam"))
    assert make(h, tpl, "Never released")["facts"] == 0 and read(h, draft)["status"] == "draft"
    name(h, TITLE)
    assert make(h, tpl, "Named at last")["facts"] == 4 and read(h, d)["status"] == "released"


def test_a_template_with_no_fact_in_any_source_is_made_as_before(dms, lib):
    h = dms
    facts_doc(h, lib)
    rows = [[*r[:9], "the brief"] for r in ROWS]
    out = make(h, pack_template(h, rows))
    assert out["facts"] == 0 and out["summary"].count("Filled") == 0
    assert make(h, pack_template(h, [], "Bare pack"), "No definitions")["facts"] == 0


def test_a_workbook_that_cannot_be_read_is_said_in_words_and_the_package_is_still_made(dms, lib):
    h = dms
    facts_doc(h, lib, b"this is not a workbook")
    out = make(h, pack_template(h))
    assert out["facts"] == 0 and out["package"] and "could not be read, so no field was filled from it" in out["summary"]
    assert states(h, out["package"], "Registration form")["reg_number"] == "guidance"


def test_a_workbook_the_person_making_the_package_may_not_read_is_not_used(dms, lib, monkeypatch):
    h = dms
    facts_doc(h, lib)
    tpl = pack_template(h)
    monkeypatch.setattr(dlib(h).folders, "may_read_record", lambda hub, actor, r, rec: not r.startswith("Document/") or not rec.get("title") == TITLE)
    assert make(h, tpl, "Not allowed")["facts"] == 0


def test_the_setting_is_declared_by_document_control_and_read_from_the_organization(dms):
    h = dms
    group = h.declared_groups()["dms"]
    assert [f["name"] for f in group["fields"]] == ["facts_workbook"] and group["fields"][0]["kind"] == "text"
    f = dlib(h).facts
    assert f.title_of(h) == ""
    name(h, "  Company   facts  ")
    assert f.title_of(h) == "Company facts"
    assert "dms" in h.organization_editable()


# ------------------------------------------------------------------------------------------------ naming a fact, finding it
@pytest.mark.parametrize("source, want", [
    ("Company Profile / UEI", ("Company Profile", "UEI")), ("  company   profile/  head   office ", ("company profile", "head office")),
    ("Tab / A / B", ("Tab", "A / B")), ("the topic", None), ("company documents", None), ("/ UEI", None), ("Tab /", None),
    ("", None), (None, None)])
def test_a_source_names_a_fact_as_a_sheet_and_a_row_and_any_other_words_stay_words(dms, source, want):
    assert dlib(dms).facts.named_by(source) == want


def test_the_value_column_is_the_first_headed_value_else_the_second(dms):
    f = dlib(dms).facts
    assert f.value_column(["Field", "Notes", "Value"]) == "Value" and f.value_column(["Field", "value ", "Value"]) == "value "
    assert f.value_column(["Field", "Status", "Detail"]) == "Status" and f.value_column(["Field"]) is None and f.value_column([]) is None
    tables = [{"sheet": "Alpha", "headers": ["Field", "Notes", "Value"], "rows": [{"Field": "Row One", "Notes": "n", "Value": "v1"}]},
              {"sheet": "Beta", "headers": ["Item"], "rows": [{"Item": "Row One"}]}]
    assert f.lookup(tables, " alpha ", "row   one") == "v1" and f.lookup(tables, "Alpha", "Row Two") == ""
    assert f.lookup(tables, "Gamma", "Row One") == "" and f.lookup(tables, "Beta", "Row One") == ""      # no sheet; no value column


# ------------------------------------------------------------------------------------------------ reading a workbook as tables
def test_every_sheet_is_a_table_its_header_row_names_the_columns_and_each_row_is_a_record(lib):
    got = lib.xlsx_write.read_tables(facts_book(lib, PROFILE + [["", "", "", ""], ["Phone", "555-0100 (invented)", "", ""]]))
    assert [t["sheet"] for t in got] == ["Company Profile", "Compliance", "Contacts"]
    profile = got[0]
    assert profile["headers"] == PROFILE_HEAD
    assert profile["rows"][0] == {"Field": "Registration number", "Value": "REG-0042 (invented)", "Last verified": "2026-11-01", "Notes": ""}
    assert [r["Field"] for r in profile["rows"]] == ["Registration number", "Legal name", "Founded", "Phone"]   # an empty row is skipped
    assert profile["rows"][2]["Value"] == "1999"                                                              # a text, as typed
    assert got[1]["rows"][1] == {"Item": "Export licence", "Status": "No", "Detail": "not held"}
    assert got[2]["headers"] == ["Field", "Notes", "Value"]


def test_a_sheet_with_only_a_header_row_has_no_records_and_a_sheet_with_nothing_has_no_headers(lib):
    got = lib.xlsx_write.read_tables(tabs_book(lib, [("Only headers", ["Field", "Value"], []), ("Rows", ["Field", "Value"], [["a", "1"]])]))
    assert got[0] == {"sheet": "Only headers", "headers": ["Field", "Value"], "rows": []}
    assert got[1]["rows"] == [{"Field": "a", "Value": "1"}]


def test_a_repeated_header_is_read_once_and_a_number_in_a_date_s_format_is_the_date(lib):
    data = tabs_book(lib, [("Dates", ["Field", "Value", "Other"], [["Renewal", 46053, "second"]])])
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for n in zin.namelist():
            raw = zin.read(n).decode()
            if n == "xl/styles.xml":
                raw = raw.replace('<cellXfs count="4">', '<cellXfs count="5">').replace(
                    "</cellXfs>", '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>')
            if n == "xl/worksheets/sheet1.xml":
                raw = re.sub(r'(<c r="B2") s="\d"', r'\1 s="4"', raw).replace(">Other<", ">field<")   # the writer refuses a repeated header
            zout.writestr(n, raw)
    got = lib.xlsx_write.read_tables(out.getvalue())[0]
    assert got["headers"] == ["Field", "Value"] and got["rows"] == [{"Field": "Renewal", "Value": "2026-01-31"}]
    assert lib.xlsx_write.read_tables(data)[0]["rows"] == [{"Field": "Renewal", "Value": "46053", "Other": "second"}]   # no date format: the digits


@pytest.mark.parametrize("limits, why", [
    ({"rows": 3}, "Big has more than 3 rows under its headers"), ({"columns": 2}, "Big has more than 2 columns"),
    ({"sheets": 1}, "has 2 sheets, and at most 1"), ({"cells": 10}, "more than 10 cells")])
def test_a_workbook_past_its_bounds_is_refused_in_words_and_never_read_in_part(lib, limits, why):
    rows = [[f"r{i}", f"v{i}", "x"] for i in range(5)]
    data = tabs_book(lib, [("Big", ["Field", "Value", "Notes"], rows), ("Small", ["Field", "Value"], [["a", "1"]])])
    with pytest.raises(ValueError) as e:
        lib.xlsx_write.read_tables(data, **{"sheets": 40, "rows": 100, "columns": 60, "cells": 1000, **limits})
    assert why in str(e.value)
    assert len(lib.xlsx_write.read_tables(data, sheets=2, rows=5, columns=3, cells=100)) == 2    # the same workbook, at its bounds


def test_a_file_that_is_no_workbook_is_refused_in_words(lib):
    with pytest.raises(ValueError):
        lib.xlsx_write.read_tables(b"not a workbook")
