"""An ``@name`` in a comment of a spreadsheet or a presentation tells the person named (#75, phase 2b). Collabora writes no
link and no reply in these comments, only the words the person typed, so the name is read against the members the editor
offers for the record. The files in ``tests/data/file-comments/code-sheets-mentions*`` were made by Collabora CODE 26.04
(two authors, "Avery Tremblay" and "Tom Wilson", invented); ``-resaved`` is the same file after another session saved it."""

import io
import json
import pathlib
import zipfile

import pytest

from conftest import M, make_doc
from nova.hub import member_ref
from nova import filecomments
from nova.integrations import collabora as cool
from nova.integrations.wopi import Wopi
from nova.web.server import App

from test_office import _page, docs, mock_cool  # noqa: F401 - the fixtures of the office tests
from test_office_comments import _kept, _notices

DATA = pathlib.Path(__file__).parent / "data" / "file-comments"
KINDS = ("xlsx", "ods", "pptx", "odp")
PART = {"xlsx": "xl/comments1.xml", "ods": "content.xml", "pptx": "ppt/comments/comment1.xml", "odp": "content.xml"}
AGENT = "scribe-agent"
LOEXT = "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"


def _fixture(ext: str, resaved: bool = False) -> bytes:
    return (DATA / f"code-sheets-mentions{'-resaved' if resaved else ''}.{ext}").read_bytes()


