"""A parameter of an action that is one record (core 1.313): what the workflow editor is told of it, which records its picker
offers, what it names of the one already written, and that what is stored is what it was."""
import json
import urllib.parse

import pytest

from conftest import M, a_document_space, tree_org
from dmstree import proposal_template, release as release_folder
from nova.web.server import App
from nova.web.workflow_editor import editor_text, places
from test_dms_templates import brief, fake, release, worksheet  # noqa: F401 - ``fake`` is a Collabora on 127.0.0.1


@pytest.fixture
def org(hub, fake):
    tree_org(hub)
    fake()
    return hub


def get(h, who: str, path: str):
    code, _, body = App(h, dev=True).handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    return code, body.decode()


def choices(h, who: str, parameter: str, **more) -> dict:
    code, body = get(h, who, "/api/choices?" + urllib.parse.urlencode({"for": parameter, **more}))
    assert code == 200, body
    return json.loads(body)


def offered(h, who, parameter, **more) -> set:
    return {r["target"] for r in choices(h, who, parameter, **more)["records"]}


FILL = "dms.fill-template.template"


def test_the_editor_is_told_a_record_s_types_and_nothing_of_how_they_are_chosen(org):
    specs = {a["id"]: {p["name"]: p for p in a["params"] or []} for a in App(org, dev=True)._action_catalog()}
    said = specs["dms.fill-template"]["template"]
    assert said["type"] == "record" and "Document" in said["of"] and "offer" not in said and "where" not in said
    assert specs["record.update"]["ref"]["type"] == "record" and specs["record.update"]["ref"]["of"] == ["*"]
    assert set(specs["dms.use-template"]["where"]["of"]) >= {"Space", "DocumentFolder"}


def test_only_a_released_template_is_offered_to_be_filled_found_by_its_title_or_listed_at_once(org):
    released = release(org, "Proposal cover", worksheet())
    release(org, "Proposal draft", worksheet(), approve=False)
    release(org, "Proposal notes", brief(), template=False)
    assert offered(org, "rana", FILL) == {released}
    assert offered(org, "rana", FILL, q="Proposal") == {released}
    only = choices(org, "rana", FILL, q="cover")["records"][0]
    assert "Proposal cover" in only["words"] and org.key_of(released) in only["words"]


def test_only_a_released_template_folder_is_offered_to_make_a_package_from(org):
    t = proposal_template(org)
    assert offered(org, "rana", "dms.use-template.template") == set()
    release_folder(org, t["template"])
    assert offered(org, "rana", "dms.use-template.template") == {t["template"]}


def test_what_a_person_may_not_open_is_not_offered_and_one_written_already_is_not_named(org, at_a_page):
    ref = release(org, "Quiet salary letter", worksheet())
    org.set_limit(M(org, "rana"), a_document_space(org), "see", ["rana", "amara"])   # the space it is kept in
    assert offered(org, "rana", FILL) == {ref}
    for more in ({}, {"q": "salary"}, {"held": ref}, {"fields": ref}):
        code, body = get(org, "sam", "/api/choices?" + urllib.parse.urlencode({"for": FILL, **more}))
        assert code == 200 and "salary" not in body and org.key_of(ref) not in body, (more, body)
    assert choices(org, "sam", FILL, held=ref)["held"]["state"] == "closed"
    assert choices(org, "sam", FILL, fields=ref) == {"fields": []}


def test_the_one_written_already_is_named_whether_or_not_it_is_offered_and_one_that_is_gone_says_so(org):
    draft = release(org, "Proposal draft", worksheet(), approve=False)
    assert "Proposal draft" in choices(org, "rana", FILL, held=draft)["held"]["words"]
    assert choices(org, "rana", FILL, held="Document/doc-nothing")["held"] == {"target": "Document/doc-nothing", "state": "gone"}
    assert choices(org, "rana", FILL, held="Nothing/x")["held"]["state"] == "closed"


def test_the_fields_of_a_chosen_template_are_named_by_their_labels(org):
    ref = release(org, "Proposal cover", worksheet())
    fields = {f["name"]: f["label"] for f in choices(org, "rana", FILL, fields=ref)["fields"]}
    assert fields["theme"] == "Theme" and fields["owner"] == "Owner"


def test_a_declared_condition_says_which_are_offered(org, monkeypatch):
    one, two = release(org, "Cover one", worksheet()), release(org, "Cover two", worksheet())
    specs = [{**p, "where": "record.title == 'Cover two'"} if p["name"] == "template" else p
             for p in org.pack.action_params["dms.fill-template"]]
    monkeypatch.setitem(org.pack.action_params, "dms.fill-template", specs)
    assert offered(org, "rana", FILL) == {two} and one != two


def test_a_parameter_that_is_no_record_of_an_action_is_not_searched(org):
    for said in ("dms.fill-template.title", "dms.fill-template.nothing", "nothing.at-all.x", "x"):
        assert get(org, "rana", f"/api/choices?for={said}")[0] == 404, said


def found(h, m) -> list:
    from nova import workflows
    return h.pack.check_workflow(workflows.parse(editor_text(m)))


