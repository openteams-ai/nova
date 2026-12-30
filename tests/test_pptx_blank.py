"""The blank .pptx (``connectors/collabora/lib/pptx_blank.py``, issue #120 phase 0): a valid package with the parts PowerPoint and
Impress need, the same bytes every time. The last test asks a real Collabora (NOVA_TEST_COLLABORA_URL) to open it and
make a PDF, and is skipped without one."""

import io
import os
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from dmslib import pptx_blank

REQUIRED = ["[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels",
            "ppt/slideMasters/slideMaster1.xml", "ppt/slideLayouts/slideLayout1.xml", "ppt/slides/slide1.xml",
            "ppt/theme/theme1.xml"]
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"


def parts() -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(pptx_blank.blank()))


def test_the_blank_is_a_zip_with_the_required_parts_all_well_formed():
    z = parts()
    assert z.testzip() is None
    assert set(REQUIRED) <= set(z.namelist())
    for name in z.namelist():
        ET.fromstring(z.read(name))   # raises on a part that is not XML
    root = ET.fromstring(z.read("ppt/presentation.xml"))
    P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    assert len(root.findall(f".//{P}sldId")) == 1 and len(root.findall(f".//{P}sldMasterId")) == 1


def test_every_part_has_a_content_type_and_every_relationship_target_is_there():
    z = parts()
    types = z.read("[Content_Types].xml").decode()
    for name in z.namelist():
        if name == "[Content_Types].xml" or name.endswith(".rels"):
            continue
        assert f'PartName="/{name}"' in types, name
    for name in [n for n in z.namelist() if n.endswith(".rels")]:
        base = posixpath.dirname(posixpath.dirname(name))
        for rel in ET.fromstring(z.read(name)).findall(REL):
            assert posixpath.normpath(posixpath.join(base, rel.get("Target"))) in z.namelist(), (name, rel.get("Target"))


def test_the_same_bytes_every_time():
    assert pptx_blank.blank() == pptx_blank.blank()
    assert {i.date_time for i in parts().infolist()} == {(1980, 1, 1, 0, 0, 0)}   # a fixed date, not the clock


def test_the_named_fixture_keeps_its_field_names():
    """tests/data/pptx-named-fields.pptx: an invented two-shape slide, the input of the spike's shape-name check (docs/plans/powerpoint.md)."""
    z = zipfile.ZipFile(os.path.join(os.path.dirname(__file__), "data", "pptx-named-fields.pptx"))
    names = re.findall(r'<p:cNvPr id="\d+" name="(fill_\w+)"', z.read("ppt/slides/slide1.xml").decode())
    assert names == ["fill_title", "fill_owner"]


REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_collabora_opens_the_blank_and_makes_a_pdf():
    from nova import filetext
    from dmslib import collabora
    pdf = collabora.convert(pptx_blank.blank(), "pptx", "pdf", url=REAL, timeout=120)
    assert pdf and pdf[:5] == b"%PDF-" and filetext.pdf_page_count(pdf) == 1
