"""The directions of the openteams-ceo video (marketing/videos/directions/openteams-ceo.toml), checked on Nova as it is today, with nothing
recorded. The month is walked as the video walks it, on an organization the video's own kit sets up: at each point the page a scene
opens must hold what that scene clicks, boxes and reads (``page_player``). The agents are the stand-ins, the topics, the documents and
the template are the invented fixtures, and nothing leaves this machine. What only a rehearsal can prove is listed (``ONLY_A_REHEARSAL``)."""
import contextlib
import importlib.util
import io
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from conftest import private_to
from page_player import Miss, Player, norm
from test_office import mock_cool  # noqa: F401 - a fixture: an office server that says what it can open
from test_sbir import drop_downs, filled, firm, kept  # noqa: F401 - firm is a fixture
from test_sbir_rw_list import _given_up
from test_sbir_submission import open_item

from nova import cli, filetext, mcp_client
from nova.hub import Hub
from nova.web.server import App

ROOT = Path(__file__).resolve().parents[1]
VIDEOS = ROOT / "marketing" / "videos"
FIXTURES = VIDEOS / "fixtures"
DIRECTIONS = VIDEOS / "directions" / "openteams-ceo.toml"
SCENES = 15   # of the script the directions follow, which its author has not yet put on main
WORKFLOWS = {"Batch": "sbir-batch", "Submission": "sbir-submission"}
RECORDS = {"Batch": "SBIRB-1", "Submission": "SBIR-1"}


@pytest.fixture(scope="module")
def kit():
    """The pipeline's modules, with stand-ins for the video venv's libraries where this machine has none of them."""
    before = dict(sys.modules)
    missing = [m for m in ("playwright", "numpy", "soundfile") if importlib.util.find_spec(m) is None]
    sys.modules.update({m: MagicMock(name=m) for m in missing + (["playwright.sync_api"] if "playwright" in missing else [])})
    sys.path[:0] = [str(VIDEOS), str(VIDEOS / "pipeline")]
    import hubctl
    from pipeline import directions, hub, loading, storycards
    yield SimpleNamespace(D=directions, hub=hub, loading=loading, cards=storycards, hubctl=hubctl)
    for p in (VIDEOS, VIDEOS / "pipeline"):
        sys.path.remove(str(p))
    for m in set(sys.modules) - set(before):
        if m.split(".")[0] in ("pipeline", "hubctl", "playwright", "numpy", "soundfile"):
            sys.modules.pop(m, None)


def load(kit, rehearse=True) -> dict:
    d = kit.D.load(DIRECTIONS)
    kit.D.check_file(d, [SimpleNamespace(n=n + 1, member="sarah", portal=False, callouts=[]) for n in range(SCENES)])
    return kit.D.for_mode(d, rehearse)


def steps_of(kit, directions, n: int) -> list[dict]:
    """A scene's actions in the order the recorder runs them, every key of them checked."""
    return kit.D.in_order(*kit.D.scene_steps(directions, SimpleNamespace(n=n, path=None, callouts=[]), 99)[:2])


def stage_names(wf: str, folder=ROOT / "modules" / "sbir" / "workflows") -> set[str]:
    """What a workflow calls its stages: each state's label, the phase several states share, and what it says as it starts."""
    d = json.loads((folder / f"{wf}.json").read_text(encoding="utf-8"))
    return {s[k] for s in d.get("state", []) for k in ("label", "phase") if s.get(k)} | {d["start"]["label"]}


class InProcess:
    """The kit's scratch hub (``pipeline/hub.py``) with its commands run in this process: the same commands, without a process each."""

    def __new__(cls, kit, tmp_path, name):
        def cli_(self, *args, timeout=None):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(["--state", str(self.state), *args])
            return out.getvalue()

        def ctl(self, cmd, *args, stdin=None):
            out, argv, said = io.StringIO(), sys.argv, sys.stdin
            sys.argv, sys.stdin = ["hubctl.py", "--state", str(self.state), cmd, *args], io.StringIO(stdin or "")
            try:
                with contextlib.redirect_stdout(out):
                    kit.hubctl.main()
            finally:
                sys.argv, sys.stdin = argv, said
            return json.loads(out.getvalue().strip().splitlines()[-1])
        kind = type("InProcess", (kit.hub.ScratchHub,), {"_cli": cli_, "ctl": ctl})
        return kind("pipe", "openteams", tmp_path / "out", log=lambda *_: None, db=name, state=tmp_path / "state", model="standin",
                    owner="Michael Thompson", owner_id="michael-thompson")


