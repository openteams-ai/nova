"""The names of document control and of the engine that code outside this repository may rely on (docs/overlays.md, "What an
overlay may rely on"): an overlay's scripts live elsewhere, so nothing here runs them when a name changes. These tests hold each
name to its parameters and to what it does. Everything is invented and every file is built in code."""
import inspect
import io
import re
import types
import zipfile
from pathlib import Path

import pytest

from conftest import M, tree_org
from dmstree import doc, space
from test_dms_required_fields import dlib
from nova import pack as packmod
from nova.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
# The list, as docs/overlays.md gives it: module -> name -> the parameters a caller passes, in order ("*" starts the ones
# passed by name). A name may gain a parameter that has a default; none of these may go, move or be renamed.
SURFACE = {
    "word_write": {"document": "markdown * title note link", "main_xml": "data", "edit": "data change link", "body_xml": "markdown ctx",
                   "text_runs": "text ctx * props link", "esc": "text", "column_widths": "texts weights",
                   "house_table": "ctx header rows widths * mark", "next_control_id": "xml", "fill_place": "data tag markdown link",
                   "put_note": "data lines", "note_text": "data", "insert_after_note": "data markdown link", "DOCX": None, "TEXT_W": None},
    "word_controls": {"scan": "xml", "list_items": "c", "last_value": "c", "choose": "xml c value", "put_block": "xml c content",
                      "Control": None},
    "office_flip": {"open_zip": "data what", "xml_text": "zf name", "rewrite": "data replace remove",
                    "template_to_document": "data ext", "OfficeError": None},
    "package_fields": {"document_file": "hub doc", "file_fields": "data ext", "fill_file": "data ext values mark",
                       "fill_document": "hub actor ref doc values mark run_id * notes rows", "fill_package": "hub actor pkg values mark run_id",
                       "next_to_fill": "hub pkg", "person_left": "hub pkg", "package_documents": "hub pkg",
                       "counted_documents": "hub pkg", "tables_shown": "hub doc shown", "sort_rows": "hub doc tables rows values",
                       "definitions_of_document": "hub doc", "definition_of": "defs key", "check_limits": "raw", "section_words": "data"},
    "left_blank": {"is_blank": "doc", "in_package": "hub pkg", "mark": "engine actor ref reason by run_id",
                   "agent_refusal": "hub ref", "reason_problem": "reason"},
    "field_definitions": {"value_problems": "definition words"},
    "folders": {"released_revision": "hub actor ref", "may_read_record": "hub actor ref rec"},
    "facts": {"title_of": "hub", "released": "hub title", "fill_package": "hub actor package reader run_id"},
    "xlsx_write": {"read_tables": "data"},
    "scores": {"read_package": "hub pkg", "shown_package": "documents room", "sort_answer": "documents passages suggestions", "score_problem": "score",
               "assessment_of": "rec", "open_round": "rec", "next_of": "rec", "agent_fields": "hub ref doc", "fields_at": "document place held",
               "start_round": "hub actor pkg * title criteria checks said by note run_id", "save_answer": "hub actor pkg * score why passages suggestions by cut run_id",
               "close_round": "hub actor pkg * note run_id", "no_score": "hub actor pkg why run_id", "set_done": "hub actor pkg said run_id",
               "change_fields": "hub actor ref values * by source run_id", "place_comments": "hub actor pkg * by run_id", "total": "one", "went_down": "got", "summary_lines": "got", "LEVELS": None, "GAINS": None},
    "templates": {"act_fill_document": "engine run step params actor", "sort_figures": "raw takes shown"},
}


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib


@pytest.mark.parametrize("module", sorted(SURFACE))
def test_each_name_is_there_with_the_parameters_a_caller_passes(lib, module):
    for name, wanted in SURFACE[module].items():
        found = getattr(getattr(lib, module), name, None)
        assert found is not None, f"{module}.{name} is gone"
        if wanted is None:
            continue
        before, _, named = wanted.partition("*")
        params = list(inspect.signature(found).parameters.values())
        by_place = before.split()
        assert [p.name for p in params][:len(by_place)] == by_place, f"{module}.{name}"
        for n in named.split():
            assert any(p.name == n and p.kind is not p.POSITIONAL_ONLY for p in params), f"{module}.{name}({n}=)"
        known = set(by_place) | set(named.split())
        for p in params:
            if p.name not in known:
                assert p.default is not p.empty or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD), f"{module}.{name} now needs {p.name}"


def test_the_guide_names_every_one_of_them(lib):
    text = (ROOT / "docs" / "overlays.md").read_text(encoding="utf-8")
    section = text.split("## What an overlay may rely on", 1)[1].split("\n## ", 1)[0]
    missing = [f"{m}.{n}" for m, names in SURFACE.items() for n in names if f"`{n}`" not in section or f"`{m}`" not in section]
    assert missing == [] and "`skill_of(run, step)`" in section


