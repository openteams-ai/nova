"""What a person signed in to the portal may send the organization (``[portal.uploads.<id>]``: files, each a record of
the upload's type about them, taken in by that type's own workflow), what the portal tells them is still needed
(``[portal.checklists.<id>]``), the questions of a kind they book, and how the portal's pages and API take them, shown in
the test-only sailing school of tests/packs/sailing-school (a sailor sends a certificate; an enrolment lists what is
still needed)."""

import base64
import copy
import dataclasses
import json
import re
import socket
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from conftest import snapshot_hub
from nova.hub import Invalid
from nova.portal import UPLOAD_FILE, Portal, check_config
from test_portal_asks_and_consent import PACK, request, today

PDF = b"%PDF-1.4\n1 0 obj\n<< >>\nendobj\ntrailer\n<< >>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
NUMBER = "S-100"


@pytest.fixture
def school(monkeypatch):
    """The sailing school, as the asks test builds it."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("sailing-school", PACK, lambda h: h.install(PACK))


def sailor(h, number=NUMBER, **more) -> str:
    rec = h.create_record(h.member("ruth"), "Sailor", {"name": "Jo Hatfield", "number": number,
                                                       "email": f"{number.lower()}@example.org", **more})
    return f"Sailor/{rec['id']}"


def certificates(h, ref=None) -> dict:
    found = h.records.search("Certificate", subject=ref, limit=None) if ref else h.records.search("Certificate", limit=None)
    return {c["id"]: c for c in found}


def signed_in(h, number=NUMBER, client="10.0.0.9"):
    """A sailor on file, signed in by their number and the code: (portal, their record, the session)."""
    p = Portal(h, dev=True)
    ref = sailor(h, number)
    got = p.begin_sign_in(number, {}, client=client)
    return p, ref, p.finish_sign_in(got["challenge"], got["dev_code"], client=client)


def api(h, op, data):
    from nova.web.server import App
    tok = h.issue_token(h.member("ruth"), "sail-portal", "portal process", scope="portal")
    status, _, body = App(h, dev=True).handle("POST", f"/api/portal/{op}", {"authorization": f"Bearer {tok}"},
                                              json.dumps(data).encode())
    return status, json.loads(body)


def with_portal(h, change):
    """The school's pack with its ``[portal]`` changed by ``change(portal table)``."""
    pack = dataclasses.replace(h.pack, portal=copy.deepcopy(h.pack.portal))
    change(pack.portal)
    return pack


def multipart(fields, files):
    bound = "novatestboundary7f3a"
    out = b"".join(f'--{bound}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                   for k, v in fields.items())
    out += b"".join(f'--{bound}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
                    f"Content-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n" for name, ctype, data in files)
    return {"content-type": f"multipart/form-data; boundary={bound}"}, out + f"--{bound}--\r\n".encode()


def portal_app(h):
    from nova.web.portal_app import LocalClient, PortalApp
    from nova.web.server import App
    tok = h.issue_token(h.member("ruth"), "sail-portal", "portal process", scope="portal")
    return PortalApp(LocalClient(App(h, dev=True), tok), dev=True)


def browser_signs_in(b, number=NUMBER):
    status, h, _ = b.go("POST", "/sign-in", {"identifier": number})
    assert status == 303, h
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(h["Location"]).query)["dev"][0]
    status, h, _ = b.go("POST", "/code", {"code": code})
    assert status == 303 and h["Location"] == "/me"


# ------------------------------------------------------------------------------------ [portal.uploads] is checked
def test_the_school_s_portal_is_valid_and_offers_its_upload_as_pdfs_and_photos_unless_it_says_otherwise(school, monkeypatch):
    assert check_config(school.pack) == []
    got = Portal(school).public()["uploads"]
    assert got == [{"id": "certificates", "label": "Send us your certificate",
                    "description": "Your boating certificate or signed waiver, as a PDF or a photo.",
                    "max_files": 3, "accept": ["pdf", "picture"], "max_bytes": UPLOAD_FILE}]
    pack = with_portal(school, lambda p: p["uploads"]["certificates"].update(accept=["ofx", "pdf"], max_files=7))
    monkeypatch.setattr(school, "pack", pack)  # the portal lists them in its own order, whatever the pack's
    got = Portal(school).public()["uploads"][0]
    assert (got["max_files"], got["accept"]) == (7, ["pdf", "ofx"])


