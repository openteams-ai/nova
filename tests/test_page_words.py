"""Words on the page (re-walk 4, round 4): a type's label keeps its acronym's capitals in a refusal; the left panel leaves
out a type whose records the person's access never reads; the empty file card names where Attach is; a state in running text is
lower case; a revision's card says what changed once."""
import re

import pytest

import test_reach_core as reach
from conftest import M, tree_org
from dmstree import doc, pdf, read, ref, space
from nova.hub import Denied
from test_check_together import in_force
from test_dms_revision import _released_then_revised
from test_list_in_a_space import ask
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=False)


# ----------------------------------------------------------------------------------------------- 1: acronyms in labels
def test_a_refusal_keeps_the_capitals_of_a_type_label_that_is_an_acronym(hub, monkeypatch):
    """Undo: put ``.lower()`` back in ``Hub._label_of`` (the 403 said "this sop audit")."""
    monkeypatch.setattr(reach, "TYPES", tuple(
        'id = "Audit"\nextends = "Engagement"\nlabel = "SOP audit"\n' if t == reach.AUDIT else t for t in reach.TYPES))
    refs = reach._world(hub)
    with pytest.raises(Denied) as e:
        hub.read_record(M(hub, "liam"), refs["audit_acme"])
    assert "You may not open this SOP audit: " in str(e.value) and "sop audit" not in str(e.value)
    assert hub._label_of("Client") == "client"           # a plain label is lower case in a sentence, as before


# ----------------------------------------------------------------------------------------------- 2: the left panel by access
def _kinds(hub, who: str) -> set[str]:
    """The types of no space that a person's left panel lists under Setup, and the same when Setup is opened on a page."""
    listed, (code, part) = set(hub.topmost_readable(M(hub, who), hub.types_in_no_space())), ask(hub, who, "/panel/in?node=Setup/setup")
    drawn = set(re.findall(r'<a class="ot-name ot-line" href="/records/(\w+)"', part)) if code == 200 else set()
    assert "Plain" in listed or "Plain" not in drawn and "Plain" not in part
    assert ("Plain" in listed) is ("Plain" in drawn)
    return listed


def test_the_left_panel_leaves_out_a_type_the_person_can_never_read_and_keeps_one_they_may(hub):
    """Undo: ``self.may_read(member, t)`` in ``Hub.topmost_readable``."""
    reach._world(hub)
    rana, liam = M(hub, "rana"), M(hub, "liam")           # rana holds no role that reads the type's data class; liam does
    assert not hub.may_read(rana, "Plain") and hub.may_read(liam, "Plain")
    assert "Plain" not in _kinds(hub, "rana") and "Plain" in _kinds(hub, "liam")
    names = lambda who: "Open to all" in ask(hub, who, "/views/base-plain-list")[1]   # noqa: E731  (the list of them, by its address, as before)
    assert names("liam") and not names("rana")


def test_a_type_stays_for_someone_who_may_read_it_though_it_has_no_records_yet(hub):
    """Not by whether it is empty today: nobody made a Plain record here, and liam still has its line."""
    for src in reach.TYPES:
        reach._in_force(hub, src)
    assert "Plain" in _kinds(hub, "liam") and "Plain" not in _kinds(hub, "rana")


# ----------------------------------------------------------------------------------------------- 3: the file card
def test_the_empty_file_card_names_where_attach_is_not_edit(dms, server):
    """Undo: put "attaches the file from Edit." back in ``files_html``."""
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), keeper="sam"))
    code, page = call(server, "GET", f"/records/{d}", token(h, "sam"))
    box = page.split("rec-file-wait", 1)[1].split("</figure>", 1)[0]
    assert "attaches the file with Attach, on the Details tab below." in box and "from Edit" not in box
    assert "<button>Attach</button>" in page.split('id="tab-details"', 1)[1]      # and it is there, in Details


def test_the_empty_file_card_names_the_tab_that_has_attach_by_the_name_the_types_screen_gives_it(hub, server):
    in_force(hub, ("type", {"id": "Leaflet", "label": "Leaflet", "plural": "Leaflets", "scheme": "workshop-service", "title": "{name}",
                            "field": [{"name": "name", "label": "Name", "required": True}, {"name": "shelf", "label": "Shelf"},
                                      {"name": "for_whom", "label": "For whom"}, {"name": "file", "label": "File", "type": "attachment"}],
                            "screen": [{"id": "view", "tab": [{"label": "Where", "fields": ["shelf"]}, {"label": "Who", "fields": ["for_whom"]}]}]}))
    r = f"Leaflet/{hub.create_record(M(hub, 'liam'), 'Leaflet', {'name': 'Belts', 'shelf': 'B2'})['id']}"
    code, page = call(server, "GET", f"/records/{r}", token(hub, "liam"))
    tabs = page.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0]
    assert code == 200 and ">Where</a>" in tabs and ">Details</a>" not in tabs and "<button>Attach</button>" in page.split('<nav class="tabs"', 1)[1]
    assert "attaches the file with Attach, on the Where tab below." in page.split("rec-file-wait", 1)[1].split("</figure>", 1)[0]