# ------------------------------------------------------------------------------------------------------------- Word
def plain(lib) -> bytes:
    """A Word file with none of the house styles yet, as one made elsewhere is: what a change uses must be added to it."""
    data = lib.word_write.document("# Tide log\n\nBefore the table.", title="Tide log")
    styles = f'<?xml version="1.0"?><w:styles xmlns:w="{lib.word_write.NS_W}"></w:styles>'
    return lib.office_flip.rewrite(data, {"word/styles.xml": styles.encode()})


def test_main_xml_is_the_body_of_a_word_file_and_refuses_another_in_words(lib):
    ww = lib.word_write
    xml = ww.main_xml(plain(lib))
    assert "<w:body>" in xml and "Before the table." in xml
    with pytest.raises(lib.office_flip.OfficeError, match="not an Office file"):
        ww.main_xml(b"plain words")


def test_edit_writes_what_the_change_returns_and_adds_the_styles_and_links_it_used(lib):
    ww = lib.word_write
    data = plain(lib)

    def change(xml, ctx, note_styles):
        para = "<w:p>" + ww.text_runs("Buoy log", ctx, link="https://example.org/a?b=1&c=2") + "</w:p>"
        return xml.replace("<w:body>", "<w:body>" + para + ww.body_xml("- one buoy", ctx), 1)
    new = ww.edit(data, change)
    z = zipfile.ZipFile(io.BytesIO(new))
    rels, styles = z.read("word/_rels/document.xml.rels").decode(), z.read("word/styles.xml").decode()
    assert "https://example.org/a?b=1&amp;c=2" in rels
    assert 'w:styleId="Hyperlink"' in styles and 'w:styleId="ListParagraph"' in styles and "word/numbering.xml" in z.namelist()
    assert "Buoy log" in ww.main_xml(new) and "one buoy" in ww.main_xml(new)

    def refuse(xml, ctx, note_styles):
        raise lib.office_flip.OfficeError("No such place.")
    with pytest.raises(lib.office_flip.OfficeError, match="No such place"):
        ww.edit(data, refuse)


def test_text_runs_are_the_words_with_a_break_at_each_line_and_a_link_only_to_the_web(lib):
    ww = lib.word_write
    assert ww.text_runs("") == ""
    assert ww.text_runs("a<b\x07\nc", props="<w:b/>") == ('<w:r><w:rPr><w:b/></w:rPr><w:t>a&lt;b</w:t></w:r><w:r><w:br/></w:r>'
                                                          '<w:r><w:rPr><w:b/></w:rPr><w:t>c</w:t></w:r>')
    seen = []

    def change(xml, ctx, note_styles):
        seen.append(ww.text_runs("harbour", ctx, link="mailto:tide@example.org"))
        seen.append(ww.text_runs("harbour", ctx, link="javascript:alert(1)"))
        seen.append(ww.text_runs("", ctx, link="https://example.org"))
        return xml
    ww.edit(plain(lib), change)
    assert seen[0].startswith('<w:hyperlink r:id="') and '<w:rStyle w:val="Hyperlink"/>' in seen[0]
    assert seen[1] == "<w:r><w:t>harbour</w:t></w:r>" and seen[2] == ""
    assert ww.text_runs("harbour", link="https://example.org") == "<w:r><w:t>harbour</w:t></w:r>"   # no ctx, no link
    assert ww.esc('a<"b>\x07') == "a&lt;&quot;b&gt;"