class Walk:
    """The scenes' steps, one after another, on the pages. What needs a screen or an office editor is passed over; a target in an
    office document is looked for in the words of the record's file, and a stage that is lit is compared with where the record is."""
    LOOKS = {"lower", "unbox", "hold", "wait", "top", "card", "uncard", "track"}

    def __init__(self, kit, scratch, app, passphrases):
        self.kit, self.scratch, self.app, self.h, self.pw = kit, scratch, app, app.hub, passphrases
        self.panes = {"left": Player(app, "sarah")}
        self.missed: list[str] = []

    def scene(self, directions, n):
        split = directions["scene"][str(n)].get("split")
        member = {4: "sarah", 5: "sarah", 6: "sarah", 7: "ethan", 11: "sarah", 12: "sophie"}.get(n)   # the script's "sign in as"
        if member and self.panes["left"].member != member:
            self.panes["left"] = Player(self.app, member)
        if split:
            self.panes = {p: Player(self.app, who) for p, who in zip(("left", "right"), split)}
        for act in steps_of(self.kit, directions, n):
            for a in act["cut"] if "cut" in act else [act]:
                try:
                    self.do(a, self.panes[a.get("pane") or act.get("pane") or "left"])
                except Miss as e:
                    self.missed.append(f"scene {n}, {a}: {e}")
                    if not self.kit.D.verb_of(a) in ("box", "point", "scroll", "office", "write", "comment", "stage"):
                        raise AssertionError("\n".join(self.missed)) from None
        self.panes = {"left": self.panes["left"]}

    def file_words(self, p) -> str:
        ref = self.h.find_key(None, p.path.strip("/").split("?")[0].split("/")[-1])
        ref = ref["ref"] if ref and "ref" in ref else p.path.split("/records/")[-1].split("?")[0]
        att = self.h.records.read(*ref.split("/", 1))["file"]
        return norm(filetext.text_of(self.h.db.get_file(att["blob"])[0], att["name"], att["contentType"], max_chars=None))

    def in_file(self, p, words):
        if norm(words) not in self.file_words(p):
            raise Miss(f"the document on {p.path} does not say {words!r}")

    def do(self, a, p):
        verb = self.kit.D.verb_of(a)
        v = a[verb]
        if verb in self.LOOKS:
            return
        target = a.get("on") if verb == "box" else v
        if verb in ("box", "point", "scroll"):
            if not isinstance(target, str) or target in ONLY_A_REHEARSAL:
                return
            if target.startswith("office="):
                return self.in_file(p, target[7:])
            p.find(target)
        elif verb == "stage":
            self.stage(v, a.get("level"))
        elif verb == "goto":
            p.goto(v)
        elif verb == "switch":
            p.member = v
            p.goto(a["to"])
        elif verb == "reload":
            p.goto(p.path)
        elif verb == "click":
            if v not in ONLY_A_REHEARSAL:
                p.click(v, nav=bool(a.get("nav")), dialog=bool(a.get("dialog")))
                self.settle()
                if a.get("nav"):
                    p.goto(p.path)   # what the hub did at once after the move, as the page shows it when it is loaded again
        elif verb in ("fill", "type"):
            p.fill(a["into"], v.replace("{page}", f"http://{self.scratch.reach}/"))
        elif verb == "passphrase":
            p.fill("css=dialog[open] input[name=passphrase]", self.pw[v])
        elif verb == "select":
            p.choose(a["into"], v)
        elif verb == "office":
            if isinstance(v, dict) and v.get("find"):
                self.in_file(p, v["find"])
        elif verb in ("write", "comment"):
            self.in_file(p, a["beside"])
        elif verb in ("clock", "tick"):
            self.scratch.tick()
        elif verb == "agents":
            self.scratch.agents(None if v is True else v)
        elif verb == "page":
            self.scratch.page(v)
        elif verb == "retry":
            self.scratch.ctl("retry")
        elif verb == "export":
            self.scratch.ctl("export", v["batch"], str(FIXTURES / v["file"]))
        elif verb == "assign":
            self.scratch.assign(v["batch"], [f"{t}={m}" for t, m in v["topics"].items()])
        elif verb == "take":
            self.scratch.ctl("take", v["submission"], v["sme"])
        elif verb == "finish":
            self.scratch.finish(v["submission"], v["sme"], v["manager"])
        elif verb == "propose":
            self.scratch.propose(v["member"], {k: x for k, x in v.items() if k != "member"})
        else:
            raise AssertionError(f"a step this walk does not play: {a}")
        self.settle()

    def settle(self):
        """What the served hub's own workers run right after a move."""
        self.h.sync_modules()
        self.h.engine.run_jobs()

    def stage(self, label, level):
        if level not in RECORDS:
            return
        looks = Player(self.app, "sarah")   # the lead, who reads both
        looks.goto("/" + RECORDS[level])
        now = looks.find("css=section.wf-strip li.wfs-now").text.removeprefix("Now: ")
        if label not in now.split(" · "):
            raise Miss(f"the strip lights {label!r} while {RECORDS[level]} is at {now!r}")


