"""Who saves a document that several people have open, against the test Collabora (``scripts/test-collabora.sh``): one who may
only read it never leaves it with something to save; what a writer types is saved with a reader beside them, by
Collabora's own autosave and as the writer leaves; and in a review a comment is saved and changed words are not (issue #517).

Each view is Collabora's own websocket (``CoolSocket``), joined with a token as the record's page issues it, and the hub's WOPI
endpoint is served to the container (``coedit_host.py``). The autosaves here are Collabora's (30 seconds after the last key), so
these tests take that long: each waits for the save itself, and only the first waits for something that must not come."""

import io
import time
import zipfile

import pytest

from conftest import M, dms_org, make_doc
from dmslib import COMMENTS_ONLY, coedit as ce, collabora as cool, opened
from dmstree import decide, doc as tree_doc, ref as tree_ref, space, status
from nova import filetext, office_write

import coedit_host as H
from test_dms_control import dms  # noqa: F401 - a fixture
from test_review_comments import DOCX, Review

pytestmark = pytest.mark.integration   # a real Collabora

WRITER, READER = "rana", "jo"
# a drop-down of Word's old form fields, which Collabora lets a view choose in without typing: "Spade" is chosen
DROP_DOWN = ('<w:p><w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="Tool"/><w:enabled/><w:ddList><w:result w:val="0"/>'
             '<w:listEntry w:val="Spade"/><w:listEntry w:val="Rake"/></w:ddList></w:ffData></w:fldChar></w:r><w:r>'
             '<w:instrText xml:space="preserve"> FORMDROPDOWN </w:instrText></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
CHOOSE_RAKE = 'formfieldevent {"type":"drop-down","cmd":"selected","data":"1"}'   # what Collabora's page sends for a choice
SAVED_WITHIN = 90.0      # an autosave comes about 35 seconds after the last key
FAILS_WITHIN = 45.0      # and a save that cannot be made was told of as long after the change
LEFT_OPEN = 80.0         # longer than two of the 36 seconds between the failed saves that were reported


def with_drop_down() -> bytes:
    """A Word file that begins with the drop-down."""
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(office_write.docx("Tools", [("p", "Tools are kept in the shed.")]))) as src, \
            zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "word/document.xml":
                data = data.replace(b"<w:body>", b"<w:body>" + DROP_DOWN.encode(), 1)
            out.writestr(i, data)
    return buf.getvalue()


