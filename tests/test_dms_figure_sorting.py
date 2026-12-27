"""Figures before they are placed: ``templates.sort_figures`` parts what a writer gave into the good and the bad, so that one
wrong figure does not cost the others, and ``dms-next-to-fill`` shows the drawing guide with a chunk whose fields can take a
figure. Invented data; nothing is drawn to PNG, so no Collabora is needed."""
import json
import types
from pathlib import Path

import pytest

from conftest import M
from dmstree import doc, package, ref, space
from nova import pack as packmod
from nova.agents.runner import fit_context
from nova.integrations import collabora as cool
from test_dms_fill_figures import SQUARE, rich
from test_dms_required_fields import dlib, dms  # noqa: F401 - dms is a fixture
from test_dms_templates import docx, para, sdt

ROOT = Path(__file__).resolve().parents[1]
GOOD = {"kind": "svg", "source": SQUARE.format("x"), "caption": "The route"}
CHART = {"kind": "chart", "source": {"type": "bar", "x": ["North", "South"], "series": [{"name": "Hours", "values": [3, 4]}]}}
TINY = {"kind": "svg", "source": ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 80" width="680" height="80">'
                                  '<text x="20" y="40" font-size="6">Intake desk</text></svg>')}
EXAMPLE = '{"approach": {"kind": "dot", "source": "digraph { a -> b }"}}'


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib


def test_each_bad_figure_is_named_with_why_and_the_good_ones_are_kept_as_given(lib):
    """Undo: give up on the lot at the first wrong one, or skip ``figures.check``, and this fails."""
    given = {"a": GOOD, "tiny": TINY, "b": CHART, "photo": {"kind": "photo", "source": "x"}, "words": "a picture, please",
             "extra": {**GOOD, "width": 3}, "long": {**GOOD, "caption": "x" * 301}, "elsewhere": GOOD, "narrow": GOOD}
    takes = [t for t in given if t not in ("elsewhere", "narrow")]
    good, bad = lib.templates.sort_figures(f"```json\n{json.dumps(given)}\n```", takes, [*takes, "narrow"])
    assert list(good) == ["a", "b"] and good == {"a": GOOD, "b": CHART}
    why = dict(bad)
    assert [t for t, _ in bad] == ["tiny", "photo", "words", "extra", "long", "elsewhere", "narrow"]
    assert "too small to read" in why["tiny"] and "font size of at least" in why["tiny"]
    assert "kind must be one of" in why["photo"] and "give {kind, source, caption}" in why["words"]
    assert "width is not part of a figure" in why["extra"] and "at most 300 characters" in why["long"]
    assert why["elsewhere"].startswith("not a field of this chunk; a figure goes under one of: a, tiny, b")
    assert why["narrow"].startswith("that field cannot take a figure; a figure goes under one of: a, tiny, b")
    assert lib.templates.sort_figures(given, takes, [*takes, "narrow"]) == (good, bad)     # already an object
    assert lib.templates.sort_figures({"a": GOOD}, [], ["a"])[1] == [("a", "that field cannot take a figure; no field of this chunk takes one.")]


@pytest.mark.parametrize("raw", [None, "", "  ", "{}", "[]", "null", {}])
def test_no_figures_is_nothing_to_sort(lib, raw):
    assert lib.templates.sort_figures(raw, ["a"]) == ({}, [])


@pytest.mark.parametrize("raw, said", [("not JSON", "a JSON object"), ("[1]", "not a list or a single value"),
                                       ("7", "not a list or a single value"), (7, "not a list or a single value"),
                                       (["a"], "not a list or a single value"), ("[" * 100_000, "a JSON object"),
                                       (b"\xff\x00", "a JSON object")],
                         ids=["words", "list", "number", "int", "python-list", "brackets-without-end", "bytes"])
def test_an_answer_that_is_wrong_as_a_whole_is_said_once_and_never_raises(lib, raw, said):
    good, bad = lib.templates.sort_figures(raw, ["a"])
    assert good == {} and [t for t, _ in bad] == [""] and said in bad[0][1]


def test_one_figure_whose_json_breaks_costs_no_other(lib):
    """The usual slip: the double quotes of a DOT label not escaped. Undo: give up on a text that is not JSON as a whole."""
    whole = json.dumps({"a": GOOD, "b": {"kind": "dot", "source": "SRC"}, "c": CHART})
    broken = whole.replace("SRC", 'digraph { x [label="Intake desk"] }')
    good, bad = lib.templates.sort_figures(broken, ["a", "b", "c"])
    assert good == {"a": GOOD, "c": CHART}
    ((tag, why),) = bad
    assert tag == "b" and "its JSON breaks, after " in why and "[label=" in why and "double quote" in why
    good, bad = lib.templates.sort_figures(whole[:-40], ["a", "b", "c"])          # an answer that ends too soon
    assert "a" in good and "c" not in good and "c" in dict(bad)                    # (b is found wrong only where Graphviz is there to draw it)
    assert lib.templates.sort_figures(json.dumps({"a": GOOD}) + " There it is.", ["a"]) == ({"a": GOOD}, [])


def test_a_source_may_hold_its_line_breaks_as_they_are(lib):
    """JSON inside a JSON answer: the outer one turns the inner \\n into a line break. Undo: read the text strictly."""
    lines = GOOD["source"].replace("><", ">\n\t<")
    raw = '{"a": {"kind": "svg", "source": "%s"}}' % lines.replace('"', '\\"')
    assert "\n" in raw and lib.templates.sort_figures(raw, ["a"]) == ({"a": {"kind": "svg", "source": lines}}, [])
    assert lib.templates._figures_read(raw) == {"a": {"kind": "svg", "source": lines}}     # as the fill itself reads it