# What the walk passes over. Besides these targets, only a rehearsal shows: that what is typed and commented in the editor lands beside the
# words the step names (the walk checks the words are in the file), the split screen, each target seen on the screen and its label clear of
# others, the cards' look, and how long each step takes.
ONLY_A_REHEARSAL = {
    "office=css:.cool-annotation:has-text('reads the web')": "the agent's answer in the comment's own thread, drawn by the editor",
}


@pytest.fixture
def filmed(kit, tmp_path, monkeypatch, mock_cool):  # noqa: F811
    """The organization as ``build.py --rehearse`` sets it up, in the order it does, and its pages."""
    name = f"scratch_pipe_ceo_{os.getpid()}"
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_DEFAULT_MODEL", "standin")
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://hub.test")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    directions = load(kit)
    scratch = InProcess(kit, tmp_path, name)
    try:
        scratch.init()
        scratch.people(kit.D.people(directions), directions["theme"])
        scratch.load(kit.loading.plan(directions, True))
        scratch.ctl("settings", json.dumps(directions["final_org"]))
        scratch.ctl("standin")
        words = scratch.passphrases([p["id"] for p in directions["people"]])
        scratch.ctl("ack", *directions["ack"])
        scratch.serve_page()
        h = Hub(tmp_path / "state")
        h.jobs_async = True
        with mcp_client._allow_for_tests(scratch.reach):
            yield directions, Walk(kit, scratch, App(h, dev=True), words)
    finally:
        scratch.stop()


# ------------------------------------------------------------------------------------------------------------ the file itself
@pytest.mark.parametrize("rehearse", [True, False])
def test_the_directions_pass_the_recorder_s_own_checks_in_both_modes(kit, rehearse, monkeypatch):
    d = load(kit, rehearse)
    scenes = [SimpleNamespace(n=n + 1) for n in range(SCENES)]
    assert sorted(map(int, d["scene"])) == [s.n for s in scenes]
    assert set(kit.D.strip_plan(d, scenes)) == {s.n for s in scenes}
    for n, scene in d["scene"].items():
        if "card" in scene:
            assert kit.cards.html(scene["card"], d["theme"])
        else:
            assert steps_of(kit, d, int(n))
    assert d["final_org"]["sbir"] == {"agencies": ["DOD"]}   # the export's path, in a rehearsal as in a final build
    prep = [kit.D.verb_of(a) for a in d["scene"]["5"]["prep"]]
    assert prep.index("export") < prep.index("clock")   # attached before the clock collects: SBIR.gov is asked nothing
    if rehearse:
        assert Path(kit.loading.plan(d, True)["template"]["path"]).is_relative_to(FIXTURES)
    else:
        for name in ("NOVA_VIDEO_DOCS", "NOVA_VIDEO_TEMPLATE"):
            monkeypatch.delenv(name, raising=False)
        with pytest.raises(SystemExit, match="NOVA_VIDEO_DOCS is not set"):
            kit.loading.plan(d, False)


def test_the_strip_and_the_cards_name_the_stages_as_the_workflows_do(kit):
    d = load(kit)
    for level in d["track"]:
        wf = WORKFLOWS[level["name"]]
        assert set(level["stages"]) <= stage_names(wf) | stage_names(WORKFLOWS["Batch"]), level["name"]
    for lane, wf in zip(d["scene"]["3"]["card"]["lanes"], WORKFLOWS.values(), strict=True):
        assert {s["name"] for s in lane["states"]} <= stage_names(wf) | stage_names(WORKFLOWS["Batch"]), lane["name"]
    template = stage_names("dms-template", ROOT / "modules" / "dms" / "workflows")
    page, own = d["scene"]["10"]["card"]["lanes"]
    assert {"Draft", "In review", "Released"} <= template & {s["name"] for s in own["states"]}
    assert "Update the template" in [s["name"] for s in page["states"]]
    stages = {f["name"]: f for f in json.loads((ROOT / "modules/sbir/types/SolicitationPage.json").read_text())["field"]}["stage"]
    track = next(a["track"] for a in steps_of(kit, d, 11) if a.get("track"))
    assert track == list(stages["labels"].values())