def model(action: str, **params) -> dict:
    return {"id": "w", "title": "W", "record": "Customer", "start": {"to": "a", "do": [{"id": "go", "title": "Go", "action": action, "params": params}]},
            "state": [{"id": "a", "label": "A", "terminal": True}]}


def test_what_is_stored_is_the_reference_or_the_placeholder_as_before_and_reads(org):
    ref = release(org, "Proposal cover", worksheet())
    for value in (ref, "{{run.record}}", "{{input.template}}"):
        m = model("dms.fill-template", template=value, title="T")
        m["input"] = [{"name": "template", "type": "string"}]
        assert json.loads(editor_text(m))["start"]["do"][0]["params"]["template"] == value
        assert not [p for p in org.pack.check_workflow(__import__("nova").workflows.parse(editor_text(m))) if "template" in p]


def test_words_where_a_reference_is_written_are_refused_and_lead_to_the_box(org):
    from nova import remarks, workflows
    m = model("record.update", ref="the proposal", set={"title": "x"})
    found = org.pack.check_workflow(workflows.parse(editor_text(m)))
    mine = [p for p in found if "ref is a record" in p]
    assert mine, found
    assert places(remarks.raw(editor_text(m)), mine)[0]["param"] == "ref"
    assert not [p for p in org.pack.check_workflow(workflows.parse(editor_text(model("dms.make-package", template="Proposal pack",
                                                                                    into="Station documents", title="T"))))
                if "template" in p or "into" in p]





def found(h, m) -> list:
    from nova import workflows
    return h.pack.check_workflow(workflows.parse(editor_text(m)))

# ------------------------------------------------------------------------------------ what a piece of work may be shown
def test_every_provider_of_the_shipped_modules_and_the_core_says_what_it_shows(org):
    from nova.engine import CORE_PROVIDER_WORDS, CORE_PROVIDERS
    catalog = App(org, dev=True)._catalog(M(org, "rana"))
    assert set(CORE_PROVIDER_WORDS) == set(CORE_PROVIDERS)
    assert set(catalog["providers"]) <= set(catalog["provider_words"])
    assert catalog["outside_providers"] == sorted(org.pack.outside)


# ------------------------------------------------------------------------------------ rows
def test_a_table_is_told_to_the_editor_as_rows_with_its_columns(org):
    specs = {a["id"]: {p["name"]: p for p in a["params"] or []} for a in App(org, dev=True)._action_catalog()}
    figures, values = specs["dms.fill-document"]["figures"], specs["dms.fill-template"]["values"]
    assert figures["type"] == "rows" and figures["key"] == "field" and figures["fields_of"] == "document"
    assert [c["name"] for c in figures["columns"]] == ["field", "kind", "source", "caption"]
    assert values["value"] == "words" and values["fields_of"] == "template" and (figures["one"], values["one"]) == ("a figure", "a value")


FIGURE = {"approach": {"kind": "dot", "source": "{{run.record}}", "caption": "The approach"}}


def test_rows_are_stored_as_the_object_they_were(org):
    m = model("dms.fill-document", figures=FIGURE, values={"theme": "{{run.today}}", "owner": ""})
    params = json.loads(editor_text(m))["start"]["do"][0]["params"]
    assert params == {"figures": FIGURE, "values": {"theme": "{{run.today}}", "owner": ""}}
    assert not [p for p in found(org, m) if "figures" in p or "values" in p]


@pytest.mark.parametrize("figures, said", [
    ({"": {"kind": "dot", "source": "x"}}, "says no put after the field"),
    ({"approach": {"source": "x"}}, "says no Kind"),
    ({"approach": {"kind": "dot"}}, "says no What it is drawn from"),
])
def test_a_row_that_lacks_what_it_needs_is_refused_and_leads_to_its_box(org, figures, said):
    from nova import remarks
    m = model("dms.fill-document", figures=figures)
    mine = [p for p in found(org, m) if said in p]
    assert mine, found(org, m)
    assert places(remarks.raw(editor_text(m)), mine)[0]["param"] == "figures"


def test_a_field_s_date_or_list_is_said_with_it(org):
    ref = release(org, "Proposal cover", worksheet())
    fields = {f["name"]: f for f in choices(org, "rana", FILL, fields=ref)["fields"]}
    assert fields["due"]["type"] == "date" and "type" not in fields["theme"]


def test_an_approver_reads_the_rows_as_rows(org):
    from nova import workflows
    wf = workflows.parse(editor_text(model("dms.fill-document", figures=FIGURE, values={"theme": "Tides"})))
    tables = {t["h"]: t for i in App(org, dev=True).flow_details(wf)["start"]["sections"] for x in i["items"] for t in x.get("tables", [])}
    figures, values = tables["Figures"], tables["Values"]
    assert figures["head"] == ["Put after the field", "Kind", "What it is drawn from", "Caption"]
    assert figures["rows"][0][:2] == ["approach", "a diagram (Graphviz)"] and figures["rows"][0][3] == "The approach"
    assert values["head"] == ["Field", "Words"] and values["rows"] == [["theme", "Tides"]]
