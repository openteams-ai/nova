"""Bring in files (#770): definitions chosen together, read, proposed and approved as one. An equipment loan, all invented."""
import json
import re

import pytest

import specs
from conftest import M
from nova import files_in, permission_lines, specifications
from nova.hub import Denied, Invalid
from nova.web.files_in_pages import items_of
from nova.web.server import App
from specs import lending
from test_carried_workflow import POSTED
from test_check_together import FLOW, LOAN
from test_set_asks_as_one_alone import ACTION, SKILL
from test_web import call, server, token  # noqa: F401 - server is a fixture

PLAIN = {**{k: v for k, v in LOAN.items() if k != "workflow"}, "owner": ["Space"]}   # kept in spaces, so a specification may say it
SCREEN = {"id": "lent", "title": "What is lent", "for": "EquipmentLoan", "tab": [{"label": "Loan", "fields": ["item"]}]}
FLOWS = {"id": "new:yard", "name": "Yard loans", "record_specification": {"reference": "RecordSpecification/standard"},
         "workflows": [{"type": "EquipmentLoan", "workflow": "equipment-loan"}]}


PASS = "four quiet maple ladders"


def the_files(**more) -> list[tuple[str, str]]:
    action = {k: v for k, v in ACTION.items() if k != "code"}
    out = {"flows.json": FLOWS, "lend.json": FLOW, "loan.json": PLAIN, "loan-ok.json": action, "letter.json": SKILL, "beside.json": SCREEN, **more}
    return [*((n, v if isinstance(v, str) else json.dumps(v, indent=2)) for n, v in out.items()), ("loan-ok.py", ACTION["code"])]


def looked(hub, who="rana", files=None):
    items = items_of(files or the_files(), [])
    files_in.look(hub, M(hub, who), items)
    return {i.files[0]: i for i in items}