BINDER = """id = "Binder"
label = "Binder"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "file"
label = "Bound copy"
type = "attachment"
attach = false
[[field]]
name = "source"
label = "The month's scans"
type = "attachment"
"""


def test_a_file_its_workflow_makes_is_not_asked_for_and_the_attach_form_names_the_file_it_takes(hub, server):
    """The card of the first file sent a person to an Attach form that takes the second one, and called it "File"."""
    kind = reach._in_force(hub, BINDER)
    assert [f["name"] for f in _app(hub)._attachable(kind)] == ["source"]
    rec = hub.create_record(M(hub, "liam"), "Binder", {"title": "December"})
    code, page = call(server, "GET", f"/records/Binder/{rec['id']}", token(hub, "liam"))
    box = page.split("rec-file-wait", 1)[1].split("</figure>", 1)[0]
    assert "<b>Bound copy</b>" in box and "Its workflow makes it." in box and "Attach" not in box
    form = page.split("/attach\"", 1)[1].split("</form>", 1)[0]
    assert 'name="field" value="source"' in form and "<label>The month&#x27;s scans (up to " in form


def test_a_reader_is_not_told_to_attach(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), keeper="sam"))
    code, page = call(server, "GET", f"/records/{d}", token(h, "liam"))
    box = page.split("rec-file-wait", 1)[1].split("</figure>", 1)[0]
    assert "Nobody has attached it yet." in box and "Attach" not in box


# ----------------------------------------------------------------------------------------------- 4: states in a sentence
def test_a_state_and_a_type_label_in_running_text_are_lower_case(dms, server):
    """Undo: put ``rt.status_label(st)`` and ``a_an(rt.label)[0].upper() + ...`` back in the locked banner, and
    ``_state_loz`` in the move dialog's "from ... to ..."."""
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", pdf("one")), keeper="sam"))
    rt = h.record_type("Document")
    assert rt.state_label("review") == "In review" and rt.label[:1].isupper() and rt.label != rt.label.lower()
    code, dialog = call(server, "GET", f"/records/{d}/move?to=review", token(h, "sam"))
    text = re.sub(r"<[^>]+>", "", dialog.split("data-modal-body", 1)[1].split("<form", 1)[0])
    assert ": from draft to in review." in text and "DRAFT" not in text and "In review" not in text
    h.update_record(M(h, "sam"), d, {"status": "review"})
    code, page = call(server, "GET", f"/records/{d}", token(h, "sam"))
    said = rt.label[:1].lower() + rt.label[1:]
    assert f"{'An' if said[0] in 'aeiou' else 'A'} {said} that is <b>in review</b> is not edited." in page
    assert "<b>In review</b> is not edited" not in page and f"A {rt.label} that" not in page


def test_an_acronym_in_a_label_keeps_its_capitals_at_the_start_of_a_sentence(dms):
    """The banner's lead is the label with its article, capitalised: an acronym stays as written."""
    app = _app(dms)
    assert app._a_label(dms.record_type("Document")) == "A controlled document"
    import types
    assert app._a_label(types.SimpleNamespace(label="SOP review")) == "An SOP review"
    assert app._a_label(types.SimpleNamespace(label="Service order")) == "A service order"
    assert app._state_in_text("in-review", None) == "in review"


# ----------------------------------------------------------------------------------------------- 5: said once
def test_a_revision_card_says_what_changed_once(dms, server):
    """Undo: drop the ``values`` test in ``_draft_changes``: the same text came again under "What changes, and why"."""
    h = dms
    d, _first, _draft = _released_then_revised(h)
    sam = M(h, "sam")
    h.update_record(sam, d, {"change_summary": "Gloves"})   # as Revise starts it: the summary is the reason it was opened
    assert read(h, d)["revision_reason"] == "Gloves"
    for who in ("sam", "amara"):
        code, page = call(server, "GET", f"/records/{d}", token(h, who))
        card = re.search(r'<section class="card draft-beside".*?</section>', page, re.S).group(0)
        assert len(re.findall(r"\bGloves\b", card)) == 1, who
        assert "What changes, and why" not in card
    h.update_record(sam, d, {"change_summary": "Gloves are now required"})   # a summary of its own: the reason is said too
    code, page = call(server, "GET", f"/records/{d}", token(h, "sam"))
    card = re.search(r'<section class="card draft-beside".*?</section>', page, re.S).group(0)
    assert "What changes, and why" in card and "Gloves are now required" in card
