"""The agent fills one fill-in field of a Word file in its open session (``Coedit.fill_blank``, issue #92).

As ``test_coedit.py``: the test Collabora and real Mongo, the hub's own WOPI endpoint served to the container, and what is
saved read back from the record's file, its fields by ``word_controls``. The people and the words are invented."""

import io
import pathlib
import re
import time
import zipfile
from html import unescape

import pytest

from conftest import M, make_doc, dms_org
from dmslib import coedit as ce, collabora as cool, filecomments, opened
from nova import pack as packmod
from nova.hub import Denied, Invalid, member_ref
from nova.live import Live

import coedit_host as H
from test_coedit import AGENT, DOCX, PERSON, asked, events, open_person, versions

ROOT = pathlib.Path(__file__).resolve().parents[1]
MARK = "{REQUIRES INPUT}"
RED = "FF0000"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OREL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SIZES = ["Small", "Large"]
CLOSING = "Closing words."


# ------------------------------------------------------------------------------------------------ the file
def _run(text, rpr=""):
    return f'<w:r>{rpr}<w:t xml:space="preserve">{text}</w:t></w:r>'


MARKED = _run(MARK, f'<w:rPr><w:color w:val="{RED}"/></w:rPr>')


def _sdt(number, tag, title, content=MARKED, kind=""):
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{title}"/><w:tag w:val="{tag}"/><w:id w:val="{number}"/>{kind}</w:sdtPr>'
            f"<w:sdtContent>{content}</w:sdtContent></w:sdt>")


def _on(i, inner):
    """``inner`` with the comment ``i`` anchored on it."""
    return f'<w:commentRangeStart w:id="{i}"/>{inner}<w:commentRangeEnd w:id="{i}"/><w:r><w:commentReference w:id="{i}"/></w:r>'


def _cell(inner):
    return f'<w:tc><w:tcPr><w:tcW w:w="4500" w:type="dxa"/></w:tcPr>{inner}</w:tc>'


def visit_plan(header_field: bool = False) -> bytes:
    """A visit plan whose blanks all hold the same red mark: inline among words, block, in table cells, plain text, date,
    drop-down; two tags share the title ``Host``, one tag is in two places, a person has written in ``lead``, the header has a
    field, and a comment is anchored in several (inside the block ones too)."""
    date = '<w:date><w:dateFormat w:val="yyyy-MM-dd"/><w:lid w:val="en-CA"/></w:date>'
    listed = "<w:dropDownList>" + "".join(f'<w:listItem w:displayText="{s}" w:value="{s}"/>' for s in SIZES) + "</w:dropDownList>"
    p = lambda *parts: f"<w:p>{''.join(parts)}</w:p>"  # noqa: E731
    body = [
        p(_run("Host: "), _on(0, _sdt(101, "host", "Host")), _run(" of the visit.")),
        p(_run("Lead: "), _sdt(102, "lead", "Lead", _run("Morgan Reid"))),
        p(_run("Approach")),
        _sdt(103, "approach", "Approach", p(_on(1, MARKED))),
        '<w:tbl><w:tblPr><w:tblW w:w="9000" w:type="dxa"/></w:tblPr><w:tblGrid><w:gridCol w:w="4500"/><w:gridCol w:w="4500"/>'
        "</w:tblGrid><w:tr>" + _cell(p(_run("Room"))) + _cell(p(_on(2, _sdt(104, "room", "Room")))) + "</w:tr><w:tr>"
        + _cell(p(_run("Notes"))) + _cell(_sdt(105, "notes", "Notes", p(_on(3, MARKED)))) + "</w:tr></w:tbl>",
        p(_run("Site: "), _on(4, _sdt(106, "site", "Site", kind="<w:text/>"))),
        p(_run("Start: "), _on(5, _sdt(107, "start", "Start", kind=date))),
        p(_run("Group size: "), _on(6, _sdt(108, "visit.size", "Size", kind=listed))),
        p(_run("Second host: "), _sdt(109, "host2", "Host")),
        p(_run("Badge: "), _sdt(110, "badge", "Badge"), _run(" and again "), _sdt(111, "badge", "Badge")),
        p(_run(CLOSING)),
    ]
    head = _sdt(120, "sheet", "Host") if header_field else _run("one")
    header = f'<w:hdr xmlns:w="{W}"><w:p>{_run("Sheet ")}{head}</w:p></w:hdr>'
    doc = (f'<w:document xmlns:w="{W}" xmlns:w14="{W14}" xmlns:r="{OREL}"><w:body>{"".join(body)}<w:sectPr>'
           '<w:headerReference w:type="default" r:id="rId9"/><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" '
           'w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>')
    main = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    kind = lambda part, name: f'<Override PartName="/word/{part}" ContentType="{main}.{name}+xml"/>'  # noqa: E731
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default '
            'Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" '
            'ContentType="application/xml"/>' + kind("document.xml", "document.main") + kind("comments.xml", "comments")
            + kind("commentsExtended.xml", "commentsExtended") + kind("header1.xml", "header") + "</Types>",
        "_rels/.rels": f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="{OREL}/officeDocument" '
            'Target="word/document.xml"/></Relationships>',
        "word/document.xml": doc,
        "word/header1.xml": header,
        "word/_rels/document.xml.rels": f'<Relationships xmlns="{REL}">'
            f'<Relationship Id="rId1" Type="{OREL}/comments" Target="comments.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.microsoft.com/office/2011/relationships/commentsExtended" '
            f'Target="commentsExtended.xml"/><Relationship Id="rId9" Type="{OREL}/header" Target="header1.xml"/></Relationships>',
        "word/comments.xml": f'<w:comments xmlns:w="{W}" xmlns:w14="{W14}">' + "".join(
            f'<w:comment w:id="{i}" w:author="Rana Haddad" w:date="2026-12-21T15:00:0{i}Z" w:initials="RH">'
            f'<w:p w14:paraId="4E6F760{i}"><w:r><w:annotationRef/></w:r>{_run(f"Question {i}?")}</w:p></w:comment>'
            for i in range(7)) + "</w:comments>",
        "word/commentsExtended.xml": f'<w15:commentsEx xmlns:w15="{W15}">' + "".join(
            f'<w15:commentEx w15:paraId="4E6F760{i}" w15:done="0"/>' for i in range(7)) + "</w15:commentsEx>",
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in parts.items():
            z.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + xml)
    return out.getvalue()


