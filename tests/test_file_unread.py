"""A file whose words could not be read is noted on the file, and its record says so, with Try again (issue #485). The rules are
tried on a stand-in for the hub's store; one walk goes through a hub, an agent's reading and the record's page."""

import hashlib
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from conftest import M, dms_org, make_doc
from nova import sources
from nova.hub import Hub
from nova.integrations import convert as conv
from nova.mentions import mentions_of
from nova.web.records_pages import RecordPages
from nova.web.server import App

from test_filetext_convert import ODS, ODT, fake  # noqa: F401 - a stand-in converter
from test_filetext_office import small_xlsx
from test_office import _page

OLD = b"STUCK old words"


class Files:
    """The store's file notes, and nothing else."""

    def __init__(self):
        self.meta: dict[str, dict] = {}

    def file_meta(self, blob):
        return self.meta.get(blob)

    def note_unread(self, blob, note):
        self.meta[blob] = {"unread": note} if note else {}


@pytest.fixture
def reader(fake, monkeypatch, frozen_clock):  # noqa: F811
    """``(read, note, server)``: ``Hub.file_words`` over a store of notes alone; the converter's memory is emptied before each
    reading, as in another process."""
    server = fake({"odt": ODT, "ods": ODS}, stuck=b"STUCK")
    monkeypatch.setattr(conv, "CONVERT_TIMEOUT", 0.2)
    hub = SimpleNamespace(db=Files())

    def read(data, name):
        conv.reset_conversion()
        return Hub.file_words(hub, hashlib.sha256(data).hexdigest(), data, name)

    return read, lambda data, name: Hub.unread(hub, {"blob": hashlib.sha256(data).hexdigest(), "name": name}), server, hub.db


def test_a_file_that_stalls_the_converter_is_noted_and_no_process_sends_it_again_for_a_while(reader, monkeypatch):
    read, note, server, db = reader
    assert read(OLD, "a.doc") is None
    assert note(OLD, "a.doc") == {"why": "timeout", "at": "2026-12-08T17:00:00Z", "until": "2026-12-08T18:00:00+00:00", "words": False}
    assert read(OLD, "a.doc") is None and len(server.requests) == 1
    server.stuck = b""
    db.note_unread(hashlib.sha256(OLD).hexdigest(), None)     # Try again, in whichever process
    assert read(OLD, "a.doc") == "Letter\nDear all" and note(OLD, "a.doc") is None


def test_the_while_ends_and_a_file_that_is_read_loses_its_note(reader, monkeypatch):
    read, note, server, db = reader
    monkeypatch.setattr(conv, "STALLED_FOR", 0.0)
    assert read(OLD, "a.doc") is None and note(OLD, "a.doc")
    server.stuck = b""
    assert read(OLD, "a.doc") == "Letter\nDear all" and note(OLD, "a.doc") is None and len(server.requests) == 2


def test_any_failure_is_said_and_only_a_stall_is_waited_out(reader):
    read, note, server, db = reader
    server.status = 500
    assert read(b"old words", "a.doc") is None and note(b"old words", "a.doc")["why"] == "HTTP 500"
    server.status = 200
    assert read(b"old words", "a.doc") == "Letter\nDear all" and note(b"old words", "a.doc") is None


def test_a_file_nova_reads_some_other_way_is_not_said_to_be_unread(reader):
    """A stalled workbook is read by Nova itself; it is not sent again for a while either, and nobody is told anything."""
    read, note, server, db = reader
    book = small_xlsx()
    server.stuck = b"PK"
    words = read(book, "a.xlsx")
    assert words and note(book, "a.xlsx") is None and db.meta[hashlib.sha256(book).hexdigest()]["unread"]["words"] is True
    assert read(book, "a.xlsx") == words and len(server.requests) == 1


def test_a_kind_nova_reads_or_has_no_words_for_is_never_noted(reader):
    read, note, server, db = reader
    assert read(b"plain", "a.txt") == "plain" and read(b"\x89PNG", "a.png") is None and read(b"not a zip", "a.docx") is None
    assert db.meta == {} and server.requests == []


def test_where_no_converter_is_set_up_nothing_is_said(reader, monkeypatch):
    """Not even of a file that stalled one which has been taken away: Try again could do nothing about it."""
    read, note, server, db = reader
    assert read(OLD, "a.doc") is None and note(OLD, "a.doc")
    monkeypatch.delenv("NOVA_COLLABORA_CONVERT_URL")
    assert note(OLD, "a.doc") is None
    assert read(b"other old words", "b.doc") is None and len(db.meta) == 1


def test_the_note_and_try_again_stand_under_the_file():
    hub = SimpleNamespace(unread=lambda a: a.get("note"), engine=SimpleNamespace(zone=lambda: ZoneInfo("America/Halifax")))
    page, rec, blob = SimpleNamespace(hub=hub), {"resourceType": "Document", "id": "d1"}, "a" * 64
    html = RecordPages._unread_html(page, rec, {"blob": blob, "note": {"at": "2026-12-08T17:00:00Z"}})
    assert "Its words could not be read, so search and agents don't see them." in html and "13:00" in html
    assert f'method="post" action="/records/Document/d1/files/{blob}/read"' in html and ">Try again</button>" in html
    assert RecordPages._unread_html(page, rec, {"blob": blob}) == ""
    busy = RecordPages._unread_html(page, rec, {"blob": blob, "note": {"at": "2026-12-08T17:00:00Z", "why": "busy"}})
    assert "could not be read because the document converter was busy, so search and agents don't see them." in busy


def test_an_unread_file_is_said_on_its_record_until_try_again_reads_it(hub, fake, monkeypatch):  # noqa: F811
    server = fake({"odt": ODT}, stuck=b"STUCK")
    monkeypatch.setattr(conv, "CONVERT_TIMEOUT", 0.2)
    dms_org(hub)
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", OLD, "Old notes.doc", "application/msword")
    ref = "Document/" + make_doc(hub, rana, {"title": "Old notes", "status": "draft", "file": att})["id"]
    app, said = App(hub, dev=True), "Its words could not be read"
    page = lambda path="", **kw: _page(app, f"/records/{ref}{path}", **kw)  # noqa: E731
    assert said not in page()[2].decode()                     # nobody has asked for them yet
    d = {"kind": "file", "key": f"{ref}#file:{att['blob'][:16]}", "ref": ref, "title": "Old notes", **att}
    row = sources.index_doc(hub, d)
    assert row["note"] == "its words could not be read" and not row["words"]
    assert mentions_of(hub).file_text(rana, ref, "file", "Old notes.doc")["available"] is False
    assert said in page()[2].decode() and len(server.requests) == 1
    # Try again: still stuck, so it is sent (a person asked) and still said
    assert page(f"/files/{att['blob']}/read", method="POST")[0] == 303 and len(server.requests) == 2
    assert said in page()[2].decode()
    server.stuck = b""
    assert page(f"/files/{att['blob']}/read", method="POST")[0] == 303
    assert said not in page()[2].decode()
    assert mentions_of(hub).file_text(rana, ref, "file", "Old notes.doc")["text"] == "Letter\nDear all"
    assert sources.index_doc(hub, d)["note"] == ""            # an agent's sources have it at once, not five minutes later
    assert hub.db.get_file(att["blob"])[0] == OLD             # the stored file is as it was
    assert page("/files/" + "b" * 64 + "/read", method="POST")[0] == 404
