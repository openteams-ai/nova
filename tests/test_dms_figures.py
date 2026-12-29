"""The dms module's figure drawer (lib/figures.py): DOT through ``dot``, a chart spec drawn by Nova, SVG cleaned, and the PNG
from Collabora. The DOT tests need Graphviz's ``dot``: on CI (CI=true) a missing one fails them, elsewhere it skips them."""
import json
import os
import re
import shutil
import stat
import struct
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import coedit_host as H
from dmslib import collabora as cool
from nova import pack as packmod
from nova.integrations import convert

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
    for word in ("proposal", "client", "contract"):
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


def words(svg: bytes) -> list[str]:
    return ["".join(t.itertext()) for t in parsed(svg).iter(SVG + "text")]


def classed(svg: bytes, cls: str) -> list:
    return [e for e in parsed(svg).iter() if e.get("class") == cls]


def xy(kind, x, *values, **more):
    return {"type": kind, "x": x, "series": [{"name": f"S{i}", "values": v} for i, v in enumerate(values, 1)], **more}


@pytest.mark.parametrize("spec,bars", [(BAR, 6), (LINE, 0)])
def test_bar_and_line_charts_draw(fig, spec, bars):
    out = fig.draw("chart", json.dumps(spec))
    svg = out["svg"]
    assert count(svg, "path", "bar") == bars
    assert count(svg, "polyline", "line") == (0 if spec["type"] == "bar" else 2)
    assert len(classed(svg, "point")) == (0 if spec["type"] == "bar" else 8)     # six on the lines, two in the legend
    text = " ".join(words(svg))
    assert "Hours" in text and "hours" in text and "Q2" in text and "Actual" in text
    assert parsed(svg).get("width") == "680" and parsed(svg).get("viewBox").startswith("0 0 680 ")


def test_bars_carry_their_values_when_there_is_room_and_none_when_there_is_not(fig):
    roomy = words(fig.draw("chart", BAR)["svg"])
    assert [roomy.count(v) for v in ("8", "12", "22")] == [1, 1, 1]      # no grid line says these
    many = xy("bar", [f"d{i}" for i in range(60)], *[[1234 + i] * 60 for i in range(6)])
    said = words(fig.draw("chart", many)["svg"])
    assert not [w for w in said if w.startswith("1,23")] and count(fig.draw("chart", many)["svg"], "path", "bar") == 360


def test_the_legend_is_a_row_above_the_plot(fig):
    root = parsed(fig.draw("chart", BAR)["svg"])
    keys = [e for e in root.iter(SVG + "rect") if e.get("class") == "key"]
    assert len({k.get("y") for k in keys}) == 1 and len(keys) == 2
    first_grid = min(float(e.get("y1")) for e in root.iter(SVG + "line"))
    assert float(keys[0].get("y")) + 12 < first_grid
    assert not classed(fig.draw("chart", xy("bar", ["a"], [1]))["svg"], "key")     # one series needs none


def test_bar_tops_are_rounded_and_a_negative_bar_hangs_from_zero(fig):
    svg = fig.draw("chart", xy("bar", ["up", "down"], [5, -5]))["svg"]
    up, down = [e.get("d") for e in classed(svg, "bar")]
    corner = r"M\S+ ([\d.]+)V([\d.]+)Q\S+ ([\d.]+) "     # the zero line, where the side ends, the bar's end
    base, side, top = (float(v) for v in re.match(corner, up).groups())
    zero, hang, foot = (float(v) for v in re.match(corner, down).groups())
    assert base == zero and top < base < foot
    assert side - top == pytest.approx(4) and foot - hang == pytest.approx(4)      # the corners are inside the bar
    assert {"5", "-5"} <= set(words(svg))


@pytest.mark.parametrize("values,ticks", [([-2600, -2500, -2100], ["-3,000", "0"]), ([0, 0, 0], ["0", "1"]),
                                          ([1e308, -1e308, 1], ["-1e308", "1e308"]), ([3e-9, 1e-9, 0], ["3e-9"]),
                                          ([2.5e9, 45e6, 1234567890], ["2.5B", "1.235B", "45M"]),
                                          ([5e-324, 0, 0], ["0"])])
def test_values_of_any_size_are_drawn_with_a_few_grid_lines(fig, values, ticks):
    svg = fig.draw("chart", xy("bar", ["a", "b", "c"], values))["svg"]
    said = words(svg)
    assert set(ticks) <= set(said), said
    assert len(list(parsed(svg).iter(SVG + "line"))) <= 9 and b"nan" not in svg and b"inf" not in svg