def staged(hub, data):
    """rana's draft document of ``data``, her comment mentions the agent, and Nova's WOPI endpoint served to the test
    Collabora."""
    H.require_collabora()
    dms_org(hub)
    att = hub.add_file(M(hub, PERSON), "Document", data, "Visit.docx", DOCX)
    ref = f"Document/{make_doc(hub, M(hub, PERSON), {'title': 'Visit', 'number': 'SOP-092', 'status': 'draft', 'file': att})['id']}"
    hub.authz.write([("group:document-author", "member", member_ref(AGENT))])
    hub._live = Live(hub)
    w = opened(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
    host = H.WopiHost(w, ref)
    try:
        yield hub, w, host, ref, asked(hub, ref)
    finally:
        host.stop()


@pytest.fixture
def plan(hub):
    yield from staged(hub, visit_plan())


def never(*a, **k):
    raise AssertionError("joined")


# ------------------------------------------------------------------------------------------------ reading
def saved_bytes(hub, ref) -> bytes:
    rec = hub.read_record(M(hub, PERSON), ref)
    return hub.read_file(M(hub, PERSON), ref, rec["file"]["blob"])[0]


def saved(hub, ref):
    """The saved file's body and its fields as ``word_controls`` reads them: ``(xml, [control, ...])``."""
    wc = packmod._load_module(ROOT / "modules" / "dms", "dms").lib.word_controls
    xml = zipfile.ZipFile(io.BytesIO(saved_bytes(hub, ref))).read("word/document.xml").decode()
    return xml, wc.scan(xml)


def shown(hub, ref) -> list[tuple[str, str]]:
    return [(c.tag, unescape(c.shown)) for c in saved(hub, ref)[1]]


def colours(xml, control) -> list[str]:
    """The colour of each run of the control that has words ('' when it has none of its own)."""
    out = []
    for r in re.findall(r"<w:r(?:\s[^>]*)?>(?:(?!</w:r>).)*</w:r>", xml[control.inner[0]:control.inner[1]], re.S):
        if re.search(r"<w:t[ >]", r):
            m = re.search(r'<w:color w:val="([^"]*)"', r)
            out.append(m.group(1) if m else "")
    return out


def threads(hub, ref) -> list[tuple[str, str]]:
    return sorted((c["key"], c["text"]) for c in filecomments.comments_in(saved_bytes(hub, ref), "docx"))


def fill(w, row, tag, value, title, *, coedit=ce.Coedit, **more):
    return coedit(w).fill_blank(row["id"], tag, value, mark=MARK, title=title, **more)


# ------------------------------------------------------------------------------------------------ a person at the same time
def type_over(person, words, new):
    """The person selects ``words`` (the first of them in the document) and types ``new`` over them."""
    person.send_uno(".uno:GoToStartOfDoc")
    ce.Coedit._find(person, words)
    person.send_uno(".uno:InsertText", {"Text": {"type": "string", "value": new}})
    person.settle(0.5)


def person_saves(w, person, ref):
    sess = w.db.find_one({"ref": ref, "in_force": {"$ne": True}})
    n = int(sess.get("saves") or 0)
    person.save()
    person.wait(lambda m: m.startswith("unocommandresult:") and '".uno:Save"' in m, 30, "the person's save")
    end = time.monotonic() + 30
    while int(w.db.get(sess["_id"]).get("saves") or 0) <= n:
        assert time.monotonic() < end, "the person's save did not reach Nova"
        person.pump(0.05)
    assert w.db.get(sess["_id"])["save_result"]["ok"], w.db.get(sess["_id"])["save_result"]


def session_fields(sock) -> list[tuple[str, str]]:
    """The fields as the person's session holds them now."""
    return [(c["tag"], c["content"]) for c in ce.Coedit._fields(sock)]


# ------------------------------------------------------------------------------------------------ the arguments (no Collabora)
def test_the_value_is_kept_as_one_line_of_plain_text_within_the_length():
    """Undo: hand ``value`` on as it came in ``check_blank`` (no ``_one_line``) and this fails."""
    got = ce.check_blank("t", " a\r\nb\tc\x00\x07\x1b\u2028d\ud800\uffff ", MARK, "T")
    assert got.value == "a b c d"
    assert ce.check_blank("t", "x" * ce.MAX_TEXT, MARK).value == "x" * ce.MAX_TEXT
    for tag, value, mark, title, choices in (("t", "x" * (ce.MAX_TEXT + 1), MARK, "", ()), ("t", "\x00\n", MARK, "", ()),
                                             ("t", 7, MARK, "", ()), ("", "x", MARK, "", ()), ("t", "x", "", "", ()),
                                             ("t", "x", "two\nlines", "", ()), ("t", "x", MARK, None, ()),
                                             ("t", f"see {MARK}", MARK, "", ()), ("t", "x", MARK, "", "Small"),
                                             ("t", "x", MARK, "", (1,))):
        with pytest.raises(Invalid):
            ce.check_blank(tag, value, mark, title, choices)


# ------------------------------------------------------------------------------------------------ filling
FILLS = [  # (tag, value, title, the field's index in document order)
    ("host2", "Bo Lind", "Host", [8]),            # the same title as a field still blank: the second blank of that title
    ("host", 'Ann "A" O\'Neil \\ {x} </w:t> & Zoë .uno:Quit', "Host", [0]),
    ("approach", "Two small groups, one after the other.", "Approach", [2]),
    ("room", "B-214", "Room", [3]),
    ("notes", "Badges at the desk.", "Notes", [4]),
    ("site", "North hall", "Site", [5]),
    ("start", "2027-02-01", "Start", [6]),
    ("badge", "Visitor", "Badge", [9, 10]),       # one tag in two places: both
]


@pytest.mark.integration   # a real Collabora
def test_each_kind_of_field_is_filled_in_black_and_nothing_else_changes(plan):
    """Every blank holds the same mark, so the right one is found by where it is. Undo: take ``nth`` as 1 in
    ``_select_blank``, or leave out the ``.uno:Color`` in ``_write_blank``, and this fails."""
    hub, w, host, ref, row = plan
    want, kept = shown(hub, ref), threads(hub, ref)
    assert [v for _, v in want] == [MARK, "Morgan Reid"] + [MARK] * 9 and len(kept) == 7
    for n, (tag, value, title, at) in enumerate(FILLS, 1):
        res = fill(w, row, tag, value, title)
        assert res == {"edit": res["edit"], "applied": True, "why": "", "saved": True, "version": n + 1, "stopped": ""}, (tag, res)
        for i in at:
            want[i] = (tag, " ".join(value.split()))
        assert shown(hub, ref) == want, tag
        xml, controls = saved(hub, ref)
        assert all(set(colours(xml, controls[i])) <= {"", "auto"} for i in at), (tag, xml)
        assert all(colours(xml, c) == [RED] for c in controls if c.shown == MARK), tag      # the other blanks stay red
        assert "<w:ins " not in xml and "<w:del " not in xml                                # not a tracked change
        assert threads(hub, ref) == kept, tag                                              # inside a block field too
    last = versions(hub, ref)[-1]
    assert (last["actor"], last["run_id"]) == (AGENT, row["run"])
    steps = events(hub, "coedit.step")
    assert [(e["data"]["op"], e["data"]["tag"], e["data"]["applied"], e["actor"]) for e in steps] == [
        ("fill_blank", t, True, AGENT) for t, *_ in FILLS]
    assert [e["data"]["version"] for e in events(hub, "coedit.saved")] == list(range(2, len(FILLS) + 2))


@pytest.mark.integration   # a real Collabora
def test_a_drop_down_takes_only_one_of_its_choices(plan):
    """Collabora takes any words in a list, so Nova checks. Undo: drop the ``blank.value not in blank.choices`` test (and
    the one on the control's ``items``) in ``_write_blank`` and this fails."""
    hub, w, host, ref, row = plan
    n, want, kept = len(versions(hub, ref)), shown(hub, ref), threads(hub, ref)
    for value, choices in (("Huge", SIZES), ("Huge", [*SIZES, "Huge"]), ("Large", ())):
        res = fill(w, row, "visit.size", value, "Size", choices=choices)
        assert not res["applied"] and not res["saved"] and "not one of the choices" in res["why"], res
    assert len(versions(hub, ref)) == n
    res = fill(w, row, "visit.size", "Large", "Size", choices=SIZES)
    assert res["applied"] and res["saved"], res
    want[7] = ("visit.size", "Large")
    assert shown(hub, ref) == want and threads(hub, ref) == kept
    xml, controls = saved(hub, ref)
    assert RED not in colours(xml, controls[7])


NOT_BLANK = "not blank: the field does not hold the mark alone"


@pytest.mark.integration   # a real Collabora
def test_a_field_that_is_not_blank_is_left_alone(plan):
    """A field a person has written in, saved or still unsaved in their open session. Undo: drop the ``!= blank.mark`` test in
    ``_write_blank`` and this fails."""
    hub, w, host, ref, row = plan
    person = open_person(hub, w, ref)
    try:
        res = fill(w, row, "lead", "Someone else", "Lead")
        assert not res["applied"] and res["why"] == NOT_BLANK, res
        type_over(person, "Morgan Reid", "Casey Reid")
        type_over(person, MARK, "Typed by Rana")           # the first blank of the file, unsaved
        res = fill(w, row, "host", "Ann", "Host")
        assert not res["applied"] and res["why"] == NOT_BLANK and not res["stopped"], res
        held = dict(session_fields(person))
        assert (held["host"], held["lead"]) == ("Typed by Rana", "Casey Reid")
    finally:
        person.leave()
    assert not events(hub, "coedit.saved")


@pytest.mark.integration   # a real Collabora
def test_a_field_that_cannot_be_named_is_not_filled_and_said_why(plan):
    """No such tag, another title. Undo: drop the title test in ``_write_blank`` and this fails."""
    hub, w, host, ref, row = plan
    n = len(versions(hub, ref))
    for tag, title, why in (("nothing", "Host", "no fill-in field"), ("host", "Guest", "another title")):
        res = fill(w, row, tag, "Ann", title)
        assert not res["applied"] and why in res["why"] and not res["stopped"], res
    assert len(versions(hub, ref)) == n
    assert [e["data"]["applied"] for e in events(hub, "coedit.step")] == [False, False]


@pytest.mark.integration   # a real Collabora
def test_a_document_with_a_field_in_its_header_is_not_filled_at_all(hub):
    """The editor's process segfaults listing the fields of such a file once it has saved it, so nothing is joined, for the
    header's field or a body's. Undo: drop the header and footer test in ``fill_blank`` and this fails."""
    gen = staged(hub, visit_plan(header_field=True))
    hub, w, host, ref, row = next(gen)
    try:
        for tag, title in (("sheet", "Host"), ("host", "Host")):
            res = ce.Coedit(w, transport=never).fill_blank(row["id"], tag, "Ann", mark=MARK, title=title)
            assert not res["applied"] and "header or footer" in res["why"] and not res["stopped"], res
        assert len(versions(hub, ref)) == 1
    finally:
        gen.close()


@pytest.mark.parametrize("name,kind", [("Visit.ods", "ods"), ("Visit.odt", "odt")])
def test_only_a_word_file_is_filled(hub, name, kind):
    """A workbook (and another kind of text file) is refused before anything is joined. Undo: drop the ``!= "docx"`` test in
    ``fill_blank`` and this fails."""
    dms_org(hub)
    ctype = cool.mime_of(cool.extension(name))
    att = hub.add_file(M(hub, PERSON), "Document", cool.blank_document(kind), name, ctype)
    ref = f"Document/{make_doc(hub, M(hub, PERSON), {'title': 'Sheet', 'number': 'SOP-093', 'status': 'draft', 'file': att})['id']}"
    hub.authz.write([("group:document-author", "member", member_ref(AGENT))])
    hub._live = Live(hub)
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    row = asked(hub, ref)
    with pytest.raises(ce.EditRefused) as exc:
        ce.Coedit(w, transport=never).fill_blank(row["id"], "host", "Ann", mark=MARK, title="Host")
    assert "Word file" in str(exc.value)
    assert [e["data"]["mention"] for e in events(hub, "coedit.refused")] == [row["id"]]


@pytest.mark.integration   # a real Collabora
def test_an_agent_with_internet_access_fills_nothing(plan, monkeypatch):
    """It reads outside words, so it writes no document. ``Coedit.allow`` says so; Nova's other bars on such an agent stand
    behind it. Undo: drop the ``is_web_agent`` refusal in ``allow`` and the first of these fails."""
    hub, w, host, ref, row = plan
    monkeypatch.setattr(hub, "is_web_agent", lambda m: bool(m) and m["id"] == AGENT)
    with pytest.raises(ce.EditRefused, match="reads outside words"):
        ce.Coedit(w).allow(row["id"], quiet=True)
    with pytest.raises(Denied):      # (the refusal's own track entry is barred to such an agent too, so it is a plain Denied)
        fill(w, row, "host", "Ann", "Host")
    assert not list(w.db.find({"ref": ref})) and len(versions(hub, ref)) == 1


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("on", [True, False])
def test_the_value_is_not_a_tracked_change_and_track_changes_are_as_they_were(plan, on):
    """Undo: run ``_write_blank`` without ``_untracked`` and the first of these fails; do not set it back in ``_untracked`` and
    it fails too."""
    hub, w, host, ref, row = plan
    person = open_person(hub, w, ref, turn_track_on=on)
    try:
        res = fill(w, row, "site", "North hall", "Site")
        assert res["applied"] and res["saved"], res
        xml, _ = saved(hub, ref)
        assert "<w:ins " not in xml and "<w:del " not in xml
        person.settle(0.5)
        assert ce.Coedit._read_state(person)["track"] is on
        type_over(person, CLOSING, "The end.")
        person_saves(w, person, ref)
        assert ("<w:ins " in saved(hub, ref)[0]) is on
    finally:
        person.leave()


@pytest.mark.integration   # a real Collabora
def test_a_person_typing_elsewhere_at_the_same_time_keeps_their_words(plan):
    """They have typed and not saved, and type on while the field is filled. Undo: compare the whole document rather than the
    fields after the write and this fails."""
    hub, w, host, ref, row = plan
    person = open_person(hub, w, ref)

    class Typing(ce.Coedit):
        def _select_blank(self, sock, *a):
            got = super()._select_blank(sock, *a)
            type_over(person, "Typed early.", "Typed early. Typed during.")
            return got
    try:
        type_over(person, CLOSING, "Typed early.")
        res = fill(w, row, "room", "B-214", "Room", coedit=Typing)
        assert res["applied"] and res["saved"], res
        xml, controls = saved(hub, ref)
        assert "Typed early. Typed during." in xml and [c.shown for c in controls][3] == "B-214"
        assert dict(session_fields(person))["room"] == "B-214"
    finally:
        person.leave()


# ------------------------------------------------------------------------------------------------ taking back
class Altering(ce.CoolSocket):
    """An editor that does not write what it is told: the value arrives with more words. ``then``: what happens once it has."""
    then = None

    def send_uno(self, command, args=None):
        value = command == ".uno:InsertText" and args["Text"]["value"] != MARK
        if value:
            args = {"Text": {"type": "string", "value": args["Text"]["value"] + " (altered)"}}
        at = super().send_uno(command, args)
        if value and self.then:
            ce.Coedit._fields(self)      # the editor has made the change
            type(self).then(self)
        return at


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("typed_after", [False, True])
def test_a_value_that_reads_back_different_is_taken_back(plan, typed_after):
    """The mark is there again, red, and nothing is saved by the agent. When a person typed after the agent's write, the editor
    refuses to undo past them, and the mark is written over the value instead. Undo: leave out the ``.uno:Undo`` in
    ``_blank_again`` (the first case still passes by writing over, so also the writing over) and this fails; leave out only the
    writing over and the second case fails."""
    hub, w, host, ref, row = plan
    person = open_person(hub, w, ref)
    was = shown(hub, ref)

    class Seat(Altering):
        then = (lambda sock: type_over(person, CLOSING, "Typed after.")) if typed_after else None

    class Over(ce.Coedit):
        def __init__(self, wopi):
            super().__init__(wopi, transport=Seat)
    try:
        res = fill(w, row, "notes", "Badges at the desk.", "Notes", coedit=Over)
        assert res == {"edit": res["edit"], "applied": False, "saved": False, "version": None, "stopped": "",
                       "why": "the editor did not write the value as asked, so it was taken back"}, res
        assert [v for _, v in session_fields(person)] == [v for _, v in was]
        assert not events(hub, "coedit.saved")
        type_over(person, "Typed after." if typed_after else CLOSING, "Saved by Rana.")
        person_saves(w, person, ref)
    finally:
        person.leave()
    xml, controls = saved(hub, ref)
    assert shown(hub, ref) == was and "Saved by Rana." in xml and "(altered)" not in xml
    assert colours(xml, controls[4]) == [RED]


@pytest.mark.integration   # a real Collabora
def test_a_drop_down_is_put_back_after_a_person_has_typed(plan):
    """A list takes no typing, so its mark goes back by tag (the editor gives it no colour back that way). Undo: drop the
    ``_set_by_tag`` branch of ``_blank_again`` and this fails."""
    hub, w, host, ref, row = plan
    person = open_person(hub, w, ref)

    class Over(ce.Coedit):
        def _set_by_tag(self_, sock, tag, value):
            ce.Coedit._set_by_tag(sock, tag, value)
            if value != MARK:
                type_over(person, CLOSING, "Typed after.")
                ce.Coedit._set_by_tag(sock, tag, "Huge")      # and the list reads back as something else
    try:
        res = fill(w, row, "visit.size", "Large", "Size", coedit=Over, choices=SIZES)
        assert not res["applied"] and "taken back" in res["why"] and not res["stopped"], res
        assert dict(session_fields(person))["visit.size"] == MARK
        type_over(person, "Typed after.", "Saved by Rana.")
        person_saves(w, person, ref)
    finally:
        person.leave()
    xml, controls = saved(hub, ref)
    assert controls[7].shown == MARK


@pytest.mark.integration   # a real Collabora
def test_a_fill_that_cannot_be_saved_is_taken_back(plan):
    """Undo: drop the ``_take_blank_back`` call in ``fill_blank`` and this fails."""
    hub, w, host, ref, row = plan
    person = open_person(hub, w, ref, turn_track_on=True)

    class Full(ce.Coedit):
        def _save(self, ed, sock, result):
            raise ce.Stopped("save", "Nova did not keep the save: the disk is full")
    try:
        res = fill(w, row, "site", "North hall", "Site", coedit=Full)
        assert not res["applied"] and not res["saved"] and "disk is full" in res["stopped"], res
        person.settle(0.5)
        assert dict(session_fields(person))["site"] == MARK and ce.Coedit._read_state(person)["track"] is True
        stopped, = events(hub, "coedit.stopped")
        assert (stopped["data"]["kind"], stopped["data"]["applied"]) == ("save", 0)
    finally:
        person.leave()