@pytest.mark.parametrize("change,says", [
    (lambda u: u.update(label=" "), "uploads.certificates.label: what a person sees it as"),
    (lambda u: u.update(notice=" "), "uploads.certificates.notice: what a person is told before"),
    (lambda u: u.update(notice="x" * 1201), "in at most 1200 characters"),
    (lambda u: u.update(max_files=0), "uploads.certificates.max_files: a whole number between 1 and 20"),
    (lambda u: u.update(per_day=True), "uploads.certificates.per_day: a whole number between 1 and 500"),
    (lambda u: u.update(accept=["exe"]), "uploads.certificates.accept: what it takes, one or more of pdf, picture"),
    (lambda u: u.update(accept=[]), "uploads.certificates.accept: what it takes"),
    (lambda u: u.update(type="NoSuchType"), "uploads.certificates.type: there is no record type 'NoSuchType'"),
    (lambda u: u.update(type="LessonRequest"), "a LessonRequest is not about a Sailor"),
    (lambda u: u.update(file="status"), "uploads.certificates.file: the attachment field of Certificate that holds "
                                        "the file, not 'status'"),
    (lambda u: u.update(values={"shoe_size": 9}), "uploads.certificates.values: Certificate has no field 'shoe_size'"),
    (lambda u: u.update(values={"status": "lost"}), "uploads.certificates.values.status: 'lost' is not one of "
                                                    "Certificate's choices for status"),
    (lambda u: u.update(values={"sailor": "Sailor/x"}), "uploads.certificates.values: sailor is the portal's to set"),
    (lambda u: u.update(today=["status"]), "uploads.certificates.today: Certificate has no date field 'status'"),
])
def test_a_bad_upload_is_refused_with_a_clear_problem(school, change, says):
    problems = check_config(with_portal(school, lambda p: change(p["uploads"]["certificates"])))
    assert any(says in p for p in problems), problems


def test_an_upload_the_portal_s_member_may_not_make_or_whose_type_reads_nothing_is_refused(school, monkeypatch):
    """What a person sends is made as the portal's member, and its type's own workflow takes it in: a type the member
    may not make a record of (it is on Edit, and not on Create), one that names no workflow, or one whose record sent would start none, is refused before anyone sends
    a file."""
    access = copy.deepcopy(school.pack.access)
    papers = access["schemes"]["sail-papers"]
    papers["create"] = [g for g in papers["create"] if g not in ("sail-online", "sail-intake")]   # (they stay on its Edit list)
    narrowed = dataclasses.replace(school.pack, access=access)
    problems = check_config(narrowed)
    assert any("uploads.certificates.type: sail-portal may not make a record of sail-papers (a Certificate's scheme)" in p
               for p in problems), problems
    # a type that names no workflow takes nothing in: nothing a person sends may lie unread
    doc = json.loads(school.pack.type_sources["Certificate"])
    del doc["workflow"]
    bare = dataclasses.replace(school.pack, type_sources={**school.pack.type_sources, "Certificate": json.dumps(doc)})
    assert any("Certificate names no workflow (\"workflow\": { \"id\": ... }) to take in what is sent" in p
               for p in check_config(bare))
    # a value that puts the record out of its workflow's ``when`` is well formed, but this hub's Certificate starts nothing
    pack = with_portal(school, lambda p: p["uploads"]["certificates"].update(values={"status": "filed", "source": "portal"}))
    assert check_config(pack) == []
    monkeypatch.setattr(school, "pack", pack)
    with pytest.raises(ValueError, match=r"uploads\.certificates: a Certificate sent with .* starts no workflow"):
        Portal(school)


def test_the_portal_is_closed_while_the_workflow_that_takes_in_an_upload_is_not_active_or_a_question_has_no_input(
        school, monkeypatch):
    """An upload's type names the workflow that reads what is sent: while that is not an active workflow of the hub's,
    the portal is closed, saying which. So it is while a kind asks a question its workflow in force no longer has an
    input for (the workflow changed on the hub, not on disk)."""
    from nova.hub import NotFound
    p = Portal(school)
    assert p.closed() is None
    real = school.workflow

    def workflow(wid, *a, **kw):
        if wid == "sail-certificate":
            raise NotFound("sail-certificate is switched off")
        return real(wid, *a, **kw)
    with monkeypatch.context() as m:
        m.setattr(school, "workflow", workflow)
        assert p.closed().startswith("uploads.certificates.type: sail-certificate is not an active workflow")
    p.cfg = copy.deepcopy(p.cfg)
    p.cfg["kinds"]["book-lesson"]["questions"].append("boat-colour")
    assert p.closed() == "kinds.book-lesson.workflow: sail-lesson in force has no input boat-colour"