def test_line_ends_are_written_apart_and_once_where_they_agree(fig):
    svg = fig.draw("chart", xy("line", ["a", "b"], [1, 100], [1, 101], [1, 20]))["svg"]
    ends = {("".join(t.itertext())): float(t.get("y")) for t in parsed(svg).iter(SVG + "text") if t.get("font-weight") == "bold"}
    assert set(ends) == {"100", "101", "20"} and abs(ends["100"] - ends["101"]) >= 15.9
    same = fig.draw("chart", xy("line", ["a", "b"], [1, 7], [2, 7], [3, 7]))["svg"]
    assert [w for w in words(same) if w == "7"] == ["7"]


def test_long_x_labels_are_wrapped_and_a_long_run_of_them_thinned(fig):
    wordy = ["Replacement of worn planking below the waterline", "Rigging inspection and renewal", "Sails",
             "Electrical_rewiring_without_any_spaces_at_all", "Antifouling", "Engine"]
    said = words(fig.draw("chart", xy("bar", wordy, [1, 2, 3, 4, 5, 6]))["svg"])
    assert {"Sails", "Antifouling", "Engine"} <= set(said)      # few of them: not one is left out
    assert "waterline" in " ".join(said) and wordy[0] not in said
    days = [f"2027-01-{i + 1:02d}" for i in range(31)]
    said = words(fig.draw("chart", xy("line", days, list(range(31))))["svg"])
    shown = [d for d in days if d in said]
    assert shown[0] == days[0] and 3 <= len(shown) < 31 and len({days.index(b) - days.index(a) for a, b in zip(shown, shown[1:])}) == 1


def test_a_long_title_legend_and_axis_label_wrap_inside_the_picture(fig):
    long = "a long run of words that goes on and on " * 6
    spec = {"type": "bar", "title": long, "y_label": long, "x": ["a"],
            "series": [{"name": long, "values": [1]}, {"name": "x" * 400, "values": [2]}]}
    root = parsed(fig.draw("chart", spec)["svg"])
    assert max(len("".join(t.itertext())) for t in root.iter(SVG + "text")) <= 130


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
    assert {"2027", "Feb", "Apr"} <= set(words(svg))


def test_a_gantt_chart_is_coloured_by_group_and_its_milestones_say_when(fig):
    svg = fig.draw("chart", GANTT)["svg"]
    one, two, three = [e.get("fill") for e in classed(svg, "task")]
    assert one != two and two == three
    assert "Month 9" in words(svg) and "Month" in words(svg)
    dated = {"type": "gantt", "tasks": [{"name": "A", "start": "2027-01-04", "end": "2027-03-01"},
                                          {"name": "Open", "at": "2027-03-01", "milestone": True}]}
    assert "1 Mar 2027" in words(fig.draw("chart", dated)["svg"])


@pytest.mark.parametrize("start,end,shown", [
    ("2027-04-28", "2027-05-06", ["May 2027", "28", "1"]), ("2026-12-09", "2027-02-26", ["2026", "2027", "6 Jan"]),
    ("1998-05-01", "2061-12-31", ["2000", "2055"]), ("0001-01-01", "9999-12-31", ["9000"]),
    ("9999-01-01", "9999-12-31", ["9999", "Dec"]), ("2027-04-28", "2027-04-28", ["28"])])
def test_a_gantt_header_suits_the_length_of_the_plan(fig, start, end, shown):
    svg = fig.draw("chart", {"type": "gantt", "tasks": [{"name": "A", "start": start, "end": end}]})["svg"]
    assert set(shown) <= set(words(svg)), words(svg)
    assert len(words(svg)) <= 30


def test_a_gantt_chart_of_many_months_stays_small_and_an_endless_one_is_refused(fig):
    far = {"type": "gantt", "tasks": [{"name": "Far", "start": 1, "end": 100_000}]}
    assert len(fig.draw("chart", far)["svg"]) < 5000
    for bad in (100_001, 10 ** 400):
        with pytest.raises(fig.FigureError, match="month number up to"):
            fig.draw("chart", {"type": "gantt", "tasks": [{"name": "A", "start": 1, "end": bad}]})


def test_the_hardest_specs_that_are_accepted_are_drawn(fig):
    sixty = xy("bar", [f"label {i}" for i in range(60)], *[[(-1) ** i * i for i in range(60)]] * 6)
    assert count(fig.draw("chart", sixty)["svg"], "path", "bar") == 360
    assert count(fig.draw("chart", {**sixty, "type": "line"})["svg"], "polyline", "line") == 6
    plan = {"type": "gantt", "tasks": [{"name": f"Job {i} " * 20, "start": i + 1, "end": i + 3, "group": f"G{i // 7}"}
                                         for i in range(60)]}
    assert count(fig.draw("chart", plan)["svg"], "rect", "task") == 60
    odd = xy("bar", ["\ud800 tab\there", "<&>\"'"], [1, 2])
    assert "<&>\"'" in words(fig.draw("chart", json.dumps(odd))["svg"])


