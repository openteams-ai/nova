"""A module's action in two files stands where an organization's own may (#770): what a step is shown, a skill's check, the start's check,
a list on a screen, and what agents are given of a file, by the same rules. The organization is tests/test_module_kept.py's, with the module
pump beside it."""
import html
import json

import pytest

from conftest import M, remove_module, say_access
from nova import agent_reads, context_actions, list_actions, module_says, remarks, replaced
from nova import pack as packmod
from nova.hub import Invalid
from nova.web.server import App
from test_module_actions import CODE, FLOW, HELLO, write
from test_module_kept import AUTOMATION, _organization, _pump, _put_in, mods  # noqa: F401 - mods is a fixture

SHOW = {"id": "pump.show", "title": "What the pump is called", "record": "Pump", "reads": ["name"]}
SHOWS = "def run(input, nova):\n    return {'sections': [{'title': 'Name', 'text': input['record']['fields']['name']}]}\n"
LIST = {"id": "pump.list", "title": "Pumps by name", "record": "Pump", "gives": "list", "asks": {"Pump": ["name"]},
        "output": [{"name": "what", "type": "string", "label": "What"}]}
LISTS = "def run(input, nova):\n    return {'rows': [{'what': r['fields']['name']} for r in nova.records.find('Pump', sort='name')]}\n"
OK = "def run(input):\n    return {'ok': True}\n"
NO = "def run(input):\n    return {'ok': False, 'message': 'not today'}\n"
START = {"id": "pump.may", "title": "May a pump be greeted", "record": "Pump"}


