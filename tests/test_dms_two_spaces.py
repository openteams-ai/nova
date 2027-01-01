"""Two spaces treat controlled documents differently (#577, phase 6), by the specifications each is set up by and with nothing changed in
document control: Policies as ever, and Forms, which takes documents alone, on a workflow of the organization's own. Everything is
invented and built in code (``tests/dmstree.py``)."""
import json
from pathlib import Path

import pytest

import specs
from conftest import M, tree_org
from dmstree import decide, doc, pdf, read, ref
from nova import pack as packmod
from nova import views as viewmod
from nova.hub import Invalid
from specs import RECORDS, SCREENS, WORKFLOWS, approve, draft, follows, offers
from test_carried_workflow import carried
from test_check_together import in_force
from test_screens import put

FORMS = "form-check"
CHECK = "Check the form and approve it"


@pytest.fixture
def two(hub):
    """(the hub, Policies, Forms)."""
    tree_org(hub)
    own = json.loads((Path(packmod.MODULES_DIR) / "dms" / "workflows" / "dms-document.json").read_text())
    own.update(id=FORMS, title="Check a form")
    del own["change_kind_by"], own["usual"]   # (one workflow says each: who changes a document's kind, and that it is the usual one)
    next(s for s in own["state"] if s["id"] == "review")["work"][0]["title"] = CHECK
    in_force(hub, ("workflow", own))
    put(hub, "screen", {"id": "form-page", "title": "A form's page", "shows": True, "tab": [{"fields": ["number", "keeper"]}]})
    records = approve(hub, draft(hub, RECORDS, name="Forms", types=offers("Document")))
    of = {"name": "Forms", "record_specification": {"reference": records}}
    flows = approve(hub, draft(hub, WORKFLOWS, **of, workflows=follows(Document=FORMS)))
    pages = approve(hub, draft(hub, SCREENS, **of, screens=[{"type": "Document", "action": "view", "screen": "form-page"}]))
    return hub, specs.space(hub, "Policies"), specs.space(hub, "Forms", record_specification=records, workflow_specification=flows,
                                                          screen_specification=pages)


def sent_for_review(h, title: str, home: str) -> str:
    d = ref(doc(h, "sam", title, home, (f"{title}.pdf", pdf(title)), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    return d


def waiting(h) -> dict[str, str]:
    """The reviews the page Documents lists: the record of each, with the work it waits for."""
    table = next(w for w in viewmod.compute(h, M(h, "amara"), h.view("dms-documents")) if w["title"] == "Reviews waiting")
    return {r["record"]: r["work"] for r in table["rows"]}


def test_a_document_walks_its_space_s_workflow_and_the_documents_page_lists_both(two):
    h, policies, forms = two
    p, f = sent_for_review(h, "Sharps", policies), sent_for_review(h, "Intake form", forms)
    assert (carried(h, p), carried(h, f)) == ("dms-document", FORMS)
    got = waiting(h)
    assert got[f] == CHECK and got[p] == "Approve the document for use"
    decide(h, p, "approve", "amara", workflow="dms-document")
    decide(h, f, "approve", "amara", workflow=FORMS)
    assert [read(h, d)["status"] for d in (p, f)] == ["released"] * 2 and not {p, f} & set(waiting(h))
    rt = h.record_type("Document")
    shown = [h.screen_for(rt, "view", read(h, d)) for d in (p, f)]
    assert shown[1].id == "form-page" and (shown[0] is None or shown[0].id != "form-page")


def test_a_space_for_documents_alone_takes_no_folder(two):
    h, policies, forms = two
    folder = lambda home: h.create_record(M(h, "sam"), "DocumentFolder", {"title": "Old forms", "owned_by": {"reference": home}})   # noqa: E731
    assert folder(policies)
    with pytest.raises(Invalid, match="Forms does not offer document folders"):
        folder(forms)
