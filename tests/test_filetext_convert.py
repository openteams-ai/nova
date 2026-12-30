"""Collabora reading office files for agents: a fake convert-to server on 127.0.0.1, results read by the OpenDocument
reader (so sheets and slides keep their headings), failures falling back to the readers Nova has itself."""
import hashlib
import http.server
import io
import os
import threading
import zipfile
from types import SimpleNamespace

import pytest

from dmslib import collabora as cool, docfill
from nova import filetext, office_write, pdf, sources
from nova.integrations import convert as conv
from test_filetext_office import deck, small_xlsx, slide

REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()

NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
      'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
      'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
      'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
      'xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"')


def odf(kind: str, body: str) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("mimetype", conv.mime_of(kind))
        z.writestr("content.xml", f'<office:document-content {NS}><office:body>{body}</office:body>'
                                  f'</office:document-content>')
    return b.getvalue()


def cell(text: str, repeat: int = 1) -> str:
    rep = f' table:number-columns-repeated="{repeat}"' if repeat > 1 else ""
    return f'<table:table-cell{rep}><text:p>{text}</text:p></table:table-cell>' if text else f"<table:table-cell{rep}/>"


ODS = odf("ods", "<office:spreadsheet>"
          '<table:table table:name="Budget"><table:table-row>' + cell("Item") + cell("Cost") + "</table:table-row>"
          "<table:table-row>" + cell("Paint") + cell("", 2) + cell("12.50") + "</table:table-row>"
          "<table:table-row>" + cell("") + "</table:table-row></table:table>"
          '<table:table table:name="Notes"><table:table-row>' + cell("Second") + "</table:table-row></table:table>"
          "</office:spreadsheet>")

FRAME = '<draw:frame presentation:class="{kind}"><draw:text-box>{paras}</draw:text-box></draw:frame>'


def frame(kind: str, *paras: str) -> str:
    return FRAME.format(kind=kind, paras="".join(f"<text:p>{p}</text:p>" for p in paras))


ODP = odf("odp", "<office:presentation>"
          '<draw:page draw:name="page1">' + frame("title", "Welcome") + frame("outline", "Hello", "everyone")
          + frame("page-number", "1") + "<presentation:notes>" + frame("notes", "Say hi") + "</presentation:notes>"
          "</draw:page>"
          '<draw:page draw:name="page2"><draw:custom-shape><text:p>Shape words</text:p></draw:custom-shape><draw:frame><table:table><table:table-row>' + cell("Plan") + cell("Cost")
          + "</table:table-row></table:table></draw:frame></draw:page></office:presentation>")

ODT = odf("odt", "<office:text><text:h text:outline-level=\"1\">Letter</text:h><text:p>Dear all</text:p></office:text>")


