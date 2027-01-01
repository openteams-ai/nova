"""A workflow says that it is the usual one of the type it is about, and which of its records start a run: a type names no
workflow of its own (#783)."""
import json
from types import SimpleNamespace

import pytest

from conftest import M
from nova import pack as packmod, workflow_says
from nova.workflows import DefinitionError
from nova.hub import Invalid, member_ref
from nova.web.server import App

LOAN = {"id": "Loan", "label": "Loan", "plural": "Loans", "scheme": "workshop-service",
        "field": [{"name": "title", "label": "Title", "required": True},
                  {"name": "status", "label": "Status", "type": "choice", "choices": ["asked", "out"]}],
        "lifecycle": {"field": "status", "initial": "asked", "abandoned": {"asked": "asked"}}}
BY_HAND = {"id": "loan-by-hand", "title": "Lent by hand", "record": "Loan", "usual": True,
           "start": {"to": "asked", "when": "record.title != 'quiet'"},
           "state": [{"id": "asked", "label": "Asked", "work": [{"id": "hand", "title": "Hand it over", "kind": "task", "fields": [{"name": "note", "type": "text"}]}]}, {"id": "out", "label": "Out", "terminal": True}],
           "edge": [{"id": "lend", "from": "asked", "to": "out", "label": "Lend"}]}
BY_POST = {**BY_HAND, "id": "loan-by-post", "title": "Lent by post", "usual": False}


def approved(hub, doc):
    try:
        version = hub.propose_workflow(M(hub, "rana"), json.dumps(doc))["version"]
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    hub.approve_workflow(M(hub, "amara"), doc["id"], version)
    return version


KEPT = "it is the usual workflow of loans, and no other says it is: let another say so in the same change"


@pytest.fixture
def loans(hub):
    hub.authz.write([("group:workshop-technician", "member", member_ref("sam"))])
    hub.approve(M(hub, "amara"), "type", "Loan", hub.propose("type", M(hub, "rana"), json.dumps(LOAN))["version"])
    approved(hub, BY_HAND)
    return hub


def lent(hub, title):
    rec = hub.create_record(M(hub, "sam"), "Loan", {"title": title})
    return rec, [r["workflow_id"] for r in hub.engine.runs(record=f"Loan/{rec['id']}")]


def test_a_new_record_follows_the_usual_workflow_and_starts_by_what_it_says(loans):
    rt = loans.record_type("Loan")
    assert "workflow" not in rt.doc and rt.workflow["id"] == "loan-by-hand"
    assert rt.states() == ["asked", "out"]
    rec, runs = lent(loans, "Tent")
    assert (rec["meta"]["workflow"], runs) == ("loan-by-hand", ["loan-by-hand"])
    assert lent(loans, "quiet")[1] == []


def test_a_type_has_one_usual_workflow_and_keeps_one(loans):
    with pytest.raises(Invalid) as no:
        loans.propose_workflow(M(loans, "rana"), json.dumps({**BY_POST, "usual": True}))
    assert no.value.problems == ["usual: the loan-by-hand workflow is already the usual one of Loan"]
    with pytest.raises(Invalid) as no:
        loans.propose_workflow(M(loans, "rana"), json.dumps({**BY_HAND, "usual": False}))
    assert no.value.problems == [f"usual: {KEPT}"]
    with pytest.raises(Invalid) as no:
        loans.retire(M(loans, "rana"), "workflow", "loan-by-hand")
    assert KEPT in str(no.value)


def test_a_types_own_text_is_read_first(loans):
    approved(loans, BY_POST)
    loans.approve(M(loans, "amara"), "type", "Loan",
                  loans.propose("type", M(loans, "rana"), json.dumps({**LOAN, "workflow": "loan-by-post"}))["version"])
    assert loans.record_type("Loan").workflow["id"] == "loan-by-post"


def test_whoever_approves_the_usual_one_away_reads_what_new_records_follow(loans):
    approved(loans, BY_POST)
    told = loans.check_together([{"kind": "workflow", "id": d["id"], "source": json.dumps(d)}
                                 for d in ({**BY_HAND, "usual": False}, {**BY_POST, "usual": True})])
    assert [x["problems"] for x in told] == [[], []]
    assert [line for x in told for line in x["impact"] if "From then on" in line] == [
        f"From then on new loans, in every space whose workflow specification says nothing of them and in no space, follow "
        f"{whom} instead of Lent by hand; records that are there keep theirs." for whom in ("Lent by post", "this one")]


def chosen(hub, wid):
    """The type as a record has it that a space gave the workflow ``wid``."""
    return hub.type_for(hub.record_type("Loan"), {"resourceType": "Loan", "meta": {"workflow": wid}}).workflow


def test_a_workflow_a_space_chose_goes_on_with_what_the_usual_one_says_until_it_says_its_own(loans):
    approved(loans, {**BY_POST, "start": {"to": "asked"}})
    assert chosen(loans, "loan-by-post")["when"] == "record.title != 'quiet'"
    approved(loans, {**BY_POST, "start": {"to": "asked", "when": "record.title == 'parcel'"}})
    assert chosen(loans, "loan-by-post")["when"] == "record.title == 'parcel'"


def test_the_organizations_own_usual_workflow_stays_when_a_modules_says_it_too(loans):
    version = {"status": "active", "version": 1, "source": json.dumps({**BY_POST, "usual": True}), "workflow_id": "a-modules"}
    own = {**version, "workflow_id": "zz-ours", "module": None}
    assert workflow_says._usual_by([{**version, "module": "dms"}, own])[0] == {"Loan": "zz-ours"}


