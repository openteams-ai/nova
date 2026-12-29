"""Figures in text fields (dms 81): dms.fill-template and dms.fill-document take ``figures`` ({tag: {kind, source, caption?}}), draw
each source (lib/figures.py, its checks unchanged) and put it just after the rich-text field with that tag, with a numbered
caption; the field itself is not touched. The source stays in the file, in a custom XML part, never on the record. A refused figure refuses the whole fill
and writes nothing. Invented data, on the neutral test organization; no Collabora is set up for the drawing (the SVG alone goes in)
and the fake one only fills text. The last tests use the real test Collabora, its converter and its editor."""
import io
import json
import pathlib
import re
import shutil
import time
import xml.etree.ElementTree as ET
import zipfile

import pytest

import coedit_host as H
from conftest import M
from dmslib import coedit as ce, collabora as cool, filecomments, opened
from nova import pack as packmod
from nova.live import Live
from test_coedit_blank import MARK, _sdt, fill as fill_live, person_saves, saved_bytes, staged, type_over
from test_dms_templates import W, dms, docx, document_xml, fake, para, release as release_template, sdt, tree  # noqa: F401 - fixtures

ROOT = pathlib.Path(__file__).resolve().parents[1]
SQUARE = '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60"><rect width="120" height="60" fill="#369"/><text x="4" y="30">{}</text></svg>'
GANTT = {"type": "gantt", "title": "{}", "tasks": [{"name": "Design", "start": 1, "end": 3}, {"name": "Build", "start": 3, "end": 6}]}


def rich(i: int, tag: str, shown: str = "Describe it", guidance: bool = True) -> str:
    """A rich-text field on lines of its own, as Word writes it."""
    mark = "<w:showingPlcHdr/>" if guidance else ""
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{tag.title()}"/><w:tag w:val="{tag}"/><w:id w:val="{i}"/>{mark}</w:sdtPr>'
            f"<w:sdtContent><w:p><w:r><w:t>{shown}</w:t></w:r></w:p></w:sdtContent></w:sdt>")


def lib(hub):
    return next(m for m in hub.pack.modules if m.id == "dms").module.lib


def alone(i: int, tag: str, shown: str = "Describe it", guidance: bool = True) -> str:
    """A rich-text field inside a paragraph, as a template made to survive the office editor has it."""
    got = sdt(i, tag, tag.title(), "rich", shown)
    return got if guidance else got.replace("<w:showingPlcHdr/>", "")


def listed(*parts: str) -> str:
    """A paragraph of a numbered list, in the list's style."""
    return ('<w:p><w:pPr><w:pStyle w:val="ListBullet"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
            + "".join(p if p.startswith("<") else f"<w:r><w:t>{p}</w:t></w:r>" for p in parts) + "</w:p>")


def table(grid: list, *rows: str) -> str:
    cols = "".join(f'<w:gridCol w:w="{w}"/>' for w in grid)
    return f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tblGrid>{cols}</w:tblGrid>{"".join(rows)}</w:tbl>'


def cell(inner: str, width: int | None = None, span: int = 1) -> str:
    props = (f'<w:tcW w:w="{width}" w:type="dxa"/>' if width else "") + (f'<w:gridSpan w:val="{span}"/>' if span > 1 else "")
    return f"<w:tc><w:tcPr>{props}</w:tcPr>{inner}</w:tc>"


def row(*cells: str, props: str = "") -> str:
    return f"<w:tr>{props}{''.join(cells)}</w:tr>"


def brief() -> bytes:
    """Fields that can take a figure: ``approach`` (alone in a paragraph), ``step`` (in a list), ``risks`` (in a table of
    one cell) and ``schedule`` (a block). Ones that cannot: ``theme`` (words beside it), ``cost`` (a narrow column) and
    ``owner`` (plain text)."""
    return docx(para("Theme: ", alone(1, "theme")), para(alone(2, "approach")), para("Between."), rich(3, "schedule"),
                para(sdt(4, "owner", "Owner")), listed(alone(5, "step")), listed("The next item."),
                table([9360], row(cell(para(alone(6, "risks")), 9360))),
                table([2800, 6560], row(cell(para(alone(7, "cost")), 2800), cell(para("Words."), 6560))), para("The end."))


def draft(hub, data: bytes | None = None) -> str:
    from dmstree import doc, space
    made = doc(hub, "sam", "Project brief (invented)", space(hub, "Work"), ("Brief.docx", data or brief()))
    return f"Document/{made['id']}"


def fill(hub, ref: str, **params):
    run = {"id": "r", "record": ref, "workflow_id": "w", "version": 1, "title": "t"}
    return lib(hub).templates.act_fill_document(hub.engine, run, None, params, hub.engine.automation_actor(run))


