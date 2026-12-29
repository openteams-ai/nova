"""What a proposed workflow changes from the one in force (nova/web/flow_changes.py): the words and the marks of its
graph, on invented data; and in the workflow's page in headless Chrome (NOVA_TEST_CHROME_LIBS, as
test_flow_view_in_browser.py)."""

import json

import pytest

from nova.web.flow_changes import compare
from nova.web.server import App
from test_flow_details import firm  # noqa: F401 - the fixture: the trail outfitter (tests/packs/flows)
from test_flow_view_in_browser import SCRIPT, served

OLD = {
    "id": "loan", "title": "Lend a tool", "deadline": {"within": "3d"},
    "start": {"to": "shelf", "do": [{"id": "stamp", "action": "record.comment"}, {"id": "tell", "action": "notice.send"}]},
    "state": [
        {"id": "shelf", "label": "On the shelf", "work": [{"id": "hand-over", "title": "Hand it over", "kind": "task"}]},
        {"id": "out", "label": "Lent out", "work": [{"id": "take-back", "title": "Take it back", "due": "2d"}]},
        {"id": "back", "label": "Returned", "terminal": True},
    ],
    "edge": [
        {"id": "lend", "label": "Lend", "from": "shelf", "to": "out", "do": [{"id": "log", "title": "Log it", "action": "record.comment"}]},
        {"id": "return", "label": "Return", "from": "out", "to": "back"},
    ],
}


def versions(change) -> tuple[str, str]:
    new = json.loads(json.dumps(OLD))
    change(new)
    return json.dumps(OLD), json.dumps(new)


def test_each_kind_of_part_new_is_said_and_marked():
    def change(d):
        d["state"].insert(2, {"id": "check", "label": "Inspection",
                              "work": [{"id": "inspect", "title": "Inspect the tool", "kind": "gate"}]})
        d["edge"][1]["to"] = "check"
        d["edge"].append({"id": "passed", "label": "Passed", "from": "check", "to": "back",
                          "do": [{"id": "thank", "title": "Say thanks", "action": "notice.send"}]})
    lines, marks = compare(*versions(change))
    assert lines == [
        "Way out Return now goes to Inspection (was: Returned).",
        "New stage: Inspection, between Lent out and Returned.",
        "New decision in Inspection: Inspect the tool.",
        "New way out of Inspection: Passed, to Returned.",
        "New automation on Passed: Say thanks.",
    ]
    assert marks == {"state": {"check": "New"}, "work": {"inspect": "New"}, "edge": {"return": "Changed", "passed": "New"},
                     "do": {"thank": "New"}}


def test_changes_are_named_by_the_form_s_words():
    def change(d):
        d["title"] = "Lend a <b>tool</b>"
        d["deadline"]["within"] = "5d"
        d["state"][1]["label"] = "On loan"
        d["state"][1]["work"][0].update(due="4d", risk="high", persons_only=True)
        d["edge"][0]["when"] = "record.status == 'ok'"
        d["edge"][0]["do"][0]["title"] = "Note it"
    lines, marks = compare(*versions(change), lambda t: t.replace("d", " days"))
    assert lines == [
        "The title is now “Lend a <b>tool</b>” (was: “Lend a tool”).",
        "Done within is now 5 days (was: 3 days).",
        "Changed: way out Lend: offered only when.",
        "Changed: Note it: title.",
        "Stage Lent out is now called On loan.",
        "Changed: Take it back: when it is due, who may do it.",
    ]
    assert marks == {"state": {"out": "Changed"}, "work": {"take-back": "Changed"}, "edge": {"lend": "Changed"},
                     "do": {"log": "Changed"}}


def test_what_is_removed_is_in_the_words_and_marks_what_lost_it():
    def change(d):
        del d["state"][1]["work"][0]
        del d["start"]["do"][1]
        del d["edge"][0]["do"]
        del d["edge"][1]
    lines, marks = compare(*versions(change))
    assert lines == [
        "Removed automation on the way a record enters: Tell.",
        "Removed automation on Lend: Log it.",
        "Removed task in Lent out: Take it back.",
        "Removed way out of Lent out: Return, to Returned.",
    ]
    assert marks == {"state": {"out": "Changed"}, "work": {}, "edge": {"lend": "Changed"}, "do": {}, "start": "Changed"}
    gone, _ = compare(*versions(lambda d: (d["state"].pop(1), d["edge"].pop(1), d["edge"][0].update(to="back"))))
    assert "Removed stage: Lent out, with its work and ways out." in gone
    assert not any("Take it back" in line or "Return," in line for line in gone)


