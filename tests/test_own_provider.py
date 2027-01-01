"""An organization's own version of what a module's data provider gives a step (#769, ``nova/provided.py``). The organization and the
module are test_own_version.py's: pump, whose provider ``pump-facts`` a person's task is given."""
import copy

import pytest

from conftest import M, remove_module, set_access
from nova import context_actions, provided, remarks, visibility
from nova.hub import Invalid, ProviderMissing
from nova.web.server import App
from test_module_actions import AUTOMATION, hub  # noqa: F401 - hub is a fixture
from test_module_kept import _organization, _pump, _put_in, mods  # noqa: F401 - mods is a fixture
from test_own_version import get, newer

CODE = """
def facts(engine, run, step, member):
    return {{"said": "theirs"}}


PROVIDERS = {{"{mid}-facts": facts}}
PROVIDER_GIVES = {{"{mid}-facts": {{"of": ["Pump"], "asks": False, "gives": "the name of the pump", "beyond": ["the maintenance book"]}}}}
GUARDS = {{"pump-look": lambda values, ctx: [] if ctx["context"]["provider:{mid}-facts"]["said"] == "theirs" else ["not shown theirs"]}}
"""

FLOW = {"id": "pump-greet", "title": "Greet a pump", "record": "Pump", "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open", "work": [{"id": "look", "title": "Look", "kind": "task", "skill": "pump-look",
                                                            "context": ["provider:pump-facts"], "fields": [{"name": "seen"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "on", "label": "On", "from": "open", "to": "done"}]}

OURS = {"id": "provider.pump-facts", "title": "Our facts", "record": "Pump", "reads": ["name"], "provider_gives": "the pump's name and no more",
        "code": ["def run(input):", '    return {"sections": [{"title": "Ours", "text": (input["record"] or {}).get("name", "closed to you")}]}']}


def organization(tmp_path, mods, code=CODE, flow=FLOW):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    d = _pump(mods, "2")
    (d / "pack.py").write_text(code.format(mid="pump"))
    (d / "skills").mkdir(exist_ok=True)
    (d / "skills" / "pump-look.json").write_text(remarks.dumps({"id": "pump-look", "title": "Look at a pump", "instructions": "Look."}))
    (d / "workflows").mkdir(exist_ok=True)
    (d / "workflows" / f"{flow['id']}.json").write_text(remarks.dumps(flow))
    _put_in(hub, "pump")
    set_access(hub, "pump-greet", exits={"on": ["kit-lead"]}, by="lee", approved_by="kai")
    return hub


def propose(hub, **over) -> int:
    return hub.propose_action(M(hub, "lee"), remarks.dumps({**OURS, **over}))["version"]


def approve(hub, version):
    hub.approve_action(M(hub, "kai"), "provider.pump-facts", version)


def run_of(hub):
    pump = hub.create_record(AUTOMATION, "Pump", {"name": "P-1"})
    run = hub.engine.start(AUTOMATION, "pump-greet", record=f"Pump/{pump['id']}", via_automation=True)
    return run, hub.db.items.find_one({"run_id": run["id"], "status": "open"})


def given(hub, item, who="lee") -> dict:
    hub.engine.claim(M(hub, who), item["id"]) if not hub.db.items.get(item["id"]).get("claimed_by") else None
    return hub.engine.context(M(hub, who), item["id"])["context"]


def shown(hub, item) -> str:
    data = given(hub, item)
    return data["action:provider.pump-facts"]["sections"][0]["text"] if "action:provider.pump-facts" in data else data["provider:pump-facts"]["said"]


def test_it_stands_in_for_a_run_that_starts_after_and_the_one_under_way_keeps_what_it_began_with(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    _, before = run_of(hub)
    approve(hub, propose(hub))
    _, during = run_of(hub)
    # (lee takes the task and may not open pumps: the module's gives its words all the same, theirs reads as lee)
    assert shown(hub, before) == "theirs" and shown(hub, during) == "closed to you"
    assert "provider:pump-facts" not in given(hub, during)
    hub.retire(M(hub, "lee"), "action", "provider.pump-facts", "back to the default")
    hub.approve_retirement(M(hub, "kai"), "action", "provider.pump-facts")
    _, after = run_of(hub)
    assert shown(hub, during) == "closed to you" and shown(hub, after) == "theirs"


def test_the_module_s_check_of_the_answer_is_still_given_the_module_s(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    approve(hub, propose(hub))
    _, item = run_of(hub)
    given(hub, item)
    assert hub.engine.complete(M(hub, "lee"), item["id"], {"seen": "yes"})


@pytest.mark.parametrize("over, said", [
    ({"provider_gives": ""}, "provider_gives: say in one line"),
    ({"asks": {"Person": ["name"]}, "code": ["def run(input, nova):", '    return {"sections": []}']}, "the module’s is declared to give of Pump only"),
    ({"organization": ["profile.name"]}, "organization: a version of a provider is given none"),
    ({"writes": {"comment": True}, "params": [{"name": "by", "type": "member"}]}, "it cannot show a step"),
    ({"output": [{"name": "said"}]}, "leave output out"),
    ({"record": "Person"}, "record: the module’s is declared to give of Pump only")])
def test_a_version_that_would_give_more_or_cannot_show_a_step_is_refused(tmp_path, mods, over, said):  # noqa: F811
    hub = organization(tmp_path, mods)
    with pytest.raises(Invalid) as refused:
        propose(hub, **over)
    assert said in " ".join(refused.value.problems)


def test_where_the_module_s_holds_words_from_outside_so_does_yours(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods, code=CODE + 'OUTSIDE = {{"{mid}-facts": "what a supplier wrote"}}\n')
    with pytest.raises(Invalid) as refused:
        propose(hub)
    assert 'yours says "outside" too' in " ".join(refused.value.problems)


def test_an_upgrade_that_declares_less_stops_the_version_from_being_worked_out(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    approve(hub, propose(hub))
    _, item = run_of(hub)
    newer(hub, mods, "3", CODE.replace('"of": ["Pump"]', '"of": ["Person"]'), FLOW)
    _put_in(hub, "pump")
    assert "could not be worked out" in given(hub, item)["action:provider.pump-facts"]["not_shown"]


def test_a_step_that_takes_a_part_of_it_has_no_version(tmp_path, mods):  # noqa: F811
    flow = copy.deepcopy(FLOW)
    flow["state"][0]["work"][0]["warn"] = "pump-facts"
    hub = organization(tmp_path, mods, flow=flow)
    with pytest.raises(Invalid) as refused:
        propose(hub)
    assert "go back to the module’s first" in " ".join(refused.value.problems)
    page = get(hub, "/actions/provider.pump-facts", "lee")
    assert "warns whoever does a step with it" in page and "Make your own version" not in page


def test_no_step_runs_it_and_no_step_names_it_by_hand(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    approve(hub, propose(hub))
    for change, said in (({"context": ["action:provider.pump-facts"]}, "an action that shows a step is named"),):
        flow = copy.deepcopy(FLOW)
        flow["state"][0]["work"][0].update(change)
        with pytest.raises(Exception) as refused:
            hub.check_workflow(remarks.dumps(flow))
        assert said in " ".join(refused.value.problems)
    flow = copy.deepcopy(FLOW)
    flow["edge"][0]["do"] = [{"id": "go", "title": "Run it", "action": "provider.pump-facts"}]
    with pytest.raises(Exception) as refused:
        hub.check_workflow(remarks.dumps(flow))
    assert "no step runs it" in " ".join(getattr(refused.value, "problems", [str(refused.value)]))


def test_its_page_says_what_it_gives_what_it_cannot_reach_and_the_approver_reads_both(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    page = get(hub, "/actions/provider.pump-facts", "lee")
    assert "the name of the pump" in page and "the maintenance book" in page and "Make your own version" in page
    editor = get(hub, "/actions/provider.pump-facts/edit", "lee")
    assert 'name="provider_gives"' in editor and "the maintenance book" in editor
    assert "pump facts" in get(hub, "/records/ActionDefinition", "lee")
    version = propose(hub)
    card = get(hub, "/actions/provider.pump-facts", "kai")
    for line in ("The module’s is given as: the name of the pump.", "Yours says it gives: the pump's name and no more",
                 "Yours may give any field it lists of pumps, to whoever does the step and may open it.",
                 "The module’s may give what whoever does the step may not open; yours won’t.",
                 "What it gives goes to the agent that does “Look” of “Greet a pump”."):
        assert line in card, line
    approve(hub, version)


def test_where_the_module_does_not_say_what_it_gives_there_is_no_version(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods, code="\n".join(x for x in CODE.split("\n") if not x.startswith("PROVIDER_GIVES")))
    with pytest.raises(Invalid) as refused:
        propose(hub)
    assert "does not say what this gives a step" in " ".join(refused.value.problems)


def test_a_version_goes_with_a_module_removed_and_comes_back_when_it_is_installed_again(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    approve(hub, propose(hub))
    remove_module(hub, M(hub, "lee"), "pump")
    assert [v["status"] for v in hub.action_versions("provider.pump-facts")] == ["retired"]
    _put_in(hub, "pump")
    assert hub.action("provider.pump-facts")[1]["module"] == ""


def test_the_upgrade_s_review_shows_the_three_texts_and_says_where_yours_would_give_more(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    approve(hub, propose(hub))
    newer(hub, mods, "3", CODE.replace('"theirs"}}', '"theirs, newer"}}').replace('"of": ["Pump"]', '"of": ["Person"]'), FLOW)
    page = get(hub, "/modules/pump", "kai")
    before, now, mine = (page.split(f"<h4>{title}</h4>")[1].split("</pre>")[0] for title in ("The module’s before", "The module’s now", "Yours"))
    assert '"theirs"}' in before and '"theirs, newer"}' in now and "closed to you" in mine
    assert "# gives: the pump's name and no more" in mine
    assert "Your version of provider.pump-facts no longer fits" in page and "declared to give of Person only" in page


def test_what_a_step_answers_is_read_as_closely_as_any_approved_version_could_give(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods, code=CODE.replace('"of": ["Pump"]', '"of": ["Pump", "Person"]'))
    step = next(w["workflow"] for w in hub.workflows() if w["workflow"].id == "pump-greet").steps[0]
    assert context_actions.classes(hub, step, "Pump") == set()
    approve(hub, propose(hub, asks={"Person": ["name"]}, code=["def run(input, nova):", '    return {"sections": []}']))
    hub.retire(M(hub, "lee"), "action", "provider.pump-facts", "back to the default")
    hub.approve_retirement(M(hub, "kai"), "action", "provider.pump-facts")
    assert context_actions.classes(hub, step, "Pump") == {hub.record_type("Person").scheme}


def test_a_version_never_reads_as_the_workflow_even_on_a_step_that_says_to(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = organization(tmp_path, mods)
    version = propose(hub)
    approve(hub, version)
    run, item = run_of(hub)
    step = next(w["workflow"] for w in hub.workflows() if w["workflow"].id == "pump-greet").steps[0]
    agent = {"id": "some-agent", "name": "Some agent", "kind": "agent"}
    asked = []

    def worked_out(engine, a, version, ref, member, *args, **kwargs):
        asked.append(member["id"])
        raise RuntimeError

    monkeypatch.setattr(context_actions, "as_workflow", lambda step: True)
    monkeypatch.setattr(context_actions, "worked_out", worked_out)
    with pytest.raises(ProviderMissing):
        context_actions.shown(hub.engine, run, step, agent, "action:provider.pump-facts", {"status": "claimed", "claimed_by": agent["id"]}, version)
    assert asked == ["some-agent"]


def test_a_version_that_says_outside_is_judged_as_words_from_outside_given_to_that_step(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    with pytest.raises(Invalid) as refused:
        propose(hub, outside="what a supplier wrote")
    assert "an agent that reads outside words" in " ".join(refused.value.problems)


def test_what_the_step_answers_counts_as_holding_what_a_version_asks_for(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods, code=CODE.replace('"of": ["Pump"]', '"of": ["Pump", "Person"]'))
    wf = lambda: next(w["workflow"] for w in hub.workflows() if w["workflow"].id == "pump-greet")   # noqa: E731
    before = visibility.step_given(hub, wf())
    approve(hub, propose(hub, asks={"Person": ["name"]}, code=["def run(input, nova):", '    return {"sections": []}']))
    assert visibility.step_given(hub, wf()) != before


def test_a_version_that_reads_words_from_outside_says_so_even_where_the_module_s_holds_none(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = organization(tmp_path, mods)
    version = propose(hub)
    monkeypatch.setattr(context_actions, "outside_fields", lambda hub: {"Pump": {"name": "what a supplier sends"}})
    for refused_to in (lambda: approve(hub, version), lambda: propose(hub)):
        with pytest.raises(Invalid) as refused:
            refused_to()
        assert 'reads name of Pump, which holds words from outside the organization (written by what a supplier sends)' in " ".join(refused.value.problems)


def test_a_version_named_by_hand_is_not_worked_out(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    approve(hub, propose(hub))
    run, _ = run_of(hub)
    step = next(w["workflow"] for w in hub.workflows() if w["workflow"].id == "pump-greet").steps[0]
    got = context_actions.shown(hub.engine, run, step, M(hub, "lee"), "action:provider.pump-facts")
    assert got["sections"] == [] and "could not be worked out" in got["not_shown"]


def test_outside_words_are_counted_while_the_version_is_in_force_or_a_run_holds_it(tmp_path, mods):  # noqa: F811
    flow = copy.deepcopy(FLOW)
    flow["state"][0]["work"][0]["persons_only"] = True   # (no agent does it, so the words need no person's decision after them)
    hub = organization(tmp_path, mods, flow=flow)
    wf = lambda: next(w["workflow"] for w in hub.workflows() if w["workflow"].id == "pump-greet")   # noqa: E731
    approve(hub, propose(hub, outside="what a supplier wrote"))
    _, item = run_of(hub)
    hub.retire(M(hub, "lee"), "action", "provider.pump-facts", "back to the default")
    hub.approve_retirement(M(hub, "kai"), "action", "provider.pump-facts")
    assert hub.steps_reading_fetched(wf()) == ("look",)
    given(hub, item)
    hub.engine.complete(M(hub, "lee"), item["id"], {"seen": "yes"})
    assert hub.steps_reading_fetched(wf()) == ()


@pytest.mark.parametrize("shut", [False, True])
def test_the_approver_reads_no_name_of_a_workflow_they_may_not_open(tmp_path, mods, monkeypatch, shut):  # noqa: F811
    hub = organization(tmp_path, mods)
    version = hub.check_action(remarks.dumps(OURS))
    if shut:
        monkeypatch.setattr(hub, "definition_shut", lambda actor, kind, did: True)
    said = " ".join(provided.said_to_approver(hub, M(hub, "kai"), version, "pump-facts"))
    assert ("Greet a pump" in said) is not shut
    assert ("1 step of workflows you may not open" in said) is shut


def test_the_editor_of_a_version_asks_nothing_it_would_be_refused_for(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods)
    editor = get(hub, "/actions/provider.pump-facts/edit", "lee")
    for name in ("set", "organization", "create", "comment", "notice", "comments", "tell_groups", "tell_people", "move", "params",
                 "settings", "change", "fetches", "groups", "asks_agents", "asks_shown", "goes_on", "gives"):
        assert f'name="{name}"' not in editor, name
    for name in ("provider_gives", "reads", "outside", "within", "code", "note"):
        assert f'name="{name}"' in editor, name


@pytest.mark.parametrize("looks", [False, True])
def test_a_type_the_module_only_looks_at_may_be_read_and_the_approver_is_told(tmp_path, mods, looks):  # noqa: F811
    code = CODE.replace('"of": ["Pump"]', '"of": ["Pump"], "reads": ["Person"]') if looks else CODE
    hub = organization(tmp_path, mods, code=code)
    over = {"asks": {"Person": ["name"]}, "code": ["def run(input, nova):", '    return {"sections": []}']}
    if not looks:
        with pytest.raises(Invalid):
            propose(hub, **over)
        return
    page = get(hub, "/actions/provider.pump-facts", "lee")
    assert "reads records of pumps and people only" in page and "only looks at people" in page
    version = propose(hub, **over)
    card = get(hub, "/actions/provider.pump-facts", "kai")
    assert "The module’s only looks at people to work out what it gives; yours may give any field it lists of them." in card
    approve(hub, version)
    _, item = run_of(hub)
    newer(hub, mods, "3", code.replace('"reads": ["Person"]', '"reads": []'), FLOW)
    _put_in(hub, "pump")
    assert "could not be worked out" in given(hub, item)["action:provider.pump-facts"]["not_shown"]


def test_a_version_that_reads_only_what_the_module_gives_of_says_nothing_of_the_others(tmp_path, mods):  # noqa: F811
    hub = organization(tmp_path, mods, code=CODE.replace('"of": ["Pump"]', '"of": ["Pump"], "reads": ["Person"]'))
    propose(hub)
    assert "only looks at people to work out what it gives; yours" not in get(hub, "/actions/provider.pump-facts", "kai")
