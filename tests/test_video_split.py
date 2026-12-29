"""The video pipeline's split scenes (marketing/videos/pipeline/split.py, split.js, recorder.py, directions.py): two
people side by side in one frame. The joining is drawn by the browser (split.js), so it is tested in the headless
Chrome every browser test uses; the rest is plain Python. The test of the recorder itself needs the video venv's
libraries (playwright, numpy) and skips without them."""
from __future__ import annotations

import base64
import http.server
import importlib
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tests.chrome_helper import chrome_json

VIDEOS = Path(__file__).resolve().parent.parent / "marketing" / "videos"


def _load(name: str, stub: bool = False):
    """marketing/videos/pipeline/<name>: its own imports are only needed by the tests that use them. stub: the video
    venv's libraries this machine lacks (playwright, numpy, soundfile) are stood in for, for the tests that drive no
    browser and no audio (the recorder's wiring, the directions' check), so CI runs them."""
    sys.path.insert(0, str(VIDEOS))
    stubbed, before = [], set(sys.modules)
    if stub:
        for mod in ("playwright", "playwright.sync_api", "numpy", "soundfile"):
            try:
                importlib.import_module(mod)
            except ImportError:
                sys.modules[mod] = MagicMock(name=mod)
                stubbed.append(mod)
    try:
        return importlib.import_module(f"pipeline.{name}")
    finally:
        sys.path.remove(str(VIDEOS))
        for mod in stubbed:
            sys.modules.pop(mod, None)
        if stubbed:  # nothing newly imported stays bound to the stand-ins
            for mod in set(sys.modules) - before:
                if mod.startswith("pipeline."):
                    sys.modules.pop(mod, None)


SP = _load("split")


def scene(n, member="ethan", portal=False):
    return SimpleNamespace(n=n, member=member, portal=portal)


# ------------------------------------------------------------------------------------------------ merge
def test_merge_joins_each_change_with_the_other_pane_as_it_was():
    left = [("l0", 0.0), ("l1", 1.0)]
    right = [("r0", 0.0), ("r1", 0.5), ("r2", 2.0)]
    assert SP.merge(left, right) == [("l0", "r0", 0.0), ("l0", "r1", 0.5), ("l1", "r1", 1.0), ("l1", "r2", 2.0)]


def test_merge_makes_one_frame_of_two_changes_at_one_moment():
    assert SP.merge([("l0", 0.0), ("l1", 1.0)], [("r0", 0.0), ("r1", 1.0)]) == [("l0", "r0", 0.0), ("l1", "r1", 1.0)]


def test_merge_waits_for_both_panes_to_have_a_frame():
    assert SP.merge([("l0", 0.0), ("l1", 0.2)], [("r0", 0.5)]) == [("l1", "r0", 0.5)]


def test_merge_shows_the_settled_frame_of_a_burst():
    left = [("l0", 0.0), ("l1", 0.01), ("l2", 0.02)]
    assert SP.merge(left, [("r0", 0.0)]) == [("l0", "r0", 0.0), ("l1", "r0", 0.01), ("l2", "r0", 0.02)]
    left = [("l0", 0.0), ("l1", 1.0)]
    right = [("r0", 0.0), ("r1", 1.01), ("r2", 2.0)]  # r1 is a settled state: shown, not held back to 2.0
    assert SP.merge(left, right) == [("l0", "r0", 0.0), ("l1", "r0", 1.0), ("l1", "r1", 1.01), ("l1", "r2", 2.0)]


def test_merge_shows_one_pane_burst_at_its_own_time_while_the_other_stays_still():
    left = [("l0", 0.0), ("l1", 1.0), ("l2", 1.016), ("l3", 1.032)]  # a dialog opens and settles at 1.032
    right = [("r0", 0.0), ("r1", 5.0), ("r2", 5.5)]
    got = SP.merge(left, right)
    assert ("l3", "r0", 1.032) in got  # the left pane's final frame, at its own time, not at 5.0
    assert [t for *_, t in got if t < 5.0] == [0.0, 1.0, 1.016, 1.032]


# ------------------------------------------------------------------------------------------------ directions
def test_split_names_two_different_signed_in_people():
    signed = {"ethan", "chloe"}
    SP.check_split(7, ["ethan", "chloe"], signed, scene(7))
    for bad in (["ethan"], ["ethan", "ethan"], ["ethan", "chloe", "priya"], "ethan", [1, 2], ["ethan", ""]):
        with pytest.raises(SystemExit, match="two different people"):
            SP.check_split(7, bad, signed, scene(7))
    with pytest.raises(SystemExit, match="priya is not signed in"):
        SP.check_split(7, ["ethan", "priya"], signed, scene(7))