def test_columns_share_the_page_by_weight_else_by_their_words(lib):
    ww = lib.word_write
    texts = [["Buoy", "Note"], ["B1", "a long note about the mooring and its chain"]]
    assert ww.column_widths(texts, [1, 3]) == [ww.TEXT_W // 4, ww.TEXT_W - ww.TEXT_W // 4]
    by_words = ww.column_widths(texts)
    assert sum(by_words) == ww.TEXT_W and by_words[1] > by_words[0]
    assert ww.column_widths(texts, [1]) == by_words and ww.column_widths(texts, [0, 0]) == by_words


def test_a_house_table_is_written_with_its_header_and_cells_as_they_were_given(lib):
    ww = lib.word_write

    def change(xml, ctx, note_styles):
        table = ww.house_table(ctx, [ww.text_runs("Buoy")], [[ww.text_runs("B1")]], [ww.TEXT_W], mark='<w:sz w:val="18"/>')
        return xml.replace("<w:body>", "<w:body>" + table, 1)
    new = ww.edit(plain(lib), change)
    xml = ww.main_xml(new)
    table = re.search(r"<w:tbl>.*</w:tbl>", xml, re.S).group(0)
    rows = re.findall(r"<w:tr>.*?</w:tr>", table, re.S)
    assert len(rows) == 2 and "<w:tblHeader/>" in rows[0] and ">Buoy<" in rows[0] and "w:fill=" in rows[0]
    assert "<w:tblHeader/>" not in rows[1] and '<w:rPr><w:sz w:val="18"/></w:rPr>' in rows[1] and ">B1<" in rows[1]
    assert f'<w:gridCol w:w="{ww.TEXT_W}"/>' in table and xml.index("</w:tbl>") < xml.index('w:val="TableGap"')
    styles = zipfile.ZipFile(io.BytesIO(new)).read("word/styles.xml").decode()
    assert all(f'w:styleId="{s}"' in styles for s in ("HouseTable", "TableText", "TableGap"))


def test_next_control_id_is_past_every_id_the_body_holds(lib):
    ww = lib.word_write
    assert ww.next_control_id("<w:body/>") == 1
    assert ww.next_control_id('<w:id w:val="-9"/><w:id w:val="41"/><w:id w:val="7"/>') == 42


def test_the_last_value_of_a_drop_down_is_the_choice_it_was_last_set_to(lib):
    wc = lib.word_controls

    def control(kept: str) -> str:
        return (f'<w:sdt><w:sdtPr><w:tag w:val="tide"/><w:dropDownList{kept}><w:listItem w:displayText="High" w:value="h&amp;1"/>'
                '</w:dropDownList></w:sdtPr><w:sdtContent><w:r><w:t>High</w:t></w:r></w:sdtContent></w:sdt>')
    assert wc.last_value(wc.scan(control(' w:lastValue="h&amp;1"'))[0]) == "h&1"
    assert wc.last_value(wc.scan(control(""))[0]) is None


def test_sort_figures_gives_those_that_can_go_in_as_they_were_and_the_others_with_why(lib):
    chart = {"kind": "chart", "source": {"type": "bar", "x": ["North"], "series": [{"name": "Hours", "values": [3]}]}}
    good, bad = lib.templates.sort_figures({"tides": chart, "moon": chart, "sun": {"kind": "photo", "source": "x"}},
                                           ["tides", "sun"], ["tides", "moon", "sun"])
    assert good == {"tides": chart} and [t for t, _ in bad] == ["moon", "sun"] and all(why for _, why in bad)


# --------------------------------------------------------------------------------------------- records and the engine
@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def test_a_documents_own_office_file_is_given_with_its_extension(dms):
    h = dms
    lib = dlib(h)
    data = lib.word_write.document("Tide words.")
    d = doc(h, "sam", "Tide log", space(h, "Logs"), ("Tide log.docx", data))
    assert lib.package_fields.document_file(h, d) == (data, "docx")
    pdf = doc(h, "sam", "Tide chart", space(h, "Charts"), ("Tide chart.pdf", b"%PDF-1.4 invented"))
    assert lib.package_fields.document_file(h, pdf) is None
    assert lib.package_fields.document_file(h, {"title": "No file"}) is None


def test_a_record_is_readable_only_when_its_type_and_the_record_are(dms, monkeypatch):
    h = dms
    d = doc(h, "sam", "Tide log", space(h, "Logs"))
    where, may = f"Document/{d['id']}", dlib(h).folders.may_read_record
    assert may(h, M(h, "sam"), where, d)
    monkeypatch.setattr(h, "reachable", lambda records: [])
    assert not may(h, M(h, "sam"), where, d)   # the record itself is out of reach
    monkeypatch.undo()
    monkeypatch.setattr(h, "may_read", lambda actor, rtype: rtype != "Document")
    assert not may(h, M(h, "sam"), where, d)   # its type is


def test_the_skill_of_a_step_is_its_own_or_its_blocks_at_the_runs_version(dms, monkeypatch):
    engine = Engine(dms)
    asked = []
    monkeypatch.setattr(dms, "skill", lambda name, version=None: asked.append((name, version)) or f"{name}@{version}")
    monkeypatch.setattr(engine, "block_of", lambda run, step: types.SimpleNamespace(extends="tide-read"))
    run = {"ctx": {"run": {"skills": {"tide-note": 3, "tide-read": 5}}}}
    assert engine.skill_of(run, types.SimpleNamespace(skill="tide-note", block=None)) == "tide-note@3"
    assert engine.skill_of(run, types.SimpleNamespace(skill=None, block="reader")) == "tide-read@5"
    assert engine.skill_of(None, types.SimpleNamespace(skill="tide-note", block=None)) == "tide-note@None"
    assert engine.skill_of(run, types.SimpleNamespace(skill=None, block=None)) is None
    assert asked == [("tide-note", 3), ("tide-read", 5), ("tide-note", None)]