class Fake:
    """A convert-to server: ``results`` maps the target format to the bytes it answers with. A file that holds ``stuck`` is
    answered only when the test is over. ``busy``: the first so many requests are refused as a busy Collabora refuses one,
    before it has read the file."""

    def __init__(self, results: dict, status: int = 200, delay: float = 0.0, stuck: bytes = b"", busy: float = 0):
        self.results, self.status, self.delay, self.requests, self.stuck = results, status, delay, [], stuck
        self.busy, self.refused = busy, 0
        self.release = threading.Event()  # set at the end: a delayed answer is let go then, not by a clock
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                if outer.refused < outer.busy:
                    outer.refused += 1
                    self.send_response(503)
                    self.send_header("Retry-After", "5")
                    self.end_headers()
                    return self.wfile.write(b"too many conversions are running")
                n = int(self.headers.get("Content-Length") or 0)
                outer.requests.append({"path": self.path, "type": self.headers.get("Content-Type", ""),
                                       "body": self.rfile.read(n)})
                outer.release.wait(30.0 if outer.stuck and outer.stuck in outer.requests[-1]["body"] else outer.delay)
                target = self.path.rsplit("/", 1)[-1]
                data = outer.results.get(target, b"")
                try:
                    self.send_response(outer.status)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass  # the reader gave up (a timeout test)

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake(monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL"):
        monkeypatch.delenv(k, raising=False)
    conv.reset_conversion()
    made = []

    def make(results, **kw):
        f = Fake(results, **kw)
        made.append(f)
        monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", f.url)
        return f

    yield make
    for f in made:
        f.close()
    conv.reset_conversion()


def test_the_multipart_request(fake):
    f = fake({"ods": ODS})
    secret = b"BIFF-bytes-of-an-xls"
    text = filetext.text_of(secret, "Quarterly report 2026.xls")
    assert text == "Budget\n   | A | B | C | D\n1 | Item | Cost\n2 | Paint |  |  | 12.50\nNotes\n   | A\n1 | Second"
    (req,) = f.requests
    assert req["path"] == "/cool/convert-to/ods"
    assert req["type"].startswith("multipart/form-data; boundary=")
    boundary = req["type"].split("boundary=")[1].encode()
    assert req["body"].startswith(b"--" + boundary + b"\r\n") and req["body"].endswith(b"--" + boundary + b"--\r\n")
    head, _, rest = req["body"].partition(b"\r\n\r\n")
    assert b'name="data"; filename="file.xls"' in head  # the field is `data`, the name is made up
    assert b"Quarterly" not in req["body"]
    assert rest.startswith(secret + b"\r\n--" + boundary)


def test_ods_and_odp_results_keep_their_headings(fake):
    fake({"ods": ODS, "odp": ODP})
    got = filetext.blocks_of(b"x", "b.xls")
    assert [(b["level"], b["text"]) for b in got["blocks"] if b["level"]] == [(1, "Budget"), (1, "Notes")]
    assert sources.passages(got["blocks"])[0]["heads"] == "Budget"
    assert filetext.text_of(b"x", "deck.ppt") == "\n".join([
        "Slide 1: Welcome", "Hello", "everyone", "Notes", "Say hi", "Slide 2", "Shape words", "Plan | Cost"])
    got = filetext.blocks_of(b"x", "deck.ppt")
    assert [b["text"] for b in got["blocks"] if b["level"] == 1] == ["Slide 1: Welcome", "Slide 2"]


def test_text_documents_and_drawings(fake):
    f = fake({"odt": ODT, "pdf": pdf.render("Plan of the shop", "Door at the north wall")})
    assert filetext.text_of(b"x", "letter.doc") == "Letter\nDear all"
    assert filetext.text_of(b"x", "letter.bin", "application/rtf") == "Letter\nDear all"
    text = filetext.text_of(b"x", "shop.vsdx")
    assert "Door at the north wall" in text
    assert [r["path"].rsplit("/", 1)[-1] for r in f.requests] == ["odt", "odt", "pdf"]


def test_xlsx_goes_to_collabora_and_falls_back_when_it_fails(fake, caplog):
    f = fake({"ods": ODS})
    assert filetext.text_of(small_xlsx(), "b.xlsx").startswith("Budget\n   | A | B | C | D\n1 | Item | Cost\n2 | Paint")  # Collabora's reading
    assert len(f.requests) == 1
    f.status = 500
    with caplog.at_level("WARNING", logger="nova.collabora"):
        native = filetext.text_of(small_xlsx(), "private-name.xlsx")
    assert native.startswith("Budget\n   | A | B | C | D\n1 | Item | Total cost")  # Nova's own reader
    assert [r.getMessage() for r in caplog.records] == ["Collabora could not convert a .xlsx file (HTTP 500)"]
    assert filetext.text_of(b"old", "a.xls") is None  # no reader of its own for it
    assert filetext.blocks_of(b"old", "a.xls") is None


def test_a_timeout_falls_back_and_is_logged(fake, monkeypatch, caplog):
    fake({"odp": ODP}, delay=30.0)  # answers only when the test is over: the 0.2 s timeout comes first, whatever the load
    monkeypatch.setattr(conv, "CONVERT_TIMEOUT", 0.2)
    deck_bytes = deck(["s.xml"], {"s.xml": slide("Native", ["words"])})
    with caplog.at_level("WARNING", logger="nova.collabora"):
        assert filetext.text_of(deck_bytes, "secret-plans.pptx") == "Slide 1: Native\nwords"
    assert [r.getMessage() for r in caplog.records] == ["Collabora could not convert a .pptx file (timeout)"]


def test_a_file_that_stalled_the_converter_is_not_sent_again_for_a_while_and_stops_no_other(fake, monkeypatch):
    f = fake({"odt": ODT}, stuck=b"STUCK")
    monkeypatch.setattr(conv, "CONVERT_TIMEOUT", 0.2)
    stuck, sha = b"STUCK old words", hashlib.sha256(b"STUCK old words").hexdigest()
    assert filetext.text_of(stuck, "a.doc") is None and conv.failed(sha, "odt") == "timeout"
    monkeypatch.setattr(conv, "CONVERT_TIMEOUT", 20.0)
    assert filetext.text_of(b"other old words", "b.doc") == "Letter\nDear all"       # the next file is sent and read
    assert filetext.text_of(stuck, "a.doc") is None and filetext.blocks_of(stuck, "renamed.doc") is None
    assert len(f.requests) == 2                                                       # the stuck one was sent once
    f.stuck = b""
    conv.forget(sha)                                                                  # asked for by a person
    assert filetext.text_of(stuck, "a.doc") == "Letter\nDear all" and conv.failed(sha, "odt") == ""
    f.stuck = b"STUCK"
    monkeypatch.setattr(conv, "CONVERT_TIMEOUT", 0.2)
    monkeypatch.setattr(conv, "STALLED_FOR", 0.0)                                     # and once the while is over
    assert filetext.text_of(stuck, "a.doc") is None and filetext.text_of(stuck, "a.doc") is None
    assert len(f.requests) == 5


def test_an_answer_that_is_an_error_is_no_reason_to_wait(fake):
    f = fake({}, status=500)
    assert filetext.text_of(b"old", "a.doc") is None and filetext.text_of(b"old", "a.doc") is None
    assert len(f.requests) == 2 and conv.failed(hashlib.sha256(b"old").hexdigest(), "odt") == "HTTP 500"


@pytest.mark.parametrize("size", [3, 12 * 1024 * 1024], ids=["small", "refused-before-it-was-all-sent"])
def test_a_busy_collabora_is_asked_again_until_it_has_a_place(fake, monkeypatch, caplog, size):
    """Undo: take a 503 as a refusal of the file, or a connection it closed while the file was sent as one that was never made."""
    monkeypatch.setattr(conv, "BUSY_PAUSE", (0.01, 0.02))
    f = fake({"odt": ODT}, busy=2)
    old = b"old" + b"-" * (size - 3)
    with caplog.at_level("WARNING", logger="nova.collabora"):
        assert filetext.text_of(old, "a.doc") == "Letter\nDear all"
    assert f.refused == 2 and len(f.requests) == 1 and old in f.requests[0]["body"]
    assert conv.failed(hashlib.sha256(old).hexdigest(), "odt") == "" and not conv.is_down() and not caplog.records


def test_a_collabora_that_stays_busy_is_given_up_after_a_while_and_is_not_called_down(fake, monkeypatch, caplog):
    monkeypatch.setattr(conv, "BUSY_PAUSE", (0.01, 0.02))
    monkeypatch.setattr(conv, "BUSY_FOR", 0.2)
    f = fake({"odt": ODT}, busy=float("inf"))
    with caplog.at_level("WARNING", logger="nova.collabora"):
        assert filetext.text_of(b"old", "a.doc") is None
    assert [r.getMessage() for r in caplog.records] == ["Collabora could not convert a .doc file (busy)"]
    assert f.refused >= 2 and conv.failed(hashlib.sha256(b"old").hexdigest(), "odt") == "busy" and not conv.is_down()
    f.busy = 0
    assert filetext.text_of(b"old", "a.doc") == "Letter\nDear all"    # the same file is sent at once when it is asked for again


def test_waiting_for_a_place_leaves_half_of_the_time_a_caller_gives(fake, monkeypatch):
    slept = []
    clock = [100.0]
    monkeypatch.setattr(conv, "time", SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda s: (slept.append(s), clock.__setitem__(0, clock[0] + s))))
    fake({"odt": ODT}, busy=float("inf"))
    assert conv.convert(b"old", "doc", "odt", timeout=6) is None and slept == [0.5, 1.0, 1.5]
    slept.clear()
    assert conv.convert(b"old", "doc", "odt") is None and slept[:4] == [0.5, 1.0, 2.0, 2.0] and sum(slept) == conv.BUSY_FOR


