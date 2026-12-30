"""The workshop's create forms: plain inputs for what a person types, and a new record lands where its lifecycle starts."""

import html
import re
import urllib.parse
import threading
from http.server import ThreadingHTTPServer

import pytest

from conftest import workshop_overlay, snapshot_hub
from nova import workflows as wfmod
from nova import schema
from nova.web.server import App, make_handler
from panel_yard import marked
from test_web import call, token

WHEN = "2026-11-20T09:30"

# type -> (who creates it, what the create screen is sent; "{customer}" is the customer's reference)
FORMS = {
    "Hazard": ("amara", {"customer": "{customer}", "code.text": "Solvent X", "type": "hazard",
                                        "criticality": "high", "reaction.0.manifestation.0.text": "Skin rash",
                                        "currentStatus.text": "active", "verificationStatus.text": "confirmed"}),
    "Visit": ("noor", {"subject": "{customer}", "participant.0.individual": "Practitioner/amara",
                           "type.0.text": "minor", "class.code": "AMB", "plannedStartDate": WHEN,
                           "reasonCode.0.text": "Noisy fan"}),
    "Reading": ("amara", {"subject": "{customer}", "status": "final", "code.text": "Humidity", "effectiveDateTime": WHEN,
                                 "valueQuantity.value": "6.6", "valueQuantity.unit": "%",
                                 "referenceRange.0.text": "4.0-6.0 %"}),
    "PartsOrder": ("amara", {"subject": "{customer}", "medicationCodeableConcept.text": "Gasket kit 5 mm",
                                       "dosageInstruction.0.text": "1 piece per service",
                                       "dispenseRequest.quantity.value": "90", "intent": "order"}),
    "Fault": ("amara", {"subject": "{customer}", "code.text": "Worn drive belt",
                               "currentStatus.text": "active", "category.0.text": "problem-list-item"}),
    "Composition": ("amara", {"subject": "{customer}", "title": "Phone call", "author": "Practitioner/amara",
                                 "encounter": "{visit}",
                                 "section.0.text": "Called about the result."}),
    "ServiceRequest": ("amara", {"subject": "{customer}", "status": "draft", "code.text": "Cardiology consult",
                                    "intent": "order", "priority": "routine", "reasonCode.0.text": "Palpitations"}),
    "Calibration": ("noor", {"customer": "{customer}", "vaccineCode.text": "Seasonal gauge calibration", "status": "completed",
                              "occurrenceDateTime": WHEN}),
}

# what each one's words land as in the record
LANDS = {
    "Hazard": [("code.text", "Solvent X"), ("reaction.0.manifestation.0.text", "Skin rash")],
    "Visit": [("type.0.text", "minor"), ("plannedStartDate", WHEN),
                  ("participant.0.individual", "Practitioner/amara")],
    "Reading": [("code.text", "Humidity"), ("valueQuantity.value", 6.6), ("valueQuantity.unit", "%")],
    "PartsOrder": [("medicationCodeableConcept.text", "Gasket kit 5 mm"), ("dispenseRequest.quantity.value", 90)],
    "Fault": [("code.text", "Worn drive belt"), ("currentStatus.text", "active")],
    "Composition": [("author.0", "Practitioner/amara"), ("section.0.text", "Called about the result.")],
    "ServiceRequest": [("code.text", "Cardiology consult")],
    "Calibration": [("vaccineCode.text", "Seasonal gauge calibration")],
}

# where a new one starts (the types without a lifecycle say their status on the form, or keep none)
STARTS = {"Visit": "planned", "Reading": "final",
          "PartsOrder": "draft", "Composition": "preliminary", "ServiceRequest": "draft",
          "Calibration": "completed"}


# what owns a record of each type: it exists only inside its customer or its visit
OWNED = {"Hazard": "Customer", "Consent": "Customer", "Fault": "Customer", "Calibration": "Customer",
         "InstalledPart": "Customer", "Coverage": "Customer", "RelatedPerson": "Customer",
         "QuestionnaireResponse": "Customer", "Visit": "Customer", "Reading": "Customer", "Composition": "Visit",
         "ChargeItem": "Visit", "PartsOrder": "Customer", "InspectionReport": "Customer",
         "ServiceRequest": "Customer", "Claim": "Customer", "Task": "Customer",
         "Communication": "Subject"}  # the core's own words: on the file of whatever subject the organization names