def _rewrite(data: bytes, ext: str, change) -> bytes:
    """``data`` with ``change`` applied to the text of the part that holds its comments."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for i in src.infolist():
            body = src.read(i)
            if i.filename == PART[ext]:
                body = change(body.decode()).encode()
            dst.writestr(i, body)
    return out.getvalue()


def _say(data: bytes, ext: str, old: str, new: str) -> bytes:
    got = _rewrite(data, ext, lambda s: s.replace(old, new))
    assert got != data, "nothing to change"
    return got


@pytest.fixture
def sheets(docs):
    """Whom the files mention exist: Sarah Martin (jo) and Avery Tremblay (liam); the saver is Rana Haddad."""
    hub, _, _ = docs
    for mid, name in (("jo", "Sarah Martin"), ("liam", "Avery Tremblay")):
        hub.db.members.update({"_id": mid}, {"$set": {"name": name}})
    return hub, Wopi(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))


def _record(hub, ext: str, data: bytes) -> tuple[str, str]:
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", data, f"Plan.{ext}", cool.mime_of(ext))
    rec = make_doc(hub, rana, {"title": f"Plan {ext}", "number": f"SOP-9{KINDS.index(ext)}", "status": "draft", "file": att})
    return f"Document/{rec['id']}", att["blob"]


def _unmatched(hub, ref):
    return hub.db.events.find({"action": "mention.unmatched", "subject": ref})


# ------------------------------------------------------------------------------------------ reading the files
@pytest.mark.parametrize("ext", KINDS)
def test_the_comments_of_a_file_collabora_wrote_are_read_with_author_and_words(ext):
    got = filecomments.comments_in(_fixture(ext), ext)
    assert [(c["author"], c["text"], c["links"], c["parent"]) for c in got] == [
        ("Avery Tremblay", "@Sarah Martin please check the quantity", [], ""),
        ("Tom Wilson", "@Avery Tremblay and @Sarah Martin, ok for Friday?", [], "")]
    assert all(len(c["key"]) == 16 and c["sent_key"] != c["key"] for c in got)
    # another save by Collabora renumbers its own ids but changes no key
    assert [c["sent_key"] for c in filecomments.comments_in(_fixture(ext, True), ext)] == [c["sent_key"] for c in got]


def test_one_list_names_the_kinds_whose_comments_are_read():
    assert set(filecomments.READ_KINDS) == {"docx", "odt", *KINDS}
    for ext in filecomments.READ_KINDS:
        assert filecomments.reads(ext) and filecomments.reads(ext.upper())
    for ext in ("doc", "rtf", "txt", "xls", "ppt", "csv", ""):
        assert not filecomments.reads(ext) and filecomments.comments_in(_fixture("xlsx"), ext) == []


def test_a_name_is_read_against_the_offered_members_longest_first_and_unmatched_says_why():
    people = [{"id": "s", "name": "Sarah"}, {"id": "sm", "name": "Sarah Martin"}, {"id": "t1", "name": "Tom Wilson"},
              {"id": "t2", "name": "tom  wilson"}]
    named = filecomments.named
    assert named("@Sarah Martin, see @sarah.", people) == (["sm", "s"], [])
    assert named("@Sarah Martinez", people) == (["s"], [])  # a name ends at a word end: this is Sarah, then a word
    assert named("@Tom Wilson", people) == ([], ["several"])  # two people of the one name
    assert named("@Zed Nobody and a@Sarah and @ alone and @", people) == ([], ["none"])  # an address is no mention
    assert named("no one", people) == ([], [])


# ------------------------------------------------------------------------------------------ a save Nova keeps
@pytest.mark.parametrize("ext", KINDS)
def test_a_mention_in_a_comment_tells_the_person_once_and_a_second_save_does_not(sheets, ext):
    hub, w = sheets
    ref, blob = _record(hub, ext, _fixture(ext))
    after = _kept(w, hub, ref, blob, "rana", _fixture(ext))
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (2, 1)  # Sarah in both comments, Avery in one
    one = [r for r in _notices(hub, "liam")][0]
    assert one["by"] == "rana" and one["file"] == f"Plan.{ext}" and one["field"] == "file" and one["comment"]
    assert one["quote"].startswith("@Avery Tremblay and @Sarah Martin")
    assert one["anchor"] == f"file:file:{one['thread']}"
    assert hub.db.events.find_one({"action": "mention.created", "subject": ref, "data.who": "jo"})
    assert _unmatched(hub, ref) == []
    _kept(w, hub, ref, after, "rana", _fixture(ext, True))  # saved again by Collabora, nothing new written
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (2, 1)


def test_an_edited_comment_is_told_again_and_the_unchanged_one_is_not(sheets):
    hub, w = sheets
    ref, blob = _record(hub, "ods", _fixture("ods"))
    after = _kept(w, hub, ref, blob, "rana", _say(_fixture("ods"), "ods", "ok for Friday?", "ok"))
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (2, 1)
    _kept(w, hub, ref, after, "rana", _fixture("ods"))  # Tom's comment was edited: its words are new, so it is told again
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (3, 2)


@pytest.mark.parametrize("ext", KINDS)
def test_a_name_that_matches_no_member_and_one_that_matches_two_send_nothing_and_are_on_the_track(sheets, ext):
    hub, w = sheets
    hub.db.members.update({"_id": "liam"}, {"$set": {"name": "Sarah Martin"}})  # two Sarah Martins now; no Avery Tremblay
    data = _say(_fixture(ext), ext, "please check the quantity", "please check the quantity, @Zed Nobody too")
    ref, blob = _record(hub, ext, data)
    after = _kept(w, hub, ref, blob, "rana", data)
    assert hub.db.mentions.find() == []
    rows = _unmatched(hub, ref)
    assert sorted(r["data"]["why"] for r in rows) == ["none", "none", "several", "several"]  # Zed, Avery; and Sarah twice
    assert all(set(r["data"]) == {"field", "file", "comment", "why"} for r in rows)
    flat = json.dumps(rows, default=str)
    assert not any(w_ in flat for w_ in ("Zed", "Nobody", "Sarah", "Avery", "quantity", "Friday"))  # no words, no name typed
    _kept(w, hub, ref, after, "rana", data)  # the same file again: said once
    assert len(_unmatched(hub, ref)) == 4


def test_a_comment_with_a_name_matched_and_one_not_tells_the_one_and_says_the_other(sheets):
    hub, w = sheets
    data = _say(_fixture("xlsx"), "xlsx", "@Sarah Martin please", "@Sarah Martin and @Zed please")
    ref, blob = _record(hub, "xlsx", data)
    _kept(w, hub, ref, blob, "rana", data)
    assert len(_notices(hub, "jo")) == 2 and len(_unmatched(hub, ref)) == 1


@pytest.mark.parametrize("ext", KINDS)
def test_a_member_who_may_not_read_the_record_is_not_told(sheets, ext):
    hub, w = sheets
    assert not hub.may_read(M(hub, "billing-agent"), "Document")
    data = _say(_fixture(ext), ext, "@Avery Tremblay and", "@Billing agent and")
    ref, blob = _record(hub, ext, data)
    _kept(w, hub, ref, blob, "rana", data)
    assert _notices(hub, "billing-agent") == [] and len(_notices(hub, "jo")) == 2 and _notices(hub, "liam") == []
    assert hub.db.events.find_one({"action": "mention.refused", "subject": ref}) and _unmatched(hub, ref) == []


def test_the_person_who_saved_is_not_told_their_own_mention(sheets):
    hub, w = sheets
    data = _say(_fixture("pptx"), "pptx", "@Avery Tremblay and", "@Rana Haddad and")
    ref, blob = _record(hub, "pptx", data)
    _kept(w, hub, ref, blob, "rana", data)
    assert _notices(hub, "rana") == [] and len(_notices(hub, "jo")) == 2


def _threaded(data: bytes, ext: str, who: str) -> bytes:
    """The file with Tom's comment as a reply to Avery's, as OpenDocument writes one (``loext:parent-name``), and Avery's
    mentioning ``who``. Collabora CODE 26.04 writes no reply in a sheet or a slide: this is the file another program, or a
    later editor, could write (made by hand from the real one)."""
    tag = "office:annotation" if ext == "ods" else "officeooo:annotation"

    def change(s):
        s = s.replace("@Sarah Martin please", f"@{who} please").replace("@Avery Tremblay and @Sarah Martin, ok", "ok")
        a = s.index(f"<{tag} ")
        b = s.index(f"<{tag} ", a + 1)
        s = s[:b] + f'<{tag} loext:parent-name="n1" ' + s[b + len(tag) + 2:]
        return s[:a] + f'<{tag} office:name="n1" ' + s[a + len(tag) + 2:]
    return _rewrite(data, ext, change)


@pytest.mark.parametrize("ext", ("ods", "odp"))
def test_a_reply_in_a_thread_with_an_agent_tells_the_agent_without_an_at(sheets, ext):
    hub, w = sheets
    hub.authz.write([("scheme:documents", "viewer", member_ref(AGENT))])
    ref, blob = _record(hub, ext, _fixture(ext))
    data = _threaded(_fixture(ext), ext, "Scribe agent")
    got = filecomments.threads(filecomments.comments_in(data, ext))
    assert len(got) == 1 and [c["author"] for c in got[0]["comments"]] == ["Avery Tremblay", "Tom Wilson"]
    after = _kept(w, hub, ref, blob, "rana", data)
    told = _notices(hub, AGENT)
    assert len(told) == 2 and told[1]["quote"] == "ok for Friday?" and told[1]["thread"] == told[0]["thread"]  # the reply, no @
    _kept(w, hub, ref, after, "rana", data)
    assert len(_notices(hub, AGENT)) == 2


# ------------------------------------------------------------------------------------------ the editor
@pytest.mark.parametrize("ext", ("xlsx", "pptx"))
def test_the_editor_of_a_sheet_and_a_deck_answers_collabora_with_names_and_shows_no_notice(docs, mock_cool, monkeypatch, ext):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    ref, blob = _record(hub, ext, _fixture(ext))
    app = App(hub, dev=True)
    js = _page(app, "/static/office.js")[2].decode()
    assert "'UI_Mention'" in js and "'Action_Mention'" in js and "filter(m => m.may_read)" in js
    assert "holds_no_links" not in js and "Mentions work in text documents" not in js and "document.body.dataset.kind" not in js
    page = _page(app, f"/records/{ref}/office/file/{blob}")[2].decode()
    assert f'data-ref="{ref}"' in page and "Mentions work in text documents" not in page
    names = json.loads(_page(app, f"/api/mentions/candidates?ref={ref}&q=am")[2])["members"]
    assert names and names[0]["id"] == "amara" and names[0]["may_read"]  # the list the page answers Collabora with
    assert "Mentions work in text documents" not in _page(app, f"/records/Document/{ref.split('/')[1]}")[2].decode()