@pytest.mark.parametrize("spec,why", [
    ("not json", "not valid JSON"), ("[1]", "JSON object"), ({"type": "pie"}, "bar, line or gantt"),
    ({"type": "bar", "series": [{"values": [1]}]}, "\"x\""),
    ({"type": "bar", "x": ["a"], "series": []}, "\"series\""),
    ({"type": "bar", "x": ["a", "b"], "series": [{"name": "s", "values": [1]}]}, "must match"),
    ({"type": "bar", "x": ["a"], "series": [{"name": "s", "values": ["x"]}]}, "must be a number"),
    ('{"type": "bar", "x": ["a"], "series": [{"values": [1' + "0" * 400 + ']}]}', "must be a number"),
    ("[" * 99_000, "not valid JSON"),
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


def asked_of_the_converter(fig, kind, source):
    """What ``draw`` hands the converter: ``(the answer of draw, [(data, ext, fmt)])``."""
    asked = []

    class Fake:
        @staticmethod
        def convert_url():
            return "http://office.invalid"

        @staticmethod
        def convert(data, ext, fmt):
            asked.append((data, ext, fmt))
            return b"\x89PNG"
    return fig.draw(kind, source, hub_or_collabora=Fake), asked


def test_the_png_is_asked_of_collabora_as_svg_to_png(fig):
    out, asked = asked_of_the_converter(fig, "chart", BAR)
    [(data, ext, fmt)] = asked
    assert out["png"] == b"\x89PNG" and out["note"] == "" and (ext, fmt) == ("svg", "png")
    drawn, sent = parsed(out["svg"]), parsed(data)
    assert drawn.get("width") == "680" and sent.get("width") == "2040"      # the SVG kept is at its own size
    assert int(sent.get("height")) == 3 * int(drawn.get("height")) and sent.get("viewBox") == drawn.get("viewBox")
    assert words(data) == words(out["svg"])


def svg_of(attrs: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}><rect width="10" height="10"/></svg>'


@pytest.mark.parametrize("attrs,size,box", [
    ('viewBox="0 0 680 200"', ("2040", "600"), "0 0 680 200"),
    ('width="680" height="200"', ("2040", "600"), "0 0 680 200"),
    ('width="340" height="100" viewBox="0 0 680 200"', ("2040", "600"), "0 0 680 200"),
    ('width="100%" height="100%" viewBox="0 0 680 200"', ("2040", "600"), "0 0 680 200"),
    ('width="680pt" viewBox="0,0,680,200"', ("2040", "600"), "0,0,680,200"),
    ('width="62pt" height="116pt" viewBox="0.00 0.00 62.00 116.00"', ("186", "348"), "0.00 0.00 62.00 116.00"),   # as dot writes it
    ('width="4in" height="2in"', ("1152", "576"), "0 0 384 192"),
    ('width="680" height="200" viewBox="0 0 680 400" style="width: 50px; color: red"', ("4000", "1176"), "0 0 680 400"),
    ('viewBox="0 0 250 2000"', ("500", "4000"), "0 0 250 2000"),
    ('viewBox="0 0 9000000 3000000"', ("4000", "1333"), "0 0 9000000 3000000"),
])
def test_the_copy_for_the_png_has_three_pixels_a_unit(fig, attrs, size, box):
    out, [(data, _, _)] = asked_of_the_converter(fig, "svg", svg_of(attrs))
    sent = parsed(data)
    assert (sent.get("width"), sent.get("height")) == size and sent.get("viewBox") == box
    assert "width" not in (sent.get("style") or "")
    assert parsed(out["svg"]).get("width") == ET.fromstring(svg_of(attrs)).get("width")


@pytest.mark.parametrize("attrs", ["", 'width="100%"', 'viewBox="0 0 0 5"', 'viewBox="0 0 nan 5" width="NaN"',
                                   'width="1e400" height="5"', 'viewBox="a b c d" height="-4"'])
def test_an_svg_of_no_known_size_goes_to_the_converter_as_it_is(fig, attrs):
    out, [(data, _, _)] = asked_of_the_converter(fig, "svg", svg_of(attrs))
    assert data == out["svg"]


REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
@pytest.mark.parametrize("kind", ["chart", "svg", "dot"])
def test_a_real_collabora_makes_the_png_at_print_size(fig, monkeypatch, request, kind):
    if kind == "dot":
        request.getfixturevalue("need_dot")
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    cool.reset_conversion()
    source = {"chart": BAR, "dot": "digraph { rankdir=LR; a -> b -> c }",
              "svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 186"><rect width="680" height="186"/></svg>'}[kind]
    out = fig.draw(kind, source)
    assert out["note"] == ""
    box = [float(v) for v in parsed(out["svg"]).get("viewBox").split()]
    wide, high = struct.unpack(">II", out["png"][16:24])
    assert abs(wide - 3 * box[2]) <= 2 and abs(high - 3 * box[3]) <= 2, (wide, high, box)


@pytest.mark.integration   # a real Collabora
def test_a_real_collabora_makes_the_png(fig, monkeypatch):
    url = H.require_collabora()   # fails on CI when it does not answer, skips elsewhere
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", url)
    cool.reset_conversion()
    out = fig.draw("chart", GANTT)
    assert out["note"] == "" and out["png"][:8] == b"\x89PNG\r\n\x1a\n"


# ------------------------------------------------------------------------------------------------------------------ problems
def drawing(body: str, attrs: str = 'viewBox="0 0 680 200" width="680" height="200" font-family="Helvetica, Arial, sans-serif"') -> bytes:
    return f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}>{body}</svg>'.encode()


def label(words_: str, x=340, y=100, size=14, more="") -> str:
    return f'<text x="{x}" y="{y}" font-size="{size}" {more}>{words_}</text>'


def box(x, y, w, h=60, more='fill="#eef3fb"') -> str:
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" {more}/>'


MIDDLE = 'text-anchor="middle"'
TOO_SMALL, PAST, WIDER, ON_TOP = "too small to read", "reaches past", "wider than the box", "on top of each other"


def test_the_guides_example_passes_the_check(fig):
    assert fig.problems(example_of(fig.GUIDE).encode()) == []


HARD_CHARTS = [BAR, LINE, GANTT,
               xy("bar", [f"2027-{i // 28 + 1:02d}-{i % 28 + 1:02d}" for i in range(60)], *[[(-1) ** i * i for i in range(60)]] * 6),
               xy("line", [f"W{i}" for i in range(60)], *[[i * k for i in range(60)] for k in range(6)]),
               xy("line", ["only"], [5], [5], [5]), xy("bar", ["a", "b"], [1e308, -1e308]), xy("bar", ["a", "b"], [0, 0]),
               xy("bar", ["Replacement of worn planking below the waterline", "x" * 300, "WWWWW mmmm " * 9], [-3, -2, -1],
                  [1234567, 0.5, 99], title="A long title " * 30, y_label="A long axis label " * 30),
               {"type": "line", "x": ["a", "b"], "series": [{"name": "W" * 250, "values": [1, 2]}, {"name": "m " * 99, "values": [1, 2]}]},
               {"type": "gantt", "tasks": [{"name": "A long task name " * 12, "start": i + 1, "end": i + 2, "group": "W" * 90,
                                            "milestone": i % 3 == 0} for i in range(60)]},
               {"type": "gantt", "tasks": [{"name": "Far", "start": 1, "end": 100_000}]},
               {"type": "gantt", "tasks": [{"name": "All of time", "start": "0001-01-01", "end": "9999-12-31"}]},
               *[{"type": "gantt", "tasks": [{"name": "A", "start": "2026-12-30", "end": end},
                                             {"name": "B", "at": end, "milestone": True}]}
                 for end in ("2026-12-30", "2027-01-09", "2027-03-20", "2027-12-31", "2031-05-05", "2090-01-01")]]


@pytest.mark.parametrize("spec", HARD_CHARTS, ids=range(len(HARD_CHARTS)))
def test_novas_own_charts_pass_the_check(fig, spec):
    """At any width; one taller than a page is the only thing its writer can put right, and is told in its own words."""
    svg = fig.draw("chart", spec)["svg"]
    if float(parsed(svg).get("height")) * 468 / 680 <= 612:
        assert fig.problems(svg) == fig.check("chart", spec) == []
    else:
        (said,) = fig.check("chart", spec)
        assert "taller than a page" in said and "fewer tasks" in said


def test_charts_keep_their_text_apart_even_measured_at_full_width(fig, monkeypatch):
    monkeypatch.setattr(fig, "_narrow_factor", lambda family: 1.0)    # the check's own allowance taken away
    for spec in HARD_CHARTS:
        found = fig.problems(fig.draw("chart", spec)["svg"])     # how small it prints is another matter: a chart taller than a page
        assert [p for p in found if "too small to read" not in p] == [], spec


def test_text_too_small_on_the_page_is_named_with_the_size_to_use(fig):
    [said] = fig.problems(drawing(label("Tiny note", size=9)))
    assert TOO_SMALL in said and '"Tiny note"' in said and "6.2 pt" in said and "at least 12" in said
    assert fig.problems(drawing(label("Fine note", size=12))) == []
    # the width on the page decides, and so does the canvas
    assert fig.problems(drawing(label("Fine note", size=12)), width_pt=234)
    assert fig.problems(drawing(label("x", size=12), 'viewBox="0 0 1400 200"'))
    assert fig.problems(drawing(label("x", x=20, size=9), 'viewBox="0 0 300 200"')) == []


@pytest.mark.parametrize("body", [
    '<g font-size="9"><text x="10" y="20">Note</text></g>',
    '<g style="font-size: 9px"><text x="10" y="20">Note</text></g>',
    '<g transform="scale(0.5)">' + label("Note", size=16) + "</g>",
    '<g transform="translate(5 5) scale(0.6,0.6) rotate(0)">' + label("Note", size=14) + "</g>",
    '<g font-size="14"><text x="10" y="20"><tspan font-size="60%">Note</tspan></text></g>',
    '<text x="10" y="20" font-size="6.5pt">Note</text>'])
def test_a_small_size_is_found_however_it_is_given(fig, body):
    [said] = fig.problems(drawing(body))
    assert TOO_SMALL in said and '"Note"' in said


def test_a_graphviz_drawing_is_judged(fig):
    wide = drawing('<g transform="scale(1 1) rotate(0) translate(4 112)"><g><title>n</title>'
                   '<text text-anchor="middle" x="27" y="-90" font-family="Times,serif" font-size="14.00">A node</text></g></g>',
                   'width="2000pt" height="120pt" viewBox="0.00 0.00 2000.00 120.00"')
    [said] = fig.problems(wide)
    assert TOO_SMALL in said and '"A node"' in said


@pytest.mark.parametrize("body,edge", [
    (label("A label that runs off the side", x=600), "right"),
    (label("A label that starts before the picture", x=30, more=MIDDLE), "left"),
    (label("Ending too soon to fit", x=60, more='text-anchor="end"'), "left"),
    (label("Above", y=2), "top"), (label("Below", y=205), "bottom"),
    ('<g text-anchor="middle">' + label("Inherited middle anchor", x=660) + "</g>", "right"),
    ('<g transform="translate(500 0)">' + label("Moved off the canvas", x=120) + "</g>", "right")])
def test_text_outside_the_picture_is_found(fig, body, edge):
    [said] = fig.problems(drawing(body))
    assert PAST in said and edge in said


def test_the_room_beside_a_viewbox_of_another_shape_counts_as_the_picture(fig):
    wide = 'viewBox="0 0 100 100" width="680" height="100" font-size="12"'
    assert fig.problems(drawing(label("beside the box", x=120, y=50, size=12), wide), width_pt=4000) == []


def test_a_label_wider_than_its_box_is_found(fig):
    words_ = "Review and approval queue"
    [said] = fig.problems(drawing(box(280, 70, 120) + label(words_, y=105, more=MIDDLE)))
    assert WIDER in said and words_ in said and "units wide" in said
    assert fig.problems(drawing(box(240, 70, 200) + label(words_, y=105, more=MIDDLE))) == []
    # measured on the narrow side: a label that just fills its box passes
    exact = fig._width(words_, 14)
    assert fig.problems(drawing(box(340 - exact / 2, 70, exact) + label(words_, y=105, more=MIDDLE))) == []
    # tspans: each line is measured by itself
    two = f'<text x="340" y="95" font-size="14" {MIDDLE}><tspan x="340">Short</tspan><tspan x="340" dy="18">{words_}</tspan></text>'
    [said] = fig.problems(drawing(box(280, 70, 120) + two))
    assert WIDER in said and words_ in said and "Short" not in said
    assert fig.problems(drawing(box(240, 70, 200) + two)) == []


def test_only_the_box_the_label_sits_in_is_judged(fig):
    words_ = "A heading across the panel"
    panel = box(20, 10, 640, 180, 'fill="none" stroke="#c9d1da"')
    assert fig.problems(drawing(panel + box(40, 100, 90) + label(words_, x=40, y=40))) == []      # above the small box
    assert WIDER in fig.problems(drawing(panel + box(300, 70, 80) + label(words_, y=105, more=MIDDLE)))[0]
    assert fig.problems(drawing(label(words_, y=105, more=MIDDLE) + box(300, 70, 80, more='fill="none" stroke="#000"'))) == []
    assert fig.problems(drawing(box(300, 70, 80, more='fill="none"') + label(words_, y=105, more=MIDDLE))) == []   # unseen
    assert fig.problems(drawing(box(330, 90, 12, 20) + label(words_, x=334, y=104))) == []         # a swatch, not a box


def test_labels_on_top_of_each_other_are_found(fig):
    [said] = fig.problems(drawing(label("First label", x=100) + label("Second label", x=140, y=104)))
    assert ON_TOP in said and '"First label"' in said and '"Second label"' in said
    lines = label("Line one", x=100, y=100) + label("Line two", x=100, y=114) + label("Beside", x=180, y=100)
    assert fig.problems(drawing(lines)) == []
    halo = label("Outlined", more='stroke="#fff" stroke-width="3"') + label("Outlined")
    assert fig.problems(drawing(halo)) == []
    stacked = '<text x="100" y="100" font-size="14"><tspan x="100">one above</tspan><tspan x="100">the other</tspan></text>'
    assert ON_TOP in fig.problems(drawing(stacked))[0]


@pytest.mark.parametrize("body", [
    '<g transform="rotate(-90 20 100)">' + label("Turned", x=900, size=4) + "</g>",
    label("Turned", x=900, size=4, more='transform="rotate(45)"'),
    label("Skewed", x=900, size=4, more='transform="skewX(10)"'),
    label("Mirrored", x=900, size=4, more='transform="scale(-1 1)"'),
    label("Turned letters", x=900, size=4, more='rotate="30"'),
    '<text x="900" font-size="4">Before<textPath href="#p">On a path</textPath></text>',
    '<defs>' + label("Never drawn", x=900, size=4) + "</defs>",
    label("Hidden", x=900, size=4, more='display="none"'), label("Hidden", x=900, size=4, more='visibility="hidden"'),
    '<svg x="10">' + label("Nested", x=900, size=4) + "</svg>",
    '<style>.big { font-size: 20px }</style>' + label("Styled", x=900, size=4, more='class="big"'),
    '<use href="#x" x="900"/><path d="M900 0H999"/>',
    label("Sized by a word", x=900, size="small"),
    label("Placed by a share", x="200%", size=14),
    label("Set wide or narrow", x=900, more='textLength="10"'),
    label("Tracked", x=660, more='letter-spacing="-3"'),
    '<text x="900" y="100" font-size="4">' + "<tspan>w</tspan>" * 201 + "</text>"])      # a text of endless parts
def test_what_cannot_be_measured_surely_passes(fig, body):
    assert fig.problems(drawing(body)) == []


def test_at_most_six_problems_and_each_short(fig):
    long = "An extremely long label " * 10
    body = "".join(label(f"{i} {long}", x=600, y=10 + i, size=5) for i in range(40))
    said = fig.problems(drawing(body))
    assert len(said) == 6 and {kind for kind in (TOO_SMALL, PAST, ON_TOP) if any(kind in s for s in said)} == {TOO_SMALL, PAST, ON_TOP}
    assert all(len(part) <= 60 for s in said for part in s.split('"')[1::2])


@pytest.mark.parametrize("svg", [
    b"", b"not svg", b"<svg", None, 7, b'<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"/>',
    drawing(label("x", x="NaN", y="inf", size="nan"), 'viewBox="0 0 nan 1e999"'),
    drawing(label("x", x="1e308", y="-1e308", size="1e308"), 'viewBox="0 0 1e-320 1e-320" width="1e9"'),
    drawing(label("x", size=-4) + label("y", size=0)),
    drawing(box("a", 1, "nan") + '<rect/><text/><text><tspan/></text>' + label("x", more='transform="scale(1e999)"')),
    drawing(label("x", more='transform="translate(,,) junk"')), drawing(label("no size anywhere", size=14), ""),
    drawing("<g>" * 5000 + label("deep") + "</g>" * 5000),
    drawing("<g>" * 150 + label("deep") + "</g>" * 150),
    drawing("<text>" + "<tspan>" * 150 + "deep" + "</tspan>" * 150 + "</text>")])
def test_the_check_never_raises(fig, svg):
    assert isinstance(fig.problems(svg), list)
    assert isinstance(fig.problems(svg, width_pt=float("nan")), list) and isinstance(fig.problems(svg, width_pt=0), list)


def test_the_check_is_quick_on_a_large_drawing(fig):
    body = box(0, 0, 500) * 3000 + label("x" * 200) * 3000 + "<text>" + "y" * 500_000 + "</text>"
    started = time.monotonic()
    assert len(fig.problems(drawing(body))) <= 6
    assert time.monotonic() - started < 10


@pytest.mark.parametrize("body,attrs", [
    ('<g transform="' + "a" * 60_000 + '"><text x="1" y="9">x</text></g>', 'viewBox="0 0 10 10"'),
    ('<text x="1' + " " * 60_000 + 'q" y="9" font-size="12' + " " * 60_000 + 'q">x</text>', 'width="1' + " " * 60_000 + 'q"'),
    ("<text>" + '<tspan x="1">' + "y" * 9 + "</tspan>" + "<tspan>word </tspan>" * 60_000 + "</text>", 'viewBox="0 0 10 10"')])
def test_long_odd_values_do_not_hold_the_check_up(fig, body, attrs):
    started = time.monotonic()
    assert isinstance(fig.problems(drawing(body, attrs)), list)
    fig._print_copy(fig.clean_svg(drawing(body, attrs)))
    assert time.monotonic() - started < 10


def test_the_copy_made_for_the_png_has_whole_text_sizes_and_the_drawing_keeps_its_own(fig):
    """Collabora draws letters at whole sizes and places them by the size said: a label of 10.5 stood right of its box's middle."""
    body = ('<text x="9" y="20" font-size="10.50">a</text><text x="9" y="40" font-size="12.4px">b</text>'
            '<text x="9" y="60" style="fill:#000; font-size: 9.5px; font-weight:bold">c</text><text x="9" y="80" font-size="14">d</text>'
            '<text x="9" y="90" font-size="10.5pt">e</text><text x="9" y="95" font-size="0.2">f</text>')
    svg = fig.clean_svg(drawing(body))
    copy = fig._print_copy(svg).decode()
    assert re.findall(r'font-size="([^"]*)"', copy) == ["11", "12", "14", "10.5pt", "1"]
    assert "font-size: 10px" in copy and "font-weight:bold" in copy
    assert b'font-size="10.50"' in svg and b"9.5px" in svg      # what goes into the document is the drawing as it was


def test_the_check_looks_at_so_many_texts_and_no_more(fig):
    assert fig.problems(drawing(label("Fine") * 600 + label("Tiny", x=10, size=4))) == []


def test_the_check_works_on_the_cleaned_drawing(fig):
    tiny = drawing(label("Never read", size=4))
    assert fig.problems(tiny) and fig.problems(b"<!DOCTYPE svg>" + tiny) == []      # what the cleaner refuses is not read


def test_an_svg_nested_without_end_is_refused_in_words(fig):
    with pytest.raises(fig.FigureError, match="more than 200 deep"):
        fig.draw("svg", drawing("<g>" * 5000 + "</g>" * 5000).decode())
    assert fig.draw("svg", drawing("<g>" * 150 + "</g>" * 150).decode())["svg"]


def test_an_entity_bomb_in_another_encoding_is_refused(fig):
    bomb = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa">]>'
            '<svg xmlns="http://www.w3.org/2000/svg"><text>&a;</text></svg>').encode("utf-16")
    with pytest.raises(fig.FigureError, match="not UTF-8"):
        fig.clean_svg(bomb)


# ------------------------------------------------------------------------------------------------- check: before it is placed
TINY = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 80" width="680" height="80">'
        '<text x="20" y="40" font-size="6">Intake desk</text></svg>')