def _page(hub, who="rana"):
    """The page's POST with files held in it, as it sends them on."""
    app = App(hub, dev=True)

    def go(files, **more):
        parts = [*((k, v) for n, t in files for k, v in (("name", n), ("text", t))), *more.items()]
        body = "".join(f'--x\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in parts) + "--x--\r\n"
        code, _, out = app.handle("POST", "/define/files", {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin",
                                                          "content-type": "multipart/form-data; boundary=x"}, body.encode())
        return code, out.decode()
    return go


def states(found) -> dict:
    return {n: (i.state, i.said) for n, i in found.items()}


def test_a_set_is_read_proposed_as_one_and_approved_as_one(hub):
    found = looked(hub)
    assert {n: i.state for n, i in found.items()} == dict.fromkeys(found, "ready"), states(found)
    assert found["loan-ok.json"].files == ["loan-ok.json", "loan-ok.py"]
    assert hub.record_type("EquipmentLoan") is None and not hub.records.read(specifications.WORKFLOWS, "yard")   # looking stores nothing
    out = files_in.propose(hub, M(hub, "rana"), list(looked(hub).values()), "the loan desk")
    tid = out["together"]
    assert out["alone"] == [] and len(files_in.waiting(hub, tid)) == 1
    with pytest.raises((Denied, Invalid)):   # who sent it does not approve it
        hub.approve_together(M(hub, "rana"), tid, specs_seen={})
    [ref] = files_in.waiting(hub, tid)
    seen = {ref: hub._record_digest(hub.records.read(*ref.split("/")))}
    hub.approve_together(M(hub, "amara"), tid, specs_seen=seen)
    assert hub.record_type("EquipmentLoan") and hub.workflow("equipment-loan") and hub.action_versions("loan-ok")[0]["status"] == "active"
    assert specifications.says(hub, ref)["workflows"] == FLOWS["workflows"] and not files_in.waiting(hub, tid)


def test_nothing_is_proposed_while_one_file_is_refused(hub):
    bad = {**SKILL, "id": "loan-note", "no_such_key": True}
    found = looked(hub, files=the_files(**{"note.json": bad}))
    assert found["note.json"].state == "refused" and found["loan.json"].state == "ready", states(found)
    with pytest.raises(Invalid):
        files_in.propose(hub, M(hub, "rana"), list(found.values()))
    assert not hub.versions("equipment-loan") and not hub.db.skill_versions.find_one({"skill_id": "loan-letter"})
    assert hub.record_type("EquipmentLoan") is None


def test_one_who_names_a_refused_file_says_so(hub):
    broken = {**PLAIN, "no_such_key": True}
    found = looked(hub, files=the_files(**{"loan.json": broken}))
    assert found["loan.json"].state == found["lend.json"].state == found["flows.json"].state == "refused", states(found)
    assert any("loan.json, which is refused" in p for p in found["lend.json"].said), found["lend.json"].said
    assert found["letter.json"].state == "ready"


@pytest.mark.parametrize("name, doc, page", [
    ("perm.json", {"name": "Yard", "lines": []}, "/records/PermissionSpecification"),
    ("helper.json", {"id": "helper", "name": "Helper", "sponsor": "amara"}, "/team/new?kind=agent"),
    ("crew.json", {"name": "Crew", "members": ["amara"]}, "/settings/groups/new"),
    ("ida.json", {"id": "ida", "name": "Ida Roy", "roles": ["x"]}, "/team"),
    ("module.json", {"id": "x", "title": "X"}, "/records/ModuleRecord"),
])
def test_what_is_made_on_its_own_page_is_listed_and_does_not_stop_the_rest(hub, name, doc, page):
    found = looked(hub, files=[(name, json.dumps(doc)), ("letter.json", json.dumps(SKILL))])
    assert (found[name].state, found[name].href) == ("elsewhere", page)
    out = files_in.propose(hub, M(hub, "rana"), [i for i in looked(hub, files=[(name, json.dumps(doc)), ("letter.json", json.dumps(SKILL))]).values()])
    assert out["together"] or out["alone"] == []


def test_each_file_is_asked_who_may_propose_it(hub):
    page = {"id": "loan-desk", "title": "Loan desk", "field": [{"name": "days", "label": "Days lent", "type": "number"}]}
    found = looked(hub, who="liam", files=[("desk.json", json.dumps(page)), ("letter.json", json.dumps(SKILL))])
    assert found["desk.json"].state == "refused" and "policy owner" in "; ".join(found["desk.json"].said), states(found)
    assert found["letter.json"].state == "ready"


def test_a_space_specification_waits_for_its_permission_specification(hub):
    space = {"id": "new", "name": "Yard space", "permission_specification": {"reference": "PermissionSpecification/not-yet"}}
    found = looked(hub, files=[("space.json", json.dumps(space))])
    assert found["space.json"].state == "refused" and "in force already" in "; ".join(found["space.json"].said)


def test_what_is_in_force_already_is_left_out_and_a_change_is_said(hub):
    hub.approve(M(hub, "amara"), "skill", "loan-letter", hub.propose("skill", M(hub, "rana"), json.dumps(SKILL))["version"])
    assert looked(hub, files=[("letter.json", json.dumps(SKILL))])["letter.json"].state == "same"
    changed = looked(hub, files=[("letter.json", json.dumps({**SKILL, "title": "Write another loan letter"}))])["letter.json"]
    assert (changed.state, changed.version) == ("ready", 1)


def test_fields_added_to_a_type_come_in_as_a_change_of_it(hub):
    hub.approve(M(hub, "amara"), "type", "EquipmentLoan", hub.propose("type", M(hub, "rana"), json.dumps(PLAIN))["version"])
    more = {"field": [{"name": "where", "label": "Where it is", "type": "string"}]}
    found = looked(hub, files=[("EquipmentLoan.json", json.dumps(more))])
    assert found["EquipmentLoan.json"].state == "ready", states(found)
    assert '"where"' in found["EquipmentLoan.json"].text
    clash = {"field": [{"name": "item", "label": "Other", "type": "string"}]}
    assert looked(hub, files=[("EquipmentLoan.json", json.dumps(clash))])["EquipmentLoan.json"].state == "refused"


def test_one_that_needs_what_waits_on_its_own_waits_too(hub):
    plain = {k: v for k, v in LOAN.items() if k != "lifecycle"}
    plain["field"] = plain["field"][:2]
    hub.approve(M(hub, "amara"), "type", "EquipmentLoan", hub.propose("type", M(hub, "rana"), json.dumps(plain))["version"])
    hub.approve_workflow(M(hub, "amara"), "equipment-loan", hub.propose_workflow(M(hub, "rana"), json.dumps(FLOW))["version"])
    hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "Ladder"})
    longer = json.loads(json.dumps(FLOW))
    longer["state"].insert(2, {"id": "late", "label": "Late", "tone": "attention"})
    longer["edge"] += [{"id": "overdue", "from": "lent", "to": "late"}, {"id": "found", "from": "late", "to": "back"}]
    finds = {**ACTION, "id": "loan-late", "asks": {"EquipmentLoan": ["item"]}, "output": [{"name": "n", "type": "number"}],
             "code": "def run(input, nova):\n    return {'n': len(nova.records.find('EquipmentLoan', {'status': 'late'}) or [])}\n"}
    found = looked(hub, files=[("lend.json", json.dumps(longer)), ("late.json", json.dumps({k: v for k, v in finds.items() if k != "code"})),
                               ("late.py", finds["code"]), ("letter.json", json.dumps(SKILL))])
    assert found["lend.json"].state == "alone" and found["letter.json"].state == "ready", states(found)
    out = files_in.propose(hub, M(hub, "rana"), list(looked(hub, files=[("lend.json", json.dumps(longer))]).values()))
    assert out == {"together": None, "alone": ["equipment-loan"]}