# ------------------------------------------------------------------------------------ [portal.checklists] is checked
def test_a_checklist_is_about_the_person_s_own_list_and_a_condition_over_their_record(school):
    """``[portal.checklists.<id>]``: a type about the person that signs in, the list field that holds what is still
    needed, and a condition that reads the record and the day, nothing else."""
    assert check_config(school.pack) == []

    def problems(**change):
        def go(p):
            p["checklists"]["needed"].update(change)
        return check_config(with_portal(school, go))
    assert any("checklists.needed.type: a Sailor is not about a Sailor" in x for x in problems(type="Sailor"))
    assert any("checklists.needed.type: a Lesson" not in x and "items: the list field of Lesson that holds what is "
               "still needed, not 'still_needed'" in x for x in problems(type="Lesson"))
    assert any("checklists.needed.items: the list field of Enrolment that holds what is still needed, not 'season'" in x
               for x in problems(items="season"))
    assert any("checklists.needed.items: the list field of Enrolment that holds what is still needed, not None" in x
               for x in problems(items=None))
    assert any("checklists.needed.when: reads member.id; it reads the record (record.<field>) and today" in x
               for x in problems(when="member.id == 'ruth'"))
    assert any(x.startswith("checklists.needed.when: ") and "reads" not in x for x in problems(when="record.status =="))
    assert problems(when="record.status == 'open' and today > '2020-01-01'") == []
    assert any("checklists.needed.type: there is no record type 'Nothing'" in x for x in problems(type="Nothing"))

    def with_id(p):
        p["checklists"]["Needed Now"] = p["checklists"].pop("needed")
    assert any(x.startswith("checklists.Needed Now: an id is lower-case letters, digits and dashes")
               for x in check_config(with_portal(school, with_id)))


# ------------------------------------------------------------------------------------ what a person sends
def test_each_file_a_sailor_sends_is_a_certificate_of_theirs_made_by_the_portal_s_member_and_filed_by_a_coach(
        school, monkeypatch):
    """The sailor sends a PDF and a photo at once (and an empty file, which is nothing): each is a certificate about
    them, made by the portal's member, received from the portal today, its file as the hub read it from its bytes (not
    its name), and the type's own workflow takes each in. Until they tick that they read what is done with what they send,
    nothing is kept; their tick is on the track, for that wording, and they are not asked again; each sailor reads it
    themselves, and once the school rewords it they are asked again."""
    p, ref, _ = signed_in(school)
    notice = school.pack.portal["uploads"]["certificates"]["notice"]
    assert p.notices_due(ref) == {"certificates": notice}
    with pytest.raises(Invalid, match="tick that you have") as exc:
        p.upload(ref, "certificates", [("waiver.pdf", PDF)])
    assert exc.value.problems == ["Nothing was sent. Read what happens to what you send, and tick that you have."]
    assert certificates(school) == {}
    got = p.upload(ref, "certificates", [("waiver.pdf", PDF), ("", PNG), ("empty.pdf", b"")], noticed=True)
    assert sorted(got.pop("records")) == sorted(f"Certificate/{c}" for c in certificates(school, ref))   # which ``Portal.answer`` keeps to itself
    assert got == {"upload": "certificates", "count": 2, "names": ["waiver.pdf", "file-2.png"]}
    new = certificates(school, ref)
    assert sorted((c["file"]["name"], c["file"]["contentType"]) for c in new.values()) == [
        ("file-2.png", "image/png"), ("waiver.pdf", "application/pdf")]
    for c in new.values():
        assert (c["status"], c["source"], c["received_on"]) == ("received", "portal", today(school))
        run = next(r for r in school.engine.runs() if r["workflow_id"] == "sail-certificate"
                   and r["record"] == f"Certificate/{c['id']}")
        assert run["steps"]["look"]["state"] == "active"
        assert school.db.events.find_one({"action": "record.created", "subject": f"Certificate/{c['id']}"})[
            "actor"] == "sail-portal"
    read = list(school.db.events.find({"action": "portal.notice_read", "subject": ref}))
    assert [(e["actor"], e["data"]["upload"], e["data"]["notice"]) for e in read] == [
        ("sail-portal", "certificates", Portal._notice_digest(notice))]
    assert p.notices_due(ref) == {}
    p.upload(ref, "certificates", [("second.pdf", PDF)])  # read once: not asked again
    assert len(certificates(school, ref)) == 3
    assert p.notices_due(sailor(school, "S-200")) == {"certificates": notice}, "each sailor reads it themselves"
    pack = with_portal(school, lambda x: x["uploads"]["certificates"].update(notice=notice + " We keep it a year."))
    monkeypatch.setattr(school, "pack", pack)
    assert Portal(school).notices_due(ref) == {"certificates": notice + " We keep it a year."}
    pack.portal["uploads"]["certificates"]["notice"] = "  ".join(notice.split(" "))  # spaced out, the same words
    assert Portal(school).notices_due(ref) == {}


