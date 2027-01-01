"""Document control, two rules the 2026-12-10 review asked for: a document number is held until its document is
discarded (a released number is never reused: a superseded or released document keeps it, and the refusal says who holds
it and what it is), and a document made again from a template follows its kind's own workflow once, as one made by hand does (#76).
Everything is invented and built in code (tests/dmstree.py)."""
import json

import pytest

from conftest import M, tree_org
from dmstree import doc, folder, from_folder, link, read, ref, release, space, take_off_gate, template, tree_of, use
from nova.hub import Invalid


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def _taken(h, where, number):
    with pytest.raises(Invalid) as err:
        doc(h, "sam", "A second one", where, number=number)
    return " ".join(err.value.problems)


def test_a_discarded_draft_frees_its_number_and_a_second_document_may_use_it(dms):
    h = dms
    where = space(h, "Forms")
    first = doc(h, "sam", "Pump manual", where, number="FRM-002", keeper="sam")
    assert "FRM-002 is held by" in _taken(h, where, "FRM-002")
    h.move_record(M(h, "sam"), ref(first), "discarded", {"discarded_because": "Written again elsewhere"})
    again = doc(h, "sam", "Pump manual, rewritten", where, number="FRM-002")   # never released: the number is free
    assert read(h, again)["number"] == "FRM-002" and read(h, first)["status"] == "discarded"
    assert "Pump manual, rewritten" in _taken(h, where, "frm-002")             # and the new one holds it


def test_a_released_or_superseded_document_keeps_its_number_and_the_refusal_says_who_holds_it(dms):
    h = dms
    where = space(h, "Forms")
    kept = doc(h, "sam", "Pump manual", where, number="FRM-002", keeper="sam")
    assert "FRM-002 is held by 'FRM-002 Pump manual', which is draft" in _taken(h, where, "FRM-002")
    stored = read(h, kept)
    h.records.update("Document", stored["id"], {**stored, "status": "superseded"})   # in use once, now out of it
    words = _taken(h, where, "FRM-002")
    assert "FRM-002 is held by 'FRM-002 Pump manual', which is superseded" in words
    assert "FRM-003 is held" not in _taken(h, where, "FRM-002")
    free = doc(h, "sam", "Pump manual, next", where, number="FRM-003")             # another number is free
    assert read(h, free)["number"] == "FRM-003"


# ------------------------------------------------------------------------------------ a kind's own workflow
FORM_FILED = json.dumps({"id": "form-filed", "title": "File a form", "record": "Document",
                         "start": {"label": "Filed", "do": [{"id": "note", "action": "context.set"}]}})
FORM = {"id": "Form", "extends": "Document", "key": "FRM", "label": "Form", "plural": "Forms",
        "workflow": {"id": "form-filed"}}   # (which has no states: nor has a Form)


def _forms(h) -> int:
    return h.db.runs.count({"workflow_id": "form-filed"})


def _a_kind_that_starts_its_own_workflow(h):
    rana, amara = M(h, "rana"), M(h, "amara")
    h.approve_workflow(amara, "form-filed", h.propose_workflow(rana, FORM_FILED, "files a form")["version"])
    h.approve(amara, "type", "Form", h.propose("type", rana, json.dumps(FORM), "a kind with its own workflow")["version"])


def test_a_document_made_again_from_a_template_or_a_folder_starts_its_kind_s_own_workflow_once(dms):
    """A kind of document that starts a workflow of its own when one is made by hand (here, filing a form) starts it in a
    template or a document package being made too, by hand or as a copy: each document there follows its own workflow. It
    starts once for each, and neither the template's review nor its release starts one again."""
    h = dms
    take_off_gate(h, "dms-template")                       # this kind has no review of its own: its template goes with it a draft
    _a_kind_that_starts_its_own_workflow(h)
    sam = M(h, "sam")
    where = space(h, "Forms")
    h.create_record(sam, "Form", {"title": "A loose form", "owned_by": link(ref(where)), "keeper": "sam"})
    assert _forms(h) == 1                                  # made by hand outside a package
    with pytest.raises(Invalid, match="given by the move that asks for it, not written by hand"):   # a Form has no such move
        h.create_record(sam, "Form", {"title": "A torn form", "owned_by": link(ref(where)), "keeper": "sam", "discarded_because": "Torn"})
    t = template(h, "sam", "Forms pack", space(h, "Templates"))
    h.create_record(sam, "Form", {"title": "Intake form", "owned_by": link(ref(t)), "parent": link(ref(t)), "keeper": "sam"})
    assert _forms(h) == 2                                  # and in a template
    release(h, ref(t))
    assert _forms(h) == 2                                  # sent, approved and released: nothing starts again
    _run, got = use(h, ref(t))
    made = tree_of(h, got["package"])[("Intake form",)]
    assert made["resourceType"] == "Form" and got["documents"] == 1
    assert _forms(h) == 3                                  # the copy made in the package is a draft of its own
    f = folder(h, "sam", "Forms folder", space(h, "Drafts"))
    h.create_record(sam, "Form", {"title": "Folder form", "owned_by": link(ref(f)), "parent": link(ref(f)), "keeper": "sam"})
    assert _forms(h) == 4                                  # in a plain folder
    _run, got = from_folder(h, ref(f))
    assert tree_of(h, got["template"])[("Folder form",)]["resourceType"] == "Form"
    assert _forms(h) == 5                                  # and the copy in the template made from it


# ------------------------------------------------------------------------------------ the tree asks a package once
def test_a_tree_asks_which_package_holds_what_is_below_an_owner_once_for_all_its_siblings(dms, monkeypatch):
    from dmstree import proposal_template
    from nova.web.outline import adder
    from nova.web.server import App
    h = dms
    t = proposal_template(h)
    sam = M(h, "sam")
    sibs = [doc(h, "sam", f"Annex {n}", t["vol1"]) for n in range(5)]
    nodes = [{"ref": ref(d), "rec": read(h, d), "kids": [], "n": 0} for d in sibs]
    climbs, real = [], h.owners_up
    monkeypatch.setattr(h, "owners_up", lambda *a, **k: climbs.append(1) or real(*a, **k))
    adds = adder(App(h, dev=False), sam, [])
    assert [adds(n) for n in nodes] == [[]] * 5
    assert len(climbs) == 1, len(climbs)
    release(h, t["template"])                       # frozen: every sibling takes nothing new, and still one climb
    climbs.clear()
    adds = adder(App(h, dev=False), sam, ["Document"])
    assert [adds(n) for n in nodes] == [[]] * 5 and len(climbs) == 1
