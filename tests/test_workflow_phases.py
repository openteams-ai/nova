"""The stages a record's page draws (#91): the way the record really took (``Hub.states_been``, ``states.way_taken``), and a
workflow's many states as a few phases (``states.in_phases``)."""
from __future__ import annotations

import html
import re

import pytest

from conftest import M
from nova.states import compile_states, in_phases, stage_path, way_taken
from test_openteams_sbir import accept, assign_topics, firm, fielded_submission_template, filled, kept, pref, web  # noqa: F401 - firm and web are fixtures
from test_web import call, token


def _shape() -> dict:
    auto = lambda i: {"id": i, "label": i.title(), "phase": "Checks", "work": [{"id": f"w-{i}", "title": "Look", "kind": "automation", "action": "x"}]}  # noqa: E731
    man = lambda i, phase=None: {"id": i, "label": i.title(), "work": [{"id": f"w-{i}", "title": "Do", "kind": "task"}],  # noqa: E731
                                 **({"phase": phase} if phase else {})}
    edge = lambda a, b, when=None: {"id": f"{a}-{b}", "label": f"{a} {b}", "from": a, "to": b, **({"when": when} if when else {})}  # noqa: E731
    doc = {"id": "w", "title": "W", "record": "Thing", "start": {"to": "draft"},
           "state": [man("draft", "Writing"), auto("look"), man("check", "Checks"), man("mend", "Checks"), man("sign"),
                     {"id": "end", "label": "End", "tone": "done"}],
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


@pytest.mark.parametrize("bad", ["", "  ", 3])
def test_a_phase_is_words(bad):
    problems: list[str] = []
    compile_states({"start": {"to": "a"}, "edge": [], "state": [{"id": "a", "label": "A", "phase": bad}]}, problems)
    assert any("phase is a few words" in p for p in problems)


def _strip(page: str) -> list[tuple[str, str]]:
    part = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    return [(k, html.unescape(w)) for k, w in re.findall(
        r'<li class="wfs-(past|now|future)"[^>]*>(?:<span class="visually-hidden">Now: </span>)?(?:<span class="wfs-ring">)?'
        r'<span class="loz[^"]*">([^<]*)</span>', part)]


def test_a_submission_shows_the_stages_it_went_through_and_the_page_of_its_workflow_says_what_happened_in_each(firm, web):  # noqa: F811
    fielded_submission_template(firm)
    ref = kept(firm)
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    accept(firm, ref)
    sref = pref(firm, "DEMO-C01-01")
    page = lambda path="": call(web, "GET", f"/records/{sref}{path}", token(firm, "ethan"))[1]  # noqa: E731
    assert _strip(page())[:2] == [("past", "Template"), ("now", "Writing · Being filled")]            # no web here: not researched, and it does not say so
    filled(firm, sref)
    ahead = [("future", x) for x in ("Management review", "Document control", "Released, to submit", "Agency's answer")]
    got = _strip(page())
    assert got == [("past", "Template"), ("past", "Writing"), ("now", "With the SME"), *ahead]
    been = [x["state"] for x in firm.states_been(M(firm, "ethan"), firm.record_type("SbirPackage"), sref)]
    assert been[0] in ("drafting", "finding") and "filling" in been and "researching" not in been
    table = page("/workflow").split("wfs-table", 1)[1].split("</table>", 1)[0]
    rows = [[re.sub(r"<[^>]+>", "", c) for c in re.findall(r"<td>(.*?)</td>", r, re.S)] for r in table.split("<tr")[2:]]
    assert [html.unescape(r[0]) for r in rows] == [w for _, w in got] and [r[1] for r in rows][:4] == ["Done", "Done", "Now", "Not yet"]
    assert "Checking" not in table                                        # Nova's own steps on the way are not what happened
    import json
    drawn = next(g for g in (json.loads(html.unescape(x)) for x in re.findall(r'<script type="application/json"[^>]*>(.*?)</script>', page("/workflow"), re.S))
                 if isinstance(g, dict) and "nodes" in g)
    by = {n["id"]: " ".join(n["title"]) if isinstance(n["title"], list) else n["title"] for n in drawn["nodes"]}
    assert list(by.values())[:5] == ["Start", "Template", "Research", "Writing", "Agent review"] and "Document control" in by.values()   # the stages, not the statuses
    wires = {(by[w["from"]], by[w["to"]]): w for w in drawn["edges"]}
    assert wires["Management review", "Document control"]["dim"] and ("Document control", "Released, to submit") in wires
    assert [w["num"] for w in drawn["edges"] if w.get("num")] and wires["With the SME", "Management review"]["on"]
    assert ("Management review", "With the SME") in wires and "or: Withdrawn" in str(drawn["nodes"])   # sent back; put aside
    assert [n["title"] for n in drawn["nodes"] if n.get("current")] == [["With the SME"]]
    assert rows[1][3].startswith("Being filled") and rows[1][2] and not rows[3][2] and not rows[3][3]