def test_a_hundred_at_most(hub):
    many = [(f"s{n}.json", json.dumps({**SKILL, "id": f"s{n}"})) for n in range(files_in.MOST + 1)]
    with pytest.raises(Invalid):
        looked(hub, files=many)


def test_agents_do_not_bring_files_in(hub):
    agent = next(m for m in hub.db.members.find({"kind": "agent", "status": "active"}))
    with pytest.raises(Denied):
        files_in.look(hub, agent, items_of([("letter.json", json.dumps(SKILL))], []))


def test_the_page_shows_the_specification_and_takes_its_signature(server, hub):  # noqa: F811
    hub.set_passphrase(M(hub, "amara"), "amara", PASS)
    out = files_in.propose(hub, M(hub, "rana"), list(looked(hub).values()))
    [ref] = files_in.waiting(hub, out["together"])
    at = f"/define/together/{out['together']}"
    page = call(server, "GET", at, token(hub, "amara"))[1]
    assert 'id="specifications"' in page and "Yard loans" in page and f'name="spec:{ref}"' in page and 'name="_sign_ok"' in page
    assert "def run(input):" in page   # an action's code is read there
    seen = re.search(rf'name="spec:{ref}" value="([^"]+)"', page).group(1)
    assert call(server, "POST", f"{at}/approve", token(hub, "amara"), form={f"spec:{ref}": seen})[0] == 422
    assert hub.record_type("EquipmentLoan") is None
    call(server, "POST", f"{at}/approve", token(hub, "amara"), form={f"spec:{ref}": seen, "_sign_ok": "1", "passphrase": PASS})
    assert hub.record_type("EquipmentLoan") and not files_in.waiting(hub, out["together"])


def test_specifications_alone_are_approved_and_sent_back_on_their_page(hub):
    hub.approve(M(hub, "amara"), "type", "EquipmentLoan", hub.propose("type", M(hub, "rana"), json.dumps(PLAIN))["version"])
    hub.approve_workflow(M(hub, "amara"), "equipment-loan", hub.propose_workflow(M(hub, "rana"), json.dumps(FLOW))["version"])
    out = files_in.propose(hub, M(hub, "rana"), list(looked(hub, files=[("flows.json", json.dumps(FLOWS))]).values()))
    [ref] = files_in.waiting(hub, out["together"])
    seen = {ref: hub._record_digest(hub.records.read(*ref.split("/")))}
    hub.approve_together(M(hub, "amara"), out["together"], specs_seen=seen)
    assert specifications.says(hub, ref)["workflows"] == FLOWS["workflows"]


