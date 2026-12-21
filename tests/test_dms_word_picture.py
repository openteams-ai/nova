"""The dms module's picture control writer (lib/word_controls.set_picture): a PNG (or an SVG with a PNG) goes into a Word picture
content control, with its part, relationship, content type and drawing. The Word files are built here from XML. One test asks a
real Collabora (NOVA_TEST_COLLABORA_URL) to make the result a PDF and is skipped without one."""

import io
import os
import re
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from nova import pack as packmod

ROOT = Path(__file__).resolve().parents[1]
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DRAWING_NS = ('xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
              'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
              'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
              'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')


@pytest.fixture(scope="module")
def wc():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib.word_controls


def png(w=40, h=20) -> bytes:
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\x00" + b"\x20\x60\xc0" * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect width="200" height="100" fill="#369"/></svg>'


def placeholder(rid="rId1", cx=2743200, cy=1371600, doc_id=1):
    return (f'<w:drawing><wp:inline {DRAWING_NS}><wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{doc_id}" name="Picture {doc_id}"/>'
            f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/></pic:blipFill></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing>')


def figure(tag="fig_architecture", body=None):
    body = placeholder() if body is None else body
    return (f'<w:sdt><w:sdtPr><w:alias w:val="Architecture"/><w:tag w:val="{tag}"/><w:showingPlcHdr/><w:picture/></w:sdtPr>'
            f'<w:sdtContent><w:p><w:r>{body}</w:r></w:p></w:sdtContent></w:sdt>')


def docx(body: str, *, images=(), rels_extra="", types_extra="", sect="") -> bytes:
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}" '
                f'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
                f'<w:body>{body}{sect}</w:body></w:document>')
    rels = "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                   f'Target="media/image{i + 1}.png"/>' for i in range(len(images)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   + ('<Default Extension="png" ContentType="image/png"/>' if images else "") + types_extra +
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", document)
        z.writestr("word/_rels/document.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + rels + rels_extra + "</Relationships>")
        for i, data in enumerate(images):
            z.writestr(f"word/media/image{i + 1}.png", data)
    return out.getvalue()


CAPTION = '<w:p><w:r><w:t>Figure 1. The architecture.</w:t></w:r></w:p>'
TEMPLATE = f'<w:p><w:r><w:t>Intro</w:t></w:r></w:p>{figure()}{CAPTION}'


def read(data: bytes, name: str) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode("utf-8")


def test_the_picture_replaces_the_placeholder_and_the_control_stays(wc):
    out = wc.set_picture(docx(TEMPLATE, images=[png(8, 8)]), "fig_architecture", png(40, 20))
    xml = read(out, "word/document.xml")
    c = next(c for c in wc.scan(xml) if c.tag == "fig_architecture")
    assert c.kind == "picture" and c.alias == "Architecture"
    assert "<w:showingPlcHdr" not in c.props
    inside = xml[c.inner[0]:c.inner[1]]
    assert inside.count("<w:drawing") == 1 and "<pic:pic>" in inside
    assert 'cx="2743200" cy="1371600"' in inside                       # the placeholder's own size
    rid = re.search(r'r:embed="([^"]+)"', inside).group(1)
    assert rid != "rId1"                                               # not the placeholder's old picture
    rels = read(out, "word/_rels/document.xml.rels")
    target = re.search(rf'Id="{rid}"[^>]*Target="([^"]+)"|Target="([^"]+)"[^>]*Id="{rid}"', rels)
    name = "word/" + (target.group(1) or target.group(2))
    assert zipfile.ZipFile(io.BytesIO(out)).read(name) == png(40, 20)
    assert "Figure 1. The architecture." in xml and xml.index("</w:sdt>") < xml.index("Figure 1.")   # the caption stays after it


def test_the_relationship_id_and_the_part_are_new_when_the_document_has_images(wc):
    three = [png(4, 4)] * 3
    rels_extra = '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    out = wc.set_picture(docx(TEMPLATE, images=three, rels_extra=rels_extra), "fig_architecture", png())
    ids = re.findall(r'\bId="([^"]+)"', read(out, "word/_rels/document.xml.rels"))
    assert len(ids) == len(set(ids)) == 4 and "rId10" not in ids and "rId4" in ids and "rId1" not in ids   # the placeholder's rId1 is dropped
    names = zipfile.ZipFile(io.BytesIO(out)).namelist()
    assert len(names) == len(set(names))
    assert sorted(n for n in names if n.startswith("word/media/")) == [f"word/media/image{i}.png" for i in (2, 3, 4)]   # and its image with it
    again = wc.set_picture(out, "fig_architecture", png(6, 6))          # a second fill adds, and breaks nothing
    assert len(set(re.findall(r'\bId="([^"]+)"', read(again, "word/_rels/document.xml.rels")))) == 4


def media(data: bytes) -> list[str]:
    return sorted(n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.startswith("word/media/"))


def test_a_redraw_leaves_one_picture_in_the_file_not_the_old_one_as_well(wc):
    """A figure drawn again replaces the first: its image part and relationship go. Undo: leave the old picture's relationship and
    part in (drop the pruning in set_picture) and this fails."""
    once = wc.set_picture(docx(TEMPLATE), "fig_architecture", png(10, 10))
    twice = wc.set_picture(once, "fig_architecture", png(30, 10))
    assert len(media(once)) == 1 and len(media(twice)) == 1
    only = zipfile.ZipFile(io.BytesIO(twice)).read(media(twice)[0])
    assert only == png(30, 10)
    assert len(re.findall(r"<Relationship ", read(twice, "word/_rels/document.xml.rels"))) == 1
    assert read(twice, "word/document.xml").count("r:embed=") == 1


def test_the_svg_and_its_png_both_go_when_the_figure_is_redrawn(wc):
    both = wc.set_picture(docx(TEMPLATE), "fig_architecture", SVG, "image/svg+xml", fallback_png=png(40, 20))
    assert len(media(both)) == 2
    again = wc.set_picture(both, "fig_architecture", png(8, 8))
    assert len(media(again)) == 1 and read(again, "word/document.xml").count("r:embed=") == 1


def test_a_picture_another_place_still_uses_is_kept(wc):
    """The placeholder's image is also used by a second drawing in the document, and image2 by a header: neither is dropped. Undo: prune
    without looking at the other uses and this fails."""
    other = f'<w:p><w:r>{placeholder("rId1", doc_id=2)}</w:r></w:p>'
    out = wc.set_picture(docx(TEMPLATE + other, images=[png(8, 8)]), "fig_architecture", png(40, 20))
    assert "word/media/image1.png" in media(out) and 'Id="rId1"' in read(out, "word/_rels/document.xml.rels")
    # a header's own relationship to the same file keeps the part, though the document's goes
    header_rels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>')
    base = docx(TEMPLATE, images=[png(8, 8)])
    z = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base)) as zin, zipfile.ZipFile(z, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("word/_rels/header1.xml.rels", header_rels)
    kept = wc.set_picture(z.getvalue(), "fig_architecture", png(40, 20))
    assert "word/media/image1.png" in media(kept) and 'Id="rId1"' not in read(kept, "word/_rels/document.xml.rels")


def test_the_content_types_are_there_once(wc):
    out = wc.set_picture(docx(TEMPLATE), "fig_architecture", png())            # no image in the file: png is added
    types = read(out, "[Content_Types].xml")
    assert len(re.findall(r'Extension="png"', types)) == 1
    out = wc.set_picture(docx(TEMPLATE, images=[png()]), "fig_architecture", png())   # already there: not added again
    assert len(re.findall(r'Extension="png"', read(out, "[Content_Types].xml"))) == 1
    both = wc.set_picture(docx(TEMPLATE), "fig_architecture", SVG, "image/svg+xml", fallback_png=png(40, 20))
    types = read(both, "[Content_Types].xml")
    assert len(re.findall(r'Extension="png"', types)) == 1 and len(re.findall(r'Extension="svg" ContentType="image/svg\+xml"', types)) == 1
    xml = read(both, "word/document.xml")
    assert "asvg:svgBlip" in xml and xml.count("r:embed=") == 2


def test_without_a_placeholder_the_picture_takes_the_text_width_in_its_own_shape(wc):
    empty = f'<w:sdt><w:sdtPr><w:tag w:val="fig_x"/><w:picture/></w:sdtPr><w:sdtContent><w:p/></w:sdtContent></w:sdt>'
    sect = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1000" w:bottom="1440" w:left="1000"/></w:sectPr>'
    out = wc.set_picture(docx(empty, sect=sect), "fig_x", png(40, 20))
    cx, cy = map(int, re.search(r'<wp:extent cx="(\d+)" cy="(\d+)"', read(out, "word/document.xml")).groups())
    assert cx == (11906 - 2000) * 635 and cy == round(cx / 2)
    assert re.search(r"<w:sdtContent><w:p><w:r><w:drawing", read(out, "word/document.xml"))


def test_a_tag_that_is_not_a_picture_control_is_refused_in_words(wc):
    text = '<w:sdt><w:sdtPr><w:tag w:val="client"/><w:text/></w:sdtPr><w:sdtContent><w:p><w:r><w:t>x</w:t></w:r></w:p></w:sdtContent></w:sdt>'
    data = docx(TEMPLATE + text)
    with pytest.raises(wc.PictureError, match="'client' is a plain-text control, not a picture control"):
        wc.set_picture(data, "client", png())
    with pytest.raises(wc.PictureError, match="no control tagged 'nope'"):
        wc.set_picture(data, "nope", png())
    with pytest.raises(wc.PictureError, match="not a PNG"):
        wc.set_picture(data, "fig_architecture", b"GIF89a")
    with pytest.raises(wc.PictureError, match="cannot be put"):
        wc.set_picture(data, "fig_architecture", b"x", "image/jpeg")


REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_collabora_opens_the_result_and_makes_a_pdf(wc):
    from nova import filetext
    from nova.integrations import collabora
    data = docx(f'<w:p><w:r><w:t>Intro</w:t></w:r></w:p>{figure()}{CAPTION}', images=[png(8, 8)])
    out = wc.set_picture(data, "fig_architecture", png(80, 40))
    pdf = collabora.convert(out, "docx", "pdf", url=REAL, timeout=120)
    assert pdf and pdf[:5] == b"%PDF-" and filetext.pdf_page_count(pdf) == 1
    svg = wc.set_picture(data, "fig_architecture", SVG, "image/svg+xml", fallback_png=png(80, 40))
    pdf = collabora.convert(svg, "docx", "pdf", url=REAL, timeout=120)
    assert pdf and pdf[:5] == b"%PDF-"
