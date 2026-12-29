"""Document control keeps its documents whole (UI 3.5, UI 3.7, workflow 5.7): a document number names one document; what a
released template holds offers nothing its save would refuse, in one banner; any kind of document is a document throughout;
a folder or a space says what it holds; New document makes a Word file. Everything is invented."""
import io
import re
import zipfile

import pytest

from conftest import tree_org
from dmslib import collabora as cool
from dmstree import decide, doc, proposal_template, read, ref, release, release_contents, space
from nova.hub import Invalid
from nova.web.server import App
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def test_a_second_document_with_the_same_number_is_refused_naming_the_first(dms):
    h = dms
    where = space(h, "Forms")
    first = doc(h, "sam", "Calibration cost log", where, number="FRM-002")
    with pytest.raises(Invalid) as err:
        doc(h, "sam", "Cost log, again", where, number="FRM-002")
    assert "Document number" in str(err.value.problems) and "FRM-002 Calibration cost log" in str(err.value.problems)
    other = doc(h, "sam", "Calibration plan", where, number="FRM-003")
    with pytest.raises(Invalid, match="not unique"):   # changed to one that is taken, however it is written
        h.update_record(h.member("sam"), ref(other), {"number": " frm-002 "})
    h.update_record(h.member("sam"), ref(other), {"number": "FRM-004"})
    assert read(h, other)["number"] == "FRM-004" and read(h, first)["number"] == "FRM-002"


def _page(server, h, who, r):
    code, html = call(server, "GET", f"/records/{r}", token(h, who))
    assert code == 200
    return re.sub(r' data-refuses="[^"]*"', "", html)   # (what each place refuses is the navigator's drag data, never said in the page)


def test_a_document_in_a_released_template_offers_nothing_it_would_refuse_and_says_so_once(dms, server):
    h = dms
    t = proposal_template(h)
    key = h.key_of(t["template"])
    draft = _page(server, h, "sam", t["tech"])
    for offered in ("?edit=1", "/attach"):   # a draft template: all of it is open
        assert offered in draft, offered
    assert "Locked:" not in draft
    release(h, t["template"])
    page = _page(server, h, "sam", t["tech"])
    for offered in ("?edit=1", "/attach", "Change type", "data-office-new"):
        assert offered not in page, offered
    assert page.count(f"Locked: part of the template {key}, which is released. Revise {key} to change it.") == 1
    assert f"Part of {key}" not in page and "is not edited" not in page   # the one banner, not two, and it says what opens it: not the
    assert "Revise to change it" not in page                              # document's own Revise, which its template refuses


def test_nothing_is_added_under_what_a_template_holds_locked(dms):
    h = dms
    t = proposal_template(h)
    app = App(h, dev=False)
    opens = lambda r: app.open_to_add(h.record_type(r.split("/")[0]), read(h, r))   # noqa: E731
    assert opens(t["template"]) and opens(t["vol1"])
    release_contents(h, t["template"])
    h.update_record(h.member("sam"), t["template"], {"status": "review"})
    assert not opens(t["template"]) and not opens(t["vol1"])      # in review: locked
    decide(h, t["template"], "approve")
    assert not opens(t["template"]) and not opens(t["deep"])      # released: frozen
    assert opens(t["where"])                                       # the space it is kept in takes new work


def test_a_folder_and_a_space_say_what_they_hold(dms, server):
    h = dms
    t = proposal_template(h)
    folder_page = _page(server, h, "sam", t["vol1"])
    assert "<h2 id='contents-h'>Contents " in folder_page and "Technical volume" in folder_page and "Annexes" in folder_page
    holds = re.search(r"<section class='children contents'[^>]*>.*?</section>", folder_page, re.S).group(0)
    assert "Technical volume" in holds and "Cost volume" not in holds    # not what is in another folder
    space_page = _page(server, h, "sam", t["where"])
    assert "<h2 id='contents-h'>Contents " in space_page and "Proposal pack" in space_page
    empty = h.create_record(h.member("rana"), "Space", {**h.space_defaults("Space"), "name": "Empty shelf"})
    assert "Nothing in it yet." in _page(server, h, "sam", f"Space/{empty['id']}")


def test_any_kind_of_document_shows_its_number(dms):
    h = dms
    kind = lambda t, b: t in ("Policy", "Document") and b == "Document"   # noqa: E731 - a kind of document, as is_a says it
    assert h.pack.summarize({"resourceType": "Policy", "number": "POL-1", "title": "Safety"}, is_a=kind) == "POL-1 Safety"
    assert h.pack.summarize({"resourceType": "Document", "number": "SOP-9", "title": "Wash"}, is_a=kind) == "SOP-9 Wash"
    assert not h.pack.summarize({"resourceType": "Space", "name": "Forms"}, is_a=kind)


def test_new_document_offers_a_word_file_first_and_it_is_a_valid_one():
    assert next(iter(cool.BLANK_KINDS)) == "docx" and cool.BLANK_KINDS["docx"] == "Word document"
    z = zipfile.ZipFile(io.BytesIO(cool.blank_document("docx")))
    assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml"} <= set(z.namelist())
    assert re.search(r"wordprocessingml.document.main\+xml", z.read("[Content_Types].xml").decode())
    assert b"<w:body>" in z.read("word/document.xml")
