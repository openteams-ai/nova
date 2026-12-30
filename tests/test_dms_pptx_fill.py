"""PowerPoint templates in document control (dms 70): the ``fill_`` text shapes of a presentation are read, checked on upload
and filled with the standard library alone (``modules/dms/lib/pptx_fill.py``, ``template_check.py``). The presentations here
are built in the tests from the blank ``connectors/collabora/lib/pptx_blank.py`` makes, with named shapes added and invented words.
One test asks a real Collabora (NOVA_TEST_COLLABORA_URL) and is skipped without one."""
import io
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from dmslib import collabora as cool, pptx_blank, docfill
from nova import filetext
from nova import pack as packmod

ROOT = Path(__file__).resolve().parents[1]
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
TEMPLATE_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
DOCUMENT_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
RED = '<a:solidFill><a:srgbClr val="FF0000"/></a:solidFill>'
TITLE_LOOK = ('<a:rPr lang="en-US" sz="2400" b="1"><a:solidFill><a:srgbClr val="1F2937"/></a:solidFill>'
              '<a:latin typeface="Arial"/></a:rPr>')


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib


def run(text: str, look: str = "") -> str:
    return f'<a:r>{look or "<a:rPr lang=" + chr(34) + "en-US" + chr(34) + "/>"}<a:t>{text}</a:t></a:r>'


def shape(name: str, *paras: str, descr: str = "", ident: int = 10, txbody: bool = True, kind: str = "sp") -> str:
    """A text box named ``name`` holding the paragraphs (XML); ``kind`` ``pic`` makes a picture with no text body."""
    alt = f' descr="{descr}"' if descr else ""
    if kind == "pic":
        return (f'<p:pic><p:nvPicPr><p:cNvPr id="{ident}" name="{name}"{alt}/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill/>'
                f'<p:spPr/></p:pic>')
    body = f'<p:txBody><a:bodyPr/><a:lstStyle/>{"".join(paras) or "<a:p/>"}</p:txBody>' if txbody else ""
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{ident}" name="{name}"{alt}/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="100000" y="100000"/><a:ext cx="4000000" cy="600000"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>{body}</p:sp>')


def para(text: str, look: str = "", ppr: str = "") -> str:
    return f"<a:p>{ppr}{run(text, look)}</a:p>"


def deck(*slides: list[str], template: bool = False, extra: dict | None = None) -> bytes:
    """The blank presentation with one slide for each list of shapes (XML), the first replacing the blank's own slide;
    ``template`` makes it a ``.potx`` (the main part's content type). ``extra``: parts added or replaced."""
    parts = {}
    with zipfile.ZipFile(io.BytesIO(pptx_blank.blank())) as z:
        for info in z.infolist():
            parts[info.filename] = z.read(info).decode()
    base = parts["ppt/slides/slide1.xml"]
    head, tail = base.split("</p:grpSpPr>", 1)[0] + "</p:grpSpPr>", "</p:spTree></p:cSld>" + base.split("</p:spTree></p:cSld>", 1)[1]
    ids, rels, types = [], [], []
    for n, shapes in enumerate(slides, 1):
        parts[f"ppt/slides/slide{n}.xml"] = head + "".join(shapes) + tail
        parts[f"ppt/slides/_rels/slide{n}.xml.rels"] = parts["ppt/slides/_rels/slide1.xml.rels"]
        ids.append(f'<p:sldId id="{255 + n}" r:id="rId{n + 10}"/>')
        rels.append(f'<Relationship Id="rId{n + 10}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
                    f'Target="slides/slide{n}.xml"/>')
        if n > 1:
            types.append(f'<Override PartName="/ppt/slides/slide{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                         f'presentationml.slide+xml"/>')
    parts["ppt/presentation.xml"] = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", f'<p:sldIdLst>{"".join(ids)}</p:sldIdLst>', parts["ppt/presentation.xml"])
    parts["ppt/_rels/presentation.xml.rels"] = parts["ppt/_rels/presentation.xml.rels"].replace("</Relationships>", "".join(rels) + "</Relationships>")
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace("</Types>", "".join(types) + "</Types>")
    if template:
        parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(DOCUMENT_TYPE, TEMPLATE_TYPE)
    parts.update(extra or {})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), text, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def good(template: bool = False) -> bytes:
    """Two slides: a title (bold Arial 24, centred, showing its placeholder in square brackets), a text box with alt text and a
    plain one that is not a field; on the second, a box already holding words and a second name in capitals."""
    return deck(
        [shape("fill_title", para("[Project title]", TITLE_LOOK, '<a:pPr algn="ctr"/>'), descr="The name of the project"),
         shape("fill_owner", para("[Owner]"), ident=11), shape("Footer", para("Invented footer"), ident=12)],
        [shape("fill_summary", para("Already written"), ident=20), shape("FILL_Budget", para("[Budget]"), ident=21)],
        template=template)