def rec(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/", 1))


def data_of(hub, ref: str) -> bytes:
    return hub.read_file(M(hub, "sam"), ref, rec(hub, ref)["file"]["blob"])[0]


def xml_of(data: bytes) -> str:
    return document_xml(data)


def control(hub, data: bytes, tag: str):
    xml = xml_of(data)
    return xml, next(c for c in lib(hub).word_controls.scan(xml) if c.tag == tag)


def field(hub, data: bytes, tag: str) -> str:
    """The whole field ``tag``, as it is written in the file."""
    xml, c = control(hub, data, tag)
    return xml[c.start:c.end]


def inside(hub, data: bytes, tag: str) -> str:
    xml, c = control(hub, data, tag)
    return xml[c.inner[0]:c.inner[1]]


def words(xml: str) -> str:
    return "".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", xml))


def figure_under(hub, data: bytes, tag: str) -> tuple[str, str]:
    """``(the picture's paragraph, the caption's paragraph)`` right after the field ``tag``."""
    xml, c = control(hub, data, tag)
    at = c.end if c.block else xml.index("</w:p>", c.end) + len("</w:p>")
    got = re.match(r"(<w:p>(?:(?!</w:p>).)*?<w:drawing>(?:(?!</w:p>).)*</w:p>)(<w:p>(?:(?!</w:p>).)*?SEQ Figure(?:(?!</w:p>).)*</w:p>)",
                   xml[at:], re.S)
    assert got, f"no figure right after {tag!r}: {xml[at:at + 200]}"
    return got.group(1), got.group(2)


def caption(hub, data: bytes, tag: str) -> str:
    return words(figure_under(hub, data, tag)[1])


def svgs(data: bytes) -> list[str]:
    z = zipfile.ZipFile(io.BytesIO(data))
    return [z.read(n).decode() for n in z.namelist() if n.startswith("word/media/") and n.endswith(".svg")]


def sources(hub, data: bytes) -> dict:
    return {e["tag"]: e for e in lib(hub).word_figures.sources(data)}


def svg_fig(words_, caption=""):
    return {"kind": "svg", "source": SQUARE.format(words_), **({"caption": caption} if caption else {})}


def svg_and_png() -> dict:
    """What ``figures.draw`` answers for a square, the PNG drawn by the real Collabora."""
    got = packmod._load_module(ROOT / "modules" / "dms", "dms").lib.figures.draw("svg", SQUARE.format("live"))
    assert got["png"]
    return {"svg": got["svg"], "png": got["png"]}


def svg_drawn(tag: str, caption: str = "") -> dict:
    """A figure as ``word_figures.place`` takes one: drawn, with no PNG."""
    return {"tag": tag, "kind": "svg", "source": "s", "caption": caption, "svg": SQUARE.format("x").encode(), "png": None}


def test_a_figure_goes_after_its_field_with_a_numbered_caption_and_the_field_is_not_touched(tree, fake):
    """Undo: put the figure inside the field, or write the number as plain words, and this fails."""
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, values={"approach": "We move in two waves.", "schedule": "Six months.", "step": "First.", "risks": "Few."})
    before = data_of(hub, ref)
    got = fill(hub, ref, figures={"schedule": {"kind": "chart", "source": GANTT | {"title": "Schedule one"}, "caption": "Work plan"},
                                  "approach": svg_fig("plan-one", "The data flow"), "risks": svg_fig("risk", "Risks"),
                                  "step": svg_fig("step")})
    assert "drew figures schedule, approach, risks, step" in got["summary"]
    data = data_of(hub, ref)
    for tag in ("approach", "schedule", "step", "risks"):
        assert field(hub, data, tag) == field(hub, before, tag), tag
    # numbered in the order they stand in the document
    assert [caption(hub, data, t) for t in ("approach", "schedule", "step", "risks")] == [
        "Figure 1. The data flow", "Figure 2. Work plan", "Figure 3.", "Figure 4. Risks"]
    assert any("plan-one" in x for x in svgs(data)) and any("Schedule one" in x for x in svgs(data))
    ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))


def test_the_figure_and_its_caption_are_centred_and_stay_together_and_the_number_is_a_field(tree, fake):
    """Undo: copy the field's paragraph style (a list's would number them), leave the sequence out, or set the caption in the
    text's size, and this fails."""
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, figures={"step": svg_fig("x", "The route")})
    picture, said = figure_under(hub, data_of(hub, ref), "step")
    for paragraph in (picture, said):
        assert '<w:jc w:val="center"/>' in paragraph and "<w:numPr" not in paragraph and "<w:pStyle" not in paragraph
    assert "<w:keepNext/>" in picture                                   # on one page with its caption
    assert '<w:spacing w:before="0" w:after="160"/>' in said            # a little room under it
    assert re.search(r"<w:instrText[^>]*> SEQ Figure \\\* ARABIC </w:instrText>", said) and "fldSimple" not in said
    runs = re.findall(r"<w:r>(.*?)</w:r>", said, re.S)
    said_in = {words(r): r for r in runs if words(r)}
    assert list(said_in) == ["Figure ", "1", ".", " The route"]
    assert all("<w:b/>" in said_in[w] for w in ("Figure ", "1", ".")) and "<w:b/>" not in said_in[" The route"]
    assert all('<w:sz w:val="20"/>' in r for r in runs)                 # no styles: text of 10 points, and the caption the same
    cx, cy = map(int, re.search(r'<wp:extent cx="(\d+)" cy="(\d+)"', picture).groups())
    assert cx == (12240 - 2880) * 635 and cy == round(cx / 2)           # the page's text width, in the figure's shape


SIZED = [("its own run", '<w:r><w:rPr><w:sz w:val="30"/></w:rPr><w:t>Words.</w:t></w:r>', "", "", 30),
         ("its paragraph's style", "<w:r><w:t>Words.</w:t></w:r>", '<w:pPr><w:pStyle w:val="Body"/></w:pPr>',
          '<w:style w:type="paragraph" w:styleId="Body"><w:basedOn w:val="Base"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Base"><w:rPr><w:rFonts w:ascii="Carlito"/><w:sz w:val="22"/></w:rPr></w:style>', 22),
         ("the default style", "<w:r><w:t>Words.</w:t></w:r>", "",
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:rPr><w:sz w:val="24"/></w:rPr></w:style>', 24),
         ("the document's defaults", "<w:r><w:t>Words.</w:t></w:r>", "",
          '<w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="26"/></w:rPr></w:rPrDefault></w:docDefaults>', 26)]


@pytest.mark.parametrize("why,run,ppr,styles,half", SIZED, ids=[c[0] for c in SIZED])
def test_a_caption_is_as_large_as_the_text_of_its_field(tree, why, run, ppr, styles, half):
    """Undo: write it a point smaller, and a document whose text is at the smallest size its package allows is over the limit
    with its first figure."""
    hub = tree
    held = (f'<w:p>{ppr}<w:sdt><w:sdtPr><w:tag w:val="approach"/></w:sdtPr><w:sdtContent>{run}</w:sdtContent></w:sdt></w:p>')
    data = docx(held, extra={"word/styles.xml": f'<w:styles {W}>{styles}</w:styles>'} if styles else None)
    out = lib(hub).word_figures.place(data, [svg_drawn("approach")])
    said = figure_under(hub, out, "approach")[1]
    assert set(re.findall(r'<w:sz w:val="(\d+)"/>', said)) == {str(half)}
    assert ('w:ascii="Carlito"' in said) == ("Carlito" in styles)
    assert lib(hub).package_fields._format_of(out, {"size": half / 2}, "The document") == []


def test_the_source_is_kept_in_the_file_and_not_on_the_record(tree, fake):
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, figures={"approach": {"kind": "svg", "source": SQUARE.format("a &amp; b"), "caption": 'The "flow" <1>'}})
    data = data_of(hub, ref)
    e = sources(hub, data)["approach"]
    assert e["kind"] == "svg" and e["source"] == SQUARE.format("a &amp; b") and e["caption"] == 'The "flow" <1>'
    assert re.search(rf'<wp:docPr id="{e["id"]}" name="{e["name"]}"', xml_of(data))
    z = zipfile.ZipFile(io.BytesIO(data))
    for n in z.namelist():
        if n.endswith((".xml", ".rels")):
            ET.fromstring(z.read(n))
    assert "customXml/item_nova_figures.xml" in z.read("word/_rels/document.xml.rels").decode()
    assert "/customXml/itemProps_nova_figures.xml" in z.read("[Content_Types].xml").decode()
    assert "figures" not in rec(hub, ref)