def test_the_workflows_page_and_its_editor_say_that_it_is_the_usual_one(loans):
    line = "The usual workflow for new loans: a space&#x27;s workflow specification may give another."
    app = App(loans, dev=True)
    for path in ("/workflows/loan-by-hand", "/workflows/loan-by-hand/edit"):
        page = app.handle("GET", path, {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin"}, b"")[2].decode()
        assert line in page, path


def test_two_modules_may_not_both_say_the_usual_workflow_of_a_type():
    def part(pid, *wids):
        return SimpleNamespace(id=pid, workflow_sources={w: json.dumps({"id": w, "record": "Loan", "usual": True}) for w in wids})
    overlay, one, two = part("firm", "ours"), part("lending", "by-hand"), part("post", "by-post")
    for parts, both in (([one, two], "by-hand (lending) and by-post (post)"), ([part("firm", "ours", "other"), one], "ours (firm) and other (firm)")):
        pack = parts[0] if parts[0].id == "firm" else overlay
        pack.all_parts = lambda: [pack, *[p for p in parts if p is not pack]]
        with pytest.raises(ValueError) as no:
            packmod._one_usual(pack)
        assert both in str(no.value)
    overlay.all_parts = lambda: [overlay, one]
    packmod._one_usual(overlay)   # (the organization's own beside a module's: its own wins)


def test_moving_which_is_usual_leaves_the_records_there_on_theirs(loans):
    rec = loans.create_record(M(loans, "sam"), "Loan", {"title": "Tent"})
    got = loans.propose_together(M(loans, "rana"), [{"kind": "workflow", "id": d["id"], "source": json.dumps(d)}
                                                    for d in ({**BY_HAND, "usual": False}, {**BY_POST, "usual": True})])
    loans.approve_together(M(loans, "amara"), got["together"])
    assert loans.db.records.get(f"Loan/{rec['id']}")["workflow"] == "loan-by-hand"
    assert loans.record_type("Loan").workflow["id"] == "loan-by-post"


def test_a_types_own_when_still_counts_where_an_organization_changed_the_type(loans):
    loans.approve(M(loans, "amara"), "type", "Loan", loans.propose("type", M(loans, "rana"), json.dumps(
        {**LOAN, "workflow": {"id": "loan-by-hand", "when": "record.title == 'kayak'"}}))["version"])
    assert loans.record_type("Loan").workflow["when"] == "record.title == 'kayak'"


def test_a_usual_workflow_is_not_left_out_while_its_type_stays():
    def part(pid, types=(), flows=()):
        return SimpleNamespace(id=pid, type_sources={t: json.dumps({"id": t}) for t in types}, view_sources={}, gate_sources={},
                               workflow_sources={w: json.dumps({"id": w, "record": "Loan", "usual": True}) for w in flows})
    lending = part("lending", types=["Loan"], flows=["by-hand"])
    pack = part("firm")
    pack.all_parts = lambda: [pack, lending]
    assert packmod._left_out_uses(pack, {"workflows": ["by-hand"]})[0] == (
        "the type Loan follows the workflow by-hand as its usual one: leave the type out too, or keep the workflow")
    assert not [x for x in packmod._left_out_uses(pack, {"workflows": ["by-hand"], "types": ["Loan"]}) if "usual" in x]


def test_a_workflow_that_says_no_when_goes_on_with_what_the_type_said_of_it(loans):
    for text in ({**LOAN, "workflow": {"id": "loan-by-post", "when": "record.title == 'parcel'"}}, LOAN):
        approved_type(loans, text)
    loans.approve_together(M(loans, "amara"), loans.propose_together(M(loans, "rana"), [
        {"kind": "workflow", "id": d["id"], "source": json.dumps(d)}
        for d in ({**BY_HAND, "usual": False}, {**BY_POST, "usual": True, "start": {"to": "asked"}})])["together"])
    assert loans.record_type("Loan").workflow == {"id": "loan-by-post", "when": "record.title == 'parcel'"}


def approved_type(hub, doc):
    hub.approve(M(hub, "amara"), "type", doc["id"], hub.propose("type", M(hub, "rana"), json.dumps(doc))["version"])


def test_an_organizations_own_version_is_no_modules_while_a_modules_waits(loans):
    row = {"_id": "loan-by-post@9", "workflow_id": "loan-by-post", "version": 9, "status": "proposed", "module": "lending",
           "source": "another text"}
    loans.db.workflow_versions.insert(row)
    with pytest.raises(DefinitionError) as no:
        loans.check_workflow(json.dumps({**BY_POST, "usual": True}), approving=True)
    assert no.value.problems == ["usual: the loan-by-hand workflow is already the usual one of Loan"]
    loans.db.workflow_versions.set(row["_id"], {"source": json.dumps({**BY_POST, "usual": True})})
    loans._defs_reset()
    loans.check_workflow(json.dumps({**BY_POST, "usual": True}), approving=True)   # the module's own text: the organization's stays


def test_an_organizations_own_version_that_drops_its_workflow_is_told_what_becomes_of_its_records(loans):
    kind = {**LOAN, "id": "Crate", "label": "Crate", "plural": "Crates"}
    approved_type(loans, kind)
    approved(loans, {**BY_HAND, "id": "crate-flow", "title": "Crates", "record": "Crate", "usual": False})
    approved_type(loans, {**kind, "workflow": "crate-flow"})
    version = loans.propose("type", M(loans, "rana"), json.dumps(kind))["version"]
    assert "New crates follow no workflow instead of the crate-flow workflow." in " ".join(loans.impact("type", "Crate", version))
    old, new = loans._def_get("type", "Crate"), loans._def_parse("type", json.dumps(kind))
    # a module's version that drops it, with no workflow coming that says usual: its records keep the one they have
    assert not [n for n in loans.impact_of("type", "Crate", old, new, []) if "follow" in n]