def test_a_file_is_what_its_bytes_say_and_one_refused_means_nothing_is_kept(school):
    """A file that is not a PDF or a photo (whatever it is named), or is too large, is refused by name, and then
    nothing sent with it is kept; nothing at all, or too many at once, is refused too."""
    p, ref, _ = signed_in(school)
    files = school.db.file_ids()
    with pytest.raises(Invalid) as got:
        p.upload(ref, "certificates", [("good.pdf", PDF), ("program.pdf", b"MZ\x90\x00 a program, named a PDF"),
                                       ("big.png", b"\x89PNG\r\n\x1a\n" + b"\0" * UPLOAD_FILE)], noticed=True)
    assert got.value.problems == ["program.pdf: not a PDF or a photo (JPEG, PNG or WebP).",
                                  "big.png: larger than 10 MB. Send a smaller copy."]
    assert certificates(school) == {}, "one file refused: none is kept"
    assert school.db.file_ids() == files, "nor any file's bytes"
    with pytest.raises(Invalid, match="Choose a file to send"):
        p.upload(ref, "certificates", [("nothing.pdf", b"")])
    with pytest.raises(Invalid, match="Send at most 3 files at a time"):
        p.upload(ref, "certificates", [(f"w-{i}.pdf", PDF) for i in range(4)], noticed=True)
    assert certificates(school) == {}


def test_a_sailor_sends_so_many_files_a_day_and_the_same_form_twice_is_one_answer(school):
    """Through the portal's API: a form sent twice (a second tap, a reload) keeps its files once and gets the same
    answer, which says what was kept; past the upload's files a day the portal says so and keeps nothing; a file that
    did not arrive whole, too many at once, a stranger's session or form, or an upload that is not offered, is refused."""
    _, ref, sid = signed_in(school)
    form = api(school, "session", {"session": sid})[1]["form"]
    pdf = base64.b64encode(PDF).decode()

    def send(submit, files=None, **extra):
        return api(school, "upload", {"session": sid, "form": form, "upload": "certificates", "submit": submit,
                                      "files": files or [{"name": "waiver.pdf", "data": pdf}], "noticed": True,
                                      **extra})
    first = send("a" * 20)
    assert first[0] == 200 and send("a" * 20) == first
    assert len(certificates(school, ref)) == 1
    status, got = api(school, "done", {"session": sid, "id": first[1]["done"]})
    assert status == 200 and got["what"] == "upload" and got["result"] == {
        "upload": "certificates", "count": 1, "names": ["waiver.pdf"]}
    three = [{"name": f"w-{i}.pdf", "data": pdf} for i in range(3)]
    assert send("b" * 20, files=three)[0] == 200 and len(certificates(school, ref)) == 4, "four a day: all four"
    status, got = send("c" * 20)
    assert status == 422 and "as many files today" in got["says"] and len(certificates(school, ref)) == 4
    assert send("e" * 20, files=[{"name": "w.pdf", "data": "not base64!"}])[0] == 422
    assert "did not arrive whole" in send("e" * 20, files=[{"name": "w.pdf", "data": "not base64!"}])[1]["says"]
    status, got = send("f" * 20, files=three + [{"name": "w.pdf", "data": "not base64!"}])  # too many: said before any is read
    assert status == 422 and "Send at most 3 files at a time" in got["says"]
    assert send("g" * 20, session="forged")[0] == 401
    assert send("h" * 20, form="forged")[0] == 422
    assert api(school, "upload", {"session": sid, "form": form, "upload": "tax-returns", "submit": "i" * 20,
                                  "files": [{"name": "w.pdf", "data": pdf}]})[0] == 404
    assert len(certificates(school, ref)) == 4
    # the notice is ticked, never a word that sounds like it: a sailor who has not read it sends nothing
    _, other, sid2 = signed_in(school, "S-200", client="10.0.0.8")
    form2 = api(school, "session", {"session": sid2})[1]["form"]
    for n, ticked in enumerate((False, "yes", None)):
        status, got = api(school, "upload", {"session": sid2, "form": form2, "upload": "certificates", "submit": f"{n}k" * 10,
                                             "files": [{"name": "w.pdf", "data": pdf}], "noticed": ticked})
        assert status == 422 and "tick that you have" in got["says"], (ticked, got)
    assert certificates(school, other) == {}