def test_a_field_with_a_figure_and_no_words_stays_blank_and_counts_as_unfilled(tree, fake):
    hub = tree
    fake()
    ref = draft(hub)
    before = data_of(hub, ref)
    fill(hub, ref, figures={"approach": svg_fig("alone", "The route")})
    data = data_of(hub, ref)
    pf = lib(hub).package_fields
    assert field(hub, data, "approach") == field(hub, before, "approach")          # its guidance stays
    assert {f["key"]: f["state"] for f in pf.file_fields(data, "docx")}["approach"] == "guidance"
    assert "approach" in lib(hub).templates.fields_left(data) and caption(hub, data, "approach") == "Figure 1. The route"


def test_a_dot_figure_is_drawn_by_graphviz(tree, fake):
    if not shutil.which("dot"):
        import os
        if os.environ.get("CI"):
            pytest.fail("Graphviz's dot is missing on CI", pytrace=False)
        pytest.skip("Graphviz's dot is not installed here")
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, figures={"approach": {"kind": "dot", "source": 'digraph { rankdir=LR; sensor -> "edge box" -> archive }'}})
    (svg,) = svgs(data_of(hub, ref))
    assert "edge box" in svg and "<script" not in svg


def test_a_figure_filled_into_a_new_document_from_a_template_keeps_its_source_in_its_file(dms, fake):
    hub = dms
    fake()
    tpl = release_template(hub, "Brief template (invented)", brief())
    run = {"id": "r", "record": tpl, "workflow_id": "w", "version": 1, "title": "t"}
    got = lib(hub).templates.act_fill(hub.engine, run, None, {"template": tpl, "title": "Depot brief (invented)", "keeper": "sam",
                                                             "values": {"theme": "Depot", "approach": "By road.", "schedule": "", "owner": "",
                                                                        "step": "", "risks": "", "cost": ""},
                                                             "figures": json.dumps({"approach": svg_fig("From template")})},
                                      hub.engine.automation_actor(run))
    assert "drew figure approach" in got["summary"]
    data = data_of(hub, got["reference"])
    assert words(inside(hub, data, "approach")) == "By road." and caption(hub, data, "approach") == "Figure 1."
    assert "From template" in sources(hub, data)["approach"]["source"]
    assert "figures" not in rec(hub, got["reference"])


REFUSED = [
    ("an unknown kind", {"approach": {"kind": "photo", "source": "x"}}, "Figure approach: A figure's kind must be one of dot, chart, svg"),
    ("a tag the document does not have", {"nowhere": svg_fig("x")}, "Figure nowhere: the document has no field tagged 'nowhere'"),
    ("a field with words beside it", {"theme": svg_fig("x")}, "Figure theme: the field tagged 'theme' is a rich-text field inside a line of words"),
    ("a plain-text field", {"owner": svg_fig("x")}, "Figure owner: the field tagged 'owner' is a plain-text control"),
    ("a field in a narrow column", {"cost": svg_fig("x")}, "Figure cost: the field tagged 'cost' is in a column too narrow"),
    ("an SVG that declares an entity", {"approach": {"kind": "svg", "source": '<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>'}}, "Figure approach:"),
    ("an SVG over the size limit", {"approach": svg_fig("x" * 2_100_000)}, "Figure approach:"),
    ("a DOT that reads a file", {"approach": {"kind": "dot", "source": 'digraph { a [image="/etc/hostname"] }'}}, "Figure approach:"),
    ("a chart that cannot be drawn", {"schedule": {"kind": "chart", "source": {"type": "gantt", "tasks": []}}}, "Figure schedule: A Gantt chart needs"),
    ("a figure that is not an object", {"approach": "digraph {}"}, "Figure approach: give {kind, source, caption}"),
]


@pytest.mark.parametrize("why,figures,said", REFUSED, ids=[r[0] for r in REFUSED])
def test_a_refused_figure_refuses_the_whole_fill_in_words_and_writes_nothing(tree, fake, why, figures, said):
    hub = tree
    fake()
    ref = draft(hub)
    before = rec(hub, ref)
    good = {"schedule": {"kind": "chart", "source": GANTT | {"title": "Good one"}}} if "schedule" not in figures else {}
    with pytest.raises(ValueError) as e:
        fill(hub, ref, values={"theme": "Depot"}, figures={**good, **figures})
    assert said in str(e.value)
    assert rec(hub, ref)["file"]["blob"] == before["file"]["blob"]     # the good figure beside it was not written either


def test_figures_that_are_not_a_json_object_are_refused_in_words(tree, fake):
    hub = tree
    fake()
    ref = draft(hub)
    with pytest.raises(ValueError, match="The figures are a JSON object keyed by each text field's tag"):
        fill(hub, ref, figures="not json at all")
    with pytest.raises(ValueError, match="not a list"):
        fill(hub, ref, figures="[1]")


def held(tag: str = "approach", words_: str = "Words.") -> str:
    return alone(1, tag, words_, guidance=False)