@pytest.fixture
def workshop(monkeypatch):
    """The workshop organization with its team and no records but one customer, and a server."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ALLOW_EXTERNAL_MODELS", raising=False)
    def build(hub):
        hub.install(workshop_overlay())
        pat = hub.records.create("Customer", {"name": [{"given": ["Ellen"], "family": "MacLeod"}],
                                             "birthDate": "1958-03-14"})
        visit = hub.records.create("Visit", {"status": "finished",
                                                 "subject": {"reference": f"Customer/{pat['id']}"}})
        return pat, visit
    hub, (pat, visit) = snapshot_hub("workshop_types:workshop", workshop_overlay(), build, result=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield hub, f"http://127.0.0.1:{httpd.server_port}", f"Customer/{pat['id']}", f"Visit/{visit['id']}"
    httpd.shutdown()
    httpd.server_close()


def test_every_workshop_type_says_what_it_is():
    from pathlib import Path
    for p in sorted((Path(__file__).parent.parent / "tests/packs/workshop/types").glob("*.json")):
        rt = schema.parse(p.read_text())
        assert rt.summary, f"{rt.id} has no summary"
        labels = [f["label"] for f in rt.fields]
        assert len(labels) == len(set(labels)), f"{rt.id}: two fields share a label"
        owner = OWNED.get(rt.id)
        assert (rt.part_of or {}).get("target") == ([owner] if owner else None), f"{rt.id}: part_of"
        if not owner:  # a record that is not part of another links to its customer
            assert all(f["rel"] for f in rt.fields if f["type"] == "reference"), rt.id
        if rt.lifecycle:
            lc = rt.lifecycle
            assert lc["initial"] in lc["states"], f"{rt.id}: no initial state"
            flow = p.parent.parent / "workflows" / f"{(rt.workflow or {}).get('id')}.json"
            wf = wfmod.parse(flow.read_text()) if rt.workflow and flow.exists() else None
            if wf is not None and wf.shape:  # written as states and edges: its edges move the record
                # a state the record's field has no value for is a stop kept on the run (a reorder being prepared)
                assert wf.record == rt.id and {st["id"] for st in wf.shape["states"]} & set(lc["states"]), \
                    f"{rt.id}: its workflow walks none of its states"
            else:
                assert any(lc["initial"] in t["from"] for t in lc["transition"]), f"{rt.id}: nothing leaves the start"


def _nested_ref(f) -> bool:
    return f["type"] == "reference" and "." in f["path"].removesuffix(".*")


@pytest.mark.parametrize("rtype", sorted(FORMS))
def test_a_create_form_is_plain_inputs_and_starts_the_record(workshop, rtype):
    hub, base, customer, visit = workshop
    who, sent = FORMS[rtype]
    rt = hub.record_type(rtype)
    own = ""
    if rt.part_of:  # a part is added from its owner's page, which names the owner (without it: "Which customer?")
        own = "?" + urllib.parse.urlencode({rt.field(rt.part_of["field"])["path"]: customer})
    code, page = call(base, "GET", f"/records/{rtype}/new{own}", token(hub, who))
    assert code == 200, page
    form = page.split('id="new"', 1)[1].split("</form>", 1)[0]
    assert 'class="mono"' not in form and "<small>JSON</small>" not in form  # nothing typed as JSON
    shown = [n for t in rt.own_screen("create").tabs for n in t["fields"]]
    for name in shown:
        f = rt.field(name)
        assert not f["advanced"] and f["type"] not in ("object", "json"), f"{rtype}.{name}"
        assert f'name="{f["path"].removesuffix(".*")}"' in form, f"{rtype}: {name} is not on the form"
    for key in sent:
        assert f'name="{key}"' in form, f"{rtype}: {key} is not on the form"
    if rt.lifecycle:
        assert f"It starts as <b>{html.escape(schema.mid_sentence(rt.state_label(rt.lifecycle['initial'])))}</b>" in form   # as its page says it

    data = {k: v.replace("{customer}", customer).replace("{visit}", visit) for k, v in sent.items()}
    code, body = call(base, "POST", f"/records/{rtype}", token(hub, who), form=data)
    assert code in (200, 303), body
    recs = [r for r in hub.records.search(rtype) if f"{rtype}/{r['id']}" != visit]
    assert len(recs) == 1, body
    rec = recs[0]
    assert customer in str(rec)
    for path, want in LANDS[rtype]:
        assert schema.first(rec, path) == want, f"{rtype}.{path}: {schema.first(rec, path)!r}"
    if rtype in STARTS:
        assert rec["status"] == STARTS[rtype]


NESTED = [("Visit", "practitioner"),
          ("Calibration", "given_by"), ("PartsOrder", "priorPrescription")]


@pytest.mark.parametrize("rtype,name", NESTED)
def test_a_reference_inside_a_list_is_a_picker(workshop, rtype, name):
    hub, base, customer, visit = workshop
    who = FORMS[rtype][0]
    rt = hub.record_type(rtype)
    f = rt.field(name)
    assert _nested_ref(f)
    own = "?" + urllib.parse.urlencode({rt.field(rt.part_of["field"])["path"]: customer}) if rt.part_of else ""
    form = call(base, "GET", f"/records/{rtype}/new{own}", token(hub, who))[1]
    assert f'<select name="{f["path"]}"' in form or f'<input name="{f["path"]}"' in form


def test_a_person_starts_a_record_where_its_lifecycle_starts(workshop):
    hub, base, customer, visit = workshop
    from nova.hub import Invalid
    with pytest.raises(Invalid, match="starts as in review, not closed"):
        hub.create_record(hub.member("amara"), "Reading",
                          {"status": "final", "review": "closed", "subject": {"reference": customer},
                           "code": {"text": "Humidity"}})


def test_a_assistant_checks_a_customer_in(workshop):
    hub, base, customer, visit = workshop
    noor = hub.member("noor")
    visit = hub.create_record(noor, "Visit", {"subject": {"reference": customer}, "plannedStartDate": WHEN})
    ref = f"Visit/{visit['id']}"
    for st in ("arrived", "triaged", "in-progress"):
        hub.update_record(noor, ref, {"status": st})
    assert hub.records.read("Visit", visit["id"])["status"] == "in-progress"


def test_no_one_finishes_a_visit_in_progress_by_hand(workshop):
    """A visit in progress ends when its note is signed (visit documentation), not by a person setting the status:
    the lifecycle move is the workflow's, for every person, a technician as much as an assistant."""
    hub, base, customer, visit = workshop
    from nova.hub import Invalid
    noor = hub.member("noor")
    visit = hub.create_record(noor, "Visit", {"subject": {"reference": customer}, "plannedStartDate": WHEN})
    ref = f"Visit/{visit['id']}"
    for st in ("arrived", "in-progress"):
        hub.update_record(noor, ref, {"status": st})
    # finished is only where signing the note leads: from in progress (or stepped out) it is no move at all
    for who in ("noor", "amara"):
        with pytest.raises(Invalid, match="does not move from in progress to completed"):
            hub.update_record(hub.member(who), ref, {"status": "finished"})
    hub.update_record(hub.member("amara"), ref, {"status": "onleave"})   # a technician's: the visit is theirs to end now
    for who in ("noor", "amara"):
        with pytest.raises(Invalid, match="does not move from customer stepped out to completed"):
            hub.update_record(hub.member(who), ref, {"status": "finished"})
    assert hub.records.read("Visit", visit["id"])["status"] == "onleave"


