"""What a drawing's code is written with (``nova/web/vendor/drawing.js``, #511): D3 and Observable Plot, in the worker of the sealed frame,
which has no document. A picture they make is drawn like any other, and they give the code nothing of the browser's."""

import json
import time

import pytest

from nova.web import viewport
from sealed_world import TIMEOUT, inside, sealed_page
from test_sealed_frame import press, words_in

ROWS = [{"who": who, "size": size, "week": week} for week, who, size in (
    ("2026-03-02", "Ada", 3), ("2026-03-02", "Ben", 5), ("2026-03-09", "Ada", 4), ("2026-03-09", "Ben", 1))]


@pytest.fixture(scope="module")
def shared():
    with sealed_page() as (_, chrome, tab, run):
        yield chrome, tab, run


@pytest.fixture
def page(shared):
    shared[0].deadline = time.monotonic() + TIMEOUT
    return shared


def drawn(run, code: str, rows=ROWS, **more) -> list:
    """What the page heard of the frame, once it has drawn the picture or said why not."""
    more.setdefault("library", viewport.library(code))
    run(f"draw({json.dumps(code)}, {json.dumps(rows)}, {json.dumps(more)})")
    return run("until(() => heard.length).then(() => heard)")


def shapes(chrome, tab, tag: str) -> list[dict]:
    return [dict(zip(n["attributes"][::2], n["attributes"][1::2])) for n in inside(chrome, tab) if n["nodeName"] == tag]


@pytest.mark.integration   # a browser
def test_d3_draws_and_what_it_draws_opens_its_row(page):
    chrome, tab, run = page
    code = """function draw({rows, rowOf}) {
  const x = d3.scaleLinear([0, d3.max(rows, (r) => r.size)], [0, 200]);
  const svg = d3.create("svg").attr("width", 200).attr("height", 100);
  svg.selectAll("rect").data(rows).join("rect").attr("y", (r, i) => i * 20).attr("height", 20)
    .attr("width", (r) => x(r.size)).style("fill", "steelblue").attr("data-row", rowOf);
  svg.append("g").attr("transform", "translate(0,80)").call(d3.axisBottom(x).ticks(2)).selectAll("text").text((v) => "=" + v);
  return svg.node();
}"""
    assert drawn(run, code) == [["ready"]]
    bars = shapes(chrome, tab, "rect")
    assert [(b["width"], b["fill"]) for b in bars] == [("120", "steelblue"), ("200", "steelblue"), ("160", "steelblue"), ("40", "steelblue")]
    assert words_in(chrome, tab) == ["=0", "=2", "=4"]
    left, top = run("(() => { const r = box.querySelector('iframe').getBoundingClientRect(); return [r.x, r.y]; })()")
    press(chrome, tab, left + 10, top + 50)
    assert run("until(() => heard.length > 1).then(() => heard)") == [["ready"], ["open", 2]]


@pytest.mark.integration   # a browser
def test_plot_draws_its_legend_title_and_links_in_one_picture(page):
    chrome, tab, run = page
    code = """const draw = ({rows, rowOf}) => Plot.plot({title: "=Load", color: {legend: true, domain: ["Ada", "Ben"]}, marks: [
  Plot.barY(rows, {x: "week", y: "size", fill: "who", href: (r) => "#" + rowOf(r)}), Plot.ruleY([0])]});"""
    assert drawn(run, code) == [["ready"]]
    assert words_in(chrome, tab) == ["=Load"]
    said = {n["nodeValue"] for n in inside(chrome, tab) if n["nodeName"] == "#text"}
    assert {"Ada", "Ben", "2026-03-02", "2026-03-09"} <= said   # the legend's names and the axis's
    bars = [s for s in shapes(chrome, tab, "rect") if "height" in s and s["height"] != "100%"]
    assert len(bars) == 4 and len({b["fill"] for b in bars}) == 2
    assert not [n for n in inside(chrome, tab) if n["nodeName"] in ("a", "image", "style", "figure")]
    assert sum("tabindex" in s for s in shapes(chrome, tab, "g")) == 4   # a link of Plot's opens its row


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("code, heard", [
    ("function draw({rows}) {\n  return d3.range(1).map(() => rows[99].size);\n}", ["error", "TypeError", 2]),
    ("function draw({rows}) {\n  const mark = Plot.dot(rows, {x: 'size'});\n  return Plot.plot({x: {type: 'no such'}, marks: [mark]});\n}", ["error", "Error", 3]),
    ("function draw() {\n  return d3.nothing();\n}", ["error", "TypeError", 2]),
    ("// d3\nfunction draw() {\n  let a = ;\n}", ["error", "SyntaxError", 3]),
], ids=["called-back", "in-the-library", "no-such-name", "syntax"])
def test_an_error_is_said_by_the_line_of_the_code_not_the_librarys(page, code, heard):
    assert drawn(page[2], code) == [heard]


@pytest.mark.integration   # a browser
def test_the_libraries_leave_the_worker_as_empty_as_it_was(page):
    chrome, tab, run = page
    code = ("const names = []; for (let at = globalThis; at !== Object.prototype; at = Object.getPrototypeOf(at)) names.push(...Object.getOwnPropertyNames(at));\n"
            "const doc = d3.create('svg').node().ownerDocument;\n"
            "function draw() { return {tag: 'svg', children: [{tag: 'desc', children: ['=' + names.join()]},\n"
            "  {tag: 'desc', children: ['=' + [doc.cookie, doc.location, doc.defaultView.fetch, doc.defaultView.parent].join()]}]}; }")
    assert drawn(run, code) == [["ready"]]
    names, document = words_in(chrome, tab)
    assert set(names[1:].split(",")) - set(viewport.KEEP) == {"console", "draw", "PERSISTENT", "TEMPORARY", "d3", "Plot"}
    assert document == "=,,,"   # the document they are given is a stand-in: no cookie, address, window or fetch


@pytest.mark.integration   # a browser
def test_the_page_fetches_them_only_for_code_that_names_one_and_says_when_they_do_not_come(page):
    _, _, run = page
    assert viewport.library("const a = d3.max([1]);") == viewport.library("Plot.plot({})") != ""
    assert viewport.library("const add3 = 1, Plots = 2;") == ""
    run('draw("function draw() { return Plot.plot({}); }", [], {library: "/static/vendor/gone.js"}), 1')
    assert run("until(() => !box.querySelector('iframe')).then(() => box.innerText.trim())") \
        == "The picture could not be drawn: what its code is written with did not load."


@pytest.mark.integration   # a browser
def test_the_code_has_each_requests_rows_by_name_and_the_number_of_any_row(page):
    chrome, tab, run = page
    rows = [{"v": "a"}, {"v": "b"}, {"v": "c"}]
    code = ("function draw({rows, data, rowOf}) { const say = (rs) => rs.map((r) => r.v + rowOf(r)).join();"
            " return {tag: 'svg', children: [rows, data.first, data.none, data.last].map((rs) => ({tag: 'desc', children: ['=' + say(rs)]}))}; }")
    assert drawn(run, code, rows, parts=[["first", 2], ["none", 0], ["last", 1]]) == [["ready"]]
    assert words_in(chrome, tab) == ["=a0,b1", "=a0,b1", "=", "=c2"]