BOXED = ("<w:p><w:r><w:pict><v:shape xmlns:v=\"urn:schemas-microsoft-com:vml\"><v:textbox><w:txbxContent>{}</w:txbxContent>"
         "</v:textbox></v:shape></w:pict></w:r></w:p>")
LETTER = '<w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
TAKES = [
    ("alone in a paragraph", para(held()), 9360),
    ("with a comment's and a bookmark's marks beside it",
     para('<w:bookmarkStart w:id="4" w:name="a"/><w:commentRangeStart w:id="0"/>', held(), '<w:commentRangeEnd w:id="0"/>',
          '<w:r><w:rPr/><w:commentReference w:id="0"/></w:r><w:bookmarkEnd w:id="4"/><w:proofErr w:type="spellEnd"/><w:r/>'), 9360),
    ("in a list", listed(held()), 9360),
    ("a block", rich(1, "approach"), 9360),
    ("a cell as wide as the page", table([9360], row(cell(para(held()), 9360))), 9144),
    ("a cell of 80 in a hundred", table([7704, 1656], row(cell(para(held()), 7704), cell(para("x"), 1656))), 7488),
    ("merged cells", table([4680, 4680], row(cell(para(held()), span=2))), 9144),
    ("a cell that says no width, by its column", table([9000], row(cell(para(held())))), 8784),
    ("a cell of a table inside a wide cell", table([9360], row(cell(table([9000], row(cell(para(held()), 9000))) + "<w:p/>", 9360))), 8784),
    ("a cell widened with tracking on",
     table([9360], row(cell(para(held()), 9360))).replace("</w:tcPr>", '<w:tcPrChange w:id="9"><w:tcPr><w:tcW w:w="500" w:type="dxa"/></w:tcPr></w:tcPrChange></w:tcPr>'), 9144),
]
REFUSES = [
    ("words beside it", para("Name: ", held()), "inside a line of words"),
    ("a tab beside it", para("<w:r><w:tab/></w:r>", held()), "inside a line of words"),
    ("a picture beside it", para("<w:r><w:drawing/></w:r>", held()), "inside a line of words"),
    ("a field inside it", para('<w:sdt><w:sdtPr><w:tag w:val="approach"/></w:sdtPr><w:sdtContent>' + held("in") + "</w:sdtContent></w:sdt>"), "holds other fields"),
    ("a text box", BOXED.format(para(held())), "in a text box"),
    ("a narrow column", table([7000, 2360], row(cell(para(held()), 7000), cell(para("x"), 2360))), "too narrow"),
    ("merged cells that are still narrow", table([2000, 2000, 5360], row(cell(para(held()), span=2), cell(para("x")))), "too narrow"),
    ("a cell of unknown width", table([], row(cell(para(held())))), "does not say"),
    ("a row of a fixed height", table([9360], row(cell(para(held()), 9360), props='<w:trPr><w:trHeight w:val="400" w:hRule="exact"/></w:trPr>')),
     "a fixed height"),
    ("the last paragraph of a section", f"<w:p><w:pPr><w:sectPr>{LETTER}</w:sectPr></w:pPr>{held()}</w:p>", "last paragraph of a section"),
    ("a section of two columns", para(held()) + f'<w:p><w:pPr><w:sectPr>{LETTER}<w:cols w:num="2" w:space="720"/></w:sectPr></w:pPr></w:p>', "too narrow"),
]


def room_of(hub, body: str) -> int:
    """The width (twips) a figure of the field ``approach`` of ``body`` would have."""
    xml = xml_of(docx(body))
    c = next(c for c in lib(hub).word_controls.scan(xml) if c.tag == "approach")
    return lib(hub).word_figures.room(xml, c)[1] // 635


@pytest.mark.parametrize("why,body,width", TAKES, ids=[c[0] for c in TAKES])
def test_a_field_with_room_takes_a_figure(tree, why, body, width):
    hub = tree
    assert room_of(hub, body) == width
    out = lib(hub).word_figures.place(docx(body), [svg_drawn("approach")])
    xml = ET.fromstring(zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml"))
    assert len(xml.findall(".//{*}drawing")) == 1 and xml_of(lib(hub).word_figures.strip(out, {"approach"})) == xml_of(docx(body))


@pytest.mark.parametrize("why,body,said", REFUSES, ids=[c[0] for c in REFUSES])
def test_a_field_without_room_takes_none(tree, why, body, said):
    hub = tree
    with pytest.raises(lib(hub).word_figures.PlaceError, match=said):
        room_of(hub, body)
    assert not any(f.get("figure") for f in lib(hub).package_fields.file_fields(docx(body), "docx") if f["key"] == "approach")


def test_a_field_in_a_header_takes_no_figure(tree):
    hub = tree
    header = f"<w:hdr {W}>{para(held('top'))}</w:hdr>"
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'header" Target="header1.xml"/></Relationships>')
    data = docx(para(held()), extra={"word/header1.xml": header, "word/_rels/document.xml.rels": rels})
    got = {f["key"]: f.get("figure", False) for f in lib(hub).package_fields.file_fields(data, "docx")}
    assert got == {"approach": True, "top": False}
    with pytest.raises(lib(hub).word_figures.PlaceError, match="no field tagged 'top'"):
        lib(hub).word_figures.place(data, [svg_drawn("top")])


def test_refilling_a_field_replaces_its_figure(tree, fake):
    """Undo: stop taking the old figures out (``_take`` in ``place``, or ``strip`` before the words) and this fails."""
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, values={"approach": "First words."}, figures={"approach": svg_fig("first draft"), "schedule": svg_fig("later")})
    fill(hub, ref, figures={"approach": svg_fig("second draft")})        # the figure alone: the words stay
    data = data_of(hub, ref)
    assert words(inside(hub, data, "approach")) == "First words." and xml_of(data).count("<w:drawing") == 2
    assert "second draft" in sources(hub, data)["approach"]["source"] and len(lib(hub).word_figures.sources(data)) == 2
    assert not any("first draft" in s for s in svgs(data)) and len(svgs(data)) == 2   # the old picture's file is gone too
    fill(hub, ref, values={"approach": "New words."})                    # the words alone: the old figure goes
    data = data_of(hub, ref)
    assert words(inside(hub, data, "approach")) == "New words." and set(sources(hub, data)) == {"schedule"}
    assert len(svgs(data)) == 1 and xml_of(data).count("<w:drawing") == 1 and caption(hub, data, "schedule") == "Figure 1."