def test_order_is_a_change_only_where_it_runs_and_remarks_never():
    def people(d):
        d["state"].reverse()
        d["edge"].reverse()
        d["remark"] = d["state"][0]["remark"] = "why"
        d["state"][2]["work"][0].update(risk="low", kind="task", remark="x")
    lines, marks = compare(*versions(people))
    assert lines == ["Nothing it does changes: only remarks, order or layout."] and not any(marks.values())
    lines, _ = compare(*versions(lambda d: d["start"]["do"].reverse()))
    assert lines == ["Changed: the automations on the way a record enters run in a different order."]
    auto = {"id": "a", "title": "A", "start": {"to": "s"}, "state": [
        {"id": "s", "label": "Sorting", "work": [{"id": "w1", "kind": "automation"}, {"id": "w2", "kind": "wait"}]},
        {"id": "t", "terminal": True}], "edge": [{"id": "one", "from": "s", "to": "t", "when": "true"}, {"id": "two", "from": "s", "to": "t"}]}
    turned = json.loads(json.dumps(auto))
    turned["state"][0]["work"].reverse()
    turned["edge"].reverse()
    lines, _ = compare(json.dumps(auto), json.dumps(turned))
    assert lines == ["Changed: the work of Sorting is in a different order.",
                     "Changed: the ways out of Sorting are tried in a different order."]


def test_a_renamed_id_is_one_removed_and_one_new_and_says_so():
    lines, marks = compare(*versions(lambda d: d["edge"][1].update(id="bring-back")))
    assert lines == ["Removed way out of Lent out: Return, to Returned.",
                     "New way out of Lent out: Return, to Returned.",
                     "Parts are matched by their id: one given a new id shows as one removed and one new."]
    assert marks["edge"] == {"bring-back": "New"}


def test_with_nothing_in_force_it_is_said_once_and_nothing_is_marked():
    assert compare(None, json.dumps(OLD)) == (["No version is in force: everything in this one is new."], {})