def test_something_that_is_not_a_file_in_the_list_is_passed_over(school):
    _, ref, sid = signed_in(school)
    form = api(school, "session", {"session": sid})[1]["form"]
    status, _ = api(school, "upload", {"session": sid, "form": form, "upload": "certificates", "submit": "j" * 20,
                                       "files": ["not a file", {"name": "w.pdf", "data": base64.b64encode(PDF).decode()}],
                                       "noticed": True})
    assert status == 200 and [c["file"]["name"] for c in certificates(school, ref).values()] == ["w.pdf"]


# ------------------------------------------------------------------------------------ what a person is told is needed
def test_a_sailor_is_told_what_is_still_needed_for_each_enrolment_of_theirs_that_the_condition_holds_of(school):
    """Per checklist, each of the person's own records of its type where its ``when`` holds now: its title, what the
    school keeps as still needed (blank lines left out), and the checklist's words. Never another person's, never one
    the condition does not hold of."""
    p, ref, _ = signed_in(school)
    other = sailor(school, "S-200")
    ruth = school.member("ruth")

    def enrol(who, season, status="open", needed=()):
        school.create_record(ruth, "Enrolment", {"sailor": who, "season": season, "status": status,
                                                 "still_needed": list(needed)})
    enrol(ref, "Spring", needed=["Boating certificate", "  ", "Signed waiver"])
    enrol(ref, "Summer")
    enrol(ref, "Autumn", status="ready", needed=["Nothing"])
    enrol(other, "Spring", needed=["Somebody else's paper"])
    assert sorted((c["title"], tuple(c["items"])) for c in p.checklists(ref)) == [
        ("Spring enrolment", ("Boating certificate", "Signed waiver")), ("Summer enrolment", ())]
    got = next(c for c in p.checklists(ref) if c["title"] == "Spring enrolment")
    assert got == {"id": "needed", "label": "Still needed for your enrolment", "title": "Spring enrolment",
                   "intro": 'What we still need from you. Send papers with "Send us your certificate".',
                   "items": ["Boating certificate", "Signed waiver"], "done": "We have everything we asked for. Thank you."}
    assert [(c["title"], c["items"]) for c in p.checklists(other)] == [("Spring enrolment", ["Somebody else's paper"])]
    # a checklist of a type this hub does not have is shown to no one
    p.cfg = copy.deepcopy(p.cfg)
    p.cfg["checklists"]["needed"]["type"] = "Nothing"
    assert p.checklists(ref) == []


# ------------------------------------------------------------------------------------ the questions of a kind
def test_a_figure_or_a_date_a_sailor_writes_for_a_kind_is_read_as_one_or_refused_in_their_words(school):
    """A kind's question that is a number or a date takes what a person writes only when it is one."""
    p, ref, _ = signed_in(school)
    with pytest.raises(Invalid) as bad:
        p.book(ref, "book-lesson", None, {"crew": "two", "start": "next week"})
    assert bad.value.problems == ["How many are sailing?: write a whole number, such as 3",
                                  "The first day you could start: write the date as year-month-day, such as 2025-03-01"]
    got = p.book(ref, "book-lesson", None, {"crew": "2", "start": "2030-05-01"})
    assert got["kind"] == "Book a lesson" and got["requested"] is True
    inputs = school.engine.run(got["run"])["ctx"]["input"]
    assert (str(inputs["crew"]), inputs["start"]) == ("2", "2030-05-01")