def part(data: bytes, name: str) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode()


def slide(data: bytes, n: int = 1) -> str:
    return part(data, f"ppt/slides/slide{n}.xml")


def words(data: bytes, n: int = 1) -> list[str]:
    return [t.text or "" for t in ET.fromstring(slide(data, n)).iter(f"{{{A}}}t")]


def shape_xml(data: bytes, name: str, n: int = 1) -> str:
    return re.search(rf'<p:sp>(?:(?!</p:sp>).)*name="{name}".*?</p:sp>', slide(data, n), re.S).group(0)


# ------------------------------------------------------------------------------------------------------------ reading
def test_the_fill_shapes_are_read_by_name_with_their_slide_guidance_and_state(lib):
    got = lib.pptx_fill.fields(good())
    assert [(f["name"], f["key"], f["slide"], f["state"]) for f in got] == [
        ("fill_title", "title", 1, "guidance"), ("fill_owner", "owner", 1, "guidance"),
        ("fill_summary", "summary", 2, "filled"), ("fill_Budget", "Budget", 2, "guidance")]
    assert [f["guidance"] for f in got] == ["The name of the project", "Owner", "", "Budget"]   # alt text first, else the placeholder
    assert lib.pptx_fill.field_words(good()) == {"summary": "Already written"}
    assert [fd["key"] for fd, _ in lib.pptx_fill.field_states(good())] == ["title", "owner", "summary", "Budget"]


def test_an_empty_shape_a_marked_one_and_one_with_words_are_told_apart(lib):
    data = deck([shape("fill_a"), shape("fill_b", para("{REQUIRES INPUT}"), ident=11), shape("fill_c", para("Words"), ident=12)])
    assert {f["key"]: f["state"] for f in lib.pptx_fill.fields(data)} == {"a": "empty", "b": "marked", "c": "filled"}


def test_a_shape_inside_a_group_is_a_field_too(lib):
    inner = shape("fill_inner", para("[Inner]"))
    data = deck([f'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="30" name="Group"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{inner}</p:grpSp>'])
    assert [f["key"] for f in lib.pptx_fill.fields(data)] == ["inner"]
    assert "Hello" in words(lib.pptx_fill.fill(data, {"inner": "Hello"}))


# ------------------------------------------------------------------------------------------------------------ filling
def test_a_value_is_written_in_the_shapes_own_first_run_and_paragraph_formatting(lib):
    out = lib.pptx_fill.fill(good(), {"title": "Moving the workshop (invented)"})
    xml = shape_xml(out, "fill_title")
    assert TITLE_LOOK in xml and '<a:pPr algn="ctr"/>' in xml and "<a:t>Moving the workshop (invented)</a:t>" in xml
    assert "[Project title]" not in xml and xml.count("<a:p>") == 1
    assert lib.pptx_fill.field_words(out)["title"] == "Moving the workshop (invented)"
    ET.fromstring(slide(out))   # still well-formed


def test_nothing_else_in_the_file_changes_not_a_part_nor_a_shape(lib):
    src = good()
    out = lib.pptx_fill.fill(src, {"title": "T", "Budget": "B"})
    a, b = zipfile.ZipFile(io.BytesIO(src)), zipfile.ZipFile(io.BytesIO(out))
    assert a.namelist() == b.namelist()
    changed = [n for n in a.namelist() if a.read(n) != b.read(n)]
    assert changed == ["ppt/slides/slide1.xml", "ppt/slides/slide2.xml"]
    cut = lambda x, name: re.sub(rf'<p:sp>(?:(?!</p:sp>).)*name="{name}".*?</p:sp>', "", x, flags=re.S)  # noqa: E731
    assert cut(slide(out), "fill_title") == cut(slide(src), "fill_title")                     # the other shapes of the slide
    assert shape_xml(out, "Footer") == shape_xml(src, "Footer") and shape_xml(out, "fill_owner") == shape_xml(src, "fill_owner")
    assert cut(slide(out, 2), "FILL_Budget") == cut(slide(src, 2), "FILL_Budget")