# ---------------------------------------------------------------------------------- a Word file that ends in a table
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
TABLE = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Spade</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
SECT = '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
ADDED = f'<p xmlns="{W}"/>'


def word(body: str, head: str = '<?xml version="1.0" encoding="UTF-8"?>') -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", f'{head}<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'.encode())
        z.writestr("word/styles.xml", "<kept/>")
    return b.getvalue()


def body_of(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.read("word/styles.xml") == b"<kept/>"
        return z.read("word/document.xml").decode().split("<w:body>")[1].split("</w:body>")[0]


@pytest.mark.parametrize("before, after", [
    (TABLE, SECT), (TABLE, ""), ("<w:p/>" + TABLE + TABLE, SECT),
    (TABLE + '<w:bookmarkEnd w:id="1"/>', SECT),                                             # a mark is no paragraph
    (f"<w:sdt><w:sdtContent>{TABLE}</w:sdtContent></w:sdt>", SECT),                          # nor is the control around it
    ("<w:p><w:r><w:t>Été</w:t></w:r></w:p>" + TABLE, SECT),                                  # (bytes are counted, not letters)
])
def test_a_word_file_that_ends_in_a_table_is_given_the_paragraph_word_would_have_written(before, after):
    assert body_of(conv.with_last_paragraph(word(before + after))) == before + ADDED + after


@pytest.mark.parametrize("data", [
    word(TABLE + "<w:p/>" + SECT), word("<w:p/>"), word(""), word(SECT),
    word(TABLE.replace("</w:tc>", TABLE + "</w:tc>") + "<w:p/>"),                            # a cell's own table is not the body's end
    word(TABLE, head='<?xml version="1.0" encoding="ISO-8859-1"?>'),
    word(TABLE, head='<!DOCTYPE x>'), word(TABLE + "</w:p>"), b"not a zip", b""])
def test_any_other_file_is_sent_as_it_is(data):
    assert conv.with_last_paragraph(data) is data


def test_only_the_copy_that_is_sent_is_given_the_paragraph(fake):
    f, data = fake({"odt": ODT}), word(TABLE + SECT)
    for name in ("a.docm", "a.dotx"):
        assert filetext.text_of(data, name) == "Letter\nDear all"
    assert filetext.text_of(data, "a.doc") == "Letter\nDear all"                             # (not one of Word's zipped kinds)
    sent = [r["body"].split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0] for r in f.requests]
    assert [body_of(s) for s in sent] == [TABLE + ADDED + SECT, TABLE + ADDED + SECT, TABLE + SECT]
    assert filetext.text_of(data, "a.docx", "application/msword") == "Spade" and len(f.requests) == 3   # Nova reads a .docx itself, whatever it is said to be


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_a_real_collabora_makes_text_of_a_word_file_that_ends_in_a_table():
    """Sent as it is, this one never comes back (CODE 26.04.5.2 and 26.04.7.1; only the conversion to text does that)."""
    b = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(office_write.docx("Tools", [("p", "In the shed:")]))) as src, zipfile.ZipFile(b, "w") as z:
        for i in src.infolist():
            data = src.read(i)
            z.writestr(i, data.replace(b"<w:sectPr", TABLE.encode() + b"<w:sectPr", 1) if i.filename == "word/document.xml" else data)
    assert conv.with_last_paragraph(b.getvalue()) != b.getvalue()
    words = conv.convert(b.getvalue(), "docx", "txt", url=REAL, timeout=30)
    assert words and "Spade" in words.decode() and "In the shed:" in words.decode()