# ------------------------------------------------------------------------------------ the pages
def test_the_pages_walk_a_sailor_from_sign_in_to_their_certificates_sent(school):
    """No script anywhere: the sailor signs in, sees what is still needed and what they may send, picks files and
    sends them; one the portal does not take is said by name and they choose again; the answer is the same page however
    often the form is sent or the page reloaded."""
    from test_portal import Browser
    app = portal_app(school)
    b = Browser(app)
    status, _, page = b.go("GET", "/")
    assert "Send us documents" in page and "<strong>Send us your certificate</strong>" in page
    assert "Your boating certificate or signed waiver, as a PDF or a photo." in page and "<script" not in page
    ref = sailor(school, "S-300")
    school.create_record(school.member("ruth"), "Enrolment", {
        "sailor": ref, "season": "Spring", "status": "open", "still_needed": ["Boating <certificate>"]})
    school.create_record(school.member("ruth"), "Enrolment", {"sailor": ref, "season": "Summer", "status": "open"})
    browser_signs_in(b, "S-300")
    page = b.go("GET", "/me")[2]
    assert '<a href="/send/certificates">Send us your certificate</a>' in page
    assert "Your boating certificate or signed waiver" in page
    assert '<h2>Still needed for your enrolment</h2><p class="muted">Spring enrolment</p>' in page
    assert "<li>Boating &lt;certificate&gt;</li>" in page and "What we still need from you." in page
    assert "<p>We have everything we asked for. Thank you.</p>" in page
    assert b.go("GET", "/send/nothing-here")[0] == 404
    status, _, page = b.go("GET", "/send/certificates")
    assert status == 200 and 'enctype="multipart/form-data"' in page and 'name="files"' in page and " multiple " in page
    assert 'accept="application/pdf,image/jpeg,image/png,image/webp"' in page
    assert "A PDF or a photo (JPEG, PNG or WebP). Up to 3 files at a time, each at most 10 MB" in page
    assert "Your boating certificate or signed waiver, as a PDF or a photo.</p>" in page
    # before they first send one, what is done with it: a tick
    assert 'role="note"' in page and "Saltmarsh Sailing School keeps what you send in Canada" in page
    assert 'type="checkbox" name="noticed" value="yes" required' in page
    form = re.search(r'name="_form" value="([^"]+)"', page).group(1)
    submit = re.search(r'name="_submit" value="([^"]+)"', page).group(1)
    hd, body = multipart({"_form": form, "_submit": submit}, [("waiver.pdf", "application/pdf", PDF)])
    status, _, page = b.go("POST", "/send/certificates", headers=hd, raw=body)
    assert status == 422 and "Read what happens to what you send, and tick that you have." in page
    assert certificates(school, ref) == {}
    hd, body = multipart({"_form": form, "_submit": submit, "noticed": "yes"},
                         [("waiver.pdf", "application/pdf", PDF), ("notes.txt", "application/pdf", b"just some words")])
    status, _, page = b.go("POST", "/send/certificates", headers=hd, raw=body)
    assert status == 422 and "notes.txt: not a PDF or a photo" in page and "Nothing was sent. Choose your files again." in page
    assert certificates(school, ref) == {}
    hd, body = multipart({"_form": form, "_submit": submit, "noticed": "yes"},
                         [("waiver.pdf", "application/pdf", PDF), ("boat.jpg", "image/jpeg", PNG)])
    status, h, _ = b.go("POST", "/send/certificates", headers=hd, raw=body)
    assert status == 303 and h["Location"].startswith("/done/")
    again = b.go("POST", "/send/certificates", headers=hd, raw=body)
    assert again[0] == 303 and again[1]["Location"] == h["Location"], "the same form twice: the same answer"
    assert sorted(c["file"]["contentType"] for c in certificates(school, ref).values()) == ["application/pdf", "image/png"], \
        "a photo is what its bytes are, whatever the browser called it"
    status, _, page = b.go("GET", h["Location"])
    assert status == 200 and "<title>Sent" in page and "the organization has what you sent" in page
    assert "<li>waiver.pdf</li>" in page and "<li>boat.jpg</li>" in page and 'href="/send/certificates"' in page
    assert b.go("GET", h["Location"])[2] == page
    assert 'name="noticed"' not in b.go("GET", "/send/certificates")[2], "read once: not asked again"
    # while it is still being taken in, the page says so and asks again in a moment
    row = school.db.portal_submits.find_one({"what": "upload", "record": ref})
    school.db.portal_submits.set(row["_id"], {"state": "working"})
    page = b.go("GET", h["Location"])[2]
    assert "<title>Sending your files" in page and "We are still taking your request." in page
    assert 'http-equiv="refresh"' in page and "<li>waiver.pdf</li>" not in page
    # nothing chosen, or a body that is no form of files: choose again
    hd, body = multipart({"_form": form, "_submit": "z" * 20}, [])
    asked = []
    real = app.client.call
    app.client.call = lambda op, data=None, **kw: (asked.append(op), real(op, data, **kw))[1]
    status, _, page = b.go("POST", "/send/certificates", headers=hd, raw=body)
    assert status == 422 and "Choose a file to send." in page and "upload" not in asked, asked
    app.client.call = real
    status, _, page = b.go("POST", "/send/certificates", {"_form": form})
    assert status == 422 and "Choose a file to send." in page
    assert b.go("POST", "/sign-out", {"_form": form})[0] == 303
    assert b.go("GET", "/send/certificates")[1]["Location"] == "/sign-in"
    assert b.go("POST", "/send/certificates", headers=hd, raw=body)[1]["Location"] == "/sign-in"


