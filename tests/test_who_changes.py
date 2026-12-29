"""A new version of a record type, a view or a workflow that changes who sees something or may do it says so, each change in one
plain sentence, to whoever approves it (nova/who_changes.py). The tool shed: tools and the shelves they are on."""

import copy
import json

import pytest

from nova import schema, views, who_changes, workflows
from test_exit_takers import a_yard

TOOL = {"id": "Tool", "label": "Tool", "scheme": "shed", "title": "{name}", "field": [
    {"name": "name", "required": True},
    {"name": "price", "label": "Price"},
    {"name": "keepers", "label": "Keepers", "type": "member", "list": True},
    {"name": "helpers", "label": "Helpers", "type": "member", "list": True},
    {"name": "lent", "label": "Lent", "type": "boolean"},
    {"name": "locked", "label": "Locked", "type": "boolean"},
    {"name": "crews", "label": "Crews", "list": True},
    {"name": "teams", "label": "Teams", "list": True},
    {"name": "shelf", "label": "Shelf", "type": "reference", "target": "Shelf", "required": True},
    {"name": "bench", "label": "Bench", "type": "reference", "target": "Bench", "required": True}]}
KEPT = {"field": "keepers", "override": ["wardens"], "restricted": "locked", "roles": "crews"}
OPEN = "everyone who may read shed sees them"


def groups(ids) -> str:
    return " or ".join(ids) or "no group"


def tool(price=None, **keys):
    doc = {**copy.deepcopy(TOOL), **keys}
    if price:
        doc["field"][1]["scheme"] = price
    return schema.parse(json.dumps(doc))


def records(old: dict, new: dict) -> list[str]:
    return who_changes.of_records(tool(**old), tool(**new), groups, str.lower)


@pytest.mark.parametrize("old, new, said", [
    (None, "till", "Price moves to the till scheme from that of its record: who may see and change it changes."),
    ("till", "safe", "Price moves to the safe scheme from the till scheme: who may see and change it changes."),
    ("till", None, "Price is in no scheme of its own any more (it was in till): everyone who may see the record sees it.")])
def test_a_field_s_own_scheme(old, new, said):
    assert who_changes.of_fields(tool(old), tool(new)) == [said]
    assert who_changes.of_fields(tool(new), tool(new)) == []


@pytest.mark.parametrize("new, said", [
    (None, "Keepers no longer says who sees a record: each stays limited to those it is limited to now, until somebody changes that on its page."),
    ({**KEPT, "field": "helpers"}, "The people a record is limited to are those in Helpers instead of Keepers."),
    ({**KEPT, "override": ["porters"]}, "Every one of its records is reached by porters instead of wardens, whoever it lists."),
    ({**KEPT, "override": []}, "Every one of its records is reached by no group instead of wardens, whoever it lists."),
    ({**KEPT, "restricted": "lent"}, "Only a record with Lent on is limited to its people, instead of one with Locked on."),
    ({**KEPT, "restricted": None}, "Every one of its records is limited to its people, instead of only those with Locked on."),
    ({**KEPT, "roles": "teams"}, "A record is reached by the groups it names in Teams instead of Crews."),
    ({**KEPT, "roles": None}, "The groups a record names in Crews no longer reach it.")])
def test_whom_a_record_is_limited_to(new, said):
    assert records({"members": KEPT}, {"members": new} if new else {}) == [said]
    assert records({"members": KEPT}, {"members": KEPT}) == []


def test_records_that_were_all_limited_are_only_with_a_field_on():
    every = {**KEPT, "restricted": None, "roles": None}
    assert records({"members": every}, {"members": KEPT}) == [
        f"Only a record with Locked on is limited to its people, instead of every one: of the others, {OPEN}.",
        "A record is reached by the groups it names in Crews too."]


def test_what_a_record_falls_under():
    shelf = {"access": {"scope": "shelf"}}
    assert records(shelf, {}) == [f"Its records no longer fall under the shelf they name: {OPEN}."]
    assert records(shelf, {"access": {"scope": "bench"}}) == [
        "Its records fall under the bench they name instead of the shelf: who sees each of them changes."]
    assert records(shelf, shelf) == []


def test_what_a_record_belongs_to():
    assert records({"owner": "Shelf"}, {"owner": ["Shelf", "Bench"]}) == [
        "Its records belong to shelf or bench instead of shelf: who sees what they belong to is who sees them."]
    assert records({"owner": "Shelf"}, {}) == [
        "Its records belong to nothing instead of shelf: who sees what they belong to is who sees them."]


def test_the_groups_of_a_view():
    def view(*roles):
        return views.parse(json.dumps({"id": "tools", "title": "Tools", "roles": list(roles),
                                       "widget": [{"title": "Tools", "type": "Tool"}]}))
    assert who_changes.of_view(view("wardens"), view("porters"), groups) == ["It is for porters instead of wardens."]
    assert who_changes.of_view(view("wardens"), view(), groups) == ["It is for everyone instead of wardens."]
    assert who_changes.of_view(view("wardens"), view("wardens"), groups) == []


