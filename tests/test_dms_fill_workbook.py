"""A workbook's page offers Fill in its fields as a Word document's does: one form field for each ``fill_`` name of a single
cell, labelled by the name in words, and the answers written into the named cells (a table's rows are written in the office
editor, and said so). A cell marked {REQUIRES INPUT} is still to fill, and is filled the same way. Nothing here needs
Collabora: Nova writes a workbook's cells itself. The workbooks are built in the tests (``test_dms_xlsx_fill.book``)."""
import io
import re
import zipfile

import pytest

from conftest import M, item_for, snapshot_onto
from dmstree import build_dms, doc, ref, space
from nova.hub import Invalid
from nova.web.server import App
from test_dms_xlsx_fill import S1, book, cell
from test_work_handoff import as_

MARK = "{REQUIRES INPUT}"


@pytest.fixture
def dms(hub, monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL"):
        monkeypatch.delenv(k, raising=False)
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def lib_of(hub):
    return next(m for m in hub.pack.modules if m.id == "dms").module.lib


def costs(hub, data: bytes | None = None) -> str:
    return ref(doc(hub, "sam", "Costs", space(hub, "Work"), ("Costs.xlsx", data or book())))


def file_of(hub, r: str) -> bytes:
    rec = hub.records.read(*r.split("/", 1))
    return hub.read_file(M(hub, "sam"), r, rec["file"]["blob"])[0]


def test_a_workbooks_form_asks_each_single_cell_name_by_its_title_and_leaves_a_table_to_the_editor(dms):
    lib = lib_of(dms)
    got = lib.templates.read_sheet_fields(book())
    assert [f["tag"] for f in got["fields"]] == ["client", "rate", "start"]
    assert [f["label"] for f in got["form"]] == ["Client", "Rate", "Start"]            # by the name in words, never fill_client
    assert [f["takes"] for f in got["fields"]] == ["text", "number", "date"]
    rate = got["form"][1]
    assert "Inputs!B2" not in rate["help"] and "Inputs!B3" in rate["help"]             # where the cell is
    assert "The sheet says: Rate: The hourly rate in dollars, numbers only." in rate["help"]
    assert "The cell beside it says: Client." in got["form"][0]["help"]
    assert any("Labor" in s and "table" in s and "office editor" in s for s in got["skipped"])
    assert not any(f["tag"] == "labor" for f in got["fields"])
    assert all("fill_" not in f["label"] and "fill_" not in f["help"] for f in got["form"])


def test_a_marked_cell_is_still_to_fill_and_the_form_says_it_needs_input(dms):
    lib = lib_of(dms)
    marked = lib.xlsx_fill.fill(book(), {}, mark=["client"])
    assert MARK in cell(marked, S1, "B2")
    states = {f["key"]: f["state"] for f in lib.package_fields.file_fields(marked, "xlsx")}
    assert states["client"] == "marked"
    form = lib.templates.read_sheet_fields(marked)["form"]
    assert f"Marked {MARK}: it needs your input." in form[0]["help"]


def test_the_page_of_a_workbook_with_cells_to_fill_offers_the_fill_in_and_it_fills_the_named_cells(dms):
    h = dms
    lib = lib_of(h)
    sam = M(h, "sam")
    one = costs(h, lib.xlsx_fill.fill(book(), {}, mark=["client"]))
    page = App(h, dev=True).handle("GET", f"/records/{one}", as_("sam"), b"")[2].decode()
    assert 'name="_workflow" value="dms-document-fill"' in page                # the page offers it, as a Word document's does
    run = h.engine.start(sam, "dms-document-fill", record=one)                 # no Collabora is set up: a workbook needs none
    shown = h.engine.run(run["id"])["ctx"]["fields"]
    assert [x["tag"] for x in shown["fields"]] == ["client", "rate", "start"]
    i = item_for(h, run, "supply")
    h.engine.claim(sam, i)
    h.engine.complete(sam, i, {"client": "Northside Dental (invented)", "rate": "85.5", "start": "2026-12-31"})
    assert h.engine.run(run["id"])["status"] == "completed"
    out = file_of(h, one)
    assert "Northside Dental (invented)" in cell(out, S1, "B2") and MARK not in cell(out, S1, "B2")
    assert re.search(r"<v>85\.5</v>", cell(out, S1, "B3"))                      # a number stays a number
    states = {f["key"]: f["state"] for f in lib.package_fields.file_fields(out, "xlsx")}
    assert states["client"] == states["rate"] == states["start"] == "filled"    # the marked cell counts as filled now
    after = h.records.read(*one.split("/", 1))
    assert after["status"] == "draft" and after["file"]["name"] == "Costs.xlsx"
    assert states["labor"] == "empty" and after["to_fill"] is True              # the table is left to the office editor


def test_a_cell_left_blank_stays_to_fill_and_a_value_of_the_wrong_kind_is_refused_in_words(dms):
    h = dms
    lib = lib_of(h)
    sam = M(h, "sam")
    one = costs(h)
    run = h.engine.start(sam, "dms-document-fill", record=one)
    i = item_for(h, run, "supply")
    h.engine.claim(sam, i)
    with pytest.raises(Invalid) as e:
        h.engine.complete(sam, i, {"client": "Harbour Studio (invented)", "rate": "plenty", "start": ""})
    assert "Rate takes a number, not plenty" in " ".join(map(str, getattr(e.value, "problems", None) or [str(e.value)]))
    assert h.engine.run(run["id"])["status"] == "running"                       # nothing was written
    h.engine.complete(sam, i, {"client": "Harbour Studio (invented)", "rate": "", "start": ""})
    states = {f["key"]: f["state"] for f in lib.package_fields.file_fields(file_of(h, one), "xlsx")}
    assert states["client"] == "filled" and states["rate"] == "empty" and states["start"] == "empty"
    assert h.records.read(*one.split("/", 1))["to_fill"] is True              # two cells are still empty


def test_a_workbook_with_no_single_cell_name_is_refused_in_words_before_it_starts(dms):
    h = dms
    only_table = costs(h, book(names=[("fill_labor", "Labor!$A$5:$C$14")]))
    with pytest.raises(Invalid, match=r"has no fill_ name of a single cell"):
        h.engine.start(M(h, "sam"), "dms-document-fill", record=only_table)
