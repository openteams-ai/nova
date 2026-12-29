"""The video pipeline's stage strip, one level or nested ("Monthly check > Batch > Submission"): the directions that
describe it (parsed and checked before anything is recorded) and the overlay that draws it, run on a static page.
The pipeline imports a browser driver and the recorder (numpy, soundfile) at the top; stand-ins are put there, since
only the directions' own checks run here."""

import http.server
import json
import os
import sys
import threading
import types

import pytest

from chrome_helper import chrome_json

VIDEOS = os.path.join(os.path.dirname(__file__), "..", "marketing", "videos")
OVERLAY = os.path.join(VIDEOS, "pipeline", "overlay.js")

LEVELS = [
    {"name": "Monthly check", "stages": ["Waiting", "Reviewing", "Done"]},
    {"name": "Batch", "stages": ["Draft", "Accepted", "Closed"]},
    {"name": "Submission", "stages": ["Drafting", "In review", "Filed"]},
]


@pytest.fixture()
def D(monkeypatch):
    stub = types.ModuleType("playwright.sync_api")
    stub.TimeoutError, stub.sync_playwright = TimeoutError, None
    if "playwright.sync_api" not in sys.modules:
        monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
        monkeypatch.setitem(sys.modules, "playwright.sync_api", stub)
    rec = types.ModuleType("pipeline.recorder")
    rec.Failed = RuntimeError
    monkeypatch.syspath_prepend(VIDEOS)
    for k in [k for k in sys.modules if k == "pipeline" or k.startswith("pipeline.")]:
        monkeypatch.delitem(sys.modules, k)
    import pipeline
    monkeypatch.setitem(sys.modules, "pipeline.recorder", rec)
    import pipeline.directions as d
    yield d
    for k in [k for k in sys.modules if k == "pipeline" or k.startswith("pipeline.")]:
        sys.modules.pop(k, None)


def test_one_level_strip_is_as_it_was(D):
    s = D.strip_after({}, {"track": ["A", "B", "C"], "track_name": "Order", "stage": "B"}, [], "t")
    assert s == {"track": ["A", "B", "C"], "stage": "B", "on": True, "name": "Order"}
    with pytest.raises(SystemExit, match="not on the strip"):
        D.strip_after(s, {"stage": "Z"}, [], "t")
    with pytest.raises(SystemExit, match="one level"):
        D.strip_after(s, {"stage": "C", "level": "Batch"}, [], "t")
    D.check(1, "steps", [{"stage": "B"}])


def test_nested_strip_levels_and_stages(D):
    s = D.strip_after({}, {"track": LEVELS}, [], "t")
    assert [x["name"] for x in s["levels"]] == ["Monthly check", "Batch", "Submission"]
    assert s["track"] == LEVELS[0]["stages"] and s["stage"] is None and s["on"]
    s = D.strip_after(s, {"stage": "Reviewing", "level": "Monthly check"}, [], "t")
    s = D.strip_after(s, {"stage": "Accepted", "level": "Batch"}, [], "t")
    assert s["track"] == LEVELS[1]["stages"] and s["stage"] == "Accepted"  # the deepest level lit is the one drawn
    s = D.strip_after(s, {"stage": "Drafting", "level": "Submission"}, [], "t")
    assert s["track"] == LEVELS[2]["stages"] and s["stage"] == "Drafting"
    assert [x["stage"] for x in s["levels"]] == ["Reviewing", "Accepted", "Drafting"]
    back = D.strip_after(s, {"stage": "Draft", "level": "Batch"}, [], "t")  # a new batch: the one inside starts again
    assert [x["stage"] for x in back["levels"]] == ["Reviewing", "Draft", None]
    assert [x["stage"] for x in s["levels"]] == ["Reviewing", "Accepted", "Drafting"]  # the earlier state untouched
    down = D.strip_after(s, {"track": []}, [], "t")
    assert not down["on"] and [x["stage"] for x in down["levels"]] == [None] * 3


def test_nested_strip_mistakes_stop_the_build(D):
    s = D.strip_after({}, {"track": LEVELS}, [], "t")
    with pytest.raises(SystemExit, match="say level"):
        D.strip_after(s, {"stage": "Draft"}, [], "t")
    with pytest.raises(SystemExit, match="say level"):
        D.strip_after(s, {"stage": "Draft", "level": "Nope"}, [], "t")
    with pytest.raises(SystemExit, match="not on level 'Batch'"):
        D.strip_after(s, {"stage": "Waiting", "level": "Batch"}, [], "t")
    with pytest.raises(SystemExit, match="a level is"):
        D.strip_after({}, {"track": [{"name": "A", "stages": []}]}, [], "t")
    with pytest.raises(SystemExit, match="names are each once"):
        D.strip_after({}, {"track": [LEVELS[0], LEVELS[0]]}, [], "t")
    with pytest.raises(SystemExit, match="goes with stage"):
        D.check(1, "steps", [{"click": "Go", "level": "Batch"}])
    with pytest.raises(SystemExit, match="track_name"):
        D.check(1, "steps", [{"track": LEVELS, "track_name": "X"}])
    D.check(1, "steps", [{"stage": "Draft", "level": "Batch"}, {"track": LEVELS}])


