"""A document's page (#407, a part of #610): one way into its file at the top, named for what this reader may do there, and the
document itself in sight without scrolling."""
import html
import re
from types import SimpleNamespace

import pytest

from chrome_helper import chrome_tab
from dmstree import doc, pdf, space
from dmstree import ref as ref_of
from nova.web.records_pages import RecordPages
from nova.web.server import App
from test_dms_control import dms  # noqa: F401
from test_office import mock_cool  # noqa: F401
from test_record_head import KEYS, menu, site  # noqa: F401
from test_review_comments import docx, review  # noqa: F401


def page_of(hub, ref, who):
    page = App(hub, dev=True).handle("GET", f"/records/{ref}", {"cookie": f"nova_as={who}", "host": "127.0.0.1:8204"}, b"")[2].decode()
    return page.split('<main id="main"', 1)[1].split("</main>", 1)[0]


def way_in(page):
    """(what the button at the top says, where it goes), or None."""
    m = re.search(r'<a class="btn secondary rec-file-way" href="([^"]*)">([^<]*)</a>', page)
    return (m.group(2), html.unescape(m.group(1))) if m else None


def beside(page):
    """The links beside the file: {their words: where they go}."""
    line = page.split('class="rec-file-ways"', 1)[1].split("</p>", 1)[0]
    return {words: html.unescape(href) for href, words in re.findall(r'<a href="([^"]*)"[^>]*>([^<]*)</a>', line)}


# ---- in plain words
def test_the_way_in_at_the_top_is_the_most_the_reader_may_do_with_any_of_the_files():
    said = {"one": {"read": "/one?view=1"}, "two": {"edit": "/two", "read": "/two?view=1"}, "three": {"edit": "/three"},
            "bad": {"edit": "https://elsewhere.example/x", "comment": "//elsewhere.example/x", "read": 7}}
    viewer = {"extensions": ["odt"], "ways": lambda app, rec, a: said[a["name"][:-4]]}
    page = RecordPages()
    page.hub = SimpleNamespace(pack=SimpleNamespace(viewers={"x.viewer": viewer}))
    rt = SimpleNamespace(fields=[{"name": "files", "path": "files", "type": "attachment", "list": True}])
    rec = lambda *names: {"resourceType": "Memo", "id": "m1", "files": [{"name": f"{n}.odt", "blob": f"{i:064x}"} for i, n in enumerate(names)]}  # noqa: E731
    assert page.main_file(rt, [rec("one", "two", "three")]) == (f"{1:064x}", "edit", "/two")
    assert page.main_file(rt, [rec("one")]) == (f"{0:064x}", "read", "/one?view=1")
    assert page.main_file(rt, [rec("one"), rec("two")])[2] == "/two"     # the draft's first, unless there is more to do with the other
    assert page.main_file(rt, [rec("bad")]) is None and page.main_file(rt, [rec()]) is None   # only an address of Nova's is a way in


# ---- on the page
@pytest.fixture
def cooled(review, mock_cool, monkeypatch):  # noqa: F811
    """A document in review with Collabora set up: sam wrote it, liam has the review, noor reads."""
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    return review


def test_an_author_edits_an_approver_comments_and_a_reader_reads(cooled):
    h, d = cooled.h, cooled.d
    at = f"/records/{d}/office/file/{cooled.blob}"
    approver, reader = page_of(h, d, "liam"), page_of(h, d, "noor")
    assert way_in(approver) == ("Comment in the document", at)
    assert way_in(reader) == ("Read full screen", f"{at}?view=1")
    assert list(beside(approver)) == ["Full screen", "Download"] and list(beside(reader)) == ["Download"]   # each way is there once
    for page in (approver, reader):                                              # why it is not edited: once, beside its name
        assert page.count("is not edited.") == 1 and "is not edited." in page.split('<p class="rec-file-head">', 1)[1].split("</p>", 1)[0]
    ref = ref_of(doc(h, "sam", "Rota", space(h, "Rotas"), ("Rota.docx", docx())))
    author = page_of(h, ref, "sam")
    assert way_in(author) == ("Edit document", f"/records/{ref}/office/file/{h.records.read(*ref.split('/', 1))['file']['blob']}")
    assert list(beside(author)) == ["Full screen", "Download"] and "Edit together" not in author and ">Open<" not in author
    assert list(menu(author))[0] == "Edit details" and menu(author)["Edit details"] == f"/records/{ref}?edit=1#edit"   # the other edit, first in the menu
    top = author.split('<div class=actions>', 1)[1].split('<details class="menu-pop rec-menu"', 1)[0]
    assert re.findall(r">([^<>]+)</a>", top) == ["Edit document"]
    for page in (author, approver, reader):
        assert len(re.findall(r'class="[^"]*\bprimary\b', page.split('id="comments"', 1)[0])) <= 1


