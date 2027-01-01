"""A template found by its name in the space a workflow runs in, and the kind of document made from it (all invented): the report that
the clock starts in each space is made from the released template of one title that the space keeps in a folder."""
import json
from urllib.parse import quote

import pytest
from conftest import M
from dmstree import folder, link, space
from test_dms_templates import docx, document_xml, fake, para, sdt  # noqa: F401
from test_in_spaces_report import MONDAY, SUNDAY, flow, org, propose, release, reports  # noqa: F401
from test_web import token

from nova import limits, state_moves, workflows
from nova.web.server import App

NAME = "Weekly sales report"


def named_flow(named: str = NAME, **more) -> str:
    """The report's workflow, filling the template of that name; ``more`` are further parameters of the step."""
    doc = json.loads(flow("x"))
    params = doc["start"]["do"][0]["params"]
    del params["template"]
    params.update({"template_named": named, **more})
    return json.dumps(doc)


def template_in(hub, where: str, name: str = NAME, kind: str = "Report", held: str = "Templates") -> str:
    """A released template in a folder of the space ``where``."""
    at = next((r for r in hub.records.search("DocumentFolder", limit=None)
               if r["title"] == held and r["owned_by"]["reference"] == where), None)
    fid = f"DocumentFolder/{at['id']}" if at else folder(hub, "rana", held, where)
    data = docx(para("Week: ", sdt(1, "week", "Week")))
    att = hub.add_file(M(hub, "rana"), kind, data, "Weekly.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    try:
        rec = hub.create_record(M(hub, "rana"), kind, {"title": name, "keeper": "rana", "file": att, "template": True,
                                                       "owned_by": link(fid), "parent": link(fid)})
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc))
    ref = f"{kind}/{rec['id']}"
    if kind == "Report":
        release(hub, ref)
    else:
        from dmstree import release_document
        release_document(hub, ref)
    return ref


def put(hub, source: str) -> None:
    """A version of the report's workflow in force. Reports that follow it already are left as they are, as its approver must say."""
    version = propose(hub, source)
    row = hub.db.workflow_versions.get(f"report-monday@{version}")
    if state_moves.of_version(hub, "report-monday", hub.workflow_of(row)[0]):
        state_moves.say_for_version(hub, M(hub, "rana"), "report-monday", version, False, {})
    hub.approve_workflow(M(hub, "amara"), "report-monday", version)


def start(hub, source: str, north: str) -> dict:
    """The workflow in force, and Monday's run in the space ``north``."""
    put(hub, source)
    hub.engine.tick(SUNDAY)
    hub.engine.tick(MONDAY)
    (run,) = [r for r in (hub.engine.run(x["id"]) for x in hub.engine.runs(limit=100)) if r.get("space") == north]
    return run


def north_of(hub) -> str:
    return f"Space/{space(hub, 'North shed')['id']}"


def made_there(hub, north: str, template: str) -> dict:
    ref = reports(hub, template).get(north)
    return hub.records.read(*ref.split("/")) if ref else None


def test_the_template_of_that_name_in_a_folder_of_the_space_is_filled(org):
    north = north_of(org)
    template = template_in(org, north)
    elsewhere = template_in(org, f"Space/{space(org, 'South shed')['id']}")
    before = org.records.read(*template.split("/"))
    started = len(org.engine.runs(record=template, limit=100))
    run = start(org, named_flow(), north)
    assert run["status"] != "cancelled", run["steps"]["make"]
    ref = next(r for k, r in reports(org, template).items() if k == north and r != elsewhere)
    rec = org.records.read(*ref.split("/"))
    assert rec["made_from"]["reference"] == template and rec["status"] == "draft"
    assert org.records.read(*template.split("/")) == before and len(org.engine.runs(record=template, limit=100)) == started


def test_a_template_of_that_name_in_another_space_is_not_taken(org):
    north = north_of(org)
    template_in(org, f"Space/{space(org, 'South shed')['id']}")
    run = start(org, named_flow(), north)
    assert run["status"] == "cancelled"
    assert f"no released template named “{NAME}” in this space" in run["steps"]["make"]["error"]


def test_two_templates_of_that_name_are_refused(org):
    north = north_of(org)
    template_in(org, north)
    template_in(org, north, held="Older")
    run = start(org, named_flow(), north)
    assert run["status"] == "cancelled" and "More than one released template" in run["steps"]["make"]["error"]


def test_a_template_kept_from_some_of_the_spaces_readers_is_not_copied(org):
    north = north_of(org)
    template = template_in(org, north)
    org.write_limit(limits.NOVA, template, limits.SEE, ["rana", "amara"], [])
    run = start(org, named_flow(), north)
    assert run["status"] == "cancelled" and "everyone who reads the space may read" in run["steps"]["make"]["error"]


def test_a_report_is_made_from_a_controlled_documents_template_and_follows_the_reports_workflow(org):
    north = north_of(org)
    template = template_in(org, north, kind="Document")
    start(org, named_flow(makes="Report"), north)
    refs = [f"Report/{r['id']}" for r in org.records.search("Report", limit=None) if r["owned_by"]["reference"] == north]
    (ref,) = refs
    rec = org.records.read(*ref.split("/"))
    assert rec["made_from"]["reference"] == template and rec["status"] == "draft" and not rec.get("template")
    assert [r["workflow_id"] for r in org.engine.runs(record=ref)] == ["report-monday"]
    assert "2026-12-07" in document_xml(org.db.get_file(rec["file"]["blob"])[0])


