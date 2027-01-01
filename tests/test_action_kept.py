"""What an action's text says is read once a text, and each action of a workflow is asked about once when Nova asks which steps read words
from outside (``Hub.action``, ``Hub.steps_reading_fetched``). Which words are from outside decides what an agent with internet access may be
given (``web_access.checked``), so every change of what is in force is seen at once: by this process and by another on the same database."""
import json

import pytest

from conftest import M, workshop_overlay
from nova import actions, web_access
from nova.hub import Hub, Invalid
from nova.store import Store
from test_action_fetches import fetching, flow, place
from test_module_actions import HELLO, write
from test_module_kept import _organization, _pump, _put_in, mods  # noqa: F401 - mods is a fixture
from test_own_actions import approved, in_force
from test_reach_core import _world

PLAIN = "def run(input):\n    return {}\n"
ASKS = "def run(input, nova):\n    return {}\n"   # a module's action that fetches is given ``nova``
ELSEWHERE = "https://www.example.org"


def fetches():
    return fetching([place(ELSEWHERE)])


def fetches_not():
    return fetching([], code=PLAIN)


@pytest.fixture
def answers(monkeypatch):
    """No answer of another test is kept for this one."""
    monkeypatch.setattr(web_access, "_CHECKED", {})


def steps_read(wf, *a) -> list[str]:
    """In place of ``work_problems``: ``checked()`` then answers which steps read words from outside, so kept answers are told apart by that."""
    return [s.id for s in wf.steps if s.reads_fetched]


def says(hub, wf) -> list[str]:
    """The steps of ``wf`` that read words from outside, as a unit of work begun now finds them."""
    hub.sync_modules()
    got = [s.id for s in wf.steps if s.reads_fetched]
    with pytest.MonkeyPatch.context() as patch:   # only here: an approval asks the real check
        patch.setattr(web_access, "work_problems", steps_read)
        assert list(hub.steps_reading_fetched(wf)) == got and web_access.checked(hub, wf) == got
    return got


@pytest.fixture
def two(hub, answers):
    """The hub, another on the same database, and a workflow whose step ``read`` is shown what the action ``look`` answered."""
    _world(hub)
    other = Hub(None, pack=workshop_overlay(), database=Store(hub.db.uri, hub.db.name))
    wf, theirs = (h._parsed_workflow(flow("collect")) for h in (hub, other))
    return hub, other, wf, theirs


def test_a_new_version_that_starts_or_stops_fetching_is_seen_at_once_here_and_elsewhere(two):
    hub, other, wf, theirs = two
    approved(hub, fetches_not())
    assert says(hub, wf) == says(other, theirs) == []
    approved(hub, fetches())
    assert says(hub, wf) == says(other, theirs) == ["read"]
    approved(hub, fetches_not())
    assert says(hub, wf) == says(other, theirs) == []


def test_a_proposed_version_changes_nothing(two):
    hub, other, wf, theirs = two
    approved(hub, fetches_not())
    assert says(hub, wf) == says(other, theirs) == []
    hub.propose_action(M(hub, "jo"), fetches())
    assert says(hub, wf) == says(other, theirs) == [] and not hub.action("look")[0].fetches


def test_a_retired_action_is_seen_at_once_here_and_elsewhere(two):
    hub, other, wf, theirs = two
    approved(hub, fetches())
    assert says(hub, wf) == says(other, theirs) == ["read"]
    hub.retire(M(hub, "rana"), "action", "look", "not needed")
    assert says(hub, wf) == ["read"]   # proposed only
    hub.approve_retirement(M(hub, "amara"), "action", "look")
    assert says(hub, wf) == says(other, theirs) == []


def test_a_version_that_is_not_approved_after_all_leaves_nothing_of_itself(two, monkeypatch):
    """The approval is rolled back after the version was already in force inside its transaction, where it was read."""
    hub, other, wf, theirs = two
    approved(hub, fetches_not())
    assert says(hub, wf) == []
    seen = []

    def broken(kind, did, by_workflow=False):
        if not hub.db.in_transaction():
            return []
        seen.append((list(hub.steps_reading_fetched(wf)), bool(hub.action("look")[0].fetches)))
        said = "a workflow would break"
        return [(wf, said)] if by_workflow else [said]
    monkeypatch.setattr(hub, "_workflows_broken_by", broken)
    with pytest.raises(Invalid, match="would break"):
        approved(hub, fetches())
    assert seen == [(["read"], True)]
    assert says(hub, wf) == says(other, theirs) == [] and not hub.action("look")[0].fetches


def test_a_new_version_of_a_workflow_that_adds_the_reading_step_is_seen(hub, answers):
    _world(hub)
    approved(hub, fetches())
    plain = json.loads(flow("collect"))
    del plain["state"][0]["work"][0]["context"]
    in_force(hub, json.dumps(plain))
    assert says(hub, hub.workflow("collect")[0]) == []
    in_force(hub, flow("collect"))
    assert says(hub, hub.workflow("collect")[0]) == ["read"]


def test_a_module_that_comes_changes_or_goes_is_seen_here_and_elsewhere(tmp_path, mods, answers):  # noqa: F811
    state, hub = _organization(tmp_path, mods)
    step = {"id": "collect", "title": "Collect", "record": "Pump", "start": {"to": "looking", "do": [
        {"id": "look", "title": "Look", "action": "pump.hello"}]},
        "state": [{"id": "looking", "label": "Looking", "work": [{"id": "read", "title": "Read", "kind": "task", "context": ["look"], "fields": [{"name": "found", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}], "edge": [{"id": "ok", "from": "looking", "to": "done", "label": "Go on"}]}
    other = Hub(state)
    wf, theirs = (h._parsed_workflow(json.dumps(step)) for h in (hub, other))
    assert says(hub, wf) == says(other, theirs) == []
    write(_pump(mods, "2"), {**HELLO, "fetches": [place(ELSEWHERE, "/topics")]}, code=ASKS, flow=None)
    _put_in(hub, "pump")
    assert says(hub, wf) == says(other, theirs) == ["read"]
    hub.uninstall_module(M(hub, "lee"), "pump", "not used")
    hub.approve_module_removal(M(hub, "kai"), "pump")
    assert says(hub, wf) == says(other, theirs) == []


def test_each_text_is_read_once_and_each_action_asked_about_once_however_many_steps_name_it(hub, answers, monkeypatch):
    monkeypatch.setattr(web_access, "work_problems", steps_read)
    _world(hub)
    approved(hub, fetches())
    many = json.loads(flow("collect"))
    look = many["start"]["do"][0]
    many["start"]["do"] = [{**look, "id": f"look{n}"} for n in range(20)]
    many["state"][0]["work"] = [{"id": f"read{n}", "title": "Read", "kind": "task", "context": ["look0"], "fields": [{"name": "found", "type": "text"}]} for n in range(20)]
    wf = hub._parsed_workflow(json.dumps(many))
    read, asked = [], []
    parse, ask = actions.parse, hub.action_fetches
    monkeypatch.setattr(actions, "parse", lambda source: (read.append(source), parse(source))[1])
    monkeypatch.setattr(hub, "action_fetches", lambda key: (asked.append(key), ask(key))[1])
    hub._defs_reset()
    for _ in range(10):
        assert len(web_access.checked(hub, wf)) == 20
    assert len(read) == 1
    # once at each of ten asks of ``checked``, and once for each step its first then asks (``work_problems``, here the stand-in that asks each)
    assert asked.count("own.look") == 10 + len(wf.steps)
