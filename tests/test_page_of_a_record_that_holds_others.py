"""The page of a record that is there for what it holds (a binder of leaves, invented, in the neutral organization): a file only its
workflow writes is a link among its details, never a frame at the top nor a box that asks for it, while a leaf's own file is still its
content; Attach is offered only for a file a person can write; and the line about the package is there only when the signature it was
given no longer covers what it holds."""
import re

import pytest

from conftest import M, snapshot_onto
from nova.web.server import App
from test_package_folder import BINDER, LEAF, OWN, binder, edit, leaf, ref, sign, yard  # noqa: F401 - yard is a fixture
from test_web import _multipart, token

AUTO = {"id": "workflow:binder-flow", "kind": "automation", "name": "Work the binder"}
STUDY = '[[field]]\nname = "study"\nlabel = "Background study"\ntype = "attachment"\nby = "workflow"\n'   # only its workflow writes it
PHOTO = '[[field]]\nname = "photo"\nlabel = "Cover photo"\ntype = "attachment"\n'
SCAN = '[[field]]\nname = "scan"\nlabel = "Scan"\ntype = "attachment"\nby = "workflow"\n'
KEPT = 'change_by = { fields = ["keeper"] }\n'


def _with(src: str, fields: str) -> str:
    """A type with more fields, before its lifecycle."""
    at = src.index("[lifecycle]")
    return src[:at] + fields + src[at:]


def put_type(h, src: str, tid: str) -> None:
    h.approve(h.member("finn"), "type", tid, h.propose("type", h.member("una"), src, "files on them")["version"])


@pytest.fixture
def files(yard):   # noqa: F811
    """The yard with a study its workflow writes on each binder, and a scan its workflow writes on each leaf."""
    def build(h):
        put_type(h, _with(BINDER, STUDY), "Binder")
        put_type(h, _with(LEAF, SCAN).replace('layout = "record"\n', 'layout = "record"\n' + OWN), "Leaf")
    snapshot_onto(yard, "page-holds-others", build)
    return yard


def page(h, r: dict, who: str = "una", query: str = "") -> str:
    code, _, body = App(h, dev=True).handle("GET", f"/records/{ref(r)}{query}", {"cookie": f"nova_as={who}"}, b"")
    assert code == 200, code
    return body.decode()


def parts(html: str) -> tuple[str, str]:
    """``(the content of the page, its Details tab)``."""
    return html.split('id="content"', 1)[1].split('<nav class="tabs"', 1)[0], html.split('id="tab-details"', 1)[1]


def written(h, r: dict, field: str, name: str = "Study.pdf") -> None:
    """The field's file, as a workflow writes it."""
    h.update_record(AUTO, ref(r), {field: h.add_file(M(h, "una"), r["resourceType"], b"%PDF-1.4 a study", name, "application/pdf")})


def test_a_file_only_the_workflow_writes_is_a_link_in_the_details_of_what_holds_others_and_a_leaf_s_own_is_still_framed(files):
    h = files
    b = binder(h)
    a = leaf(h, b)
    content, details = parts(page(h, b))
    assert "It is not here yet" not in content and "Background study" not in content     # no box that asks for it
    assert "Hull plan" in content and "<th>Background study</th>" not in details
    written(h, b, "study")
    content, details = parts(page(h, b))
    row = re.search(r"<tr><th>Background study</th><td>(.*?)</td></tr>", details).group(1)
    assert re.search(r'<a href="/records/Binder/[^"]+/files/[0-9a-f]{64}">Study\.pdf</a>', row)
    assert "Study.pdf" not in content and "<iframe" not in content
    # a leaf holds nothing: its file, whoever writes it, is its content, and a leaf with none says so
    content, details = parts(page(h, a))
    assert "rec-file-wait" in content and "<b>Scan</b>" in content
    written(h, a, "scan", "Hull.pdf")
    content, details = parts(page(h, a))
    assert '<iframe class="doc-frame"' in content and "Hull.pdf" in content and "<th>Scan</th>" not in details


def test_a_view_screen_that_has_no_place_for_the_linked_file_does_not_lose_it(files):
    h = files
    put_type(h, _with(BINDER, STUDY).replace("[lifecycle]\n", '[[screen]]\nid = "view"\n[[screen.tab]]\nlabel = "What"\nfields = ["title"]\n[lifecycle]\n', 1), "Binder")
    b = binder(h)
    written(h, b, "study")
    details = parts(page(h, b))[1]
    assert details.count("<th>Background study</th>") == 1 and "Study.pdf" in details