def test_only_files_a_signed_in_sailor_sends_from_the_portal_may_be_a_large_body(school):
    """The portal refuses a large body before it is read unless it is files a signed-in person sends, from its own
    pages, to /send/: a stranger, another site, or any other page gets a form's size."""
    from test_portal import Browser
    from nova.web.portal_app import MAX_FORM, UPLOAD_BODY
    from nova.web.server import MAX_BODY, make_handler
    sailor(school, "S-300")
    app = portal_app(school)
    b = Browser(app)
    browser_signs_in(b, "S-300")
    cookie = "; ".join(f"{k}={v}" for k, v in b.jar.items())
    mine = {"host": "127.0.0.1:8210", "cookie": cookie}
    assert UPLOAD_BODY * 4 // 3 + MAX_FORM <= MAX_BODY, "files in base64 fit what the hub takes"
    assert app.body_limit("POST", "/send/certificates", mine) == UPLOAD_BODY
    assert app.body_limit("POST", "/send/certificates?x=1", {**mine, "origin": "http://127.0.0.1:8210"}) == UPLOAD_BODY
    assert app.body_limit("POST", "/send/certificates", {**mine, "origin": "https://elsewhere.example"}) == MAX_FORM
    assert app.body_limit("POST", "/send/certificates", {"host": "127.0.0.1:8210"}) == MAX_FORM
    assert app.body_limit("POST", "/send/certificates", {**mine, "cookie": "php_session=forged"}) == MAX_FORM
    assert app.body_limit("POST", "/book/book-lesson", mine) == MAX_FORM
    assert app.body_limit("GET", "/send/certificates", mine) == MAX_FORM
    assert app.handle("POST", "/sign-in", mine, b"x" * (MAX_FORM + 1))[0] == 413
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app, max_body=app.body_limit, timeout=5))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_address[1]
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b"POST /send/certificates HTTP/1.1\r\nHost: 127.0.0.1:8210\r\nContent-Length: 999999\r\n\r\n")
            assert b" 413 " in s.recv(200), "a stranger's large body is never read"
        junk = b"x" * (MAX_FORM * 2)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(f"POST /send/certificates HTTP/1.1\r\nHost: 127.0.0.1:8210\r\nCookie: {cookie}\r\n"
                      f"Content-Type: multipart/form-data; boundary=zz\r\nContent-Length: {len(junk)}\r\n"
                      f"Connection: close\r\n\r\n".encode() + junk)
            assert b" 422 " in s.recv(200), "the signed-in sailor's body is read, and the page says what is wrong"
    finally:
        httpd.shutdown()
