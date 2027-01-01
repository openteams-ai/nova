"""A step's ``warn`` may name several data providers (``docs/workflows.md``, "A warning before the work"): their words are said in the
order named, one that is not running or fails is said in its place, and each has to be there to be approved."""
import pytest

from conftest import M
from nova import workflows
from test_way_order import flow, hub, in_force, looking, parsed, run_of  # noqa: F401 (hub is a fixture)


def warned(names):
    doc = flow()
    doc["state"][1]["work"][0]["warn"] = names
    return doc


def test_the_words_of_each_are_said_in_order_and_one_that_fails_is_said_in_its_place(hub, monkeypatch):  # noqa: F811
    monkeypatch.setitem(hub.pack.providers, "first-said", lambda *a: ["One thing is left:", "the roof"])
    monkeypatch.setitem(hub.pack.providers, "second-said", lambda *a: "Nobody has priced it.")

    def broken(*a):
        raise ValueError("the price list is missing")
    monkeypatch.setitem(hub.pack.providers, "broken-said", broken)
    in_force(hub, warned(["second-said", "broken-said", "first-said", "second-said"]))
    ref = looking(hub)
    step = hub.workflow("yard-chore")[0].step("look")
    assert step.warns() == ["second-said", "broken-said", "first-said"]
    assert hub.engine.warnings(M(hub, "finn"), run_of(hub, ref), step) == [
        "Nobody has priced it.", "This could not be checked: the price list is missing.", "One thing is left:", "the roof"]


def test_one_name_stays_one_name_and_what_is_no_name_is_refused():
    assert parsed(warned("first-said")).step("look").warn == "first-said"
    for bad in ([], [""], ["a-said", 3], [f"said-{n}" for n in range(6)], {"a": 1}):
        with pytest.raises(workflows.DefinitionError) as e:
            parsed(warned(bad))
        assert "warn names a data provider" in " ".join(e.value.problems), bad


def test_every_one_named_has_to_be_there(hub, monkeypatch):  # noqa: F811
    monkeypatch.setitem(hub.pack.providers, "first-said", lambda *a: [])
    with pytest.raises(Exception) as e:  # noqa: PT011 - said by the proposal, whatever it raises
        in_force(hub, warned(["first-said", "no-such-said"]))
    assert "there is no provider 'no-such-said'" in str(getattr(e.value, "problems", e.value))
