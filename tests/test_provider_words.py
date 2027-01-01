"""Whoever approves a workflow reads what each module's data provider that a step names gives, and who takes the step and may not open it."""
import ast
from pathlib import Path

import pytest

from nova import context_actions, pack as packmod
from conftest import M, set_access
from nova.connectors import load_connector
from nova.workflows import Step
from test_context_action import looking, made, started  # noqa: F401 - fixtures

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.usefixtures("field_lists_of_old")
PARTS = sorted(p.parent for top in ("modules", "connectors") for p in (ROOT / top).glob("*/pack.py"))


@pytest.mark.parametrize("folder", PARTS, ids=lambda p: p.name)
def test_every_provider_of_a_shipped_part_says_what_it_gives(folder):
    part = (packmod.load_module if folder.parent.name == "modules" else load_connector)(folder.name)
    assert sorted(set(part.providers) - set(part.provider_gives)) == []


@pytest.mark.parametrize("table, says", [
    ({"gone": {"gives": "x", "of": [], "asks": True}}, "which this part does not give"),
    ({"here": {"gives": "x", "of": []}}, "it says gives"),
    ({"here": {"gives": "", "of": [], "asks": True}}, "it says gives"),
    ({"here": "x"}, "it says gives")])
def test_a_table_said_wrongly_is_refused(table, says):
    with pytest.raises(ValueError, match=says):
        packmod.check_provider_gives(table, {"here"}, "the module m")


def test_every_place_a_step_names_a_provider_is_read():
    step = Step(id="s", kind="task", title="S", context=["provider:shown.a", "record:Binder"], in_parts={"over": "provider:over.a"},
                subtasks="provider:left", fields_from="provider:form.fields", warn=["warned"])
    assert context_actions.providers_of(step) == ["shown", "over", "left", "form", "warned"]


GIVES = {"gives": "the words of every slip", "of": ["Slip"], "asks": False}


def approver_reads(hub, refs, monkeypatch, said: dict | None, takers) -> list[str]:
    monkeypatch.setitem(hub.pack.providers, "kit-slips", lambda engine, run, step, member: {})
    if said is not None:
        monkeypatch.setitem(hub.pack.provider_gives, "kit-slips", said)
    started(hub, refs, looking(context=["provider:kit-slips"]))
    set_access(hub, "look", start=M(hub, "amara")["roles"], exits={"finish": takers})
    return [x for x in hub.checked_by_words("workflow", hub.workflow("look")[0]) if x.startswith("the step")]


def viewers(hub) -> set[str]:
    return {g for x in hub.lists_anywhere("Slip") for g in hub.scheme_viewers(x.partition(":")[2])}


def test_the_approver_reads_what_it_gives_and_who_takes_the_step_and_may_not_open(made, monkeypatch):  # noqa: F811
    hub, refs = made
    out = next(g for g in (r["_id"] for r in hub.db.roles.find({})) if g not in viewers(hub) and g != "everyone")
    assert approver_reads(hub, refs, monkeypatch, GIVES, [out, sorted(viewers(hub))[0]]) == [
        f"the step “Look” is given the words of every slip; those in {hub.group_words([out])} may not open slips"]


def test_nothing_is_said_of_who_may_not_open_where_the_provider_asks_or_they_may(made, monkeypatch):  # noqa: F811
    hub, refs = made
    may = sorted(viewers(hub))[:1]
    assert approver_reads(hub, refs, monkeypatch, GIVES, may) == ["the step “Look” is given the words of every slip"]
    out = next(g for g in (r["_id"] for r in hub.db.roles.find({})) if g not in viewers(hub) and g != "everyone")
    set_access(hub, "look", start=M(hub, "amara")["roles"], exits={"finish": [out]})
    monkeypatch.setitem(hub.pack.provider_gives, "kit-slips", {**GIVES, "asks": True})
    assert "the step “Look” is given the words of every slip" in hub.checked_by_words("workflow", hub.workflow("look")[0])


def test_a_provider_with_no_sentence_is_said_too(made, monkeypatch):  # noqa: F811
    hub, refs = made
    assert approver_reads(hub, refs, monkeypatch, None, sorted(viewers(hub))[:1]) == [
        "the step “Look” is given what its module's code works out (kit-slips)"]