def test_a_reference_inside_a_list_is_edited_in_place_and_read_as_a_link(workshop):
    """participant.0.individual: the form shows who it is now, a change keeps the entry's other keys and the
    {reference} shape, and the record reads it as a link."""
    hub, base, customer, visit = workshop
    rec = hub.records.create("Visit", {"status": "planned", "subject": {"reference": customer},
                                           "plannedStartDate": "2030-01-07T09:00", "participant": [
        {"type": [{"text": "primary performer"}], "individual": {"reference": "Practitioner/amara"}}]})
    url = f"/records/Visit/{rec['id']}"
    noor = token(hub, "noor")
    form = call(base, "GET", f"{url}?edit=1", noor)[1].split('id="edit"', 1)[1].split("</form>", 1)[0]
    pick = form.split('name="participant.0.individual"', 1)[1].split("</select>", 1)[0]
    assert '<option value="Practitioner/amara" selected' in pick and "Practitioner/liam" in pick
    code, body = call(base, "POST", f"{url}/edit", noor, form={"_version": str(rec["meta"]["versionId"]),
                                                               "participant.0.individual": "Practitioner/liam"})
    assert code == 303, body
    after = hub.records.read("Visit", rec["id"])
    assert after["participant"] == [{"type": [{"text": "primary performer"}],
                                     "individual": {"reference": "Practitioner/liam"}}]
    assert after["subject"] == {"reference": customer}  # what the form did not send is kept
    page = call(base, "GET", url, noor)[1]
    assert "Liam" in page.split("Technician", 1)[1].split("</tr>", 1)[0]