def test_a_name_is_matched_with_or_without_fill_and_in_any_case(lib):
    out = lib.pptx_fill.fill(good(), {"FILL_TITLE": "One", "owner": "Two", "budget": "Three"})
    assert words(out)[:2] == ["One", "Two"] and "Three" in words(out, 2)


def test_a_new_line_is_a_paragraph_in_the_same_look(lib):
    out = lib.pptx_fill.fill(good(), {"title": "One\nTwo\n\nFour"})
    xml = shape_xml(out, "fill_title")
    assert xml.count("<a:p>") == 4 and xml.count(TITLE_LOOK) == 3 and words(out)[:3] == ["One", "Two", "Four"]
    assert lib.pptx_fill.field_words(out)["title"] == "One Two Four"


def test_xml_in_a_value_is_text_and_never_markup(lib):
    nasty = 'A <b> & "c" </a:t></a:r></a:p></p:txBody></p:sp><p:sp> \x00 end'
    out = lib.pptx_fill.fill(good(), {"title": nasty})
    root = ET.fromstring(slide(out))   # well-formed: nothing escaped the text
    assert len(list(root.iter("{http://schemas.openxmlformats.org/presentationml/2006/main}sp"))) == 3
    got = words(out)[0]
    assert got == 'A <b> & "c" </a:t></a:r></a:p></p:txBody></p:sp><p:sp>  end'   # the control character is dropped, the rest is text


def test_a_blank_value_leaves_the_shape_as_it_is(lib):
    src = good()
    out = lib.pptx_fill.fill(src, {"title": "   ", "owner": "", "summary": None, "Budget": "Nine"})
    assert shape_xml(out, "fill_title") == shape_xml(src, "fill_title") and shape_xml(out, "fill_owner") == shape_xml(src, "fill_owner")
    assert slide(out) == slide(src) and "Nine" in words(out, 2)
    assert lib.pptx_fill.fill(src, {"title": ""}) == src   # nothing to write: the file is the file


def test_a_name_that_is_not_a_field_is_refused_in_words_before_anything_is_written(lib):
    with pytest.raises(ValueError) as e:
        lib.pptx_fill.fill(good(), {"title": "T", "nobody": "x", "footer": "y"})
    msg = str(e.value)
    assert "nobody" in msg and "footer" in msg and "not fill-in shapes" in msg and "title" in msg and "Budget" in msg


def test_a_value_over_the_bound_is_refused(lib):
    with pytest.raises(ValueError, match="takes up to"):
        lib.pptx_fill.fill(good(), {"title": "x" * (lib.pptx_fill.MAX_VALUE + 1)})


def test_a_marked_shape_is_red_and_written_over_it_goes_back_to_its_own_look(lib):
    marked = lib.pptx_fill.fill(good(), {"title": "T"}, mark=["owner", "Budget", "title"])   # title has words: not marked
    owner = shape_xml(marked, "fill_owner")
    assert "{REQUIRES INPUT}" in owner and RED in owner
    assert {f["key"]: f["state"] for f in lib.pptx_fill.fields(marked)} == {
        "title": "filled", "owner": "marked", "summary": "filled", "Budget": "marked"}
    assert lib.pptx_fill.field_words(marked) == {"title": "T", "summary": "Already written"}
    again = lib.pptx_fill.fill(marked, {"owner": "Rana"})
    assert RED not in shape_xml(again, "fill_owner") and "<a:t>Rana</a:t>" in shape_xml(again, "fill_owner")
    assert RED in shape_xml(again, "FILL_Budget", 2)   # the one not written stays marked
    titled = lib.pptx_fill.fill(good(), {}, mark=["title"])   # a bold Arial run keeps its look, with the red fill after its line
    assert TITLE_LOOK.replace('<a:solidFill><a:srgbClr val="1F2937"/></a:solidFill>', RED) in shape_xml(titled, "fill_title")


# ------------------------------------------------------------------------------------------------------------ checking
def macro(data: bytes) -> bytes:
    return deck([shape("fill_a", para("[A]"))], extra={"ppt/vbaProject.bin": "invented"})


