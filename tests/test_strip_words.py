"""The words of the record page's workflow strip (re-walk 3): a record that has settled (in force) does not say it is
"Waiting"; who a record waits for is said once on the page; the pieces beside the stage are separate things in the text;
the refusal of a move only the workflow makes reads plainly."""
import re

import pytest

from conftest import snapshot_onto
from conftest import M
from dmstree import build_dms, decide, doc, pdf, read, ref, space
from test_dms_revision import _released_then_revised
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def _strip(page: str) -> str:
    return page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]


def test_a_released_document_s_strip_says_where_it_is_not_that_it_waits(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", pdf("one")), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert read(h, d)["status"] == "released"
    code, page = call(server, "GET", f"/records/{d}", token(h, "liam"))
    waits = re.findall(r'<p class="wfs-waits">(.*?)</p>', _strip(page), re.S)
    assert waits and "In force until revised or superseded" in waits[0]       # where the record is, as it is said
    assert "Waiting" not in waits[0]                                           # undo: drop the `settled` test in record_work_parts


def test_a_wait_before_the_record_has_settled_still_says_waiting(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), keeper="sam"))
    code, page = call(server, "GET", f"/records/{d}", token(h, "sam"))
    assert "Waiting for" in re.findall(r'<p class="wfs-waits">(.*?)</p>', _strip(page), re.S)[0]


def test_who_a_document_waits_for_is_said_once_not_again_in_its_file_box(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), keeper="sam"))
    code, page = call(server, "GET", f"/records/{d}", token(h, "sam"))
    assert "Waiting for" in _strip(page)
    box = page.split("rec-file-wait", 1)[1].split("</figure>", 1)[0]
    assert "It is not here yet." in box and "Waiting for" not in box            # undo: pass the strip's sentence to files_html again
    assert page.count("Waiting for") == 1


def test_the_pieces_beside_the_stage_are_separate_in_the_text(dms, server):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    code, page = call(server, "GET", f"/records/{d}", token(h, "liam"))
    also = _strip(page).split('class="wfs-also', 1)[1].split("</p>", 1)[0]
    text = re.sub(r"<[^>]+>", "", also)
    assert "Revision 2 (draft, not in force)" in text
    assert re.search(r"Released\s*·\s*Revision 2 \(draft, not in force\)", text)
    assert not re.search(r"not in force\)[A-Za-z]", text)                      # undo: join the pieces with "" again