def test_check_says_nothing_of_a_figure_that_reads_well(fig):
    assert fig.check("svg", example_of(fig.GUIDE)) == []
    assert fig.check("chart", BAR) == [] and fig.check("chart", json.dumps(GANTT)) == []


def test_check_gives_why_a_figure_cannot_be_drawn_in_draw_s_words(fig):
    for kind, source in (("svg", "<svg"), ("chart", "not JSON"), ("photo", "x"), ("svg", None),
                         ("dot", 'digraph { a [image="x.png"] }')):
        with pytest.raises(fig.FigureError) as said:
            fig.draw(kind, source)
        assert fig.check(kind, source) == [str(said.value)]


def test_check_gives_what_is_wrong_with_the_drawing_at_the_width_it_is_placed_at(fig):
    (said,) = fig.check("svg", TINY)
    assert said == fig.problems(fig.draw("svg", TINY)["svg"])[0] and "too small to read" in said
    assert fig.check("svg", TINY, width_pt=1000) == []


def test_check_sends_nothing_to_collabora(fig, monkeypatch):
    def never(*a, **kw):
        raise AssertionError("a check converts nothing")
    monkeypatch.setenv("NOVA_COLLABORA_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(convert, "convert", never)
    assert fig.check("chart", BAR) == []
    with pytest.raises(AssertionError, match="converts nothing"):
        fig.draw("chart", BAR)


def test_check_finds_no_fault_in_dot_where_graphviz_is_missing_or_will_not_run(fig, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert fig.check("dot", "digraph { a -> b }") == []
    (tmp_path / "dot").write_text("not a program")
    (tmp_path / "dot").chmod(0o755)
    assert fig.check("dot", "digraph { a -> b }") == []
    assert "read a file" in fig.check("dot", 'digraph { a [image="x.png"] }')[0]   # the source's own faults are still said


def test_check_raises_for_nothing(fig, monkeypatch):
    def broken(source):
        raise KeyError("x")
    monkeypatch.setattr(fig, "_draw_chart", broken)
    assert fig.check("chart", BAR) == ["The figure could not be drawn: simplify its source, or give it as another kind of figure."]


def test_an_ordinary_dot_graph_with_default_settings_passes_and_a_very_wide_one_is_too_small(fig, need_dot):
    assert fig.check("dot", 'digraph { "Request received" -> "Triage" -> "Work plan"; "Triage" -> "Ask again" [label="missing"] }') == []
    assert fig.check("dot", 'digraph { rankdir=LR; node [shape=box]; "Sensor" -> "Edge computer" -> "Store" -> "Dashboard" }') == []
    wide = "digraph { rankdir=LR; " + " -> ".join(f'"Step number {i}"' for i in range(8)) + " }"
    assert "too small to read" in fig.check("dot", wide)[0]


# ------------------------------------------------------------------------------------------------- a graph as a page shows it
def test_a_dot_graph_is_drawn_in_the_guide_s_look_and_its_source_may_say_otherwise(fig, need_dot):
    """Undo: run dot with no defaults and the graph is black ovals in Times."""
    low = fig.draw("dot", 'digraph { a -> b [label="then"]; b [fillcolor="#1f5fbf" fontcolor=white] }')["svg"].decode()
    assert "<ellipse" not in low and "Times" not in low and 'font-family="Helvetica' in low
    assert low.count('fill="#eef3fb"') == 1 and 'fill="#1f5fbf"' in low and 'stroke="#5b6675"' in low


def test_a_small_dot_graph_stands_on_a_page_wide_canvas_and_is_not_blown_up(fig, monkeypatch, tmp_path):
    """Placed as wide as the page's 468 points, a unit is still a point. Undo: leave the canvas as dot made it, 100 points wide,
    and three boxes fill the page."""
    fake_dot(tmp_path, monkeypatch, "/bin/cat >/dev/null; echo '<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"100pt\" "
             "height=\"188pt\" viewBox=\"0.00 0.00 100.00 188.00\"><g/></svg>'")
    root = parsed(fig.draw("dot", "digraph { a }")["svg"])
    assert (root.get("width"), root.get("height"), root.get("viewBox")) == ("468pt", "188pt", "-184.00 0.00 468.00 188.00")
    assert root[0].tag == SVG + "rect" and root[0].get("x") == "-184.00" and root[0].get("fill") == "#ffffff"


def test_a_dot_graph_wider_than_the_page_or_of_no_known_size_is_left_as_dot_made_it(fig):
    for attrs in ('width="600pt" height="90pt" viewBox="0 0 600 90"', 'viewBox="0 0 60 90"', 'width="60pt" height="90pt"'):
        given = svg_of(attrs).encode()
        assert fig._page_wide(given) == given


def test_text_in_a_drawing_taller_than_the_page_is_judged_at_the_size_it_is_placed(fig):
    """680 by 1800 units is placed 612 points high, so 15 units print at 5.1 points. Undo: judge by the width alone."""
    tall = drawing(label("Intake desk", size=15), 'viewBox="0 0 680 1800" width="680" height="1800"')
    (said,) = fig.problems(tall)
    assert "would print at 5.1 pt" in said and "at least 24, or make the drawing shorter" in said
    assert fig.problems(drawing(label("Intake desk", size=15), 'viewBox="0 0 680 880" width="680" height="880"')) == []


def test_a_grid_line_does_not_run_through_a_bar_s_value(fig):
    """96 stands where the line of 100 is, 60 stands clear of any. Undo: write the number over the line."""
    svg = fig.draw("chart", {"type": "bar", "x": ["a", "b"], "series": [{"name": "Hours", "values": [96, 60]}]})["svg"]
    (clear,) = [e for e in parsed(svg).iter(SVG + "rect") if e.get("class") == "clear"]
    (text,) = [e for e in parsed(svg).iter(SVG + "text") if e.text == "96"]
    x, y, wide, high = (float(clear.get(k)) for k in ("x", "y", "width", "height"))
    assert x < float(text.get("x")) < x + wide and y < float(text.get("y")) - 5 < y + high and clear.get("fill") == "#ffffff"