def test_split_is_for_a_hub_scene():
    with pytest.raises(SystemExit, match="card or on the portal"):
        SP.check_split(7, ["ethan", "chloe"], {"ethan", "chloe"}, scene(7, member=None))
    with pytest.raises(SystemExit, match="card or on the portal"):
        SP.check_split(7, ["ethan", "chloe"], {"ethan", "chloe"}, scene(7, portal=True))


def test_signed_in_is_sign_people_and_scene_members():
    d = {"sign": ["a"], "people": [{"id": "b", "name": "B"}]}
    assert SP.signed_in(d, [scene(1, "c"), scene(2, None)]) == {"a", "b", "c"}


def test_pane_is_left_or_right_and_only_in_a_split_scene():
    SP.check_pane(7, "steps", {"at": 1, "click": "x", "pane": "right"}, ["a", "b"])
    SP.check_pane(7, "steps", {"at": 1, "click": "x"}, None)
    with pytest.raises(SystemExit, match="pane goes in a split scene"):
        SP.check_pane(7, "steps", {"at": 1, "click": "x", "pane": "left"}, None)
    with pytest.raises(SystemExit, match='"left" or "right"'):
        SP.check_pane(7, "steps", {"at": 1, "click": "x", "pane": "middle"}, ["a", "b"])


def test_labels_are_the_peoples_names_else_their_ids():
    d = {"people": [{"id": "ethan", "name": "Ethan Gray"}]}
    assert SP.labels(d, ["ethan", "chloe-ng"]) == ["Ethan Gray", "Chloe Ng"]


def test_the_directions_check_reads_split_and_pane():
    D = _load("directions", stub=True)
    scenes = [scene(7, "ethan"), scene(8, "chloe")]
    ok = {"scene": {"7": {"split": ["ethan", "chloe"],
                          "steps": [{"at": 1, "click": "css=a", "pane": "right"},
                                    {"at": 1, "cut": [{"goto": "/x", "pane": "left"}], "pane": "right"}]}}}
    D.check_file(ok, scenes)
    D.scene_steps(ok, scenes[0], 3)
    with pytest.raises(SystemExit, match="priya is not signed in"):
        D.check_file({"scene": {"7": {"split": ["ethan", "priya"]}}}, scenes)
    with pytest.raises(SystemExit, match="pane goes in a split scene"):
        D.scene_steps({"scene": {"8": {"steps": [{"at": 1, "click": "css=a", "pane": "left"}]}}}, scenes[1], 3)
    with pytest.raises(SystemExit, match="pane goes in a split scene"):  # the pane inside a cut is checked too
        D.scene_steps({"scene": {"8": {"steps": [{"at": 1, "cut": [{"goto": "/x", "pane": "left"}]}]}}}, scenes[1], 3)


# ------------------------------------------------------------------------------------------------ the joined frame
PAGE = """<!doctype html><meta charset=utf-8><pre id=out></pre><script>
%s
const lay = %s;
const sw = (color) => { const c = document.createElement('canvas'); c.width = lay.pane; c.height = lay.h - lay.label;
  const g = c.getContext('2d'); g.fillStyle = color; g.fillRect(0, 0, c.width, c.height);
  const u = c.toDataURL('image/jpeg', 0.95); return u.slice(u.indexOf(',') + 1); };
(async () => {
  try {
    const out = await __split.compose(sw('#ff0000'), sw('#0000ff'), ['Ethan', 'Chloe'], lay);
    const img = new Image(); await new Promise((ok) => { img.onload = ok; img.src = 'data:image/jpeg;base64,' + out; });
    const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
    const g = c.getContext('2d'); g.drawImage(img, 0, 0);
    const at = (x, y) => [...g.getImageData(x, y, 1, 1).data].slice(0, 3);
    document.getElementById('out').textContent = JSON.stringify({size: [img.width, img.height],
      left: at(300, 600), right: at(1500, 600), divider: at(960, 600), bar: at(10, 5),
      inner_left: at(940, 600), inner_right: at(980, 600)});
  } catch (e) { document.getElementById('out').textContent = JSON.stringify({error: String(e)}); }
})();
</script>"""


@pytest.mark.integration   # a browser
def test_the_joined_frame_has_each_page_on_its_side_a_divider_and_names():
    doc = PAGE % ((VIDEOS / "pipeline" / "split.js").read_text(), json.dumps(SP.layout()))
    got = chrome_json(doc=doc, budget=5000)
    assert got["size"] == [1920, 1080]
    red, blue = lambda p: p[0] > 200 and p[1] < 60 and p[2] < 60, lambda p: p[2] > 200 and p[0] < 60 and p[1] < 60
    assert red(got["left"]) and blue(got["right"])
    assert red(got["inner_left"]) and blue(got["inner_right"])  # the pages reach the divider's edge
    assert all(abs(c - w) < 30 for c, w in zip(got["divider"], (100, 116, 139)))  # and the divider is on the seam
    assert not red(got["bar"]) and not blue(got["bar"])  # the bar above a pane is not the page