def test_a_picture_deleted_from_the_file_drops_its_source_at_the_next_fill(tree, fake):
    """Undo: stop calling ``tidy`` after a fill and this fails."""
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, figures={"approach": svg_fig("one"), "schedule": svg_fig("two")})
    data = data_of(hub, ref)
    xml = xml_of(data)
    picture = figure_under(hub, data, "approach")[0]                                  # a person deletes one
    less = lib(hub).office_flip.rewrite(data, {"word/document.xml": xml.replace(picture, "", 1).encode()})
    sam = M(hub, "sam")
    hub.update_record(sam, ref, {"file": hub.add_file(sam, "Document", less, "Brief.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert set(sources(hub, data_of(hub, ref))) == {"approach", "schedule"}      # not yet: nothing has been filled
    fill(hub, ref, values={"theme": "Depot"})
    assert set(sources(hub, data_of(hub, ref))) == {"schedule"} and len(svgs(data_of(hub, ref))) == 1


def test_the_package_fill_takes_a_figure_out_of_a_field_it_gives_words_and_not_of_one_it_marks(tree):
    """Undo: strip the marked fields' figures too, or none, in ``fill_file`` and this fails."""
    hub = tree
    wf, pf = lib(hub).word_figures, lib(hub).package_fields
    data = wf.place(brief(), [svg_drawn("approach"), svg_drawn("risks")])
    out, filled, marked = pf.fill_file(data, "docx", {"approach": "Now known."}, mark=True)
    assert "approach" in filled and "risks" in marked
    assert [e["tag"] for e in wf.sources(out)] == ["risks"] and len(svgs(out)) == 1 and xml_of(out).count("<w:drawing") == 1
    assert "{REQUIRES INPUT}" in inside(hub, out, "risks") and caption(hub, out, "risks") == "Figure 1."


def test_only_a_field_with_room_is_marked_as_taking_a_figure(tree):
    """Undo: mark every field, or none, in ``file_fields`` and this fails."""
    hub = tree
    got = {f["key"]: f.get("figure", False) for f in lib(hub).package_fields.file_fields(brief(), "docx")}
    assert got == {"theme": False, "approach": True, "schedule": True, "owner": False, "step": True, "risks": True, "cost": False}


def test_a_picture_control_is_never_a_field(tree, fake):
    hub = tree
    data = docx(para(sdt(1, "fig_plan", "Plan", "picture", "Insert the plan")), rich(2, "approach", guidance=False))
    pf = lib(hub).package_fields
    assert [f["key"] for f in pf.file_fields(data, "docx")] == ["approach"]
    assert lib(hub).templates.fields_left(data) == []
    with pytest.raises(lib(hub).word_figures.PlaceError, match="is a picture control"):
        lib(hub).word_figures.place(data, [svg_drawn("fig_plan")])


def test_a_workbook_is_refused_a_figure(tree):
    from test_dms_xlsx_fill import book
    hub = tree
    from dmstree import doc, space
    made = doc(hub, "sam", "Costs (invented)", space(hub, "Work"), ("Costs.xlsx", book()))
    with pytest.raises(ValueError, match="figures are drawn into the text fields of a Word document only"):
        fill(hub, f"Document/{made['id']}", values={}, figures={"approach": svg_fig("x")})


# ------------------------------------------------------------------------------------------------ comments at a figure's field
def anchored(data: bytes) -> dict[str, str]:
    """The comments of the body by id: each is marked once (a start, then an end, then its reference in a run), in the body."""
    xml = xml_of(data)
    ET.fromstring(xml.encode())
    body = xml[xml.index("<w:body>"):xml.index("</w:body>")]
    found = {}
    for cid in re.findall(r'<w:comment(?:RangeStart|RangeEnd|Reference)\b[^>]*w:id="(\d+)"', body):
        marks = [re.findall(rf'<w:comment{kind}\b[^>]*w:id="{cid}"', body) for kind in ("RangeStart", "RangeEnd", "Reference")]
        assert [len(m) for m in marks] == [1, 1, 1], (cid, marks)
        a, b, c = (body.index(m[0]) for m in marks)
        assert a < b < c
        assert re.search(rf'<w:r(?:\s[^>]*)?>(?:(?!</w:r>).)*<w:commentReference\b[^>]*w:id="{cid}"', body, re.S)
        found[cid] = body[a:b]
    return found


def noted(hub, ref: str, values: dict, key: str) -> None:
    lib(hub).package_fields.fill_document(hub, M(hub, "sam"), ref, rec(hub, ref), values,
                                          notes=[{"keys": [key], "text": "Check this."}])


def said_in_file(data: bytes) -> list[str]:
    return [c["text"] for c in filecomments.comments_in(data, "docx")]


@pytest.mark.parametrize("words_first", [True, False], ids=["a comment, then a figure", "a figure, then a comment"])
def test_a_comment_at_a_field_stays_anchored_when_its_figure_is_put_in_redrawn_and_written_over(tree, fake, words_first):
    hub = tree
    fake()
    ref = draft(hub)
    if words_first:
        noted(hub, ref, {"approach": "By road."}, "approach")
        fill(hub, ref, figures={"approach": svg_fig("one", "Route")})
    else:
        fill(hub, ref, values={"approach": "By road."}, figures={"approach": svg_fig("one", "Route")})
        noted(hub, ref, {}, "approach")
    assert len(anchored(data_of(hub, ref))) == 1
    for again in ({"figures": {"approach": svg_fig("two", "Route")}}, {"values": {"approach": "By sea."}},
                  {"figures": {"approach": svg_fig("three")}}, {"values": {"approach": "By air."}}):
        fill(hub, ref, **again)
        data = data_of(hub, ref)
        (anchor,) = anchored(data).values()
        assert "w:tag w:val=\"approach\"" in anchor and said_in_file(data) == ["Check this."], again


@pytest.mark.parametrize("where", ["picture", "caption"])
def test_a_person_s_comment_on_a_figure_stays_in_the_file_when_the_figure_is_taken_out(tree, fake, where):
    """The marks sit in a paragraph that goes. Undo: drop them with it (in ``_without_figures``) and this fails."""
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, values={"approach": "By road."}, figures={"approach": svg_fig("one", "Route")})
    noted(hub, ref, {}, "approach")                                  # a comment, which the next lines move onto the figure
    data = data_of(hub, ref)
    xml = xml_of(data)
    cid = next(iter(anchored(data)))
    xml, marks = xml[:xml.index("<w:body>")], xml[xml.index("<w:body>"):]
    start = re.search(r"<w:commentRangeStart[^>]*/>", marks).group(0)
    end = re.search(rf'<w:commentRangeEnd[^>]*/><w:r>(?:(?!</w:r>).)*<w:commentReference[^>]*w:id="{cid}"[^>]*/></w:r>', marks, re.S).group(0)
    body = xml + marks.replace(start, "").replace(end, "")
    moved = lib(hub).office_flip.rewrite(data, {"word/document.xml": body.encode()})
    picture, said = figure_under(hub, moved, "approach")
    part = picture if where == "picture" else said
    body = xml_of(moved).replace(part, part.replace("</w:pPr>", "</w:pPr>" + start).replace("</w:p>", end + "</w:p>"))
    theirs = draft(hub, lib(hub).office_flip.rewrite(data, {"word/document.xml": body.encode()}))
    fill(hub, theirs, values={"approach": "Now in words."})
    out = data_of(hub, theirs)
    assert len(anchored(out)) == 1 and "<w:drawing" not in xml_of(out) and said_in_file(out) == ["Check this."]


def test_a_document_that_shows_a_figure_is_filled_by_nova_alone(tree, fake):
    """Undo: leave ``shows`` out of ``_fill_controls`` and Collabora writes the words."""
    hub = tree
    got = fake()
    ref = draft(hub)
    writes = lambda: [c for c in got.calls if c["path"].endswith("/transform-document-structure")]   # noqa: E731
    fill(hub, ref, figures={"approach": svg_fig("x")})
    fill(hub, ref, values={"schedule": "Six months."})
    assert writes() == [] and words(inside(hub, data_of(hub, ref), "schedule")) == "Six months."
    fill(hub, ref, values={"approach": "No figure now."})                            # the last figure goes: Collabora again
    assert writes()


# ------------------------------------------------------------------------------------------------- what is not Nova's stays
def mine(n: int) -> str:
    """A picture a person put in: named as an office program names one."""
    return (f'<w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
            f'<wp:extent cx="10" cy="10"/><wp:docPr id="{90 + n}" name="Picture {n}"/></wp:inline></w:drawing></w:r>')


def test_a_person_s_own_pictures_stay_when_a_figure_is_redrawn(tree, fake):
    """A picture of their own beside Nova's, in the caption's paragraph and in one of its own. Undo: take out a paragraph
    because it held a figure or a caption, whatever else it holds, and this fails."""
    hub = tree
    fake()
    wf = lib(hub).word_figures
    ref = draft(hub)
    fill(hub, ref, values={"approach": "By road."}, figures={"approach": svg_fig("one", "Route")})
    data = data_of(hub, ref)
    picture, said = figure_under(hub, data, "approach")
    xml = xml_of(data).replace(picture + said, picture.replace("</w:p>", mine(1) + "</w:p>")
                               + said.replace("</w:p>", mine(2) + "</w:p>") + "<w:p>" + mine(3) + "</w:p>")
    theirs = lib(hub).office_flip.rewrite(data, {"word/document.xml": xml.encode()})
    fill(hub, draft(hub, theirs), figures={"approach": svg_fig("two", "Again")})
    for out in (wf.strip(theirs, {"approach"}), wf.place(theirs, [svg_drawn("approach", "Again")])):
        left = xml_of(out)
        assert [n for n in ("Picture 1", "Picture 2", "Picture 3") if f'name="{n}"' in left] == ["Picture 1", "Picture 2", "Picture 3"]
        assert " Route" not in words(left) and "By road." in left


def pictures(hub, data: bytes, tag: str) -> list[bytes]:
    """The picture files shown under the field ``tag``, read through the body's relationships (a KeyError when one is gone)."""
    z = zipfile.ZipFile(io.BytesIO(data))
    files = dict(re.findall(r'<Relationship Id="([^"]*)"[^>]*Target="([^"]*)"', z.read("word/_rels/document.xml.rels").decode()))
    return [z.read("word/" + files[rid]) for rid in re.findall(r'r:embed="([^"]*)"', figure_under(hub, data, tag)[0])]


def media(data: bytes) -> list[str]:
    return sorted(n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.startswith("word/media/"))


def test_a_redrawn_figure_leaves_one_picture_in_the_file(tree, fake):
    """Undo: leave the pictures taken out in the file and it grows with each redraw."""
    wf = lib(tree).word_figures
    png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (120).to_bytes(4, "big") + (60).to_bytes(4, "big")   # its head: all that is read of it
    once = wf.place(brief(), [svg_drawn("approach", "one") | {"png": png}])
    twice = wf.place(once, [svg_drawn("approach", "two") | {"png": png}])
    assert len(media(once)) == len(media(twice)) == 2                      # the SVG and its PNG
    assert media(wf.strip(twice, {"approach"})) == []


def test_a_picture_file_two_figures_or_a_header_show_stays_until_the_last_of_them_goes(tree, fake):
    """An office program keeps one file for pictures that look the same. Undo: take the file out with the first figure that
    showed it and the other one, or the header, shows a picture that is not there."""
    hub = tree
    wf, flat = lib(hub).word_figures, lib(hub).office_flip
    data = wf.place(brief(), [svg_drawn("approach", "One"), svg_drawn("risks", "Other")])
    rels = zipfile.ZipFile(io.BytesIO(data)).read("word/_rels/document.xml.rels").decode()
    one, other = media(data)
    shared = flat.rewrite(data, {"word/_rels/document.xml.rels": rels.replace(other[5:], "/" + one).encode()}, {other})  # an absolute target too
    assert media(shared) == [one]
    left = wf.strip(shared, {"approach"})
    assert media(left) == [one] and rels_named(left, one) == 1 and figure_under(hub, left, "risks")
    again = wf.place(shared, [svg_drawn("approach", "Again")])             # the new picture is not written over the shared file
    assert len(media(again)) == 2 and rels_named(again, one) == 1
    assert media(wf.strip(left, {"risks"})) == []

    alone_ = wf.place(brief(), [svg_drawn("approach", "One")])
    buf = io.BytesIO(alone_)
    with zipfile.ZipFile(buf, "a") as z:                                   # a header that shows the same picture
        z.writestr("word/_rels/header1.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="t/image" Target="{media(alone_)[0][5:]}"/></Relationships>')
    out = wf.strip(buf.getvalue(), {"approach"})
    assert media(out) == media(alone_) and rels_named(out, media(alone_)[0]) == 0 and wf.sources(out) == []


def rels_named(data: bytes, file: str) -> int:
    """How many of the body's relationships name the picture file ``file``."""
    return zipfile.ZipFile(io.BytesIO(data)).read("word/_rels/document.xml.rels").decode().count(file.split("/")[-1] + '"')


def test_a_field_a_person_dragged_the_picture_into_is_not_taken_out_with_it(tree, fake):
    """Undo: take out a paragraph whose only words are none, with the field in it, and the field is gone."""
    hub = tree
    fake()
    wf, wc = lib(hub).word_figures, lib(hub).word_controls
    data = wf.place(docx(para(alone(1, "approach")), para("After.")), [svg_drawn("approach", "c")])
    run = re.search(r"<w:r><w:drawing>.*?</w:drawing></w:r>", figure_under(hub, data, "approach")[0], re.S).group(0)
    xml, c = control(hub, data, "approach")
    xml = xml.replace(figure_under(hub, data, "approach")[0], "")
    moved = xml[:c.inner[0]] + run + xml[c.inner[1]:]                  # in place of its words
    out = wf.strip(lib(hub).office_flip.rewrite(data, {"word/document.xml": moved.encode()}), {"approach"})
    assert [c.tag for c in wc.scan(xml_of(out))] == ["approach"] and "<w:drawing" not in xml_of(out)


# ------------------------------------------------------------------------------------------------------ the real Collabora
def real(monkeypatch) -> str:
    url = H.require_collabora()   # fails on CI when it does not answer, skips elsewhere
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", url)
    cool.reset_conversion()
    return url


def drawn_chart(hub, title: str) -> dict:
    drawn = lib(hub).figures.draw("chart", GANTT | {"title": title})
    assert drawn["png"]
    return drawn


@pytest.mark.integration   # a real Collabora
def test_five_fills_in_a_row_with_a_real_collabora_keep_every_figure_as_it_was_placed(tree, monkeypatch):
    """A document is filled a few fields at a time. Undo: let Collabora write a document that shows figures and the print PNG
    comes back a third of its size, the caption's number loses its look, and this fails."""
    real(monkeypatch)
    hub = tree
    wf = lib(hub).word_figures
    later = "".join(para(alone(20 + i, f"later{i}")) for i in range(1, 6))
    made = wf.place(docx(para("Top."), para(alone(2, "approach")), listed(alone(5, "step")), table([9360], row(cell(para(alone(6, "risks")), 9360))),
                         rich(3, "schedule"), later),
                    [{"tag": t, "kind": "chart", "source": "src " + t, "caption": "Plan " + t, **drawn_chart(hub, "Five " + t)}
                     for t in ("approach", "step", "risks", "schedule")])
    ref = draft(hub, made)
    shown = lambda data: [figure_under(hub, data, t) for t in ("approach", "step", "risks", "schedule")]   # noqa: E731
    prints = lambda data: sorted(z.read(n) for z in [zipfile.ZipFile(io.BytesIO(data))] for n in z.namelist() if n.endswith((".png", ".svg")))   # noqa: E731
    run = {"id": "r", "record": ref, "workflow_id": "w", "version": 1, "title": "t"}
    listed_ = lib(hub).templates.act_document_fields(hub.engine, run, None, {"document": ref}, M(hub, "sam"))
    assert [f["tag"] for f in listed_["fields"]] == ["approach", "step", "risks", "schedule", "later1", "later2", "later3", "later4", "later5"]
    for i in range(1, 6):
        fill(hub, ref, values={f"later{i}": f"Words {i}."})
    data = data_of(hub, ref)
    assert [words(inside(hub, data, f"later{i}")) for i in range(1, 6)] == [f"Words {i}." for i in range(1, 6)]
    assert shown(data) == shown(made) and prints(data) == prints(made) and wf.sources(data) == wf.sources(made)
    assert xml_of(data).count("<w:drawing") == 4 and xml_of(data).count("SEQ Figure") == 4
    said = cool.convert(data, "docx", "txt", url=H.CODE_URL, timeout=120).decode("utf-8", "replace")
    assert re.findall(r"Figure \d\. Plan \w+", said) == [f"Figure {n}. Plan {t}" for n, t in enumerate(("approach", "step", "risks", "schedule"), 1)]


def editor_save(hub, ref: str, find: str, type_instead: str) -> None:
    """A person opens the document in the editor, types ``type_instead`` over ``find`` and saves."""
    hub._live = Live(hub)
    w = opened(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
    host = H.WopiHost(w, ref)
    try:
        sam = M(hub, "sam")
        sess = w.open(sam, ref, "file", hub.read_record(sam, ref)["file"]["blob"])
        token, ttl = w.issue(sam, sess["_id"], write=True, origin=w.cool.origin)
        person = ce.CoolSocket(H.CODE_URL, w.cool.origin, deadline=time.monotonic() + 90)
        try:
            person.join(f"{w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={token}&access_token_ttl={ttl}")
            type_over(person, find, type_instead)
            person_saves(w, person, ref)
        finally:
            person.leave()
    finally:
        host.stop()


@pytest.mark.integration   # a real Collabora
def test_a_save_in_the_real_editor_leaves_figures_in_place_and_a_field_written_again_replaces_its_own(tree, monkeypatch):
    """A field inside a paragraph stays a rich-text field through the save, so it takes a figure again, and the save leaves
    the figures, their names and sources where they were. Undo: put a figure inside its field and the picture is pushed out
    of it, or look for a figure only by its place and the old one stays."""
    real(monkeypatch)
    hub = tree
    wf, wc = lib(hub).word_figures, lib(hub).word_controls
    data = docx(para("Typed closing."), para(alone(1, "approach", "First.", guidance=False)),
                table([9360], row(cell(para(alone(6, "risks", "One line.", guidance=False)), 9360))), para("The end."))
    data = wf.place(data, [{"tag": t, "kind": "chart", "source": "src " + t, "caption": "Plan " + t, **drawn_chart(hub, "Saved " + t)}
                           for t in ("approach", "risks")])
    ref = draft(hub, data)
    noted(hub, ref, {}, "approach")
    editor_save(hub, ref, "Typed closing.", "Typed by a person.")
    saved = data_of(hub, ref)
    assert "Typed by a person." in xml_of(saved) and {e["tag"] for e in wf.sources(saved)} == {"approach", "risks"}
    held_ = {c.tag: c for c in wc.scan(xml_of(saved))}
    assert held_["approach"].kind == "rich-text" and held_["approach"].shown == "First."
    assert [caption(hub, saved, t) for t in ("approach", "risks")] == ["Figure 1. Plan approach", "Figure 2. Plan risks"]
    assert len(anchored(saved)) == 1

    fill(hub, ref, figures={"approach": svg_fig("new", "Redrawn")})
    out = data_of(hub, ref)
    assert words(inside(hub, out, "approach")) == "First." and caption(hub, out, "approach") == "Figure 1. Redrawn"
    assert xml_of(out).count("<w:drawing") == 2 and xml_of(out).count("SEQ Figure") == 2 and len(anchored(out)) == 1
    fill(hub, ref, values={"risks": "Words only."})
    out = data_of(hub, ref)
    assert xml_of(out).count("<w:drawing") == 1 and xml_of(out).count("SEQ Figure") == 1 and "Plan risks" not in words(xml_of(out))
    assert [e["tag"] for e in wf.sources(out)] == ["approach"] and words(inside(hub, out, "risks")) == "Words only."


@pytest.mark.integration   # a real Collabora
def test_a_real_collabora_saves_a_file_with_figures_and_keeps_their_sources(tree, monkeypatch):
    url = H.require_collabora()   # fails on CI when it does not answer, skips elsewhere
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", url)
    cool.reset_conversion()
    hub = tree
    wf, figs = lib(hub).word_figures, lib(hub).figures
    drawn = figs.draw("chart", GANTT | {"title": "Saved"})
    assert drawn["png"]
    made = wf.place(brief(), [{"tag": t, "kind": "chart", "source": "src " + t, "caption": "Plan " + t, **drawn}
                              for t in ("approach", "schedule")])
    saved = cool.convert(made, "docx", "docx", url=url, timeout=120)
    assert saved and {e["tag"]: e["source"] for e in wf.sources(saved)} == {"approach": "src approach", "schedule": "src schedule"}
    assert "SEQ Figure" in xml_of(saved) and wf.tidy(saved) is not None
    assert {e["tag"] for e in wf.sources(wf.tidy(saved))} == {"approach", "schedule"}   # the pictures are still found
    left = wf.strip(saved, {"approach"})                                   # Collabora kept one file for the two, which look the same
    assert len(media(saved)) == 2 and pictures(hub, left, "schedule") == pictures(hub, saved, "schedule")
    assert not wf.sources(wf.strip(saved, {"approach", "schedule"})) and "<w:drawing" not in xml_of(wf.strip(saved, {"approach", "schedule"}))
    pdf = cool.convert(made, "docx", "txt", url=url, timeout=120).decode("utf-8", "replace")
    assert "Figure 1. Plan approach" in pdf and "Figure 2. Plan schedule" in pdf


def test_the_form_reads_a_field_s_words_without_its_figure_so_sending_it_back_keeps_the_figure(tree, fake):
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, values={"approach": "By road."}, figures={"approach": svg_fig("kept", "The route")})
    before = data_of(hub, ref)
    assert lib(hub).package_fields.held_words(before, "docx")["approach"] == "By road."
    got = fill(hub, ref, values={"approach": "By road."})            # the box as the form showed it
    assert data_of(hub, ref) == before and "Nothing was written" in got["summary"]
    assert set(sources(hub, data_of(hub, ref))) == {"approach"}


@pytest.mark.integration   # a real Collabora
def test_a_blank_filled_in_a_live_session_keeps_the_figure_after_it(hub, monkeypatch):
    """The agent fills the marked field of a document people have open (``Coedit.fill_blank``). Undo: put the figure inside
    its field and the session's write and save lose it."""
    real(monkeypatch)
    wf = packmod._load_module(ROOT / "modules" / "dms", "dms").lib.word_figures
    made = wf.place(docx(para("Typed closing."), para(_sdt(101, "approach", "Approach")), para("The end.")),
                    [{"tag": "approach", "kind": "svg", "source": "src", "caption": "The route", **svg_and_png()}])
    session = staged(hub, made)
    hub, w, host, ref, row = next(session)
    try:
        got = fill_live(w, row, "approach", "By road.", "Approach")
        assert got["applied"] and got["saved"], got
        out = saved_bytes(hub, ref)
    finally:
        session.close()
    xml = xml_of(out)
    at = xml.index("</w:p>", xml.index('w:val="approach"'))
    assert "By road." in xml[:at] and "<w:drawing" not in xml[:at] and MARK not in xml
    assert xml.count("<w:drawing") == 1 and xml.count("SEQ Figure") == 1 and "The route" in words(xml[at:xml.index("The end.")])
    assert [e["tag"] for e in wf.sources(out)] == ["approach"] and "src" == wf.sources(out)[0]["source"]