def test_a_withdrawn_change_sends_its_specifications_back(hub):
    out = files_in.propose(hub, M(hub, "rana"), list(looked(hub).values()))
    [ref] = files_in.waiting(hub, out["together"])
    hub.withdraw(M(hub, "rana"), "skill", "loan-letter", 1, "not yet")
    assert not files_in.waiting(hub, out["together"]) and hub.records.read(*ref.split("/"))["meta"]


def test_new_types_with_something_refused_offer_the_first_round(hub):
    go = _page(hub)
    stuck = {**ACTION, "id": "loan-late", "asks": {"EquipmentLoan": ["item"]}, "organization": ["desk.days"]}
    files = [("loan.json", json.dumps(PLAIN)), ("late.json", json.dumps(stuck)), ("letter.json", json.dumps(SKILL))]
    code, page = go(files)
    assert "comes in two rounds" in page.replace("\n", " ") or "two rounds" in page, page[-3000:]
    code, page = go(files, op="first")
    assert "two rounds" not in page and "late.json" not in page and "letter.json" not in page and "loan.json" in page


def test_setup_offers_it_to_a_person_who_may_make_definitions(hub):
    app = App(hub, dev=True)
    assert "/define/files" in [x["href"] for x in app.setup_adds(M(hub, "rana"))]


def test_a_file_does_not_change_which_specifications_a_used_space_specification_names(hub):
    lending(hub)
    records = specs.draft(hub, specs.RECORDS, who="amara", types=specs.offers("EquipmentLoan"))
    specs.approve(hub, records, who="rana", by="amara")
    perm = specs.written_for(hub, records)
    ref = specs.space_specification(hub, permission_specification=permission_lines.STANDARD, record_specification="RecordSpecification/standard")
    specs.space(hub, record_specification="RecordSpecification/standard", permission_specification=permission_lines.STANDARD)
    assert specifications.spaces_using(hub, ref)
    rid = ref.partition("/")[2]
    other = {"id": rid, "permission_specification": {"reference": perm}}
    found = looked(hub, who="amara", files=[("space.json", json.dumps(other))])
    assert found["space.json"].state == "refused" and "change that on its own page" in "; ".join(found["space.json"].said), states(found)
    print("WORDS", found["space.json"].said)
    named = looked(hub, who="amara", files=[("space.json", json.dumps({"id": rid, "name": "Set up for the yard", "permission_specification": {"reference": permission_lines.STANDARD}}))])
    assert named["space.json"].state == "ready", states(named)
    out = files_in.propose(hub, M(hub, "amara"), list(looked(hub, who="amara", files=[("space.json", json.dumps({"id": rid, "name": "Set up for the yard", "permission_specification": {"reference": permission_lines.STANDARD}}))]).values()))
    page = App(hub, dev=True).handle("GET", f"/define/together/{out['together']}", {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    said = " ".join(re.sub("<[^>]+>", " ", page[page.index('id="specifications"'):page.index('id="decide"')]).split())
    print("WORDS", said)
    assert "Spaces it changes" in said and "Nothing a space follows: its name, or what it is for." in said


def test_a_change_that_asks_what_becomes_of_records_is_made_on_its_own_page(hub):
    lending(hub)
    flows = specs.draft(hub, specs.WORKFLOWS, workflows=specs.follows(EquipmentLoan="equipment-loan"))
    specs.approve(hub, flows)
    at = specs.space(hub, workflow_specification=flows)
    hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "Ladder", "owned_by": {"reference": at}})
    posted = {"id": flows.partition("/")[2], "workflows": specs.follows(EquipmentLoan=POSTED["id"])}
    found = looked(hub, who="liam", files=[("flows.json", json.dumps(posted))])
    print("WORDS", found["flows.json"].said)
    assert found["flows.json"].state == "refused" and "change it on its own page" in "; ".join(found["flows.json"].said), states(found)
