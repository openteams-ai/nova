"""The form that makes a space has a name and one pick, and a space's page shows what comes of it (#785). All invented: the yard of
``tests/specs.py``."""
import re

import pytest

import specs
from conftest import M, say_access
from nova import schema, specifications
from specs import RECORDS, approve, browser_form, draft, offers, send, space, written_for
from test_module_added_pages import _get
from test_specification_pages import section

PICK = "space_specification"
NEW = "/records/Space/new"


@pytest.fixture
def yard(hub):
    """Rana makes spaces, and works on loans."""
    specs.lending(hub)
    say_access(hub, "workshop-service", {k: ["document-controller"] for k in ("view", "create", "edit", "move", "delete")})
    hub.loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan")))
    hub.lent = written_for(hub, hub.loans)
    hub.for_loans = approve(hub, f"{specifications.SPACE}/{hub.create_record(M(hub, 'rana'), specifications.SPACE, {
        'name': 'For Loans', 'record_specification': {'reference': hub.loans}, 'permission_specification': {'reference': hub.lent}})['id']}", by="rana")
    return hub


def before_more(page: str) -> str:
    return re.search(r'<form[^>]*id="new">(.*?)<details class="advanced space-more"', page, re.S)[1]


def test_a_new_space_takes_a_name_and_one_pick(yard):
    page = _get(yard, "rana", NEW)
    first = before_more(page)
    assert re.findall(r'<(?:input|textarea|select)[^>]*name="(\w+)"', first.replace('type="hidden"', 'type="hidden" x')) .count(PICK) == 2
    assert 'name="name"' in first and "description" not in first and "record_specification" not in page
    assert first.index("> Standard</label>") < first.index("> For Loans</label>")
    assert re.search(r'> For Loans</label><p class="muted">Equipment loans</p>', first)
    assert f'value="{specifications.SPACE}/standard" required checked' in first
    fields = browser_form(yard, "rana", NEW)
    at = send(yard, "rana", "/records/Space", {**fields, "name": ["Loft"], PICK: [yard.for_loans]})
    rec = yard.records.read(*at.removeprefix("/records/").split("?")[0].split("/"))
    assert rec["name"] == "Loft" and schema.ref_of(rec[PICK]) == yard.for_loans


def test_the_pick_names_only_types_the_reader_may_open(yard):
    assert "Equipment loans" in before_more(_get(yard, "rana", NEW))
    say_access(yard, "workshop-service", {k: ["workshop-billing"] for k in ("view", "create", "edit", "move", "delete")})
    assert "Equipment loans" not in before_more(_get(yard, "rana", NEW))


def test_the_pick_says_nothing_of_a_record_specification_the_reader_may_not_open(yard):
    say_access(yard, specifications.SCHEME, {k: ["workshop-billing"] for k in ("view", "create", "edit", "delete", "move")})
    assert "Equipment loans" not in before_more(_get(yard, "rana", NEW))


def test_a_space_s_page_shows_what_comes_of_it(yard):
    shed = space(yard, "Shed", record_specification=yard.loans)
    said = section(_get(yard, "rana", f"/records/{shed}"), "specifications")
    assert said.index(f'href="/records/{yard.loans}"') < said.index(f'href="/records/{yard.lent}"')
    assert re.search(r'<th scope="row">Equipment loans</th><td><b>[^<]+</b></td><td>The usual ones</td>', said)
    say_access(yard, specifications.SCHEME, {k: ["workshop-billing"] for k in ("view", "create", "edit", "delete", "move")})
    closed = section(_get(yard, "rana", f"/records/{shed}"), "specifications")   # who works on loans, and may not open specifications
    assert "Record specification you may not open" in closed and "<table" not in closed and "Equipment loans" not in closed