def test_a_good_template_has_no_problems_and_each_problem_is_refused_in_words(lib):
    p = lib.pptx_fill.problems
    assert p(good(template=True), "potx") == [] and p(good()) == []
    twice = p(deck([shape("fill_a", para("x")), shape("FILL_A", para("y"), ident=11)], [shape("fill_a", para("z"), ident=12)]), "potx")
    assert len(twice) == 1 and 'used by 3 shapes (slide 1, slide 1, slide 2)' in twice[0] and "Selection Pane" in twice[0]
    pic = p(deck([shape("fill_logo", kind="pic"), shape("fill_ok", para("[Ok]"), ident=11), shape("fill_gone", txbody=False, ident=12)]), "potx")
    assert len(pic) == 2 and '"fill_logo" on slide 1 is a picture' in pic[0] and '"fill_gone" on slide 1 is not a text shape' in pic[1]
    assert "holds macros" in " ".join(p(macro(b""), "potx")) and "vbaProject.bin" in " ".join(p(macro(b""), "potx"))
    assert p(deck([shape("Plain", para("x"))])) == []   # a plain .pptx needs no fields
    none = p(deck([shape("Plain", para("x"))], template=True), "potx")
    assert len(none) == 1 and "no fill-in shapes" in none[0] and "plain .pptx" in none[0]


def test_an_encrypted_strict_and_unreadable_file_is_refused_in_words(lib):
    p = lib.pptx_fill.problems
    assert "password-protected" in p(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)[0]
    assert "not an Office file" in p(b"not a zip at all")[0]
    strict = deck([shape("fill_a", para("[A]"))], extra={"ppt/presentation.xml": '<p:presentation xmlns:p="http://purl.oclc.org/ooxml/presentationml/main"/>'})
    out = p(strict, "potx")
    assert len(out) == 1 and "Strict Open XML" in out[0] and "ppt/presentation.xml" in out[0]
    broken = deck([shape("fill_a", para("[A]"))], extra={"ppt/slides/slide1.xml": "<p:sld><oops"})
    assert "not well-formed" in p(broken)[0] and "ppt/slides/slide1.xml" in p(broken)[0]
    dtd = deck([shape("fill_a", para("[A]"))], extra={"ppt/slides/slide1.xml": '<!DOCTYPE x [<!ENTITY e "x">]><p:sld/>'})
    assert "DTD" in p(dtd)[0]


def test_the_upload_check_reads_a_potx_and_refuses_a_macro_template(lib):
    check = lib.template_check
    assert "potx" in check.CHECKED and "potm" in check.CHECKED
    assert check.file_problems(good(template=True), "potx") == []
    out = check.file_problems(deck([shape("fill_a", para("x")), shape("fill_a", para("y"), ident=11)], template=True), "potx")
    assert len(out) == 1 and "used by 2 shapes" in out[0]
    gone = check.file_problems(good(template=True), "potm")
    assert len(gone) == 1 and "macro-enabled template (.potm)" in gone[0] and ".potx" in gone[0]
    assert check.file_problems(good(), "pptx") == []   # a plain .pptx is not checked


def test_a_template_type_becomes_the_presentation_it_makes_and_nothing_else_changes(lib):
    flat = lib.office_flip
    src = good(template=True)
    out, ext = flat.template_to_document(src, "potx")
    assert ext == "pptx" and DOCUMENT_TYPE in part(out, "[Content_Types].xml") and TEMPLATE_TYPE not in part(out, "[Content_Types].xml")
    a, b = zipfile.ZipFile(io.BytesIO(src)), zipfile.ZipFile(io.BytesIO(out))
    assert [n for n in a.namelist() if a.read(n) != b.read(n)] == ["[Content_Types].xml"]
    assert flat.is_template_type(src) and not flat.is_template_type(out)
    assert docfill.TEMPLATE_TYPES["potx"] == "pptx"
    with pytest.raises(docfill.CollaboraError, match=r"\.potx is changed to a \.pptx first"):
        docfill.structure(src, "potx")


# ---------------------------------------------------------------------------------------------------- a real Collabora
REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_a_real_collabora_opens_the_filled_presentation_and_makes_a_pdf_with_the_values_in_it(lib, monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    cool.reset_conversion()
    flipped, _ = lib.office_flip.template_to_document(good(template=True), "potx")
    filled = lib.pptx_fill.fill(flipped, {"title": "Harbour crane inspection", "owner": "Rana Haddad", "summary": "Two cranes checked",
                                          "Budget": "Forty thousand"})
    pdf = cool.convert(filled, "pptx", "pdf")
    assert pdf and pdf[:5] == b"%PDF-"
    text = " ".join((filetext.text_of(pdf, "x.pdf") or "").split())
    for want in ("Harbour crane inspection", "Rana Haddad", "Two cranes checked", "Forty thousand"):
        assert want in text
    assert "[Project title]" not in text and "[Owner]" not in text
    assert "Already written" not in text
