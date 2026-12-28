"""The stages a submission's page draws (#91): where it came from, is and can go next in the strip, and all of them, with what
happened in each, in View workflow."""
from __future__ import annotations

import html
import re

from conftest import M
from test_sbir import WF, accept, assign_topics, decide, firm, fielded_submission_template, filled, kept, pref, web  # noqa: F401 - firm and web are fixtures
from test_web import call, token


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
    assert len(_strip(page())) < 6                                                                    # where it can go next, not the whole path
    filled(firm, sref)
    assert _strip(page()) == [("past", "Agent review"), ("now", "With the SME"), ("future", "Management review"), ("future", "Withdrawn")]
    ahead = ["Management review", "Document control", "Released, to submit", "Agency's answer"]
    whole = ["Template", "Writing", "Agent review", "With the SME", *ahead]                                           # View workflow has all of it
    been = [x["state"] for x in firm.states_been(M(firm, "ethan"), firm.record_type("SbirPackage"), sref)]
    assert been[0] in ("drafting", "finding") and "filling" in been and "researching" not in been
    table = page("/workflow").split("wfs-table", 1)[1].split("</table>", 1)[0]
    rows = [[re.sub(r"<[^>]+>", "", c) for c in re.findall(r"<td>(.*?)</td>", r, re.S)] for r in table.split("<tr")[2:]]
    assert [html.unescape(r[0]) for r in rows] == whole and [r[1] for r in rows][:5] == ["Done", "Done", "Done", "Now", "Not yet"]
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
    assert rows[1][3].startswith("Being filled") and rows[1][2] and not rows[4][2] and not rows[4][3]
    decide(firm, "ethan", sref, WF, "finish", "to-management", assign={f"{WF}/manage": "daniel"})   # it came from the expert, though it began there too
    assert _strip(page())[:3] == [("past", "With the SME"), ("now", "Management review"), ("future", "Document control")]
    assert ("future", "With the SME") not in _strip(page())                                           # sent back: on the stage it came from