@pytest.mark.parametrize("kept_from", [False, True])
def test_another_kind_beside_a_fixed_template_is_made_only_where_its_readers_may_read_the_template(org, kept_from):
    """A workflow that runs in no space, with one fixed template: what it makes stands beside the template."""
    import json
    template = template_in(org, north_of(org), kind="Document")
    if kept_from:
        org.write_limit(limits.NOVA, template, limits.SEE, ["rana", "amara"], [])
    doc = json.loads(flow(template))
    del doc["trigger"]["in_spaces"]
    doc["start"]["do"][0]["params"]["makes"] = "Report"
    put(org, json.dumps(doc))
    org.engine.tick(SUNDAY)
    org.engine.tick(MONDAY)
    said = [r["title"] for r in org.records.search("Report", limit=None)]
    errors = [s.get("error") for x in org.engine.runs(limit=100) for s in org.engine.run(x["id"])["steps"].values() if s.get("error")]
    if kept_from:
        assert not said and "kept from some people" in errors[0], (said, errors)
    else:
        assert said and not errors, (said, errors)


@pytest.mark.parametrize("more, says", [({"template": "Document/abc"}, "not both"), ({"makes": "Space"}, "not a kind of controlled document"),
                                        ({"makes": "Parcel"}, "not a kind of controlled document")])
def test_what_cannot_be_is_refused_where_it_is_proposed(org, more, says):
    with pytest.raises(workflows.DefinitionError) as refused:
        org.check_workflow(named_flow(**more), member=M(org, "rana"))
    assert any(says in p for p in refused.value.problems), refused.value.problems


def test_a_name_is_refused_for_a_workflow_that_runs_in_no_space(org):
    import json
    (said,) = org.pack.action_checks["dms.fill-template"](org, M(org, "rana"), {"template_named": NAME, "title": "A report", "_record": ""})
    assert said[0] == "template_named" and "runs in no space" in said[1]
    assert '"in_spaces": true' in said[1]   # (how a workflow by the clock comes to run in one)


def test_a_name_is_taken_for_the_report(org):
    org.check_workflow(named_flow(makes="Report"), member=M(org, "rana"))


def test_the_workflows_page_says_which_template_is_filled_and_what_is_made(org):
    put(org, named_flow(makes="Report"))
    panel = App(org, dev=False).flow_details(org.workflow("report-monday")[0])
    assert f"Fills the template named “{NAME}” in the space, and makes a report." in json.dumps(panel, ensure_ascii=False)


def fields_offered(hub, who: str) -> list[str]:
    app = App(hub, dev=False)
    got = app.respond("GET", f"/api/choices?for=dms.fill-template.template&fields=&named={quote(NAME)}&workflow=report-monday",
                      {"authorization": f"Bearer {token(hub, who)}"}, b"")
    assert got[0] == 200, got
    return [f["name"] for f in json.loads(got[2])["fields"]]


def test_the_editor_offers_the_fields_of_the_template_of_that_name_in_a_space_that_uses_the_workflow(org):
    north = north_of(org)
    template = template_in(org, north)
    put(org, named_flow())
    assert fields_offered(org, "rana") == ["week"]
    org.write_limit(limits.NOVA, template, limits.SEE, ["amara"], [])
    assert fields_offered(org, "rana") == []


def test_a_value_no_template_of_that_name_is_given_is_said_where_it_is_proposed(org):
    template_in(org, north_of(org))
    put(org, named_flow())
    with pytest.raises(workflows.DefinitionError) as refused:
        org.check_workflow(named_flow(values={}), member=M(org, "rana"))
    assert any("No value for: Week" in p for p in refused.value.problems), refused.value.problems


@pytest.mark.integration   # a browser
def test_the_popup_editors_rows_offer_the_fields_of_the_template_named_in_words(org, monkeypatch):
    from test_workflow_editor_in_browser import READY, editing, pick
    template_in(org, north_of(org))
    put(org, named_flow())
    draft = {"id": "report-monday", "title": "Report", "record": "Report",
             "start": {"to": "doing", "do": [{"id": "fill", "title": "Fill it", "action": "dms.fill-template", "params": {"title": "Report"}}]},
             "state": [{"id": "doing", "label": "Being done", "terminal": True}]}
    monkeypatch.setattr(App, "_new_workflow", lambda app, me: json.dumps(draft))
    with editing(org, who="rana") as page:
        page.until(READY)
        page.click(pick("start"))
        page.click("dialog.sp .sp-chip-open")
        page.until("document.querySelector('dialog.sp [data-param=template_named] input')")
        page.run("(i => { i.value = " + json.dumps(NAME) + "; i.dispatchEvent(new Event('input', {bubbles: true})); "
                 "i.dispatchEvent(new Event('change', {bubbles: true})); })(document.querySelector('dialog.sp [data-param=template_named] input'))")
        page.until("document.querySelector('dialog.sp [data-param=values] [data-add]')")
        page.click("dialog.sp [data-param=values] [data-add]")
        page.until("[...document.querySelectorAll('dialog.sp select[aria-label=\"Field, Value 1\"] option')].some((o) => o.value === 'week')")


def test_a_template_some_of_the_spaces_readers_may_not_open_is_not_counted(org):
    north = north_of(org)
    template = template_in(org, north)
    org.write_limit(limits.NOVA, template_in(org, north, held="Older"), limits.SEE, ["rana", "amara"], [])
    run = start(org, named_flow(), north)
    assert run["status"] != "cancelled", run["steps"]["make"]
    assert made_there(org, north, template)["made_from"]["reference"] == template
