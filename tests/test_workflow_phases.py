"""The stages a record's page draws (#91): the way the record really took (``Hub.states_been``, ``states.way_taken``), and a
workflow's many states as a few phases (``states.in_phases``)."""
from __future__ import annotations

import pytest

from nova.states import compile_states, in_phases, next_states, stage_path, way_taken


def _shape() -> dict:
    auto = lambda i: {"id": i, "label": i.title(), "phase": "Checks", "work": [{"id": f"w-{i}", "title": "Look", "kind": "automation", "action": "x"}]}  # noqa: E731
    man = lambda i, phase=None: {"id": i, "label": i.title(), "work": [{"id": f"w-{i}", "title": "Do", "kind": "task"}],  # noqa: E731
                                 **({"phase": phase} if phase else {})}
    edge = lambda a, b, when=None: {"id": f"{a}-{b}", "label": f"{a} {b}", "from": a, "to": b, **({"when": when} if when else {})}  # noqa: E731
    doc = {"id": "w", "title": "W", "record": "Thing", "start": {"to": "draft"},
           "state": [man("draft", "Writing"), auto("look"), man("check", "Checks"), man("mend", "Checks"), man("sign"),
                     {"id": "end", "label": "End", "tone": "done", "terminal": True}],
           "edge": [edge("draft", "look"), edge("look", "check", "w-look.more == true"), edge("look", "sign"), edge("check", "mend"),
                    edge("check", "sign"), edge("mend", "sign"), edge("sign", "end"), edge("sign", "draft")]}
    problems: list[str] = []
    shape = compile_states(doc, problems)[1]
    assert not problems, problems
    return shape


def _said(shape, now, been):
    return [(g["phase"] or g["states"][0], g["when"]) for g in in_phases(shape, way_taken(shape, now, been), now)]


def test_the_way_taken_is_the_records_own_and_what_is_ahead_is_the_main_course():
    shape = _shape()
    assert stage_path(shape, "sign") == ["draft", "look", "sign", "end"]                                      # the shortest way there
    assert way_taken(shape, "sign", ["draft", "look", "check", "mend", "sign"]) == ["draft", "look", "check", "mend", "sign", "end"]
    assert way_taken(shape, "draft", ["draft", "look", "sign", "draft"]) == ["draft", "look", "sign", "end"]  # sent back: all of it is ahead again
    for unknown in (None, [], ["draft"]):                                                                     # a history that does not say
        assert way_taken(shape, "sign", unknown) == stage_path(shape, "sign")


def test_a_phase_is_one_stage_and_one_the_record_only_passed_through_is_not_drawn():
    shape = _shape()
    assert _said(shape, "sign", ["draft", "look", "check", "mend", "sign"]) == [
        ("Writing", "past"), ("Checks", "past"), ("sign", "now"), ("end", "future")]
    assert _said(shape, "sign", ["draft", "look", "sign"]) == [("Writing", "past"), ("sign", "now"), ("end", "future")]   # nothing was checked
    assert _said(shape, "draft", ["draft"]) == [("Writing", "now"), ("Checks", "future"), ("sign", "future"), ("end", "future")]
    assert _said(shape, "mend", ["draft", "look", "check", "mend"])[1] == ("Checks", "now")                               # not also behind it


def test_what_is_next_is_every_way_out_past_what_is_only_on_the_way():
    shape = _shape()
    assert next_states(shape, "draft") == ["check", "sign"]             # through the look, which Nova makes itself
    assert next_states(shape, "check") == ["sign"]                      # the mending is in the phase it is in
    assert next_states(shape, "sign") == ["end", "draft"]               # on, or sent back
    assert next_states(shape, "end") == []


@pytest.mark.parametrize("bad", ["", "  ", 3])
def test_a_phase_is_words(bad):
    problems: list[str] = []
    compile_states({"start": {"to": "a"}, "edge": [], "state": [{"id": "a", "label": "A", "phase": bad, "terminal": True}]}, problems)
    assert any("phase is a few words" in p for p in problems)