# ------------------------------------------------------------------------------------------------ the recorder
class TwoPeople(http.server.BaseHTTPRequestHandler):
    """/login?as=<id> sets that person's cookie; /page is red for ethan and blue for chloe: two cookies, two pages."""
    COLORS = {"ethan": "#ff0000", "chloe": "#0000ff"}

    def do_GET(self):
        path, _, query = self.path.partition("?")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        if path == "/login":
            self.send_header("Set-Cookie", f"who={query.removeprefix('as=')}; Path=/")
            body = "signed in"
        else:
            who = (self.headers.get("Cookie") or "").removeprefix("who=")
            body = f"<body style='margin:0;background:{self.COLORS.get(who, '#00ff00')}'><h1>{who}</h1>"
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


def test_a_split_scene_records_two_signed_in_people_side_by_side(tmp_path):
    pytest.importorskip("numpy")
    pytest.importorskip("soundfile")
    pytest.importorskip("playwright")
    R = _load("recorder")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TwoPeople)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    rec = R.Recorder(base, tmp_path / "frames", log=lambda *a: None, dev=True)
    try:
        rec.open_split(["ethan", "chloe"], ["Ethan", "Chloe"])
        rec.sign_in_split()
        for which in ("left", "right"):
            rec.use(which)
            rec.page.goto(base + "/page")
        rec.use("left")

        def become_chloe():  # a step in the left pane: this person's cookie changes, and their page with it
            rec.page.goto(base + "/login?as=chloe")
            rec.page.goto(base + "/page")
        shot = rec.scene("split", [0.4], [], {1: ([become_chloe], [])}, lead=0.2, tail=0.2, run=lambda act: act())
        assert len(shot.frames) > 1
        probe = rec.browser.new_page()

        def pixels(path, points):
            b64 = base64.b64encode(Path(path).read_bytes()).decode()
            return probe.evaluate("""async ([b64, pts]) => { const i = new Image(); i.src = 'data:image/jpeg;base64,' + b64;
                await i.decode(); const c = document.createElement('canvas'); c.width = i.width; c.height = i.height;
                const g = c.getContext('2d'); g.drawImage(i, 0, 0);
                return [[i.width, i.height], ...pts.map(([x, y]) => [...g.getImageData(x, y, 1, 1).data].slice(0, 3))]; }""",
                                  [b64, points])
        first, last = (pixels(shot.frames[k][0], [[480, 700], [1440, 700]]) for k in (0, -1))
        assert first[0] == [1920, 1080] and last[0] == [1920, 1080]
        (lr, lg, lb), (rr, rg, rb) = first[1], first[2]
        assert lr > 200 and lb < 60  # the left pane is ethan's page: red
        assert rb > 200 and rr < 60  # the right pane is chloe's: blue, on the same frame
        (lr, lg, lb), (rr, rg, rb) = last[1], last[2]
        assert lb > 200 and lr < 60  # the left pane's page then changed (a step in the left pane): chloe's cookie
        assert rb > 200 and rr < 60  # while the right pane was left as it was
        assert [t for _, t in shot.frames] == sorted(t for _, t in shot.frames)
    finally:
        rec.close()
        srv.shutdown()


def test_a_step_runs_in_its_pane_left_by_default_and_a_cut_keeps_its_own():
    D = _load("directions", stub=True)
    pressed = []

    class Page:
        def __init__(self, name):
            self.keyboard = SimpleNamespace(press=lambda key: pressed.append((name, key)))

    class Rec:
        split_names = ["ethan", "chloe"]
        timing = False
        pane = None

        def __init__(self):
            self.pages = {"left": Page("left"), "right": Page("right")}

        def use(self, which):
            self.pane = which

        @property
        def page(self):
            return self.pages[self.pane]

        def settle(self):
            pass

        def cut(self, fn):
            fn()

    rec = Rec()
    actor = D.Actor(rec, SimpleNamespace(base="http://x"), scene(7), {})
    actor.settle = lambda: None
    actor.run({"press": "a"})
    actor.run({"press": "b", "pane": "right"})
    actor.run({"press": "c"})
    actor.run({"cut": [{"press": "d"}, {"press": "e", "pane": "left"}], "pane": "right"})
    actor.run({"press": "f"})
    assert pressed == [("left", "a"), ("right", "b"), ("left", "c"), ("right", "d"), ("left", "e"), ("left", "f")]


