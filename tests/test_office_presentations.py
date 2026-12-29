"""Presentations (.pptx and .ppt) against a real Collabora Online (NOVA_TEST_COLLABORA_URL; scripts/test-collabora.sh
makes one on 127.0.0.1:19981). The test plays Collabora's side of WOPI against Nova (CheckFileInfo, PutFile) with real
files and the real discovery; the real Collabora reads the files, converts them to PDF and makes the .ppt. Skipped
without one. Slide text is invented."""

import json
import os
import zipfile
import io

import pytest

from conftest import M, dms_org, make_doc
from dmslib import EDITED_BY, collabora as cool, pptx_blank, opened
from nova import filetext
from nova.integrations import convert

REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()
pytestmark = [pytest.mark.integration,   # a real Collabora
              pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")]

EXTS = ["pptx", "ppt"]
EMPTY = '<a:p><a:endParaRPr lang="en-US"/></a:p>'


def deck(text: str) -> bytes:
    """The blank presentation with ``text`` as its one slide's title."""
    src, buf = zipfile.ZipFile(io.BytesIO(pptx_blank.blank())), io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            raw = src.read(info)
            if info.filename == "ppt/slides/slide1.xml":
                assert raw.decode().count(EMPTY) == 1
                raw = raw.decode().replace(EMPTY, f'<a:p><a:r><a:rPr lang="en-US"/><a:t>{text}</a:t></a:r></a:p>').encode()
            out.writestr(info, raw)
    return buf.getvalue()


def file_of(ext: str, text: str) -> bytes:
    """A presentation of kind ``ext`` saying ``text``: the .pptx made here, the .ppt made from it by the real Collabora."""
    data = deck(text)
    if ext == "pptx":
        return data
    out = convert.convert(data, "pptx", "ppt", url=REAL, timeout=120)
    assert out and not out.startswith(b"PK"), "Collabora did not make a .ppt"
    return out


def pdf_text(data: bytes, ext: str) -> str:
    pdf = convert.convert(data, ext, "pdf", url=REAL, timeout=120)
    assert pdf and pdf[:5] == b"%PDF-", f"Collabora did not make a PDF of the .{ext}"
    return filetext.text_of(pdf, "x.pdf") or ""


@pytest.fixture(autouse=True)
def code(monkeypatch):
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    convert.reset_conversion()
    yield
    convert.reset_conversion()


@pytest.fixture
def cooler():
    c = cool.Collabora(REAL, "http://hub.test", timeout=30)
    assert c.discovery(), "the real Collabora gave no discovery"
    return c


@pytest.fixture
def wopi(hub, cooler):
    dms_org(hub)
    return opened(hub, cooler), hub


def draft(hub, ext: str, text: str = "Quarterly review", status: str = "draft", who: str = "rana"):
    """A document holding a presentation, as ``(ref, blob, name)``; a released one is made by the installer."""
    keeper = M(hub, "rana")
    name = f"Review.{ext}"
    att = hub.add_file(keeper, "Document", file_of(ext, text), name, cool.mime_of(ext))
    actor = keeper if status == "draft" else {"id": "module:dms", "kind": "automation", "name": "Document control",
                                              "status": "active"}
    rec = make_doc(hub, actor, {"title": "Review", "status": status, "file": att})
    return f"Document/{rec['id']}", att["blob"], name


def call(w, hub, ref, blob, who, method="GET", body=b"", **headers):
    """One WOPI call as Collabora makes it (the real discovery names no proof keys, so none is checked): (status, headers, body)."""
    sess = w.open(M(hub, who), ref, "file", blob)
    token, _ = w.issue(M(hub, who), sess["_id"], write=True, origin="http://hub.test")
    path = f"/wopi/files/{sess['_id']}" + ("/contents" if method == "POST" else "")
    return w.handle(method, path, {"access_token": token}, {k.replace("_", "-"): v for k, v in headers.items()}, body,
                    f"{path}?access_token={token}")


def info(w, hub, ref, blob, who):
    code, _, body = call(w, hub, ref, blob, who)
    assert code == 200
    return json.loads(body)


def put(w, hub, ref, blob, body, who="rana"):
    return call(w, hub, ref, blob, who, "POST", body, x_cool_wopi_isexitsave="true")


# ------------------------------------------------------------------------------------------------------ discovery
def test_the_real_discovery_offers_the_presentation_actions(cooler):
    d = cooler.discovery()
    for ext in ("pptx", "ppt", "potx", "odp"):
        assert d.action(ext, "edit"), f"no edit action for .{ext}"
        assert d.action(ext, "view"), f"no view action for .{ext}"
    assert "/browser/" in d.action("ppt", "edit")  # S3: CODE 26.04 edits a .ppt, so Nova offers it to edit


@pytest.mark.parametrize("ext", EXTS)
def test_the_extension_is_one_nova_opens_in_the_editor(ext):
    assert ext in convert.OFFICE_EXTENSIONS and convert.extension(f"a.{ext}") == ext
    assert convert.extension("noname", cool.mime_of(ext)) == ext  # found by its type when the name says nothing
    assert cool.mime_of(ext) != "application/octet-stream"


# ------------------------------------------------------------------------------------------------------ CheckFileInfo
@pytest.mark.parametrize("ext", EXTS)
def test_a_draft_s_keeper_may_write_and_a_reader_may_not(wopi, ext):
    w, hub = wopi
    ref, blob, name = draft(hub, ext)
    got = info(w, hub, ref, blob, "rana")
    assert got["UserCanWrite"] is True and got["BaseFileName"] == name and got["Size"] > 0 and got["Version"] == blob
    assert info(w, hub, ref, blob, "jo")["UserCanWrite"] is False  # the front desk reads documents, does not write them
    assert put(w, hub, ref, blob, file_of(ext, "A reader's change"), who="jo")[0] == 403
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == blob


@pytest.mark.parametrize("ext", EXTS)
def test_a_released_presentation_is_read_only_and_refuses_a_save(wopi, ext):
    w, hub = wopi
    ref, blob, _ = draft(hub, ext, status="released")
    assert info(w, hub, ref, blob, "rana")["UserCanWrite"] is False
    assert put(w, hub, ref, blob, file_of(ext, "Changed after release"))[0] == 403
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == blob  # nothing was saved


# ------------------------------------------------------------------------------------------------------ PutFile
@pytest.mark.parametrize("ext", EXTS)
def test_a_save_with_changed_slide_text_is_a_new_version_and_the_old_one_stays(wopi, ext):
    w, hub = wopi
    ref, blob, name = draft(hub, ext, "Quarterly review")
    before = hub.record_history(M(hub, "rana"), ref)
    new = file_of(ext, "Quarterly review, second draft")
    code, _, _ = put(w, hub, ref, blob, new)
    assert code == 200
    history = hub.record_history(M(hub, "rana"), ref)
    assert len(history) == len(before) + 1 and history[0]["comment"] == EDITED_BY + "Rana Haddad"
    rec = hub.read_record(M(hub, "rana"), ref)
    assert rec["file"]["blob"] != blob and rec["file"]["name"] == name  # kept in the format it came in
    assert hub.read_file(M(hub, "rana"), ref, rec["file"]["blob"])[0] == new
    assert hub.read_file(M(hub, "rana"), ref, blob)[0] == file_of(ext, "Quarterly review")  # the old file is still there
    assert "second draft" in pdf_text(new, ext)


# ------------------------------------------------------------------------------------------------------ real conversion
@pytest.mark.parametrize("ext", EXTS)
def test_the_saved_file_converts_to_a_pdf_whose_text_is_read_back(wopi, ext):
    w, hub = wopi
    ref, blob, _ = draft(hub, ext, "Opening slide")
    put(w, hub, ref, blob, file_of(ext, "Budget outlook for the year"))
    rec = hub.read_record(M(hub, "rana"), ref)
    saved = hub.read_file(M(hub, "rana"), ref, rec["file"]["blob"])[0]
    text = pdf_text(saved, ext)
    assert "Budget outlook for the year" in text and "Opening slide" not in text


def test_a_ppt_is_read_through_the_converter_and_not_without_one(monkeypatch):
    data = file_of("ppt", "Safety moment")
    assert data[:4] != b"PK\x03\x04"
    text = filetext.text_of(data, "Review.ppt", cool.mime_of("ppt"))
    assert text and "Safety moment" in text  # _converted: .ppt to .odp by Collabora, then read
    assert "Safety moment" in (filetext.text_of(data, "x", cool.mime_of("ppt")) or "")  # by its type when the name says nothing
    monkeypatch.delenv("NOVA_COLLABORA_CONVERT_URL")
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    assert not (filetext.text_of(data, "Review.ppt") or "").count("Safety moment")  # with no Collabora it is not read