def flow(**work):
    work = {"id": "look", "title": "Look", "kind": "task", "persons_only": True, "context": ["action:pump.show"],
            "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}], **work}
    return {"id": "pump-greet", "title": "Greet a pump", "record": "Pump", "trigger": {"start_check": "pump.may"}, "start": {"to": "looking"},
            "state": [{"id": "looking", "label": "Looking", "work": [work]}, {"id": "done", "label": "Done", "terminal": True}],
            "edge": [{"id": "finish", "from": "looking", "to": "done"}]}


def add(d, doc, code):
    (d / "actions" / f"{doc['id'].partition('.')[2]}.json").write_text(remarks.dumps(doc))
    (d / "actions" / f"{doc['id'].partition('.')[2]}.py").write_text(code)


def brought(mods, version="2", show=SHOW, start=OK):  # noqa: F811
    d = write(_pump(mods, version), flow=flow())
    add(d, show, SHOWS)
    add(d, START, start)
    add(d, LIST, LISTS)
    return d


@pytest.fixture
def hub(tmp_path, mods):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    brought(mods)
    _put_in(hub, "pump")
    say_access(hub, "pump-data", {"view": ["everyone"]}, by="lee", approver="kai")
    return hub


def test_a_step_is_shown_what_a_modules_action_works_out_and_its_start_is_checked(hub, mods):  # noqa: F811
    rec = hub.create_record(AUTOMATION, "Pump", {"name": "Bilge"})
    run = hub.engine.run(hub.engine.start(AUTOMATION, "pump-greet", record=f"Pump/{rec['id']}", via_automation=True)["id"])
    wf = hub.workflow_of(run)[0]
    item = hub.db.items.find_one({"run_id": run["id"], "step_id": "look"})
    view = hub.engine._step_view(M(hub, "lee"), hub.engine._item_row(item), run, wf, wf.step("look"))
    assert view["context"]["action:pump.show"]["sections"] == [{"title": "Name", "text": "Bilge"}]
    assert "action:pump.show" in [x["value"] for x in context_actions.offered(hub)]
    assert any("is shown what the action “What the pump is called” works out" in x for x in context_actions.said_to_approver(hub, wf))
    brought(mods, "3", start=NO)
    _put_in(hub, "pump")
    with pytest.raises(Invalid, match="its check “May a pump be greeted” does not let it"):
        hub.engine.start(AUTOMATION, "pump-greet", record=f"Pump/{rec['id']}", via_automation=True)


@pytest.mark.parametrize("over, words", [
    ({"writes": {"set": ["name"]}}, "declares writes"),
    ({"params": [{"name": "who", "type": "string", "required": True}]}, "which nothing gives it")])
def test_a_module_whose_step_names_one_that_does_more_than_answer_is_not_put_in(tmp_path, mods, over, words):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    brought(mods, show={**SHOW, **over})
    with pytest.raises(Invalid) as e:
        _put_in(hub, "pump")
    assert words in " ".join(e.value.problems)


def test_a_list_of_the_modules_is_offered_and_given(hub):
    assert [x["id"] for x in list_actions.offered(hub, None)] == ["pump.list"]
    hub.create_record(AUTOMATION, "Pump", {"name": "Bilge"})
    assert list_actions.worked_out(hub, M(hub, "lee"), "pump.list")["rows"] == [{"cells": ["Bilge"], "tone": None}]


def test_whoever_installs_reads_what_each_may_read_and_for_whom(mods):  # noqa: F811
    said = "\n".join(module_says.code_says(packmod.load_module(str(brought(mods)))))
    assert "What the pump is called (pump.show): works on Pump and reads its name; writes nothing" in said
    assert "shows the step “Look” of the workflow pump-greet, read as whoever does the step may" in said
    assert "may refuse the start of the workflow pump-greet" in said and "may ask for Pump records: name" in said


def test_the_organizations_version_stands_in_where_the_module_shows_a_step(hub):
    ours = {**SHOW, "code": SHOWS.replace("'Name'", "'Ours'")}
    v = hub.propose_action(M(hub, "lee"), json.dumps(ours))["version"]
    hub.approve_action(M(hub, "kai"), "pump.show", v)
    assert context_actions.in_force(hub, "pump.show")[1] == v
    with pytest.raises(Invalid) as e:   # one that could not show the step is refused, as for an own one
        hub.propose_action(M(hub, "lee"), json.dumps({**ours, "writes": {"set": ["name"]}}))
    assert "declares writes" in " ".join(e.value.problems)


def test_once_its_module_is_gone_a_definition_that_names_it_says_so(hub):
    assert context_actions.in_force(hub, "pump.show")
    remove_module(hub, M(hub, "lee"), "pump")
    assert context_actions.in_force(hub, "pump.show") is None
    assert "there is no action 'pump.list'" in " ".join(list_actions.problems(hub, "pump.list", None))


# ------------------------------------------------------------------------------------------------ what agents are given of a file
def test_a_cell_one_rule_rewords_stays_so_beside_a_rule_that_gives_the_files_own_words():
    part = agent_reads.Part([{"Budget": {1: {1: "kept back"}, 2: {}}}, {"Budget": {1: {1: "wage"}}}])
    assert part.rows("Budget", [(1, ["wage", "x"]), (2, ["rent", "y"])])[0] == [(1, ["kept back", "x"])]


# a module's rule for a file, and the organization's own for the same one: both hold
RULE = {"id": "pump.rule", "title": "The maker's rule", "record": "Pump", "reads": ["name"], "agent_reads": "book"}
ALL = "def run(input):\n    return {'sheets': None}\n"


def booked(mods, version, rule=True):  # noqa: F811
    d = brought(mods, version)
    kind = d / "types" / "Pump.json"
    doc = json.loads(kind.read_text())
    doc["field"].append({"name": "book", "label": "Book", "type": "attachment"})
    kind.write_text(json.dumps(doc))
    if rule:
        add(d, RULE, ALL)
    return d


def test_a_modules_rule_for_a_file_and_the_organizations_own_both_hold(tmp_path, mods):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    booked(mods, "2", rule=False)
    _put_in(hub, "pump")
    mine = {**RULE, "id": "mine", "title": "Ours", "code": ALL}
    v = hub.propose_action(M(hub, "lee"), json.dumps(mine))["version"]
    hub.approve_action(M(hub, "kai"), "mine", v)
    with pytest.raises(Invalid) as e:   # two of the organization's own for one file: still one too many
        hub.check_action(json.dumps({**mine, "id": "mine-too"}))
    assert "already stands for" in " ".join(e.value.problems)
    booked(mods, "3")
    _put_in(hub, "pump")   # the module's comes with an upgrade, beside it
    assert [r[0] for r in agent_reads.own_rules(hub)] == ["mine", "pump.rule"]
    assert "another rule for that file" in agent_reads.whole_again(hub, "mine")
    [said] = agent_reads.removal_words(hub, "pump")
    assert said.startswith("agents get Book of pumps whole again")
    with pytest.raises(Invalid) as e:   # the organization's version of the module's stands for the file as it does
        hub.check_action(json.dumps({**{k: v for k, v in RULE.items() if k != "agent_reads"}, "code": ALL}))
    assert "until yours does, agents get that file whole" in " ".join(e.value.problems)
    version = hub.propose_action(M(hub, "lee"), json.dumps({**RULE, "code": ALL.replace("None", "{}")}))["version"]
    a, row = hub.action("pump.rule", version)
    assert "in place of what the module pump keeps from agents" in hub._signs("action", row, a, "")[0]


def test_a_version_of_yours_made_before_the_module_stood_for_a_file_no_longer_follows(tmp_path, mods):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    plain = {k: v for k, v in RULE.items() if k != "agent_reads"}
    add(booked(mods, "2", rule=False), plain, ALL)
    _put_in(hub, "pump")
    v = hub.propose_action(M(hub, "lee"), json.dumps({**plain, "code": ALL.replace("None", "{}")}))["version"]
    hub.approve_action(M(hub, "kai"), "pump.rule", v)
    booked(mods, "3")
    code, _, body = App(hub, dev=True).handle("GET", "/modules/pump", {"cookie": "nova_as=kai", "sec-fetch-site": "same-origin"}, b"")
    page = html.unescape(body.decode() if isinstance(body, bytes) else body)
    assert code == 200 and "stands for the file Book where agents are concerned: until yours does, agents get that file whole" in page
    assert "What its actions may read and write, and for whom" in page and "The maker's rule (pump.rule): works on Pump" in page
    _put_in(hub, "pump")   # yours stays in force, and is still said to differ
    assert hub.action("pump.rule")[1]["version"] == v and agent_reads.own_rules(hub) == []
    [(aid, differs, _)] = replaced.drift(hub, M(hub, "lee"), next(m for m in hub.pack.modules if m.id == "pump"),
                                         hub.pack.action_params, hub.pack.action_outputs)
    assert aid == "pump.rule" and "agents get that file whole" in " ".join(differs)


SKILL = """---
id: pump-look
title: Look at a pump
check: {check}
output: ok
output.ok.type: string
---

Look.
"""


@pytest.mark.parametrize("check, words", [("pump.may", ""), ("pump.show", "cannot be a check"), ("pump.list", "cannot be a check")])
def test_a_modules_skill_names_only_a_check_that_can_be_one(tmp_path, mods, check, words):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    d = brought(mods)
    (d / "skills").mkdir(exist_ok=True)
    (d / "skills" / "pump-look.md").write_text(SKILL.format(check=check))
    if not words:
        _put_in(hub, "pump")
        assert hub.skill("pump-look").check == check
        return
    with pytest.raises(Invalid) as e:
        _put_in(hub, "pump")
    assert words in " ".join(e.value.problems)


def test_a_modules_screen_lists_what_its_action_gives(tmp_path, mods):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    d = brought(mods)
    (d / "screens").mkdir(exist_ok=True)
    (d / "screens" / "pump-view.json").write_text(json.dumps({"id": "pump-view", "title": "A pump", "for": "Pump", "as": ["view"],
                                                              "shows": True,
                                                              "tab": [{"label": "Pump", "fields": ["name", {"widget": "list", "action": "pump.list"}]}]}))
    kind = d / "types" / "Pump.json"   # the type's own page: asked as the types go in, before the actions do
    kind.write_text(json.dumps({**json.loads(kind.read_text()), "screens": {"view": "pump-view"}}))
    _put_in(hub, "pump")
    assert hub.check_screen(hub.screen("pump-view")) == []