def test_everything_in_the_video_s_fixtures_says_it_is_invented():
    """The rehearsal's topics, documents and templates: each file says so in its own words, and an address in one never resolves."""
    said = 0
    for p in sorted(x for x in FIXTURES.rglob("*") if x.is_file()):
        text = p.read_text() if p.suffix == ".csv" else filetext.text_of(p.read_bytes(), p.name, "")
        assert "invented" in (text or "").lower(), p.name
        assert all(host.endswith(".invalid") for host in re.findall(r"https?://([^/\s,]+)", text)), p.name
        said += 1
    assert said >= 9


# ------------------------------------------------------------------------------------------------------------ the story
@pytest.mark.integration   # a process of its own on the database
def test_every_step_of_the_story_finds_its_place_on_today_s_pages(kit, filmed):
    directions, walk = filmed
    pages = next(m.module for m in walk.h.pack.modules if m.id == "sbir").lib.pages
    assert {s["name"]: private_to(walk.h, s) for s in walk.h.records.search("Space", limit=None)} == {   # what the kit loaded is private, as the work is
        name: ([], sorted(pages.space_roles(templates))) for name, templates in (("SBIR Documents", False), ("SBIR Templates", True))}
    for n in range(4, 14):
        if n != 10:
            walk.scene(directions, n)
    assert walk.missed == []


# ------------------------------------------------------------------------------------------------------------ what the kit does off camera
def test_the_kit_picks_a_topics_sme_in_the_batchs_word_file(kit, firm):  # noqa: F811
    ref = kept(firm)
    key, before = firm.key_of(ref), drop_downs(firm, ref)
    first, second = list(before)[:2]
    who = next(value for _, value in before[first]["items"] if value)
    kit.hubctl.assign_topics(firm, key, [f"1={who}", f"{second.split('/')[-1]}={who}"])   # by its place, and by its number
    after = drop_downs(firm, ref)
    assert after[first]["value"] == who and after[second]["value"] == who
    assert {t: f["value"] for t, f in after.items() if t not in (first, second)} == {t: f["value"] for t, f in before.items() if t not in (first, second)}
    with pytest.raises(SystemExit, match="no topic '99'"):
        kit.hubctl.assign_topics(firm, key, [f"99={who}"])


def test_the_sme_takes_over_a_fill_the_analyst_agent_gave_up_and_the_submission_goes_on_to_them(kit, firm, monkeypatch):  # noqa: F811
    """``hubctl take``: every field still open is left for a person, in red, by the SME, and one more pass of the agents hands the
    submission to them. Asked for again, or when nothing waits with the SME, it changes nothing."""
    ref, _ = _given_up(firm)
    key, pf = firm.key_of(ref), next(m.module for m in firm.pack.modules if m.id == "dms").lib.package_fields

    def ctl(*args):
        monkeypatch.setattr(sys, "argv", ["hubctl.py", "--state", "unused", *args])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            kit.hubctl.main()
        return json.loads(out.getvalue().strip().splitlines()[-1])
    monkeypatch.setattr(kit.hubctl, "hub", lambda state: firm)
    monkeypatch.setenv("NOVA_DATABASE_NAME", "scratch_pipe_unused")   # the kit's commands refuse any other name
    states = lambda: [f["state"] for _, d in pf.package_documents(firm, ref) for f in pf.document_fields(firm, d) or []]   # noqa: E731
    was_open = sum(s != "filled" for s in states())
    got = ctl("take", key, "chloe")
    assert got["taken"] is True and got["marked"] > 0
    assert was_open and sum(s == "marked" for s in states()) == was_open
    assert open_item(firm, filled(firm, ref), "finish")["assignee"] == "chloe"   # the agents work on until it is with the SME
    assert ctl("take", key, "chloe") == {"taken": False, "marked": 0}
    assert ctl("finish", key, "chloe", "daniel")["sent"] is True
    assert set(states()) == {"filled"}