def test_a_source_that_cannot_be_drawn_is_a_bad_figure_and_never_raises(lib):
    deep = {"type": "bar"}
    for _ in range(3000):
        deep = {"x": deep}
    given = {t: {"kind": k, "source": s} for t, k, s in (("a", "chart", deep), ("b", "svg", None), ("c", ["dot"], "x"),
                                                         ("d", "svg", "\ud800"))}
    good, bad = lib.templates.sort_figures(given, list(given))
    assert good == {} and [t for t, _ in bad] == ["a", "b", "c", "d"] and all(w for _, w in bad)


def test_only_so_many_figures_are_looked_at_as_one_fill_draws(lib, monkeypatch):
    """Undo: check every entry and a writer's hundred figures are all drawn inside the caller's transaction."""
    looked = []
    monkeypatch.setattr(lib.figures, "check", lambda kind, source, width_pt=468, *, timeout=None: looked.append(kind) or [])
    tags = [f"f{i}" for i in range(lib.templates.MAX_FIGURES + 2)]
    good, bad = lib.templates.sort_figures({t: CHART for t in tags}, tags)
    assert list(good) == tags[:-2] and len(looked) == lib.templates.MAX_FIGURES
    assert bad == [(t, "a fill draws at most 12 figures.") for t in tags[-2:]]


def test_graphviz_has_so_long_over_all_the_figures_of_one_sorting(lib, monkeypatch):
    """A clock that each check moves on: the first graph may take what dot may, later ones what is left, and no less than a
    little. Undo: give each its full time and twelve slow graphs hold the caller two minutes."""
    now, given = [100.0], []
    monkeypatch.setattr(lib.templates, "time", types.SimpleNamespace(monotonic=lambda: now[0]))

    def check(kind, source, width_pt=468, *, timeout=None):
        given.append(timeout)
        now[0] += 6
        return []
    monkeypatch.setattr(lib.figures, "check", check)
    tags = ["a", "b", "c", "d"]
    lib.templates.sort_figures({t: CHART for t in tags}, tags)
    assert given == [10.0, 9.0, 3.0, 1.0]


def test_check_s_time_limit_is_the_one_dot_is_given(lib, monkeypatch):
    given = []

    def dot(source, timeout):
        given.append(timeout)
        return SQUARE.format("x").encode()
    monkeypatch.setattr(lib.figures, "_draw_dot", dot)
    assert lib.figures.check("dot", "digraph { a }", timeout=2.5) == [] and lib.figures.check("dot", "digraph { a }") == []
    assert given == [2.5, None]


def test_sorting_makes_no_png_and_writes_nothing(lib, monkeypatch):
    def never(*a, **kw):
        raise AssertionError("sorting converts nothing")
    monkeypatch.setenv("NOVA_COLLABORA_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(cool, "convert", never)
    assert lib.templates.sort_figures({"a": CHART}, ["a"]) == ({"a": CHART}, [])


# ------------------------------------------------------------------------------------------------------- the guide, shown
def shown_for(h, title: str, data: bytes) -> dict:
    """What ``dms-next-to-fill`` shows of a new package holding one document, ``data``."""
    pkg = package(h, f"{title} pack", space(h, title))
    doc(h, "sam", title, pkg, (f"{title}.docx", data))
    run = {"id": "run-chunk", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": ref(pkg), "started_by": "sam"}
    return h.pack.providers["dms-next-to-fill"](h.engine, run, None, M(h, "sam"))


def test_the_drawing_guide_is_shown_once_after_the_fields_when_one_can_take_a_figure_and_not_otherwise(dms):
    """Undo: leave the guide out, give it with every chunk, or put it on the end of the form, and this fails."""
    h = dms
    plain = shown_for(h, "Plain", docx(para("Name: ", sdt(1, "name", "Name"))))
    assert plain["tags"] == ["name"] and "figure_guide" not in plain and "figure_tags" not in plain
    got = shown_for(h, "Plan", docx(para("Name: ", sdt(1, "name", "Name")), rich(2, "approach"), rich(3, "steps")))
    guide = dlib(h).figures.GUIDE
    assert got["figure_tags"] == ["approach", "steps"] and got["figure_guide"] == guide
    keys = list(got)
    assert keys.index("form") < keys.index("figure_guide") and "Drawing a figure" not in got["form"]
    assert json.dumps(got).count("Drawing a figure") == 1


def test_a_chunk_cut_to_a_model_s_window_keeps_the_guide_whole(dms):
    """Each long text is cut from its end. Undo: put the guide on the end of the form and it is what goes, mid-sentence."""
    h = dms
    words = "Say what the work is and who does it. " * 10
    got = shown_for(h, "Long", docx(*[rich(i, f"part{i}", words) for i in range(1, 21)]))
    assert len(got["form"]) > 2 * len(got["figure_guide"])
    entry = {"provider:dms-next-to-fill": got}
    cut = fit_context(entry, len(json.dumps(entry)) - len(got["figure_guide"]))["provider:dms-next-to-fill"]
    assert "(cut: the first" in cut["form"] and cut["figure_guide"] == got["figure_guide"] and cut["figure_tags"] == got["figure_tags"]


def test_the_guide_s_example_goes_into_a_json_answer_as_it_is(lib):
    """A source is a string inside a JSON answer, where each double quote has to be escaped. Undo: write the example's
    attributes with double quotes."""
    guide = lib.figures.GUIDE
    example = guide[guide.index("<svg xmlns"):guide.rindex("</svg>") + 6]
    assert '"' not in example and "rankdir=TB" in guide and "3 to 8 boxes" in guide