class Open:
    """A document open in Collabora: who has joined it, what was saved, and what the file says."""

    def __init__(self, hub, ref):
        self.hub, self.ref, self.views = hub, ref, []
        self.w = opened(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
        self.host = H.WopiHost(self.w, ref)

    def join(self, who: str, write: bool):
        rec = self.hub.read_record(M(self.hub, who), self.ref)
        sess = self.w.open(M(self.hub, who), self.ref, "file", rec["file"]["blob"])
        token, ttl = self.w.issue(M(self.hub, who), sess["_id"], write=write, origin=self.w.cool.origin)
        sock = ce.CoolSocket(H.CODE_URL, self.w.cool.origin, deadline=time.monotonic() + 240)
        self.views.append(sock)
        sock.join(f"{self.w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={token}&access_token_ttl={ttl}")
        return sock

    def saved(self, who: str, **said) -> dict:
        """The next save by ``who`` that says ``said`` (``autosave="true"``), waited for while every view is read."""
        end = time.monotonic() + SAVED_WITHIN
        while time.monotonic() < end:
            for c in self.host.puts(who):
                if all(c[k] == v for k, v in said.items()):
                    return c
            for v in self.views:
                if v.sock:
                    v.pump(0.1)
            time.sleep(0.05)
        raise AssertionError(f"no save by {who} that says {said}: {self.host.puts()}")

    def words(self) -> str:
        """What the file says: the session's working copy (an autosave makes no version), else the record's."""
        sess = self.w.db.find({"ref": self.ref})[0]
        return filetext.document_words(self.hub.db.get_file(sess.get("working") or sess["base"])[0], sess["name"], DOCX)

    def close(self):
        for v in self.views:
            v.leave()
        self.host.stop()


@pytest.fixture
def tools(hub):
    H.require_collabora()
    dms_org(hub)
    att = hub.add_file(M(hub, WRITER), "Document", with_drop_down(), "Tools.docx", DOCX)
    rec = make_doc(hub, M(hub, WRITER), {"title": "Tools", "number": "SOP-041", "status": "draft", "file": att})
    doc = Open(hub, f"Document/{rec['id']}")
    try:
        yield doc
    finally:
        doc.close()


@pytest.fixture
def review(dms):  # noqa: F811
    """A Word document of sam's in review, its approval liam's to give."""
    H.require_collabora()
    doc = Open(dms, Review(dms).d)
    try:
        yield doc
    finally:
        doc.close()


@pytest.fixture
def in_force(dms):  # noqa: F811
    """A Word document of sam's that liam has approved: released, so nobody writes it, its keeper neither."""
    H.require_collabora()
    d = tree_ref(tree_doc(dms, "sam", "Tools", space(dms, "Policies"), ("Tools.docx", with_drop_down()), keeper="sam"))
    dms.update_record(M(dms, "sam"), d, {"status": "review"})
    decide(dms, d, "approve", "liam", workflow="dms-document")
    assert status(dms, d) == "released"
    doc = Open(dms, d)
    try:
        yield doc
    finally:
        doc.close()


def test_a_released_document_left_open_to_read_is_never_asked_to_be_saved(in_force):
    """The report of issue #517: a released Word document opened to read, Collabora trying every 36 seconds to save it. Its
    keeper, whose page asks for writing, and another reader have it open, choose in its drop-down and leave it. Undo: run this
    against ``collabora/code:26.04.5.2.1`` and it fails."""
    views = [in_force.join("sam", write=True), in_force.join("noor", write=False)]
    at = [v.send(CHOOSE_RAKE) for v in views]
    # every view is read while the time goes by, so what Collabora says to either of them is in its log
    end = time.monotonic() + LEFT_OPEN
    while time.monotonic() < end:
        for v in views:
            v.pump(1.0)
    for v, since in zip(views, at):
        assert not [m for m in v.log[since:] if m.startswith("error:") or m == "statechanged: .uno:ModifiedStatus=true"]
    assert in_force.host.puts() == [] and not in_force.w.db.find({"ref": in_force.ref})[0].get("working")


def test_a_readers_choice_in_a_drop_down_changes_nothing_and_no_save_fails(tools):
    """Collabora 26.04.5 took the choice, could not save it with a reader's view, and told them every 36 seconds "Document cannot
    be saved, please check your permissions". Undo: run this against ``collabora/code:26.04.5.2.1`` and it fails."""
    reader = tools.join(READER, write=False)
    at = reader.send(CHOOSE_RAKE)
    failed = reader.wait(lambda m: m.startswith("error:") and "savefailed" in m, FAILS_WITHIN, "a failed save", since=at,
                         required=False)
    assert failed is None
    assert not [m for m in reader.log[at:] if m == "statechanged: .uno:ModifiedStatus=true"]
    assert tools.host.puts() == [] and not tools.w.db.find({"ref": tools.ref})[0].get("working")


@pytest.mark.parametrize("first", ["the reader", "the writer"])
def test_what_a_writer_types_beside_a_reader_is_saved_by_itself_and_as_they_leave(tools, first):
    if first == "the reader":
        tools.join(READER, write=False)
    writer = tools.join(WRITER, write=True)
    if first == "the writer":
        tools.join(READER, write=False)
    writer.send("textinput id=0 text=Oiled.")
    assert tools.saved(WRITER, autosave="true")["code"] == 200
    assert "Oiled." in tools.words()
    at = writer.send("textinput id=0 text=Sharpened.")
    writer.wait(lambda m: m == "statechanged: .uno:ModifiedStatus=true", ce.STEP_SECONDS, "the second change", since=at)
    writer.leave()                                   # the reader still has it open
    assert tools.saved(WRITER, autosave="false")["code"] == 200
    assert "Oiled.Sharpened." in tools.words()
    assert [p["code"] for p in tools.host.puts()] == [200] * len(tools.host.puts())
    rec = tools.hub.read_record(M(tools.hub, WRITER), tools.ref)
    assert "Oiled.Sharpened." in filetext.document_words(tools.hub.db.get_file(rec["file"]["blob"])[0], "Tools.docx", DOCX)


def test_in_a_review_a_comment_is_saved_beside_a_reader_and_changed_words_are_not(review):
    """Undo: take the last refusal out of ``Wopi._check_words`` (a save and the version made of it both ask it) and the second
    save is kept."""
    review.join("noor", write=False)
    liam = review.join("liam", write=True)
    before = review.words()
    at = liam.send_uno(".uno:InsertAnnotation", {"Text": {"type": "string", "value": "Say who may sign people in."}})
    liam.wait(lambda m: ce._added_comment(m, "Say who may sign people in."), ce.STEP_SECONDS, "the comment", since=at)
    liam.save()
    assert review.saved("liam", autosave="false")["code"] == 200
    kept = review.hub.read_record(M(review.hub, "liam"), review.ref)["file"]["blob"]
    with zipfile.ZipFile(io.BytesIO(review.hub.db.get_file(kept)[0])) as z:
        assert b"Say who may sign people in." in z.read("word/comments.xml")
    assert review.words() == before and review.hub.revision_authors(review.ref) == {"sam"}
    review.host.calls.clear()
    at = liam.send("textinput id=0 text=Never.")
    liam.wait(lambda m: m == "statechanged: .uno:ModifiedStatus=true", ce.STEP_SECONDS, "the changed words", since=at)
    liam.save()
    assert review.saved("liam", autosave="false")["code"] == 403
    assert review.w.saves(review.ref, "file", kept) == {"saves": 2, "ok": False, "why": COMMENTS_ONLY}
    assert review.hub.read_record(M(review.hub, "liam"), review.ref)["file"]["blob"] == kept
