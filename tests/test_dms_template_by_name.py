"""A template found by its name in the space a workflow runs in, and the kind of document made from it (all invented): the report that
the clock starts in each space is made from the released template of one title that the space keeps in a folder."""
import pytest
from conftest import M
from dmstree import folder, link, space
from test_dms_templates import docx, document_xml, fake, para, sdt  # noqa: F401
from test_in_spaces_report import GATES, MONDAY, SUNDAY, flow, made, org, propose, release, reports  # noqa: F401

from nova import limits, workflows

NAME = "Weekly sales report"


def named_flow(named: str = NAME, **more) -> str:
    """The report's workflow, filling the template of that name; ``more`` are further parameters of the step."""
    import json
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


def start(hub, source: str, north: str) -> dict:
    """The workflow in force, and Monday's run in the space ``north``."""
    hub.approve_workflow(M(hub, "amara"), "report-monday", propose(hub, source))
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
    org.approve_workflow(M(org, "amara"), "report-monday", propose(org, json.dumps(doc)))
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


def test_a_name_is_taken_for_the_report(org):
    org.check_workflow(named_flow(makes="Report"), member=M(org, "rana"))
