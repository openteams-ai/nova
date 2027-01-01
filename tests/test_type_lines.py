"""A record type is its fields: who may do what with its records is said by permission specifications, and a new one is closed until one
names it (#791). The organization starts empty, and the parts are approved in their order: types, actions, workflows, specifications.
Everything here is invented."""
import html
import json
import re
from urllib.parse import urlencode

import pytest

from conftest import M, dms_org
from nova import approved, cli, permission_lines as lines, specification_set, specifications
from nova.hub import Denied, Hub, Invalid
from nova.web.server import App
from test_module_added_pages import _at, _get

INSTALLER = {"id": "test", "kind": "installer"}
PERMS, SPEC, RECORDS = specifications.PERMISSIONS, specifications.SPACE, specifications.RECORDS
NOBODY_YET = "Nobody may see or make its records until a permission specification says who"
UNSAID = "Who may see deals isn't said yet: this is asked again at each write"


def type_(tid: str, key: str, field: str, **more) -> str:
    return json.dumps({"id": tid, "key": key, "label": tid, "plural": f"{tid}s", "title": "{name}", "extends": "Record", **more,
                       "field": [{"name": "name", "type": "string", "required": True}, {"name": field, "type": "string"}]})


CODE = """def run(input, nova):
    return {'set': {'total': ', '.join(d['fields']['amount'] for d in nova.records.find('Deal', {}, sort='amount'))}}
"""
ACTION = json.dumps({"id": "total", "title": "Total the deals", "record": "Order", "asks": {"Deal": ["amount"]},
                     "writes": {"set": ["total"]}, "code": CODE})