@pytest.mark.parametrize("place, on", [("", "details"), (', "study"', "screen-more")])
def test_the_linked_file_is_on_the_tab_that_has_a_place_for_it_else_on_the_first(files, place, on):
    """Undo: the line that adds a linked file no tab has a place for; and leave every file off the tabs (``not self._linked_file``)."""
    h = files
    tabs = '[[screen]]\nid = "view"\n[[screen.tab]]\nlabel = "What"\nfields = ["title"]\n[[screen.tab]]\nlabel = "More"\nfields = ["keeper"' + place + "]\n"
    put_type(h, _with(BINDER, STUDY).replace("[lifecycle]\n", tabs + "[lifecycle]\n", 1), "Binder")
    b = binder(h)
    written(h, b, "study")
    for tab in ("details", "screen-more"):
        got = page(h, b, query=f"?tab={tab}").split('<div class="rec-tab"', 1)[1]
        assert got.count("<th>Background study</th>") == (tab == on) and ("Study.pdf" in got) == (tab == on), tab


def test_attach_is_offered_only_for_a_file_a_person_can_write_and_another_is_refused_before_it_is_kept(files):
    h = files
    b = binder(h)
    assert "/attach" not in page(h, b)                                            # the study alone: its workflow's
    body, ctype = _multipart({"field": "study"}, ("mine.pdf", "application/pdf", b"%PDF-1.4 mine"))
    kept_files = lambda: h.db.events.find({"action": "file.added", "actor": "una"})   # noqa: E731
    code, _, said = App(h, dev=True).handle("POST", f"/records/{ref(b)}/attach", {"authorization": f"Bearer {token(h, 'una')}", "content-type": ctype}, body)
    assert code != 303 and b"Pick the field to attach the file to" in said
    assert not kept_files()
    put_type(h, _with(BINDER, STUDY + PHOTO), "Binder")                           # one a person writes, beside it
    form = re.search(r'<form method="post" action="[^"]+/attach".*?</form>', page(h, b), re.S).group(0)
    assert '<input type="hidden" name="field" value="photo">' in form and "study" not in form
    put_type(h, _with(BINDER, STUDY + PHOTO + KEPT), "Binder")                    # one only its keeper changes
    kept = binder(h, "Kept file", keeper=M(h, "finn")["id"])
    assert "/attach" in page(h, kept, "finn") and "/attach" not in page(h, kept, "una")


def test_a_package_says_only_that_its_signature_no_longer_covers_what_it_holds(files):
    h = files
    b = binder(h)
    a = leaf(h, b)
    banner = lambda: re.findall(r'<div class="flash info"><p>(.*?)</p></div>', page(h, b))   # noqa: E731
    assert banner() == []                                                         # not signed: the strip and the tab say it
    sign(h, b)
    assert banner() == []                                                         # signed, and it covers what it holds
    edit(h, a, {"title": "Hull plan B"})
    assert len(banner()) == 1 and "no longer covers what this holds: signed version" in banner()[0] and "Hull plan B changed" in banner()[0]
    sign(h, b)
    assert banner() == []


def test_what_changed_since_a_package_was_signed_names_only_what_the_reader_may_open(files, monkeypatch):
    h = files
    b = binder(h)
    a, kept = leaf(h, b), leaf(h, b, "Kept leaf")
    sign(h, b)
    edit(h, a, {"title": "Hull plan B"})
    edit(h, kept, {"title": "Kept leaf two"})
    said = lambda who: h.signed_covers(M(h, who), ref(b), h.signatures(M(h, who), ref(b))[0])   # noqa: E731
    assert "Hull plan B" in said("finn") and "Kept leaf two" in said("finn")
    real = h.kept_from
    monkeypatch.setattr(h, "kept_from", lambda member, r, *a_, **kw: r == ref(kept) and member["id"] == "finn" or real(member, r, *a_, **kw))
    assert "Hull plan B" in said("finn") and "Kept leaf" not in said("finn")
    assert "Kept leaf two" in said("una")
    monkeypatch.setattr(h, "kept_from", lambda member, r, *a_, **kw: r in (ref(kept), ref(a)))
    assert said("finn").endswith("before what it holds changed")