def test_unreachable_collabora_is_not_asked_again_for_a_while(monkeypatch, caplog):
    conv.reset_conversion()
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:1")  # nothing listens there
    with caplog.at_level("WARNING", logger="nova.collabora"):
        assert filetext.text_of(b"x", "a.xls") is None
        assert filetext.text_of(b"x", "b.doc") is None
    assert [r.getMessage() for r in caplog.records] == ["Collabora could not convert a .xls file (unreachable)"]
    conv.reset_conversion()


def test_no_server_configured_uses_only_the_native_readers(fake, monkeypatch):
    f = fake({"ods": ODS})
    monkeypatch.delenv("NOVA_COLLABORA_CONVERT_URL")
    assert filetext.text_of(small_xlsx(), "b.xlsx").startswith("Budget\n   | A | B | C | D\n1 | Item | Total cost")
    assert filetext.text_of(b"x", "a.xls") is None
    assert f.requests == []


def test_the_url_settings(monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL"):
        monkeypatch.delenv(k, raising=False)
    assert conv.convert_url() is None
    monkeypatch.setenv("NOVA_COLLABORA_URL", "https://office.example.ca/")
    assert conv.convert_url() == "https://office.example.ca"
    monkeypatch.setenv("NOVA_COLLABORA_DISCOVERY_URL", "http://collabora:9980")
    assert conv.convert_url() == "http://collabora:9980"
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:9999/")
    assert conv.convert_url() == "http://127.0.0.1:9999"


def test_the_convert_url_alone_leaves_the_office_buttons_off(monkeypatch):
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:9999")
    assert cool.Collabora.from_env() is None  # the one gate the pages and WOPI check
    monkeypatch.setenv("NOVA_COLLABORA_URL", "http://127.0.0.1:9999")
    assert cool.Collabora.from_env() is not None


def test_a_file_over_the_upload_cap_is_not_sent(fake, monkeypatch):
    f = fake({"ods": ODS})
    monkeypatch.setattr(conv, "MAX_UPLOAD", 10)
    assert filetext.text_of(b"x" * 11, "a.xls") is None and f.requests == []


def test_a_result_over_the_cap_is_refused(fake, monkeypatch, caplog):
    fake({"ods": ODS})
    monkeypatch.setattr(conv, "MAX_CONVERTED", 100)
    with caplog.at_level("WARNING", logger="nova.collabora"):
        assert filetext.text_of(b"x", "a.xls") is None
    assert caplog.records[0].getMessage() == "Collabora could not convert a .xls file (result too large)"


def test_native_formats_are_never_converted(fake):
    f = fake({"ods": ODS})
    assert filetext.text_of(ODT, "a.odt") == "Letter\nDear all"
    assert filetext.text_of(ODS, "a.ods").startswith("Budget\n   | A | B | C | D\n1 | Item | Cost")  # an .ods read here has its headings too
    assert filetext.text_of(b"plain words", "a.txt") == "plain words"
    assert f.requests == []


def test_an_empty_index_is_read_again_when_collabora_could_read_it(fake, monkeypatch):
    row = {"note": "it has no words Nova can read (a picture or a scan)", "at": "2026-01-01T00:00:00Z"}
    d = {"kind": "file", "name": "old.xls", "contentType": ""}
    assert sources._read_again(row, d) is False  # no Collabora configured
    fake({})
    assert sources._read_again(row, d) is True  # Collabora now, and the last try was long ago
    assert sources._read_again({**row, "at": sources._now()}, d) is False  # just tried
    assert sources._read_again({**row, "note": ""}, d) is False  # it had words
    assert sources._read_again(row, {**d, "name": "photo.png"}) is False  # a kind Collabora does not convert


def test_collabora_still_names_what_convert_holds_and_shares_its_pause(monkeypatch):
    """The editor's callers still import the conversion names from ``collabora``: they are ``convert``'s own, and its template
    calls stop for the same pause after the converter could not be reached."""
    for name in ("convert", "convert_url", "convert_target", "reset_conversion", "extension", "mime_of", "OFFICE_EXTENSIONS"):
        assert getattr(cool, name) is getattr(conv, name), name
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:9")
    conv.reset_conversion()
    conv.note_down()
    with pytest.raises(docfill.CollaboraError, match="could not be reached a moment ago"):
        docfill.structure(b"x", "docx")
    conv.reset_conversion()


def test_ods_rows_are_numbered_past_repeated_empty_rows():
    ods = odf("ods", "<office:spreadsheet>"
              '<table:table table:name="Rates"><table:table-row>' + cell("Rate") + "</table:table-row>"
              '<table:table-row table:number-rows-repeated="3"><table:table-cell/></table:table-row>'
              "<table:table-row>" + cell("", 2) + cell("Fee") + "</table:table-row></table:table>"
              "</office:spreadsheet>")
    assert filetext.text_of(ods, "r.ods") == "Rates\n   | A | B | C\n1 | Rate\n5 |  |  | Fee"