def test_a_nested_picker_past_the_list_is_typed_and_found_when_saved(workshop, monkeypatch):
    """Past PICK records a nested reference is a search box: a typed name is found on save, and a name two records
    share is refused, not guessed."""
    from nova.web import records_pages
    hub, base, customer, visit = workshop
    monkeypatch.setattr(records_pages, "PICK", 3)
    mk = lambda med: hub.records.create("PartsOrder", {
        "status": "active", "intent": "order", "subject": {"reference": customer},
        "medicationCodeableConcept": {"text": med}})
    old = mk("Filter pack 500 ml")
    for med in ("Gasket kit 5 mm", "Gasket kit 5 mm", "Amlodipine 5 mg", "Seal kit 20 mm"):
        mk(med)
    amara = token(hub, "amara")
    form = call(base, "GET", f"/records/PartsOrder/new?subject={customer}", amara)[1].split('id="new"', 1)[1]
    assert re.search(r'<input name="priorPrescription\.reference"[^>]* data-picker data-find="[^"]+" list="', form)
    sent = {"subject": customer, "medicationCodeableConcept.text": "Filter pack 1000 mg", "intent": "order"}
    code, body = call(base, "POST", "/records/PartsOrder", amara,
                      form={**sent, "priorPrescription.reference": "Gasket kit 5 mm"})
    assert code == 422 and "2 records are called" in body, body
    code, body = call(base, "POST", "/records/PartsOrder", amara,
                      form={**sent, "priorPrescription.reference": "Filter pack 500 ml"})
    assert code in (200, 303), body
    new = next(r for r in hub.records.search("PartsOrder")
               if (r.get("medicationCodeableConcept") or {}).get("text") == "Filter pack 1000 mg")
    assert new["priorPrescription"] == {"reference": f"PartsOrder/{old['id']}"}
    page = call(base, "GET", f"/records/PartsOrder/{new['id']}", amara)[1]
    assert f'href="/customers/{customer.split("/")[1]}/parts-orders/{old["id"]}"' in page


def test_a_note_from_a_visit_starts_with_its_customer_and_the_writer_as_author(workshop):
    """A link named in the address brings what that record already says: the visit's customer is the note's customer,
    and the person writing it is its author; neither is typed again, and a link typed in is never replaced."""
    hub, base, customer, visit = workshop
    amara = token(hub, "amara")
    form = call(base, "GET", f"/records/Composition/new?encounter={visit}", amara)[1].split('id="new"', 1)[1]
    subj = form.split('name="subject"', 1)[1].split("</select>", 1)[0]
    assert re.search(r'<option value="%s"[^>]*selected' % re.escape(customer), subj), subj
    assert re.search(r'name="author" value="Practitioner/amara" checked', form)
    assert not re.search(r'name="author" value="Practitioner/(?!amara)[^"]*" checked', form)


def test_a_part_page_marks_the_line_of_its_owners_kind_in_the_left_panel(workshop):
    hub, base, customer, visit = workshop
    allergy = hub.records.create("Hazard", {"customer": {"reference": customer},
                                                        "code": {"text": "Solvent X"}})
    owners = f'/{hub.pack.subject["path"]}'
    amara = token(hub, "amara")
    assert marked(call(base, "GET", f"/records/Hazard/{allergy['id']}", amara)[1]) == [owners]
    q = urllib.parse.urlencode({"customer": customer})
    assert marked(call(base, "GET", f"/records/Hazard/new?{q}", amara)[1]) == [owners]
    note = hub.records.create("Composition", {"status": "preliminary", "title": "Call", "subject": {"reference": customer},
                                              "encounter": {"reference": visit}})
    page = call(base, "GET", f"/records/Composition/{note['id']}", amara)[1]  # a visit's note: marked as the visit is
    assert marked(page) == marked(call(base, "GET", f"/records/{visit}", amara)[1]) == [owners]
