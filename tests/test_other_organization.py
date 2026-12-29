"""The core is organization-agnostic: a consulting office runs on it with no medical code."""

from pathlib import Path

import pytest

import defs
from conftest import quiet, snapshot_hub
from nova.agents.runner import run_all_local
from nova.hub import Denied

PACK = str(Path(__file__).parent / "packs" / "office")


@pytest.fixture
def firm(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("office", PACK, lambda h: h.install(PACK))


def test_a_consulting_office_issues_a_report(firm):
    lee, kim = firm.member("lee"), firm.member("kim")
    client = firm.create_record(kim, "Client", {"name": [{"text": "Avery Boudreau"}]})
    for kind, amount in (("design", 120), ("review", 30.5)):
        firm.create_record(lee, "TimeEntry", {"client": {"reference": f"Client/{client['id']}"}, "kind": kind,
                                            "amount": amount})
    run = firm.engine.start(kim, "client-report", record=f"Client/{client['id']}", inputs={"year": 2026})
    run_all_local(firm, log=quiet)
    r = firm.engine.run(run["id"])
    assert r["steps"]["prepare"]["by"] == "report-agent" and r["ctx"]["prepare"]["hours"] == 150.5
    # the agent's sponsor was told about its medium-risk work
    assert any(i["kind"] == "notice" for i in firm.engine.inbox(lee))
    # reception may not read work records, so it neither sees the chart's time entries nor the agent's draft
    with pytest.raises(Denied):
        firm.read_record(kim, f"TimeEntry/{firm.records.search('TimeEntry')[0]['id']}")
    review = firm.db.items.find_one({"run_id": run["id"], "step_id": "review"}, sort="n")["id"]
    firm.engine.complete(lee, review, {"hours": 150.5, "summary": "checked"})
    sign = firm.db.items.find_one({"run_id": run["id"], "step_id": "sign"}, sort="n")["id"]
    assert not firm.engine.eligibility(firm.member("report-agent"), firm.engine.item(sign))[0]
    firm.engine.decide(lee, sign, "issue", "")
    assert firm.records.search("Invoice")[0]["subject"]["reference"] == f"Client/{client['id']}"
    assert firm.file_of(lee, f"Client/{client['id']}")["classes"].keys() >= {"work", "billing"}
    assert firm.track.verify()["ok"]


def test_its_web_pages_say_clients(firm):
    from nova.web.server import App
    app = App(firm, dev=True)
    kim = {"cookie": "nova_as=kim", "sec-fetch-site": "same-origin"}
    code, _, body = app.handle("POST", "/clients", {**kim, "content-type": "application/x-www-form-urlencoded"},
                               b"name.0.text=Avery+Boudreau&email=a%40example.com&intake=1")
    assert code == 303
    code, _, body = app.handle("GET", "/clients", kim, b"")
    assert code == 200 and b"Avery Boudreau" in body and b"Register a client" in body
    assert b"atient" not in body  # no patients anywhere
    assert any(ev["action"] == "event.received" and ev["data"].get("type") == "client.signed-up"
               for ev in firm.track.list(limit=500))  # the pack's own registration event


# --------------------------------------------------------------------------------- the core's base types
def test_an_office_books_a_meeting_through_the_core(firm):
    """Meeting extends the core's Booking: the core's calendar and booking.book keep it, knowing nothing of offices."""
    from nova.engine import act_booking_book, bookings
    kim = firm.member("kim")
    client = firm.create_record(kim, "Client", {"name": [{"text": "Avery Boudreau"}], "email": "a@example.com"})
    ref = f"Client/{client['id']}"
    assert firm.title(client) == "Avery Boudreau · a@example.com" and firm.subject_types() == {"Client"}
    assert firm.project(client) == {"name": "Avery Boudreau", "identifier": None, "contact": "a@example.com"}
    run = {"id": None, "record": ref}
    made = act_booking_book(firm.engine, run, None, {"slot": "2027-04-06T10:00|lee", "reason": "Kickoff meeting"}, kim)
    meeting = firm.records.read(*made["reference"].split("/", 1))
    assert meeting["client"] == {"reference": ref} and meeting["staff"] == ["lee"] and meeting["reason"] == "Kickoff meeting"
    [b] = bookings(firm, since="2027-04-06")
    assert b["type"] == "Meeting" and b["with"] == ["lee"] and b["subject"] == ref and not b["cancelled"]
    with pytest.raises(ValueError, match="taken in the meantime"):
        act_booking_book(firm.engine, run, None, {"slot": "2027-04-06T10:00|lee"}, kim)
    firm.update_record(kim, made["reference"], {"called_off": True})
    assert bookings(firm, since="2027-04-06") == []  # its own true/false field is the Booking's cancelled
    act_booking_book(firm.engine, run, None, {"slot": "2027-04-06T10:00|lee"}, kim)  # the time is free again


def test_registering_the_same_client_twice_is_noticed(firm):
    from nova.web.server import App
    app = App(firm, dev=True)
    kim = {"cookie": "nova_as=kim", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
    assert app.handle("POST", "/clients", kim, b"name.0.text=H%C3%A9l%C3%A8ne+C%C3%B4t%C3%A9")[0] == 303
    code, _, body = app.handle("POST", "/clients", kim, b"name.0.text=helene+cote")
    assert code == 200 and b"may be a client already registered" in body and len(firm.records.search("Client")) == 1
    assert app.handle("POST", "/clients", kim, b"name.0.text=helene+cote&_different=1")[0] == 303
    assert len(firm.records.search("Client")) == 2


def test_a_pack_type_keeps_the_base_contract_or_is_refused():
    from nova import schema
    from nova.workflows import DefinitionError
    head = 'id = "Visit"\nscheme = "x"\nextends = "Booking"\n'
    for bad, says in ((head + '[base]\nstart = "when"\n[[field]]\nname = "when"\ntype = "number"\n', "start is datetime"),
                      (head + '[base]\nstart = false\n', "Booking needs it"),
                      (head + '[base]\ncolour = "x"\n', "has no field 'colour'"),
                      (head + '[base]\ncancelled = { when = "record.status ==" }\n', "base.cancelled"),
                      ('id = "Lot"\nscheme = "x"\nextends = "Patient"\n', "neither one of the core's base types"),
                      ('id = "Lot"\nabstract = true\n', "scheme: say which access scheme")):
        with pytest.raises(DefinitionError, match=says):
            schema.parse(bad)
    # the base fields it does not name are inherited, as the base declares them
    visit = schema.parse(head)
    assert visit.extends == "Booking" and visit.field("start")["type"] == "datetime" and visit.is_a("Booking")


def test_a_module_reference_to_subject_takes_the_organizations_subjects(firm):
    """A module says target = ["Subject"] (a CAPA about whoever the work is about): any type extending it fits."""
    from nova import schema
    capa = schema.parse('id = "Finding"\nscheme = "profile"\n[[field]]\nname = "about"\ntype = "reference"\n'
                        'target = ["Subject"]\n', catalog=firm)
    kim = firm.member("kim")
    client = firm.create_record(kim, "Client", {"name": [{"text": "Avery Boudreau"}]})
    entry = firm.create_record(firm.member("lee"), "TimeEntry", {"kind": "design", "amount": 1})
    ok = {"about": {"reference": f"Client/{client['id']}"}}
    assert schema.validate(capa, ok, is_a=firm.is_a) == []
    assert schema.validate(capa, {"about": {"reference": f"TimeEntry/{entry['id']}"}}, is_a=firm.is_a)
    assert firm.concrete(["Subject", "TimeEntry"]) == ["Client", "TimeEntry"]


def test_an_organization_without_a_portal_has_none(firm):
    """``[portal]`` is a pack's choice: an office that sets none loads, and has no portal to serve."""
    from nova.portal import Portal, check_config
    assert firm.pack.portal == {} and check_config(firm.pack) == []
    with pytest.raises(ValueError, match="no \\[portal\\]"):
        Portal(firm)


# That the core's code and pages name nothing of any pack is tests/test_core_is_neutral.py.


def test_every_record_the_core_reads_keeps_the_contract(firm, hub):
    """What the core reads of a pack's record (its projection) fits the base type's Avro schema, in both organizations."""
    from nova import contract
    from nova.engine import act_booking_book
    kim = firm.member("kim")
    c = firm.create_record(kim, "Client", {"name": [{"text": "Avery Boudreau"}], "email": "a@example.com"})
    act_booking_book(firm.engine, {"id": None, "record": f"Client/{c['id']}"}, None,
                     {"slot": "2027-04-06T10:00|lee"}, kim)
    seen = 0
    for h in (firm, hub):
        for base in ("Subject", "Booking"):
            for t in h.of_base(base):
                for rec in h.records.search(t, limit=None):
                    assert contract.conforms(base, h.project(rec)) == [], (t, rec.get("id"))
                    seen += 1
    assert seen >= 3
    out = contract.export([firm.record_type("Meeting")])
    assert out["version"] == contract.CORE_CONTRACT and {t["name"] for t in out["types"]} == {"Subject", "Booking", "Restriction", "Page", "Folder", "Group", "Visualization", "OrganizationMember",
                                                                                              "Definition", "InstalledModule", "SetupSpace", "SavedView"}
    assert out["extensions"] == [{"type": "Meeting", "extends": "ca.nova.core.Booking",
                                  "base": {"start": {"fields": ["start"]}, "end": {"fields": ["end"]},
                                           "reason": {"fields": ["reason"]}, "subject": {"fields": ["client"]},
                                           "with": {"fields": ["staff"]}, "cancelled": {"fields": ["called_off"]},
                                           "kind": {"fields": ["kind"]}, "priority": {"fields": ["priority"]},
                                           "overbooked": {"fields": ["overbooked"]}}}]


def test_a_pack_for_another_contract_is_refused(tmp_path):
    import shutil
    from nova.pack import load
    d = tmp_path / "acct"
    shutil.copytree(PACK, d)
    defs.edit(d / "pack", lambda data: data["organization"].update(requires_core="2"))
    with pytest.raises(ValueError, match="data contract 2; this core keeps 1"):
        load(str(d))
    from nova import contract
    major, minor = map(int, contract.CORE_CONTRACT.split("."))
    newer = f"{major}.{minor + 1}"  # a minor the core has not reached yet (not a fixed number: the core keeps moving)
    defs.edit(d / "pack", lambda data: data["organization"].update(requires_core=newer))
    with pytest.raises(ValueError, match=f"needs the core's data contract {newer}"):
        load(str(d))
    # versions compare as numbers, not as text: 1.9 is older than 1.10, and 1.10 older than 1.11
    for older in ("1", "1.0", "1.9", "1.10", contract.CORE_CONTRACT):
        contract.check_requires("acct", older)


def test_a_reference_to_subject_is_picked_by_the_clients_title(firm):
    """A field written against the core's Subject offers the office's clients, and takes one typed as shown."""
    from nova import schema
    from nova.web.server import App
    app = App(firm, dev=True)
    kim = firm.member("kim")
    c = firm.create_record(kim, "Client", {"name": [{"text": "Avery Boudreau"}], "email": "a@example.com"})
    h = {"cookie": "nova_as=kim", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
    code, _, page = app.handle("GET", "/records/Complaint/new", h, b"")
    assert code == 200 and b"Avery Boudreau \xc2\xb7 a@example.com" in page
    body = "about=Avery+Boudreau+%C2%B7+a%40example.com&what=Late+filing".encode()
    code, hdrs, _ = app.handle("POST", "/records/Complaint", h, body)
    assert code == 303, code
    [made] = firm.records.search("Complaint")
    assert schema.ref_of(made["about"]) == f"Client/{c['id']}" and firm.subject_of(made) == f"Client/{c['id']}"


def test_a_record_named_by_its_id_is_said_in_the_log_once_for_its_type(hub, caplog, monkeypatch):
    """A record's last-resort name is its type and id: on a screen that says something is wrong (a type with no
    title, pack code that is not running), so the log says it too, with why, and not once a page."""
    import logging
    rec = {"resourceType": "NoSuchType", "id": "abc123"}
    monkeypatch.setattr(hub.pack, "summarize", lambda rec, is_a=None: None)  # as when the pack's code names nothing
    with caplog.at_level(logging.WARNING, logger="nova.catalog"):
        assert hub.title(rec) == "NoSuchType abc123"
        assert hub.title({**rec, "id": "def456"}) == "NoSuchType def456"
    said = [r.getMessage() for r in caplog.records if "named by its type and id" in r.getMessage()]
    assert len(said) == 1 and said[0].startswith("NoSuchType/abc123 is named by its type and id: ")
