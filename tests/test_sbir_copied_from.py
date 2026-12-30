"""What the SBIR module makes from a template is a copy of its contents, says which that was, and has no limit of it (#758): a submission with its
documents, and a new template that starts from another. The organization is the one ``test_sbir`` builds; Priya leads, and Chloe is on no limit."""
import json

import pytest

from conftest import M
from nova import schema
from nova.limits import SEE
from nova.web.server import App
from test_limits import may_limit
from test_sbir import WF, decide, firm, read  # noqa: F401 - firm: a fixture
from test_sbir_agency_templates import A, navy  # noqa: F401 - navy: a fixture
from test_sbir_submission import package_docs
from test_sbir_template_missing import NASA, NAVY, missing, ref_of_sub

pytestmark = pytest.mark.usefixtures("at_a_page")


@pytest.fixture
def lead(navy):  # noqa: F811
    for t in ("Template", "SbirTemplate"):
        may_limit(navy[0], t, "sbir-lead")
    return navy


def original(h, ref: str) -> str | None:
    return schema.ref_of(read(h, ref).get("made_from"))


def test_a_submission_and_its_documents_link_to_what_they_were_made_from_and_have_no_limit_of_it(lead):
    h, dod, nav = lead
    from test_sbir_template_missing import agency_template, batch_of
    tpl = agency_template(h, nav, "I", "Navy Phase I")
    h.set_limit(M(h, "priya"), tpl, SEE, people=["priya", "ethan"])
    batch = batch_of(h, {A: NAVY})
    decide(h, "priya", batch, "sbir-batch", "assign", "accept")
    sub = ref_of_sub(h, A)
    [(title, made)], was = package_docs(h, sub).items(), package_docs(h, tpl)
    assert original(h, sub) == tpl and original(h, made) == was[title]
    assert not h.db.records.get(sub).get("limits") and not h.db.records.get(made).get("limits") and h.db.records.get(made)["limit"] == h.db.records.get(sub)["limit"]
    shown = {who: json.dumps([h.read_record(M(h, who), sub), h.record_history(M(h, who), sub)], default=str) for who in ("priya", "chloe")}
    assert tpl in shown["priya"] and tpl not in shown["chloe"]
    said = {}
    for who in ("priya", "chloe"):
        code, _, body = App(h, dev=True).handle("GET", f"/records/{sub}?tab=screen-more", {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
        assert code == 200
        said[who] = body.decode()
    assert "<th>Copied from</th>" in said["priya"] and f"/records/{tpl}" in said["priya"]
    assert "Copied from" not in said["chloe"] and h.key_of(tpl) not in said["chloe"]


def test_a_new_template_that_starts_from_another_links_to_that_and_has_no_limit_of_it(lead):
    h = lead[0]
    _, general, _ = missing(lead, {A: NASA})
    h.set_limit(M(h, "priya"), general, SEE, people=["priya", "ethan"])
    sub = ref_of_sub(h, A)
    decide(h, "priya", sub, WF, "pick", "new-template")
    new = schema.ref_of(read(h, sub)["new_template"])
    assert original(h, new) == general and {t: original(h, r) for t, r in package_docs(h, new).items()} == package_docs(h, general)
    assert not [r for r in (new, *package_docs(h, new).values()) if h.db.records.get(r).get("limits")]