# ------------------------------------------------------------------------------------------------- the page, in Chrome
READ = SCRIPT + """
(async () => {
  try {
    await until(() => [...document.querySelectorAll("[data-wf-view]")].filter((v) => v.querySelector(".wf-canvas .ng-node")).length === 2, "both graphs");
    const tagged = (n) => n.closest(".ng-flag").textContent;
    const marked = (v) => ({
      names: [...v.querySelectorAll(".ng [aria-label]")].map((n) => n.getAttribute("aria-label")).filter((t) => /, new\\b|, changed\\b/.test(t)),
      tags: [...v.querySelectorAll(".ng .ng-tag")].map((n) => [n.textContent, tagged(n)]),
      key: [...v.querySelectorAll(".legend .ng-tag")].map((n) => n.textContent) });
    const [active, proposed] = document.querySelectorAll("[data-wf-view]");
    out.active = marked(active);
    out.proposed = marked(proposed);
    // the rings, seen from as far out as Fit goes and with the part selected
    proposed.querySelector(".ng-fit").click();
    const graph = proposed.querySelector(".ng"), zoom = () => new DOMMatrix(getComputedStyle(graph.querySelector(".react-flow__viewport")).transform).a;
    await until(() => Math.abs(graph.style.getPropertyValue("--ng-zoom") - zoom()) < 0.001 && zoom() < 1, "fitted");
    const ring = (k) => { const n = graph.querySelector(".ng-flag-" + k + ":not(.react-flow__node)"), s = getComputedStyle(n);
      return { style: s.outlineStyle, colour: s.outlineColor, seen: parseFloat(s.outlineWidth) * zoom() }; };
    out.rings = { new: ring("new"), changed: ring("changed") };
    out.places = [...new Set([...graph.querySelectorAll(".react-flow__node")].map((n) => getComputedStyle(n).position))];
    out.overview = [...graph.querySelectorAll(".react-flow__minimap-node.ng-flag")].map((n) => n.getAttribute("class"));
    const state = graph.querySelector(".ng-panel.ng-flag");
    state.querySelector(".ng-head").click();
    await until(() => state.classList.contains("sel"), "selected");
    const sel = getComputedStyle(state);
    out.selected = { shadow: sel.boxShadow !== "none", ring: sel.outlineStyle };
    const words = document.querySelector(".wf-changes");
    out.above = !!(words.compareDocumentPosition(proposed) & Node.DOCUMENT_POSITION_FOLLOWING);
    out.said = words.querySelector("p").textContent;
    out.lines = [...words.querySelectorAll("li")].map((li) => li.textContent);
    out.shown = [...words.querySelectorAll(":scope > ul > li")].length;
    out.folds = [...words.querySelectorAll("summary")].map((s) => s.textContent);
    out.diff = !!words.querySelector("details pre.diff");
    out.markup = document.querySelectorAll("main b.x").length;
    out.sideways = sideways();
  } catch (e) { out.error = String(e); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


def propose(hub):
    """A version of the trip workflow with a new stage, a new way out and automation, and changes to what is there."""
    flow = json.loads(hub.workflow("flows-trip")[1]["source"])
    states = {s["id"]: s for s in flow["state"]}
    edges = {e["id"]: e for e in flow["edge"]}
    flow["title"] = 'Plan <b class="x">and</b> walk a trip'
    states["drafting-legs"]["work"][0]["due"] = "2d"
    states["reviewing-legs"]["help"] = "The lead looks."
    edges["approved"]["label"] = "Make the legs"
    edges["approved"]["do"] = [{**a, "after": [x for x in a.get("after", []) if x != "clear"]}
                               for a in edges["approved"]["do"] if a["id"] != "clear"]
    edges["approved"]["do"].append({"id": "say", "title": "Say it starts", "action": "record.comment",
                                    "params": {"by": "{{review.by}}", "body": "Started."}})
    flow["edge"].append({"id": "start-over", "label": "Start over", "from": "reviewing-legs", "to": "drafting-legs"})
    hub.propose_workflow(hub.member("lee"), json.dumps(flow), "More to it")


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_the_proposed_graph_marks_what_is_new_and_changed_under_the_words(firm, width, height):  # noqa: F811
    propose(firm)
    got = served(firm, "/workflows/flows-trip", READ, width, height)
    assert got.get("error") is None, got.get("error")
    assert got["active"] == {"names": [], "tags": [], "key": []}
    assert got["proposed"]["key"] == ["New", "Changed"]
    names = got["proposed"]["names"]
    assert any(n.startswith("Start over, from Reviewing legs to Drafting legs") and n.endswith(", new") for n in names)
    assert any(n.startswith("Make the legs, from") and n.endswith(", changed") for n in names)
    assert any(n.startswith("Automation: Say it starts") and ", new" in n for n in names), names
    assert "State: Reviewing legs, changed" in names
    tags = got["proposed"]["tags"]  # each tag's word, and the words of the part it rings
    for word, part in (("New", "Start over"), ("Changed", "Make the legs"), ("New", "Say it starts"),
                       ("Changed", "Draft the legs of"), ("Changed", "Reviewing legs")):
        assert any(t == word and part in text for t, text in tags), (word, part, tags)
    rings = got["rings"]  # told apart without their colour, and about 2px on the screen at Fit
    assert rings["new"]["style"] == "solid" and rings["changed"]["style"] == "dashed"
    assert rings["new"]["colour"] != rings["changed"]["colour"]
    assert min(rings["new"]["seen"], rings["changed"]["seen"]) >= 1.7, rings
    assert got["places"] == ["absolute"]  # a ring never moves what it rings: React Flow's wrappers stay where they are put
    if width > 700:  # a phone's graph has no overview
        assert any("ng-flag-new" in c for c in got["overview"]) and any("ng-flag-changed" in c for c in got["overview"])
    assert got["selected"] == {"shadow": True, "ring": "dashed"}
    assert got["above"] and got["said"] == "Compared with v1, the version in force."
    assert got["lines"][0] == "The title is now “Plan <b class=\"x\">and</b> walk a trip” (was: “Plan and walk a trip”)."
    assert "Changed: Draft the legs of the trip: when it is due." in got["lines"]
    assert "Removed automation on Make the legs: Clear the draft." in got["lines"]
    assert "New way out of Reviewing legs: Start over, to Drafting legs." in got["lines"]
    assert got["diff"] and got["folds"][-1] == "The text, line by line"
    assert got["shown"] == 6 < len(got["lines"]) and got["folds"][0] == f"{len(got['lines']) - 6} more"
    assert got["markup"] == 0 and got["sideways"] <= 0


def test_a_proposal_older_than_the_version_in_force_is_compared_with_the_one_in_force():
    new = dict(OLD, title="Borrow a tool")
    versions = [{"version": 3, "status": "active", "source": json.dumps(OLD)},
                {"version": 2, "status": "proposed", "source": json.dumps(new)},
                {"version": 1, "status": "superseded", "source": json.dumps(new)}]
    said, _ = App._what_changes(App.__new__(App), versions[1], versions, "")
    assert "Compared with v3, the version in force, which was approved after this one was proposed." in said
    assert "“Borrow a tool” (was: “Lend a tool”)" in said
