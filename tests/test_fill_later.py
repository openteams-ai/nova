"""A filled template may leave fields for later, a proposal says which values are missing, and what was typed by its internal
name is picked: the states of a record, a person, the fields of the template the run's record was made from."""
import json

import pytest

from conftest import M, a_document_space, tree_org
from nova import workflows
from nova.web.server import App
from nova.web.workflow_editor import editor_text, places
from test_dms_templates import docx, document_xml, fake, para, release, sdt, sdt_block, worksheet  # noqa: F401

TICK = "tick Leave the other fields for later"


@pytest.fixture
def org(hub, fake):
    tree_org(hub)
    fake()
    return hub


def cover(hub) -> str:
    return release(hub, "Proposal cover", docx(para("Due: ", sdt(1, "due", "Due day", "date")), sdt_block(2, "approach", "Our approach")))


def act(hub, name: str, **params):
    """The action as a workflow's step runs it: by a run, which alone writes what a fill notes on the new document."""
    about = release(hub, "Run holder", worksheet())
    run = hub.engine.start(M(hub, "rana"), "dms-template-fill", record=about, inputs={"title": "Run holder"})
    return hub.pack.actions[name](hub.engine, run, None, params, M(hub, "rana"))


def held(hub, ref: str) -> str:
    doc = hub.records.read(*ref.split("/", 1))
    return document_xml(hub.db.get_file(doc["file"]["blob"])[0])


def test_a_field_with_no_value_is_refused_unless_it_is_left_for_later(org):
    ref = cover(org)
    for given in ({"values": {"due": "2027-01-04"}}, {"values": {"due": "2027-01-04"}, "rest_later": False}):
        with pytest.raises(ValueError, match="No value for: approach"):
            act(org, "dms.fill-template", title="Cover", template=ref, **given)
    with pytest.raises(ValueError, match="No value for: approach"):   # an agent's one JSON object that forgot a field
        act(org, "dms.fill-template", title="Cover", template=ref, rest_later=True, answer={"values": {"due": "2027-01-04"}})


def test_what_is_left_for_later_keeps_its_prompt_is_said_and_is_filled_afterwards(org):
    ref = cover(org)
    got = act(org, "dms.fill-template", title="Cover", template=ref, rest_later=True, values={"due": "2027-01-04"})
    assert got["left"] == ["approach"] and "still to be filled: Our approach." in got["summary"]
    assert "2027-01-04" in held(org, got["reference"]) and held(org, got["reference"]).count("showingPlcHdr") == 1
    notes = [v.get("comment") for v in org.record_history(M(org, "rana"), got["reference"])]
    assert "Still to be filled: Our approach." in notes
    filled = act(org, "dms.fill-document", document=got["reference"], values={"approach": "By tide tables"})
    assert filled["left"] == [] and "By tide tables" in held(org, got["reference"])


def test_every_field_may_be_left_for_later(org):
    got = act(org, "dms.fill-template", title="Cover", template=cover(org), rest_later=True)
    assert got["left"] == ["due", "approach"] and held(org, got["reference"]).count("showingPlcHdr") == 2


def flow(template: str, **params) -> str:
    return editor_text({"id": "cover-flow", "title": "Cover flow", "record": "Customer",
                        "start": {"to": "doing", "do": [{"id": "fill", "title": "Fill the cover", "action": "dms.fill-template",
                                                         "params": {"title": "Cover", "template": template, **params}}]},
                        "state": [{"id": "doing", "label": "Being done", "terminal": True}]})


def said(hub, source: str, who: str = "rana") -> list[str]:
    try:
        hub.check_workflow(source, member=M(hub, who))
    except workflows.DefinitionError as exc:
        return exc.problems
    return []


def test_a_proposal_that_gives_some_fields_and_not_others_is_told_which_by_their_labels_at_the_values_box(org):
    ref = cover(org)
    source = flow(ref, values={"due": "{{run.today}}"})
    problems = said(org, source)
    assert problems == ["step fill: No value for: Our approach. Give each one a value, or tick Leave the other fields for later."]
    assert places(json.loads(source), problems)[0]["param"] == "values"
    with pytest.raises(Exception, match="has problems"):
        org.propose_workflow(M(org, "rana"), source)
    assert said(org, flow(ref, values={"due": "{{run.today}}"}, rest_later=True)) == []
    assert said(org, flow(ref, values={"due": "{{run.today}}", "approach": ""})) == []
    assert said(org, flow("{{run.record}}", values={"due": "x"})) == []   # which template is not known until it runs
    org.check_workflow(source)   # read by Nova itself, as what is in force is


def test_a_template_one_may_not_open_is_answered_as_one_that_is_not_there(org, at_a_page):
    ref = cover(org)
    org.set_limit(M(org, "rana"), a_document_space(org), "see", ["rana", "amara"])
    closed = said(org, flow(ref, values={"due": "x"}), who="jo")
    assert closed == said(org, flow("Document/never-made", values={"due": "x"}), who="jo") == []
    assert said(org, flow(ref, values={"due": "x"}))   # who may open it is told


def test_the_version_in_force_is_read_as_it_is_and_a_change_of_it_is_checked(org, monkeypatch):
    ref = cover(org)
    source = flow(ref, values={"due": "x"})
    with monkeypatch.context() as m:
        m.setattr(org, "_action_checks", lambda *a: [])
        out = org.propose_workflow(M(org, "jo"), source, "first")
        org.approve_workflow(M(org, "rana"), "cover-flow", out["version"])
    assert said(org, source) == []
    assert said(org, source.replace("Cover flow", "Cover flow again"))


def test_the_editor_is_given_people_and_agents_by_name_and_the_states_of_each_type(org):
    app = App(org, dev=True)
    cat = app._catalog(M(org, "rana"))
    assert ["rana", org.member("rana")["name"]] in [m[:2] for m in cat["members"]]
    assert {m["id"] for m in org.members("agent") if m["status"] == "active"} <= {m[0] for m in cat["members"]}
    assert ["draft", "Draft"] in cat["record_states"]["Document"]
    specs = {a["id"]: {p["name"]: p for p in a.get("params") or []} for a in cat["actions"]}
    assert specs["record.advance"]["to"]["states_of"] == "ref" and specs["dms.fill-template"]["rest_later"]["tick"] is True
    assert specs["dms.fill-document"]["values"]["made_from"] == "template"


def test_the_states_offered_for_a_type_that_lists_none_are_those_of_the_workflows_its_records_follow(org, monkeypatch):
    app = App(org, dev=True)
    real = org.record_type("Document")

    def followed(title: str, label: str):
        class Followed:
            states_by = title

            def states(self):
                return ["open", "shut"]

            def state_label(self, st):
                return "Shut" if st == "shut" else label
        return Followed()
    monkeypatch.setattr(org, "states_by_workflow", lambda rt: [followed("a-flow", "Open"), followed("b-flow", "Waiting")])
    assert app._followed_states(real) == [["open", "Open (a-flow), Waiting (b-flow)"], ["shut", "Shut"]]
