"""The dms module's figure drawer (lib/figures.py): DOT through ``dot``, a chart spec drawn by Nova, SVG cleaned, and the PNG
from Collabora. The DOT tests need Graphviz's ``dot``: on CI (CI=true) a missing one fails them, elsewhere it skips them."""
import json
import os
import shutil
import stat
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import coedit_host as H
from nova import pack as packmod
from nova.integrations import collabora as cool

ROOT = Path(__file__).resolve().parents[1]
SVG = "{http://www.w3.org/2000/svg}"


@pytest.fixture(scope="module")
def fig():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib.figures


@pytest.fixture(autouse=True)
def no_collabora(monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL"):
        monkeypatch.delenv(k, raising=False)
    cool.reset_conversion()


@pytest.fixture
def need_dot():
    if not shutil.which("dot"):
        if os.environ.get("CI"):
            pytest.fail("Graphviz's dot is missing on CI: the workflow installs the graphviz package", pytrace=False)
        pytest.skip("Graphviz's dot is not installed here")


def parsed(svg: bytes):
    return ET.fromstring(svg)


def count(svg: bytes, tag: str, cls: str) -> int:
    return sum(1 for e in parsed(svg).iter(SVG + tag) if e.get("class") == cls)


BAR = {"type": "bar", "title": "Hours", "x": ["Q1", "Q2", "Q3"], "y_label": "hours",
       "series": [{"name": "Plan", "values": [10, 20, 15]}, {"name": "Actual", "values": [8, 22, 12]}]}
LINE = {**BAR, "type": "line"}
GANTT = {"type": "gantt", "title": "Schedule", "tasks": [
    {"name": "Design", "start": 1, "end": 3, "group": "Phase 1"}, {"name": "Build", "start": 3, "end": 8, "group": "Phase 2"},
    {"name": "Review", "start": 9, "end": 9, "group": "Phase 2"}, {"name": "Launch", "milestone": True, "start": 9}]}


def example_of(guide: str) -> str:
    return guide[guide.index("<svg xmlns"):guide.rindex("</svg>") + 6]


def test_the_drawing_guide_is_short_and_about_no_one_in_particular(fig):
    assert len(fig.GUIDE.strip().splitlines()) <= 60
    low = fig.GUIDE.lower()
    for word in ("proposal", "sbir", "client", "contract", "openteams"):
        assert word not in low, word
    for colour in ("#17324d", "#5b6675", "#1f5fbf", "#eef3fb", "#2a8c82", "#e0a030", "#c9d1da", "#e3e8ee"):
        assert colour in low, colour
    assert all(kind in low for kind in fig.KINDS)


def test_the_guides_example_is_drawn_as_written(fig):
    src = example_of(fig.GUIDE)
    out = parsed(fig.draw("svg", src)["svg"])
    written = ET.fromstring(src)
    assert out.get("viewBox").split()[2] == out.get("width") == "680"
    # the cleaner takes nothing out of it
    assert [(e.tag, sorted(e.attrib.items())) for e in out.iter()] == [(e.tag, sorted(e.attrib.items())) for e in written.iter()]
    assert 3 <= len([r for r in out.iter(SVG + "rect") if r.get("x")]) <= 7


def test_dot_draws_valid_svg(fig, need_dot):
    out = fig.draw("dot", "digraph { rankdir=LR; a -> b -> c; a -> c }")
    root = parsed(out["svg"])
    assert root.tag == SVG + "svg" and b"DOCTYPE" not in out["svg"]
    assert len([e for e in root.iter(SVG + "g") if e.get("class") == "node"]) == 3
    assert len([e for e in root.iter(SVG + "g") if e.get("class") == "edge"]) == 3


def test_a_bad_dot_source_is_reported_in_words(fig, need_dot):
    with pytest.raises(fig.FigureError, match="could not draw"):
        fig.draw("dot", "digraph { a -> ")


@pytest.mark.parametrize("attr", ['image="/etc/passwd"', 'shapefile = "x.png"', 'fontpath="/"', 'imagepath="/tmp"',
                                  '"image"="/etc/passwd"', 'stylesheet="x.css"'])
def test_dot_that_reads_files_is_refused_before_dot_runs(fig, attr):
    with pytest.raises(fig.FigureError, match="read a file"):
        fig.draw("dot", f"digraph {{ a [{attr}] }}")


def test_dot_html_label_image_is_refused(fig):
    with pytest.raises(fig.FigureError, match="read a file"):
        fig.draw("dot", 'digraph { a [label=<<TABLE><TR><TD><IMG SRC="/etc/passwd"/></TD></TR></TABLE>>] }')


def test_dot_over_the_size_cap_is_refused(fig):
    with pytest.raises(fig.FigureError, match="larger than"):
        fig.draw("dot", "digraph {" + "a->b;" * 30_000 + "}")


def test_a_missing_dot_says_so(fig, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(fig.FigureError, match="Graphviz is not installed"):
        fig.draw("dot", "digraph { a -> b }")


def fake_dot(tmp_path, monkeypatch, body: str):
    exe = tmp_path / "dot"
    exe.write_text("#!/bin/sh\n" + body + "\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(tmp_path))


def test_a_hung_dot_is_stopped(fig, monkeypatch, tmp_path):
    marker = tmp_path / "left-running"
    fake_dot(tmp_path, monkeypatch, f"/bin/sleep 30; echo late > {marker}")
    monkeypatch.setattr(fig, "DOT_TIMEOUT", 0.3)
    with pytest.raises(fig.FigureError, match="did not finish within 0.3 seconds"):
        fig.draw("dot", "digraph { a -> b }")


def test_dot_runs_with_an_empty_environment_and_the_source_on_stdin(fig, monkeypatch, tmp_path):
    seen = tmp_path / "seen"
    fake_dot(tmp_path, monkeypatch,
             f'echo "args:$*" > {seen}; /usr/bin/env >> {seen}; /bin/cat >> {seen}; '
             "echo '<svg xmlns=\"http://www.w3.org/2000/svg\"/>'")
    monkeypatch.setenv("NOVA_SECRET_PROBE", "leak")
    fig.draw("dot", "digraph { marker_node }")
    got = seen.read_text()
    assert got.startswith("args:-Tsvg") and "NOVA_SECRET_PROBE" not in got and "digraph { marker_node }" in got
    assert "PATH=" not in got.replace("/bin/", "")


def test_a_failing_dot_gives_its_own_words(fig, monkeypatch, tmp_path):
    fake_dot(tmp_path, monkeypatch, "echo 'Error: syntax error in line 1' >&2; exit 1")
    with pytest.raises(fig.FigureError, match="syntax error in line 1"):
        fig.draw("dot", "digraph { a -> b }")


@pytest.mark.parametrize("spec,rects", [(BAR, 6), (LINE, 0)])
def test_bar_and_line_charts_draw(fig, spec, rects):
    out = fig.draw("chart", json.dumps(spec))
    svg = out["svg"]
    assert count(svg, "rect", "bar") == rects
    assert count(svg, "polyline", "line") == (0 if spec["type"] == "bar" else 2)
    assert count(svg, "circle", "point") == (0 if spec["type"] == "bar" else 6)
    text = " ".join("".join(t.itertext()) for t in parsed(svg).iter(SVG + "text"))
    assert "Hours" in text and "hours" in text and "Q2" in text and "Actual" in text


def test_a_gantt_chart_has_a_bar_per_task_and_a_diamond_per_milestone(fig):
    svg = fig.draw("chart", GANTT)["svg"]
    assert count(svg, "rect", "task") == 3 and count(svg, "polygon", "milestone") == 1
    text = " ".join("".join(t.itertext()) for t in parsed(svg).iter(SVG + "text"))
    assert "Phase 1" in text and "Launch" in text and "Schedule" in text


def test_a_gantt_chart_takes_iso_dates(fig):
    spec = {"type": "gantt", "tasks": [{"name": "A", "start": "2027-01-10", "end": "2027-03-01"},
                                         {"name": "B", "start": "2027-03-02", "end": "2027-04-30"}]}
    svg = fig.draw("chart", spec)["svg"]
    assert count(svg, "rect", "task") == 2
    assert "2027-02" in "".join(parsed(svg).itertext())


@pytest.mark.parametrize("spec,why", [
    ("not json", "not valid JSON"), ("[1]", "JSON object"), ({"type": "pie"}, "bar, line or gantt"),
    ({"type": "bar", "series": [{"values": [1]}]}, "\"x\""),
    ({"type": "bar", "x": ["a"], "series": []}, "\"series\""),
    ({"type": "bar", "x": ["a", "b"], "series": [{"name": "s", "values": [1]}]}, "must match"),
    ({"type": "bar", "x": ["a"], "series": [{"name": "s", "values": ["x"]}]}, "must be a number"),
    ({"type": "gantt", "tasks": []}, "\"tasks\""),
    ({"type": "gantt", "tasks": [{"name": "A", "start": 3, "end": 2}]}, "ends before"),
    ({"type": "gantt", "tasks": [{"name": "A", "start": 1, "end": "2027-01-01"}]}, "not a mix"),
    ({"type": "gantt", "tasks": [{"name": "A", "start": "soon", "end": 2}]}, "month number or an ISO date"),
    ({"type": "gantt", "tasks": [{"start": 1, "end": 2}]}, "needs a \"name\""),
])
def test_a_bad_chart_spec_is_refused_in_words(fig, spec, why):
    with pytest.raises(fig.FigureError, match=why):
        fig.draw("chart", spec if isinstance(spec, str) else json.dumps(spec))


HOSTILE = b"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" onload="alert(1)" width="10" height="10">
<script>alert(2)</script>
<foreignObject><div xmlns="http://www.w3.org/1999/xhtml">hi</div></foreignObject>
<style>@import url(http://evil.example/x.css); .a { fill: url(http://evil.example/p); } .b { fill: url(#g) }</style>
<a xlink:href="http://evil.example/"><rect id="r" width="5" height="5" onclick="x()" style="fill:url(https://evil.example/f)"/></a>
<use href="#r"/><image href="http://evil.example/i.png"/><image xlink:href="data:image/png;base64,AAAA"/>
<animate attributeName="href" to="javascript:alert(3)"/>
<circle cx="1" cy="1" r="1" fill="url(//evil.example/c)"/></svg>"""


def test_hostile_svg_is_cleaned(fig):
    svg = fig.draw("svg", HOSTILE)["svg"]
    low = svg.decode().lower()
    for bad in ("script", "foreignobject", "onload", "onclick", "evil.example", "javascript", "@import", "data:image", "animate", "alert"):
        assert bad not in low, bad
    root = parsed(svg)
    assert root.get("width") == "10"
    assert [e.get("href") for e in root.iter(SVG + "use")] == ["#r"]
    assert "url(#g)" in low and len(list(root.iter(SVG + "rect"))) >= 1


def test_clean_svg_keeps_a_clean_figure_as_it_is(fig):
    src = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 4"><rect width="4" height="4" fill="#123456"/></svg>'
    root = parsed(fig.draw("svg", src)["svg"])
    assert root.get("viewBox") == "0 0 4 4" and root.find(SVG + "rect").get("fill") == "#123456"


def test_an_entity_bomb_is_refused_without_expanding(fig):
    bomb = ('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
            '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]><svg xmlns="http://www.w3.org/2000/svg"><text>&c;</text></svg>')
    with pytest.raises(fig.FigureError, match="document type declaration"):
        fig.draw("svg", bomb)


@pytest.mark.parametrize("src,why", [
    ("", "empty"), ("<html><body/></html>", "not an SVG"), ("<svg><rect/></svg>", "not an SVG"),
    ("<svg xmlns='http://www.w3.org/2000/svg'", "well-formed"), ("just words", "well-formed"),
    ("<svg xmlns='http://www.w3.org/2000/svg'>" + "x" * 2_000_000 + "</svg>", "larger than")])
def test_non_svg_input_is_refused(fig, src, why):
    with pytest.raises(fig.FigureError, match=why):
        fig.draw("svg", src)


def test_an_unknown_kind_is_refused(fig):
    with pytest.raises(fig.FigureError, match="must be one of dot, chart, svg"):
        fig.draw("mermaid", "graph TD; a-->b")


def test_dot_output_is_cleaned_too(fig, monkeypatch, tmp_path):
    fake_dot(tmp_path, monkeypatch, "/bin/cat >/dev/null; echo '<svg xmlns=\"http://www.w3.org/2000/svg\" onload=\"x()\"><script>1</script></svg>'")
    low = fig.draw("dot", "digraph { a }")["svg"].decode()
    assert "onload" not in low and "script" not in low


def test_without_collabora_the_svg_comes_alone_with_a_note(fig):
    out = fig.draw("chart", BAR)
    assert out["png"] is None and "Collabora is not set up" in out["note"] and out["svg"].startswith(b"<?xml")


def test_a_collabora_that_gives_nothing_leaves_the_svg_with_a_note(fig):
    class Fails:
        @staticmethod
        def convert_url():
            return "http://office.invalid"

        @staticmethod
        def convert(data, ext, fmt):
            return None
    out = fig.draw("chart", BAR, hub_or_collabora=Fails)
    assert out["png"] is None and "did not convert" in out["note"]


def test_the_png_is_asked_of_collabora_as_svg_to_png(fig):
    asked = []

    class Fake:
        @staticmethod
        def convert_url():
            return "http://office.invalid"

        @staticmethod
        def convert(data, ext, fmt):
            asked.append((data, ext, fmt))
            return b"\x89PNG"
    out = fig.draw("chart", BAR, hub_or_collabora=Fake)
    assert out["png"] == b"\x89PNG" and out["note"] == "" and asked == [(out["svg"], "svg", "png")]


def test_a_real_collabora_makes_the_png(fig, monkeypatch):
    url = H.require_collabora()   # fails on CI when it does not answer, skips elsewhere
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", url)
    cool.reset_conversion()
    out = fig.draw("chart", GANTT)
    assert out["note"] == "" and out["png"][:8] == b"\x89PNG\r\n\x1a\n"
