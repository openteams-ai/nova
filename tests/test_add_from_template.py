"""**Add** on a type whose workflow makes the file from a template starts that workflow, and offers no blank file (#792; all invented)."""
import urllib.parse

import pytest
from conftest import M, give_workflow_to
from dmstree import space
from test_dms_templates import fake  # noqa: F401
from test_in_spaces_report import made, org, put_in_force, release  # noqa: F401
from test_office import _page, mock_cool  # noqa: F401

from nova import specifications, template_starts
from nova.web.server import App


@pytest.fixture(autouse=True)
def editor(org, mock_cool, monkeypatch):  # noqa: F811 - something edits office files here (set after org: its Collabora unsets it)
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)


def page(hub, who: str, path: str) -> tuple[int, str]:
    got = _page(App(hub, dev=True), path, who)
    return got[0], got[2].decode()


def north(hub) -> str:
    template = made(hub)
    release(hub, template)
    put_in_force(hub, template)
    return f"Space/{space(hub, 'North shed')['id']}"


def add_in(hub, at: str, more: str = "", who: str = "rana") -> str:
    status, said = page(hub, who, f"/records/Report/new?owned_by={urllib.parse.quote(at, safe='')}{more}")
    assert status == 200, said[-2000:]
    return said


def test_add_starts_the_workflow_that_makes_it_for_whoever_may_start_it(org):
    at = north(org)
    give_workflow_to(org, "report-monday", "document-author")
    said = add_in(org, at)
    assert 'action="/start"' in said and 'value="report-monday"' in said
    assert f'<option value="{at}" selected>' in said   # in the space Add was pressed in
    assert 'name="_blank_file"' not in said
    assert "Or add one with a completed file" in said

    attach = add_in(org, at, "&file=attach")
    assert 'action="/records/Report"' in attach and 'type="file" name="file"' in attach
    assert 'name="_blank_file"' not in attach


def test_who_may_not_start_it_is_offered_no_start_and_no_blank_file(org):
    at = north(org)
    assert not org.start_offered(M(org, "rana"), org.workflow("report-monday")[0])
    said = add_in(org, at)
    assert 'action="/start"' not in said and "/start?workflow" not in said
    assert "made from a template by" in said and "You may not start it here." in said
    assert 'name="_blank_file"' not in said and 'type="file" name="file"' in said


def test_a_type_made_by_no_template_keeps_its_blank_file(org):
    at = north(org)
    status, said = page(org, "rana", f"/records/Document/new?kind=Document&owned_by={urllib.parse.quote(at, safe='')}")
    assert status == 200 and 'name="_blank_file"' in said and "made from a template by" not in said


def test_where_spaces_differ_the_form_says_where_to_start_it(org, monkeypatch):
    at = north(org)
    other = f"Space/{space(org, 'South shed')['id']}"
    give_workflow_to(org, "report-monday", "document-author")
    real = specifications.workflow_of
    monkeypatch.setattr(specifications, "workflow_of", lambda hub, rt, rec: "another" if other in str(rec) else real(hub, rt, rec))
    rt = org.record_type("Report")
    assert template_starts.for_new(org, M(org, "rana"), rt, None)[1] is False
    status, said = page(org, "rana", "/records/Report/new")
    assert status == 200 and 'action="/records/Report"' in said and 'name="_blank_file"' not in said
    assert "In some spaces a report is made from a template by" in said and "/start?workflow=report-monday" in said
    assert template_starts.for_new(org, M(org, "rana"), rt, {"resourceType": "Report", "owned_by": {"reference": at}})[1] is True
    assert template_starts.for_new(org, M(org, "rana"), rt, {"resourceType": "Report", "owned_by": {"reference": other}}) == (None, True)


def test_the_box_of_a_list_opens_the_form_instead_of_taking_a_title(org):
    at = north(org)
    server = App(org, dev=False)
    req = {"me": M(org, "rana"), "path": f"/records/{at}", "query": {}, "headers": {}}
    box = server.add_here(req, req["me"], ["Report"], place=at)
    assert "<form" not in box and 'href="/records/Report/new?owned_by=Space%2F' in box and "+ Add a report" in box
    assert "<form" in server.add_here(req, req["me"], ["Document"], place=at)