def test_unbox_all_takes_the_callouts_down_in_both_panes():
    D = _load("directions", stub=True)
    called = []

    class Page:
        def __init__(self, name):
            self.evaluate = lambda js, arg=None: called.append((name, js.split("__phv.")[-1], arg))

    class Rec:
        split_names = ["ethan", "chloe"]
        timing = False
        pane = None

        def __init__(self):
            self.pages = {"left": Page("left"), "right": Page("right")}

        def use(self, which):
            self.pane = which

        @property
        def page(self):
            return self.pages[self.pane]

        def up(self, prefix):
            return []

        def ready(self, keys=None):
            pass

    actor = D.Actor(Rec(), SimpleNamespace(base="http://x"), scene(7), {})
    actor.run({"unbox": "all"})
    assert called == [("left", "unbox(id)", "all"), ("right", "unbox(id)", "all")]
    called.clear()
    actor.run({"unbox": 2, "pane": "right"})  # a numbered one stays in its pane
    assert called == [("right", "unbox(id)", 2)]


def test_switch_is_refused_in_a_split_scene_and_ordinary_elsewhere():
    D = _load("directions", stub=True)
    with pytest.raises(SystemExit, match="switch is not for a split scene"):
        D.check(7, "steps", [{"at": 1, "switch": "chloe"}], ["ethan", "chloe"])
    with pytest.raises(SystemExit, match="switch is not for a split scene"):  # in a cut too
        D.check(7, "steps", [{"at": 1, "cut": [{"switch": "chloe"}]}], ["ethan", "chloe"])
    D.check(7, "steps", [{"at": 1, "switch": "chloe"}], None)


def _bare_recorder():
    """A Recorder with no browser: the wiring of its kept scripts and panes, on fake contexts."""
    R = _load("recorder", stub=True)

    class Ctx:
        def __init__(self):
            self.scripts = []

        def add_init_script(self, script=None, path=None):
            handle = SimpleNamespace(src=script or path, closed=False)
            handle.close = lambda: setattr(handle, "closed", True)
            self.scripts.append(handle)
            return handle

        def new_page(self):
            return MagicMock()

        def new_cdp_session(self, page):
            return MagicMock()

    rec = object.__new__(R.Recorder)
    rec.log = lambda *a: None
    rec.theme = "dark"
    rec._kept, rec._frames, rec.fast = {}, None, False
    rec.strip_state = dict(R.NO_STRIP)
    rec.browser = SimpleNamespace(new_context=lambda **kw: Ctx())
    rec._context()
    return R, rec


def test_a_split_panes_kept_scripts_are_tracked_so_the_next_keep_takes_them_back():
    R, rec = _bare_recorder()
    rec.keep("lower_at", "window.__phvLowerAt = 'top';")
    rec.panes.append(rec._new_pane(960, 1048))  # the split opens after: the right pane gets what was kept
    right = rec.panes[1].ctx.scripts
    assert [h.src for h in right if "LowerAt" in str(h.src)] == ["window.__phvLowerAt = 'top';"]
    rec.keep("lower_at", "window.__phvLowerAt = 'bottom';")  # a step in the split scene: the old one goes everywhere
    assert [h.closed for h in right if "'top'" in str(h.src)] == [True]
    assert [h.closed for h in rec.panes[0].ctx.scripts if "'top'" in str(h.src)] == [True]
    assert [h.closed for h in right if "'bottom'" in str(h.src)] == [False]


def test_the_stage_strip_is_kept_and_drawn_on_the_left_pane_only():
    R, rec = _bare_recorder()
    rec.panes.append(rec._new_pane(960, 1048))
    drawn = []
    for i, p in enumerate(rec.panes):
        p.page = SimpleNamespace(evaluate=lambda js, arg, i=i: drawn.append(i))
    rec.strip({"track": ["A", "B"], "stage": "A", "on": True, "name": None})
    assert drawn == [0]
    assert any("__phvStrip" in str(h.src) for h in rec.panes[0].ctx.scripts)
    assert not any("__phvStrip" in str(h.src) for h in rec.panes[1].ctx.scripts)
    rec.panes.append(rec._new_pane(960, 1048))  # a pane opened later doesn't get it either
    assert not any("__phvStrip" in str(h.src) for h in rec.panes[2].ctx.scripts)


def test_stubbed_loads_leave_no_pipeline_module_bound_to_the_stand_ins():
    _load("recorder", stub=True)
    if all(_importable(m) for m in ("playwright", "numpy", "soundfile")):
        pytest.skip("nothing is stubbed where the libraries are installed")
    left = [m for m in ("pipeline.recorder", "pipeline.pace", "pipeline.narration") if m in sys.modules]
    assert left == []


def _importable(mod):
    try:
        importlib.import_module(mod)
    except ImportError:
        return False
    return True