FLOW = json.dumps({"id": "add-up", "title": "Add up", "record": "Order", "trigger": {}, "start": {"to": "done", "do": [
    {"id": "add", "title": "Add", "action": "own.total", "reads": ["Deal"], "on_fail": "failed"}]},
    "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]})


@pytest.fixture
def org(tmp_path, monkeypatch):
    """A new organization with its first owner, Olivia, and a second policy owner, Omar."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(tmp_path / "state"), "init", "--name", "Harbour Supply", "--timezone", "America/Halifax", "--owner", "Olivia Owner"])
    hub = Hub(tmp_path / "state")
    hub._create_member(INSTALLER, {"id": "omar", "kind": "person", "name": "Omar Haddad", "roles": list(hub.member("olivia-owner")["roles"])})
    hub.authz.write([(obj, rel, "member:omar") for obj, rel, sub in hub.authz.read(obj="organization:main") if sub == "member:olivia-owner" and rel != "owner"])
    return hub


def olivia(hub):
    return hub.member("olivia-owner")


def omar(hub):
    return hub.member("omar")


def post(hub, who: str, path: str, **sent):
    return App(hub, dev=True).handle("POST", path, _at(hub, who, **{"content-type": "application/x-www-form-urlencoded"}),
                                     urlencode(sent).encode())


def make_type(hub, source: str) -> None:
    """Made from the form that makes one, and approved."""
    tid = json.loads(source)["id"]
    code, _, page = post(hub, "olivia-owner", "/define/types/propose", source=source, note=f"{tid}s")
    assert code == 303, re.sub(r"<[^>]+>|\s+", " ", page.decode().split("<main", 1)[-1])[:600]
    hub.approve(omar(hub), "type", tid, 1)


def text(page: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def named(hub, tid: str) -> bool:
    return any(tid in line["types"] for ref in (lines.STANDARD, *lines.others(hub)) for line in lines.in_force(hub, ref))


def draft(hub, kind: str, name: str, **says) -> str:
    return f"{kind}/{hub.create_record(olivia(hub), kind, {'name': name, **says})['id']}"


def set_up(hub, deal_viewers: str) -> dict:
    """The specifications of the sales space, drafts: orders are everyone's to see, and deals ``deal_viewers``'s."""
    records = draft(hub, RECORDS, "Sales records", offers="listed", types=[{"type": "Deal"}, {"type": "Order"}])
    of = {"record_specification": {"reference": records}}
    said = [{"types": ["Space"], "view": ["everyone"], "create": ["everyone"]},
            {"types": ["Order"], "view": ["everyone"], "create": ["everyone"], "edit": ["everyone"], "move": ["everyone"]},
            {"types": ["Deal"], "view": [deal_viewers], "create": [deal_viewers], "edit": [deal_viewers]}]
    permissions = draft(hub, PERMS, "Sales permissions", lines=said, **of)
    space = draft(hub, SPEC, "Sales set-up", **of, permission_specification={"reference": permissions})
    return {RECORDS: records, PERMS: permissions, SPEC: space}


def approve_set(hub, got: dict) -> None:
    specification_set.send(hub, olivia(hub), got[SPEC])
    specification_set.approve(hub, omar(hub), got[SPEC], {p: hub._record_digest(hub.records.read(*p.split("/")))
                                                          for p in specification_set.waiting(hub, got[SPEC])})


def parts(hub) -> None:
    """The types, the action and the workflow, in the order they are approved in."""
    make_type(hub, type_("Deal", "DEAL", "amount", owner=["Space"]))
    make_type(hub, type_("Order", "ORD", "total", owner=["Space"]))
    version = hub.propose_action(olivia(hub), ACTION)["version"]
    assert UNSAID in _get(hub, "omar", "/actions/total").replace("&#x27;", "'")
    hub.approve_action(omar(hub), "total", version)
    hub.approve_workflow(omar(hub), "add-up", hub.propose_workflow(olivia(hub), FLOW, "as agreed")["version"])
    hub.approve_policy(omar(hub), "access", "workflow:add-up", hub.propose_access(olivia(hub), ("workflow", "add-up"), {"start": olivia(hub)["roles"]})["version"])


def first_write(hub) -> tuple[dict, dict]:
    """A space with a deal and an order in it, and the workflow run on the order: the order and the step."""
    given = {"space_specification": {"reference": f"{SPEC}/{next(r['id'] for r in hub.records.search(SPEC) if r['name'] == 'Sales set-up')}"}}
    space = hub.create_record(olivia(hub), "Space", {**hub.space_defaults("Space", given), **given, "name": "Sales"})
    owned = {"owned_by": {"reference": f"Space/{space['id']}"}}
    hub.create_record(olivia(hub), "Deal", {"name": "Harbour", "amount": "120", **owned})
    order = hub.create_record(olivia(hub), "Order", {"name": "First", **owned})
    run = hub.engine.run(hub.engine.start(olivia(hub), "add-up", record=f"Order/{order['id']}")["id"])
    return hub.records.read("Order", order["id"]), run["steps"]["add"]


def test_a_type_made_from_the_form_is_in_no_specification_and_closed(org):
    form = text(_get(org, "olivia-owner", "/define/types/new"))
    assert "Who may do what with its records" not in form
    code, _, _ = post(org, "olivia-owner", "/define/types/propose", source=type_("Deal", "DEAL", "amount"), note="Deals")
    assert code == 303
    page = _get(org, "omar", "/define/types/Deal")
    assert NOBODY_YET in text(page) and 'href="/records/PermissionSpecification"' in page
    org.approve(omar(org), "type", "Deal", 1)
    assert not named(org, "Deal") and NOBODY_YET in text(_get(org, "olivia-owner", "/define/types/Deal"))
    others = [m for m in org.members() if not org.is_organization_owner(m)]
    assert others and not any(org.may(m, act, "Deal") for m in others for act in ("view", "create"))


def test_the_parts_go_through_in_their_order_and_the_first_write_happens(org):
    parts(org)
    approve_set(org, set_up(org, "everyone"))
    order, step = first_write(org)
    assert step["state"] == "done" and order["total"] == "120", step


def test_a_specification_that_leaves_out_readers_of_the_source_is_told_and_the_write_is_refused(org):
    parts(org)
    got = set_up(org, sorted(olivia(org)["roles"])[0])
    specification_set.send(org, olivia(org), got[SPEC])
    said = "Total the deals would be refused when it writes what deals say into orders"
    together = f"/specification-sets/{got[SPEC].split('/')[1]}"   # where the two are approved as one
    for path in (f"/records/{got[PERMS]}", f"/records/{got[SPEC]}", together):
        assert said in text(_get(org, "omar", path)), path
    assert "Run by the workflow Add up." in text(_get(org, "omar", f"/records/{got[PERMS]}"))
    specification_set.approve(org, omar(org), got[SPEC], {p: org._record_digest(org.records.read(*p.split("/")))
                                                          for p in specification_set.waiting(org, got[SPEC])})
    order, step = first_write(org)
    assert step["state"] != "done" and not order.get("total"), step
    with pytest.raises(Invalid) as no:   # named now: an action is approved as ever
        org.propose_action(olivia(org), ACTION.replace("Total the deals", "Total them again"))
    assert "goes only to" in " ".join(no.value.problems)


@pytest.fixture
def yard(hub):
    """The test organization, with two policy owners."""
    dms_org(hub)
    return hub


def test_a_type_under_another_goes_by_its_line_and_its_page_says_so(yard):
    kind = json.dumps({"id": "Manual", "label": "Manual", "plural": "Manuals", "extends": "Document", "field": []})
    version = yard.propose("type", M(yard, "rana"), kind)["version"]
    page = text(_get(yard, "amara", "/define/types/Manual"))
    assert "Who may do what with its records: as Controlled document has it, by Standard" in page and NOBODY_YET not in page
    yard.approve(M(yard, "amara"), "type", "Manual", version)
    assert "as Controlled document has it, by Standard" in text(_get(yard, "amara", "/define/types/Manual"))