def test_top_level_nested_track_in_the_plan(D):
    class Scene:
        def __init__(self, n):
            self.n = n
    directions = {"track": LEVELS, "scene": {"1": {"steps": [
        {"at": 1, "stage": "Reviewing", "level": "Monthly check"}, {"at": 2, "stage": "Accepted", "level": "Batch"}]}}}
    D.check_file(directions, [Scene(1), Scene(2)])
    plan = D.strip_plan(directions, [Scene(1), Scene(2)])
    assert not plan[1]["on"] and plan[1]["levels"][1]["stage"] is None
    assert plan[2]["on"] and plan[2]["stage"] == "Accepted"
    inner_first = {"track": LEVELS, "scene": {"1": {"steps": [{"at": 1, "stage": "Accepted", "level": "Batch"}]}}}
    with pytest.raises(SystemExit, match="light 'Monthly check' first"):
        D.strip_plan(inner_first, [Scene(1)])
    with pytest.raises(SystemExit, match="one-level"):
        D.strip_plan({**directions, "track_name": "X"}, [Scene(1)])
    bad = {"track": LEVELS, "scene": {"1": {"steps": [{"at": 1, "stage": "Accepted"}]}}}
    with pytest.raises(SystemExit, match="say level"):
        D.strip_plan(bad, [Scene(1)])


PAGE = """<!doctype html><meta charset=utf-8><body><p>page</p><script>%s</script><script>%s</script><script>
window.requestAnimationFrame = (f) => setTimeout(() => f(performance.now()), 0);
const out = document.createElement('pre'); out.id = 'out'; document.body.appendChild(out);
try {
  const q = (sel, root) => [...(root || document.getElementById('phv-root')).querySelectorAll(sel)];
  __phv.strip(%s, false);
  const names = q('.phv-level-name').map(n => n.textContent);
  const chips = q('.phv-chip').map(c => [c.textContent.replace('\\u2713', ''), c.className]);
  const crumbs = q('.phv-level-stage').map(n => n.textContent);
  out.textContent = JSON.stringify({names, crumbs, chips});
} catch (e) { out.textContent = JSON.stringify({error: String(e && e.stack || e)}); }
</script>"""


def _drawn(state):
    """The page, served over http (the strip is never drawn on a file: page, as a card is), run in Chrome."""
    js = open(OVERLAY, encoding="utf-8").read()
    page = (PAGE % ("window.__phvStrip = %s;" % json.dumps(state), js, json.dumps(state))).encode()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        return chrome_json(url=f"http://127.0.0.1:{srv.server_port}/", window=(1600, 900))
    finally:
        srv.shutdown()
        srv.server_close()


NESTED = {"track": LEVELS[2]["stages"], "stage": "In review", "on": True, "name": None,
          "levels": [{"name": "Monthly check", "track": LEVELS[0]["stages"], "stage": "Reviewing"},
                     {"name": "Batch", "track": LEVELS[1]["stages"], "stage": "Accepted"},
                     {"name": "Submission", "track": LEVELS[2]["stages"], "stage": "In review"}]}


@pytest.mark.integration   # a browser
def test_overlay_draws_three_levels():
    got = _drawn(NESTED)
    assert got["names"] == ["Monthly check", "Batch", "Submission"]
    assert got["crumbs"] == ["Reviewing", "Accepted"]  # the outer levels as their current stage
    classes = {name: set(cls.split()) for name, cls in got["chips"]}
    assert [n for n, _ in got["chips"]] == ["Drafting", "In review", "Filed"]  # the innermost level's stages
    assert "done" in classes["Drafting"] and "now" in classes["In review"] and "future" in classes["Filed"]
    assert "future" not in classes["In review"] and "future" not in classes["Drafting"]


@pytest.mark.integration   # a browser
def test_overlay_shows_only_levels_reached_and_one_level_still_draws():
    two = json.loads(json.dumps(NESTED))
    two["levels"][2]["stage"] = None
    two.update(track=LEVELS[1]["stages"], stage="Accepted")
    got = _drawn(two)
    assert got["names"] == ["Monthly check", "Batch"]
    assert [n for n, _ in got["chips"]] == LEVELS[1]["stages"]
    flat = _drawn({"track": ["A", "B", "C"], "stage": "B", "on": True, "name": "Order"})
    assert flat["names"] == [] and [n for n, _ in flat["chips"]] == ["A", "B", "C"]
    assert "now" in flat["chips"][1][1] and "future" in flat["chips"][2][1]


def test_a_step_may_set_the_track_and_light_a_stage_of_a_level(D):
    both = {"track": LEVELS, "stage": "Waiting", "level": "Monthly check"}
    D.check(1, "steps", [both])
    s = D.strip_after({}, both, [], "t")
    assert [x["stage"] for x in s["levels"]] == ["Waiting", None, None]
    top = D.strip_after({}, {"track": True, "stage": "Reviewing", "level": "Monthly check"}, LEVELS, "t")
    assert top["stage"] == "Reviewing"
    D.check(1, "steps", [{"track": True, "stage": "Reviewing", "level": "Monthly check"}])
    with pytest.raises(SystemExit, match="goes with stage in the same step"):
        D.check(1, "steps", [{"track": LEVELS, "level": "Batch"}])


def test_an_inner_level_is_not_lit_while_an_outer_one_is_dark(D):
    s = D.strip_after({}, {"track": LEVELS}, [], "t")
    with pytest.raises(SystemExit, match="light 'Monthly check' first"):
        D.strip_after(s, {"stage": "Draft", "level": "Batch"}, [], "t")
    s = D.strip_after(s, {"stage": "Waiting", "level": "Monthly check"}, [], "t")
    with pytest.raises(SystemExit, match="light 'Batch' first"):
        D.strip_after(s, {"stage": "Drafting", "level": "Submission"}, [], "t")
    D.strip_after(s, {"stage": "Draft", "level": "Batch"}, [], "t")


def test_the_strip_css_holds_no_literal_colours():
    import re
    css = open(OVERLAY).read()
    css = css[css.index(".phv-strip{"):css.index(".phv-in{")]
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", css)