def test_where_nothing_opens_the_file_its_details_are_what_is_edited(dms):  # noqa: F811
    h = dms
    where = space(h, "Rotas")
    held = ref_of(doc(h, "sam", "Rota", where, ("Rota.pdf", pdf("one"))))
    page = page_of(h, held, "sam")
    assert way_in(page) is None and ">Edit details</a>" in page.split('<div class=actions>', 1)[1].split("<details", 1)[0]
    assert beside(page)["Full screen"].endswith(f"/files/{h.records.read(*held.split('/', 1))['file']['blob']}")
    none = page_of(h, ref_of(doc(h, "sam", "Plan", where)), "sam")
    assert ">Edit</a>" in none and "Edit details" not in none                    # no file: there is one thing to edit


# ---- in a browser
@pytest.mark.integration   # a browser
def test_the_document_starts_in_sight_and_the_keyboard_finds_the_ways_past_it(cooled, site):  # noqa: F811
    d = cooled.d
    with chrome_tab(f"{site}/records/{d}", cookie=("nova_as", "liam"), window=(1280, 800)) as (chrome, tab, run):
        def press(key):
            for kind in ("keyDown", "keyUp"):
                chrome.call("Input.dispatchKeyEvent", {"type": kind, **KEYS[key]}, tab)
        seen = """[...document.querySelectorAll('.doc-skip')].map((n) => { const b = n.getBoundingClientRect(); return b.width > 2 && b.height > 2; })"""
        frame = "Math.round(document.querySelector('iframe.doc-office').getBoundingClientRect().top)"
        top, hidden = run(frame), run(seen)
        above = run("[...document.querySelectorAll('.crumbs, .pagehead, .rec-line, .wf-strip, .record > .flash, .rec-file-head')].map((n) => { const b = n.getBoundingClientRect(); return [n.className, Math.round(b.top), Math.round(b.bottom)]; })")
        assert top <= 300, (top, above)
        assert hidden == [False, False]
        run("document.querySelector('.rec-file-ways a[download]').focus()")
        press("Tab")
        assert run("document.activeElement.textContent") == "Skip the document"
        assert run(seen) == [True, False] and run(frame) == top                  # it shows over the document, which stays where it is
        press("Tab")
        assert run("document.activeElement.textContent") == "Work in the document"
        press("Enter")
        assert run("document.querySelector('iframe.doc-office').inert") is False
        plain = run("""(() => { const n = document.createElement('div'); n.className = 'flash info'; document.querySelector('.record').append(n);
          const s = getComputedStyle(n); return [s.backgroundColor, s.paddingLeft, getComputedStyle(n, '::before').content]; })()""")
        assert plain == ["rgba(0, 0, 0, 0)", "0px", "none"]                      # what is so and asks nothing of anyone is no box


@pytest.mark.integration   # a browser
def test_alt_e_edits_the_details_from_inside_the_closed_menu(cooled, site):  # noqa: F811
    h = cooled.h
    ref = ref_of(doc(h, "sam", "Rota", space(h, "Rotas"), ("Rota.docx", docx())))
    with chrome_tab(f"{site}/records/{ref}", cookie=("nova_as", "sam"), window=(1280, 800)) as (chrome, tab, run):
        assert run("document.querySelector('.rec-menu').open") is False
        for kind in ("keyDown", "keyUp"):
            chrome.call("Input.dispatchKeyEvent", {"type": kind, "key": "e", "code": "KeyE", "unmodifiedText": "e",
                                                    "windowsVirtualKeyCode": 69, "modifiers": 1}, tab)
        chrome.event("Page.loadEventFired")
        assert run("!!document.querySelector('form#edit')")