MEND = {"id": "mend", "title": "Mend a tool", "record": "Tool", "start": {"to": "broken"}, "state": [
    {"id": "broken", "label": "Broken", "work": [{"id": "fix", "title": "Mend it", "kind": "task", "skill": "mending", "due": "2d"}]},
    {"id": "whole", "label": "Whole", "terminal": True}], "edge": [{"id": "fixed", "from": "broken", "to": "whole"}]}


@pytest.mark.parametrize("keys, said, back", [
    ({"reassign_by": ["porters"]}, "'Mend it' is given to someone else by porters instead of the group told when it is late.",
     "'Mend it' is given to someone else by the group told when it is late instead of porters."),
    ({"escalate_to": "wardens"}, "When 'Mend it' is late, it is told to wardens instead of no group: who is told may give it to someone else.",
     "When 'Mend it' is late, it is told to no group instead of wardens: who is told may give it to someone else."),
    ({"people_role": "porters"}, "When an agent does not finish 'Mend it', it goes to porters instead of the groups that take it.",
     "When an agent does not finish 'Mend it', it goes to the groups that take it instead of porters."),
    ({"cancel_by": ["porters"]}, "Once their work is taken up, only porters may cancel a run, not whoever started it.",
     "Whoever started a run may cancel it until its end: it is no longer kept to porters.")])
def test_the_groups_a_workflow_names(keys, said, back):
    doc = copy.deepcopy(MEND)
    (doc if "cancel_by" in keys else doc["state"][0]["work"][0]).update(keys)
    plain, named = (workflows.parse(json.dumps(d)) for d in (MEND, doc))
    for old, new, words in ((plain, named, [said]), (named, plain, [back]), (named, named, [])):
        assert who_changes.of_workflow(old, new, groups, lambda wf: {}) == words


def test_the_groups_of_a_way_out():
    one, two = (workflows.parse(json.dumps({**MEND, "title": t})) for t in ("One", "Two"))
    ways = {"One": {"fixed": ("from Broken: Mended", ["porters"])},
            "Two": {"fixed": ("from Broken: Mended", ["wardens"]), "scrapped": ("from Broken: Scrap it", ["wardens"])}}
    assert who_changes.of_workflow(one, two, groups, lambda wf: ways[wf.title]) == [
        "The way out from Broken: Mended is taken by wardens instead of porters.",
        "There is a new way out, from Broken: Scrap it: it is taken by wardens."]
    assert who_changes.of_workflow(one, one, groups, lambda wf: ways[wf.title]) == []


def test_whoever_approves_a_workflow_reads_it(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, lambda doc: None)
    now = json.loads(hub.workflow("yard-job")[1]["source"])
    more = {**copy.deepcopy(now), "cancel_by": ["shipwright"]}
    more["edge"].append({"id": "give-up", "label": "Give up", "from": "working", "to": "dropped"})
    one, two = (workflows.parse(json.dumps(d), hub) for d in (now, more))
    notes = hub.agent_impact_of(one, two)
    assert "Once their work is taken up, only Shipwright may cancel a run, not whoever started it." in notes
    assert ("There is a new way out, from Being worked on: Give up: it is taken by Yard lead, Shipwright, Dock office or Online desk."
            in notes)
    assert not any("way out" in n or "cancel" in n for n in hub.agent_impact_of(one, one))


def test_whoever_approves_a_type_and_a_view_reads_it(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, lambda doc: None)
    job = json.loads(hub.record_type("Job").source)
    apart = copy.deepcopy(job)
    next(f for f in apart["field"] if f["name"] == "what")["scheme"] = "berths"
    old, new = hub.record_type("Job"), hub._def_parse("type", json.dumps(apart))
    assert any("to the berths scheme from that of its record" in n for n in hub.impact_of("type", "Job", old, new))
    assert any("no scheme of its own any more" in n for n in hub.impact_of("type", "Job", new, old))
    lent = copy.deepcopy(job)
    lent["field"] += [{"name": "tool", "label": "Tool"}, {"name": "till", "label": "Till", "scheme": "berths"}]
    notes = hub.impact_of("type", "Job", old, hub._def_parse("type", json.dumps(lent)))
    assert "New field Tool." in notes and "New field Till, in the berths scheme." in notes
    kept = copy.deepcopy(job)
    kept["field"].append({"name": "crew", "label": "Crew", "type": "member", "list": True})
    open_, limited = (hub._def_parse("type", json.dumps({**kept, **m})) for m in ({}, {"members": {"field": "crew"}}))
    assert any("Crew no longer says who sees a record: each stays limited" in n for n in hub.impact_of("type", "Job", limited, open_))
    view = {"id": "jobs", "title": "Jobs", "widget": [{"title": "Jobs", "type": "Job"}]}
    one, two = (hub._def_parse("view", json.dumps({**view, "roles": r})) for r in (["yard-lead"], ["dock-office"]))
    assert "It is for Dock office instead of Yard lead." in hub.impact_of("view", "jobs", one, two)
