"""What the browser does in each scene: a video's directions file (directions/<slug>.toml).

    [org]                         # the organization the build sets up (`nova init --overlay <overlay> --owner <name>`)
    overlay = "openteams"         # an overlay's directory, or the name of an example under overlays/
    owner = {id = "ana", name = "Ana Ng"}   # the first owner; init makes the id from the name, and the build
                                  # stops if it is not this one
    theme = "light"               # every person's Appearance ("light" or "dark"; a [[people]] theme overrides it)
    [[people]]                    # added by the owner after init, in this order; no passphrase is ever written here
    id = "priya"
    name = "Priya Rao"
    groups = ["sbir-lead"]        # held-back groups are approved by the owner
    sign = ["omar", "kayla"]      # who types a passphrase on camera (default: every scene's member); every person's
                                  # has a passphrase for the recording (a final build)
    ack = ["omar", "kayla"]       # whose notices from the demo's seed are cleared first (default: every scene's member)
    dev = false                   # serve the hub as it is used: people sign in with their passphrase (default: true)
    portal = {member = "client-portal", issuer = "anne"}   # the portal beside the hub, for a portal scene
    track = ["Received", "Triage", "Investigation", "Closed"]  # the stage strip's chips (a stage step brings it up)
                                  # or levels (a nested strip): [{name = "Batch", stages = [...]}, ...], outermost first;
                                  # a step then says `stage = "Accepted", level = "Batch"` (DIRECTIONS.md)
    track_name = "Complaint"      # shown at the strip's left (optional; a step's own track takes its own track_name)
    lower_at = "top"              # where a lower third goes: "bottom" (the default), "top" or its foot's px up
    theme = "light"               # the video's look: "dark" (the series', the default) or "light" (pipeline/themes.py)
    pace = 1.5                    # this video's pace (pipeline/pace.py; default 1.5; build.py --pace overrides it)

    [scene.4]
    min = 18                      # --live only: the scene is at least this long (seconds); the pauses take the extra
    lower_at = 420                # this scene's lower thirds (else the top-level lower_at)
    prep = [{goto = "/records/Complaint/new"}]          # before the recording starts: not on screen
    steps = [
      {at = 1, box = 1},                                 # as sentence 1 starts: callout 1 of the scene
      {at = 2, type = "SpiroLite handle overheated", into = "css=input[name=summary]"},
      {at = 5, click = "Create", nav = true},
      {at = 5, after = true, box = 2, on = "css=.state"},  # after sentence 5 is spoken; `on` overrides the target
      {at = 5, hold = 1.5},                              # 1.5 s more silence after sentence 5 (at = "end": before
    ]                                                    # the scene's tail); the only silence a director adds

A target is text on the page (the smallest visible element holding it; in an open dialog, only the dialog), or
"A && B" (the smallest holding both: a History row by its step and its person), "exact=..." for the whole text of an
element, "row=..." for a field by its label (with its value or box), or "css=..." for a selector.

Actions: goto, click (nav: it loads a page; dialog: it opens one), type (into, cps, end: from the end of the text,
newline), fill, select (into), check, passphrase (a member: theirs, typed into the dialog's passphrase box), scroll (a
target, or pixels), top, box (a callout's number; on), unbox (a number or "all"), point, press, wait (seconds of the
recording, at the video's pace: a slow stretch the conform may speed up; never a silence), hold (seconds of silence
after its sentence, or at "end": the timeline waits, and the screen with it; divided by the video's pace, as every
silence that is not the voice's own is), reload,
agents (true: the agents work until nothing is left for them; an agent's id: one visit of that one; prep only), expect ({key, field, value}: the hub must
hold it, or the build stops), ack (members), card (true: the scene's title card, as its "Title card" shot words it, or
[title, line, ...]; laid over the page, which shows when it goes), uncard (the card fades, 0.6 s), lower (a lower third's words, up
across pages until lower = "" takes it down; lower_at: where, from this step on in the scene), inset (a PDF's page or
a text file laid over the page until inset = false or the scene ends: pipeline/inset.py; a callout boxes a part of it
by an inset= target), switch (a member: a cut to them, signed in, on the page `to` names),
cut (a list of actions done off camera, quickly: the video cuts from before them to after them), stage (a chip of the
stage strip lit, the ones before it ticked; it stays across pages), track (a new strip, named by track_name; true:
the top-level one; []: taken down; one step may give track and stage together), tick (true: the hub's schedules run
once, as cron runs them, `nova tick`; in a prep or a cut), page (the stand-in outside page moves to a stage: "rfi",
"draft-rfp", "draft-rfp-reflowed" or "final-rfp"; in a prep or a cut; the hub must be served with reach), attach (a file from the video's files folder,
out/v3/<slug>/files/, put on a form's file box: into, else the page's or the open dialog's).

A scene with no directions signs in as its member, opens its page's /path, and boxes its callouts in turn as its
sentences are spoken, each on its quoted text.
"""
from __future__ import annotations

import datetime
import re
import tomllib
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"   # the invented files a rehearsal may use

from . import inset as INS
from . import loading as LOAD
from .office import Office
from .org import org, people, theme  # noqa: F401  (the [org] table; its own module so it needs no browser)
from . import split as SP
from .themes import theme_of
from .errors import Failed


def fill_in(text: str) -> str:
    """{today} and {today+N}: dates as the hub's forms take them (the recording's own day, so every clock the hub
    counts from it is real)."""
    def date(m):
        return (datetime.date.today() + datetime.timedelta(days=int(m.group(1) or 0))).isoformat()
    return re.sub(r"\{today(?:\+(\d+))?\}", date, text)


def title_card(scene) -> tuple[str, list[str]]:
    """The scene's title card: the quoted words of its shot that starts "Title card", the first being the title
    ("Title / line / line" in one quote is the same card)."""
    for shot in scene.shots:
        if re.match(r"\s*Title card\b", shot):
            quoted = [p for q in re.findall(r'"([^"]+)"', shot) for p in q.split(" / ")]
            if quoted:
                return quoted[0], quoted[1:]
    raise SystemExit(f"scene {scene.n}: a card action, but no shot is a title card with its words quoted")


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text()
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        line = re.search(r"at line (\d+)", str(e))
        at = text.splitlines()[int(line[1]) - 1].strip() if line else ""
        raise SystemExit(f"{path}: not TOML: {e}" + (f"\n  the line: {at}" if at else "") +
                         "\n  An inline table ({...}) closes on the line it opens: an array inside it may run over"
                         " lines, but nothing after the array may. Write a long card as a table of its own,"
                         " [scene.N.card], a key a line (DIRECTIONS.md, Story cards).") from None


TOP = {"final_org", "rehearsal_org", "org", "people", "theme", "sign", "ack", "dev", "portal", "track", "track_name", "lower_at", "pace", "load", "scene"}  # a directions file's keys
PACES = (0.75, 2.5)  # the paces a directions file may set
SCENE = {"min", "prep", "steps", "card", "lower_at", "split"}  # a [scene.N] table's
TOP_OF = """([el, most]) => { const r = el.getBoundingClientRect(), d = document.createElement('div');
  d.style.cssText = `position:absolute;left:${r.x + scrollX}px;top:${r.y + scrollY}px;width:${r.width}px;` +
    `height:${Math.min(r.height, most)}px;pointer-events:none;background:none;border:0`;
  document.body.appendChild(d); return d; }"""  # a box's `most`
LOWER_PX = (250, 900)  # a lower_at in px: its foot's height, from just over the captions (overlay.js) to near the top


def lower_place(v, where: str):
    """A lower_at: "bottom", "top", or the lower third's foot's height above the screen's bottom in px."""
    if v in ("bottom", "top") or (isinstance(v, int) and not isinstance(v, bool) and LOWER_PX[0] <= v <= LOWER_PX[1]):
        return v
    raise SystemExit(f"{where}: lower_at = {v!r}: \"bottom\" (the default, its foot 290 px up), \"top\" (under the "
                     f"stage strip), or its foot's height in px, {LOWER_PX[0]} to {LOWER_PX[1]}")


def for_mode(directions: dict, rehearse: bool) -> dict:
    """The directions for one mode: a step with `only = "final"` is played in a final build alone, one with
    `only = "rehearsal"` in a rehearsal alone (a cut's steps too); the key is dropped. `final_org` is a final build's organization settings and `rehearsal_org` a rehearsal's: each mode
    gets its own as `final_org` (what the build merges), and a rehearsal without one gets none."""
    want = "rehearsal" if rehearse else "final"

    def keep(acts):
        out = []
        for a in acts or []:
            if isinstance(a, dict) and a.get("only") not in (None, want):
                continue
            if isinstance(a, dict):
                a = {k: v for k, v in a.items() if k != "only"}
                if isinstance(a.get("cut"), list):
                    a["cut"] = keep(a["cut"])
            out.append(a)
        return out
    out = {k: v for k, v in directions.items() if k not in ("final_org", "rehearsal_org")}
    if directions.get("rehearsal_org" if rehearse else "final_org"):
        out["final_org"] = directions["rehearsal_org" if rehearse else "final_org"]
    out["scene"] = {n: {**d, **{k: keep(d[k]) for k in ("prep", "steps") if k in d}} if isinstance(d, dict) else d
                    for n, d in (directions.get("scene") or {}).items()}
    return out


def lower_at(directions: dict, n: int):
    """Where scene n's lower thirds go as it starts: its own lower_at, else the top-level one, else "bottom"."""
    d = (directions.get("scene") or {}).get(str(n)) or {}
    return d.get("lower_at", directions.get("lower_at", "bottom"))


def check_file(directions: dict, scenes):
    """The file's own keys: a misspelt one (`step` for `steps`, a [scene.12] in a script of 11 scenes) stops the
    build before the hub starts, instead of being passed over."""
    if bad := sorted(set(directions) - TOP):
        raise SystemExit(f"the directions: no key {', '.join(bad)} at the top (its keys: {', '.join(sorted(TOP))})")
    LOAD.check(directions.get("load") or {})
    if "org" in directions:
        org(directions)
    people(directions)
    theme(directions.get("theme"))
    name = directions.get("track_name")
    if name is not None and (not isinstance(name, str) or not name.strip() or not directions.get("track")):
        raise SystemExit(f"track_name = {name!r}: the top-level strip's name, a word or two, with its track = [...]")
    theme_of(directions)
    if "lower_at" in directions:
        lower_place(directions["lower_at"], "the directions")
    if "pace" in directions:
        v = directions["pace"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not PACES[0] <= v <= PACES[1]:
            raise SystemExit(f"pace = {v!r}: a number from {PACES[0]} to {PACES[1]} (1.5, the series' pace: "
                             "pipeline/pace.py)")
    have = sorted(s.n for s in scenes)
    for n, d in (directions.get("scene") or {}).items():
        if not n.isdigit() or int(n) not in have:
            raise SystemExit(f"the directions have [scene.{n}], but the script's scenes are {have[0]} to {have[-1]}")
        if not isinstance(d, dict):
            raise SystemExit(f"[scene.{n}] is a table (min, prep, steps, card, lower_at)")
        if bad := sorted(set(d) - SCENE):
            raise SystemExit(f"[scene.{n}]: no key {', '.join(bad)} (a scene's keys: {', '.join(sorted(SCENE))})")
        if "lower_at" in d:
            lower_place(d["lower_at"], f"[scene.{n}]")
        if "split" in d:
            SP.check_split(n, d["split"], SP.signed_in(directions, scenes), next((s for s in scenes if s.n == int(n)), None))


def scene_steps(directions: dict, scene, n_sentences: int) -> tuple[list[dict], dict, float]:
    """(prep actions, {sentence: (during, after)} plus "end", minimum seconds) for one scene."""
    d = (directions.get("scene") or {}).get(str(scene.n))
    steps: dict = {}
    if d is None:
        prep = [{"goto": scene.path}] if scene.path else []
        m = len(scene.callouts)
        for i in range(m):
            at = min(n_sentences, 1 + round(i * n_sentences / max(1, m)))
            steps.setdefault(at, ([], []))[0].append({"unbox": "all"})
            steps[at][0].append({"box": i + 1})
        return prep, steps, 0.0
    check(scene.n, "prep", d.get("prep", []), d.get("split"))
    check(scene.n, "steps", d.get("steps", []), d.get("split"))
    for st in d.get("steps", []):
        at = st.get("at", 1)
        if at == "end":
            steps.setdefault("end", ([], []))[0].append(st)
            continue
        if not 1 <= int(at) <= n_sentences:
            raise SystemExit(f"scene {scene.n}: a step at sentence {at}, but the scene has {n_sentences}")
        # a hold comes after its sentence (on --live, Actor.run pauses there; on the timeline it is the plan's)
        steps.setdefault(int(at), ([], []))[1 if st.get("after") or "hold" in st else 0].append(st)
    return d.get("prep", []), steps, float(d.get("min", 0))


def holds(directions: dict, scene, n_sentences: int) -> dict:
    """A scene's holds, for its timeline (pace.plan): {sentence k (1-based): seconds of silence after it, "end":
    before the tail}. A hold after the last sentence is the end's. Several at one place add up."""
    d = (directions.get("scene") or {}).get(str(scene.n)) or {}
    out: dict = {}
    for st in d.get("steps", []):
        if isinstance(st, dict) and "hold" in st:
            at = st.get("at", 1)
            k = "end" if at == "end" or int(at) >= n_sentences else int(at)
            out[k] = out.get(k, 0.0) + float(st["hold"])
    return out


def _watched_page():
    import importlib.util
    spec = importlib.util.spec_from_file_location("watched_page", Path(__file__).parents[1] / "tools" / "watched_page.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# A step's keys that qualify its action, never the action itself.
MODIFIERS = ("at", "after", "pane", "on", "into", "nav", "dialog", "cps", "end", "newline", "exact", "to", "place",
             "track_name", "lower_at", "level", "only", "beside", "once", "most")
# The actions (Actor.run): each step names one.
VERBS = {"goto", "reload", "click", "point", "type", "fill", "passphrase", "select", "check", "scroll", "top", "box",
         "unbox", "card", "uncard", "lower", "switch", "cut", "press", "wait", "hold", "agents", "ack", "expect",
         "stage", "track", "tick", "page", "attach", "inset", "assign", "finish", "take", "propose", "clock", "uno", "retry", "export",
         "office", "write", "comment"}
PAGE_STAGES = tuple(_watched_page().STAGES)  # the stand-in page's stages (tools/watched_page.py)
HOLD_MOST = 6.0  # seconds: the longest hold (a longer silence loses the viewer: say it, or show something)
PAIRS = [{"track", "stage"}]  # the only actions one step may carry together: a new strip, and its stage lit
PLACES = ("above", "below", "left", "right")  # a box's `place`: the side of the box its label goes
# attach's target, to the file box itself: the input, a label's control, or the one inside what was found
FILE_INPUT = """e => { const n = Array.isArray(e) ? e[e.length - 1] : e;
  if (!n || !n.matches) return null;
  const file = x => x && x.matches && x.matches('input[type=file]') ? x : null;
  return file(n) || file(n.control) || n.querySelector('input[type=file]') || file((n.closest('label') || {}).control)
    || null; }"""
# an inset's pdf target, to the link it is, is in, or holds: [its address, its words]
LINK_OF = """e => { for (const n of (Array.isArray(e) ? e : [e])) {
    const a = n && n.matches && (n.matches('a[href]') ? n : (n.closest('a[href]') || n.querySelector('a[href]')));
    if (a) return [a.href, (a.innerText || '').trim()]; }
  return null; }"""


def uses_page(directions: dict) -> bool:
    """Whether any prep, step or cut moves the stand-in page, so the build serves the hub with reach."""
    def walk(acts):
        return any(isinstance(a, dict) and ("page" in a or walk(a.get("cut"))) for a in acts or [] if a)
    return any(isinstance(d, dict) and (walk(d.get("prep")) or walk(d.get("steps")))
               for d in (directions.get("scene") or {}).values())


def check(n: int, where: str, acts: list, split=None):
    """Every action names one known verb (a cut's too), so a typo stops the build before it records anything. split:
    the scene's two people, when it is split (a step's `pane` is for those scenes only)."""
    for act in acts:
        if isinstance(act, dict):
            SP.check_pane(n, where, act, split)
            SP.check_no_switch(n, where, act, split)
        verbs = [k for k in act if k not in MODIFIERS] if isinstance(act, dict) else []
        if (len(verbs) != 1 and set(verbs) not in PAIRS) or not set(verbs) <= VERBS:
            unknown = [k for k in verbs if k not in VERBS]
            raise SystemExit(f"scene {n}, {where}: {act!r}: " + (
                f"no action {', '.join(unknown)} (the actions: {', '.join(sorted(VERBS))})" if unknown else
                "no action in it" if not verbs else f"one action to a step, not {', '.join(verbs)}"))
        if "only" in act and act["only"] not in ("final", "rehearsal"):
            raise SystemExit(f"scene {n}, {where}: {act!r}: only = \"final\" or \"rehearsal\"")
        if "once" in act and (act["once"] is not True or where != "prep"):
            raise SystemExit(f"scene {n}, {where}: {act!r}: once = true marks a prep step that changes the hub's records "
                             "for good: left out with --prepared, when the shared install already holds what it does")
        if "most" in act and (verbs[0] != "box" or isinstance(act["most"], bool) or not isinstance(act["most"], int)
                              or act["most"] < 40):
            raise SystemExit(f"scene {n}, {where}: {act!r}: most goes with box: the px down a tall target it stops at")
        if verbs[0] == "office":
            v = act["office"]
            if v is not True and not (isinstance(v, dict) and v and set(v) <= {"zoom", "find"}):
                raise SystemExit(f"scene {n}, {where}: {act!r}: office = true, or {{zoom = 10, find = \"words\"}}")
        if verbs[0] == "write" and not (isinstance(act["write"], str) and act.get("beside")):
            raise SystemExit(f"scene {n}, {where}: {act!r}: write = \"text\", beside = \"words of the paragraph it ends\"")
        if verbs[0] == "comment":
            v = act["comment"]
            if not isinstance(v, dict) or not v.get("text") or not set(v) <= {"to", "text"}:
                raise SystemExit(f"scene {n}, {where}: {act!r}: comment = {{to = \"Name\", text = \"...\"}} (to: optional)")
        if "beside" in act and verbs[0] not in ("write", "comment"):
            raise SystemExit(f"scene {n}, {where}: {act!r}: beside goes with write or comment")
        if "place" in act and (verbs[0] != "box" or act["place"] not in PLACES):
            raise SystemExit(f"scene {n}, {where}: {act!r}: place goes with box, and is {', '.join(PLACES[:-1])} or "
                             f"{PLACES[-1]}")
        if "track_name" in act and (not isinstance(act.get("track"), list) or not act["track"]
                                    or not isinstance(act["track_name"], str) or not act["track_name"].strip()
                                    or isinstance(act["track"][0], dict)):
            raise SystemExit(f"scene {n}, {where}: {act!r}: track_name names a new one-level strip: it goes with "
                             "track = [...] of stage names (a nested strip's levels carry their own names)")
        if "level" in act and ("stage" not in verbs or not isinstance(act["level"], str) or not act["level"].strip()):
            raise SystemExit(f"scene {n}, {where}: {act!r}: level names the nested strip's level a stage is in: it "
                             "goes with stage in the same step")
        if "lower_at" in act:
            if verbs[0] != "lower":
                raise SystemExit(f"scene {n}, {where}: {act!r}: lower_at goes with lower (or in [scene.{n}], or at "
                                 "the top of the directions)")
            lower_place(act["lower_at"], f"scene {n}, {where}")
        if verbs[0] == "inset":
            INS.check(act["inset"], f"scene {n}, {where}")
        if verbs[0] == "hold":
            v = act["hold"]
            if where != "steps" or "after" in act:
                raise SystemExit(f"scene {n}, {where}: {act!r}: a hold is a step of its own, {{at = k, hold = s}}: "
                                 "the silence after sentence k (at = \"end\": before the tail); never in a prep or a "
                                 "cut, and never `after` (it always comes after its sentence)")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= HOLD_MOST:
                raise SystemExit(f"scene {n}, {where}: {act!r}: hold = seconds of silence, more than 0 and at most "
                                 f"{HOLD_MOST:g}")
        if verbs[0] == "tick" and (act["tick"] is not True or not (where == "prep" or where.endswith("in a cut"))):
            raise SystemExit(f"scene {n}, {where}: {act!r}: tick = true, in a prep or inside a cut (it runs off camera;"
                             " in a cut, reload after it so the page shows what it started)")
        if verbs[0] == "retry" and (act["retry"] is not True or not (where == "prep" or where.endswith("in a cut"))):
            raise SystemExit(f"scene {n}, {where}: {act!r}: retry = true, in a prep or inside a cut (it runs off camera)")
        if verbs[0] == "clock" and (act["clock"] is not True or not (where == "prep" or where.endswith("in a cut"))):
            raise SystemExit(f"scene {n}, {where}: {act!r}: clock = true, in a prep or inside a cut (it runs off camera)")
        if verbs[0] == "page" and (act["page"] not in PAGE_STAGES
                                   or not (where == "prep" or where.endswith("in a cut"))):
            raise SystemExit(f"scene {n}, {where}: {act!r}: page = {', '.join(PAGE_STAGES)}, in a prep or inside a cut "
                             "(the stand-in page changes off camera; reload or tick after it)")
        if verbs[0] == "attach":
            p = act["attach"]
            if not isinstance(p, str) or not p.strip() or p.startswith(("/", "~")) or ".." in Path(p).parts:
                raise SystemExit(f"scene {n}, {where}: {act!r}: attach names a file in the video's files folder "
                                 "(out/v3/<slug>/files/), by its path inside it")
        if verbs[0] == "cut":
            check(n, f"{where}, in a cut", act["cut"], split)


def attachments(directions: dict) -> list[str]:
    """Every file the directions attach (prep, steps and cuts), so a missing one stops the build before the hub."""
    out = []

    def walk(acts):
        for act in acts or []:
            if isinstance(act, dict):
                if isinstance(act.get("attach"), str):
                    out.append(act["attach"])
                if isinstance(act.get("cut"), list):
                    walk(act["cut"])
    for d in (directions.get("scene") or {}).values():
        if isinstance(d, dict):
            walk(d.get("prep"))
            walk(d.get("steps"))
    return sorted(set(out))


def verb_of(act) -> str | None:
    return next((k for k in act if k not in MODIFIERS), None) if isinstance(act, dict) else None


def in_order(prep: list, steps: dict) -> list[dict]:
    """A scene's actions in the order they run: prep, each sentence's (during, then after), then "end"."""
    out = list(prep)
    for k in sorted(x for x in steps if x != "end"):
        during, after = steps[k]
        out += during + after
    return out + list(steps.get("end", ([], []))[0])


def leaves(act) -> bool:
    """After this step the page is another (or another person's)."""
    v = verb_of(act)
    return (v in ("goto", "reload", "switch") or (v == "click" and bool(act.get("nav")))
            or (v == "cut" and any(leaves(x) for x in act["cut"])))


def ahead(order: list[dict], act: dict, callouts: list, most: int = 6) -> list[str]:
    """What a callout's label keeps clear of: the targets the scene shows, clicks, types into or scrolls to after this
    box while it is still up, up to and including the next callout's. It stops where this box comes down (an unbox of
    it, or "all") and where the page changes (goto, reload, switch, a click with nav, a cut that does one)."""
    i = next((i for i, x in enumerate(order) if x is act), None)
    if i is None:
        return []
    out = []
    for x in order[i + 1:]:
        v = verb_of(x)
        if v == "unbox" and str(x["unbox"]) in ("all", str(act.get("box"))):
            break
        if v == "box":
            n = int(x["box"])
            t = x.get("on") or (callouts[n - 1].target if 0 < n <= len(callouts) else None)
            if t:
                out.append(t)
            break
        if v in ("click", "point", "check"):
            out.append(x[v])
        elif v in ("type", "fill", "select", "passphrase", "attach"):
            t = x.get("into") or ("css=dialog[open] input[name=passphrase]" if v == "passphrase" else None)
            if t:
                out.append(t)
        elif v == "scroll" and isinstance(x[v], str):
            out.append(x[v])
        if leaves(x) or len(out) >= most:
            break
    return out


# ---- the stage strip (Recorder.strip): {track: [the chips], stage: the lit one or None, on: shown, name: its name}
# A nested strip adds levels: [{name, track, stage}, ...] (outermost first); track and stage then mirror the deepest
# level shown (the last one with a stage lit, else the first), whose chips the overlay draws.
def levels_of(t, where: str) -> list[dict] | None:
    """A track given as levels, [{name = "Batch", stages = [...]}, ...] -> [{name, track, stage: None}]; None for a
    plain list of stage names. Names and stages are unique and non-empty."""
    if not isinstance(t, list) or not t or not all(isinstance(x, dict) for x in t):
        return None
    names = []
    for lv in t:
        if set(lv) != {"name", "stages"} or not isinstance(lv["name"], str) or not lv["name"].strip() \
                or not isinstance(lv["stages"], list) or not lv["stages"] \
                or not all(isinstance(x, str) and x.strip() for x in lv["stages"]) \
                or len(set(lv["stages"])) != len(lv["stages"]):
            raise SystemExit(f"{where}: track = {t!r}: a level is {{name = \"...\", stages = [\"A\", \"B\"]}} (stages "
                             "each once)")
        names.append(lv["name"])
    if len(set(names)) != len(names):
        raise SystemExit(f"{where}: track = {t!r}: the levels' names are each once")
    return [{"name": lv["name"], "track": list(lv["stages"]), "stage": None} for lv in t]


def mirror(s: dict) -> dict:
    """Sets a nested strip's track and stage to the deepest level shown."""
    lv = s["levels"]
    deep = max([i for i, x in enumerate(lv) if x["stage"]] or [0])
    s.update(track=list(lv[deep]["track"]), stage=lv[deep]["stage"])
    return s


def new_track(s: dict, t, name, where: str) -> dict:
    """Puts the track t (stage names, or levels) on s, nothing lit."""
    lv = levels_of(t, where)
    if lv:
        s.update(levels=lv, name=None, on=True)
        return mirror(s)
    if not (isinstance(t, list) and all(isinstance(x, str) and x.strip() for x in t) and len(set(t)) == len(t)):
        raise SystemExit(f"{where}: track = {t!r}: a list of the stages' names (each once), a list of levels, "
                         "true, or []")
    s.pop("levels", None)
    s.update(track=list(t), stage=None, on=True, name=name)
    return s


def strip_after(state: dict, act: dict, default: list, where: str, default_name: str | None = None) -> dict:
    """The strip after one step. track = [...]: a new strip, nothing lit, named by the step's track_name (or not
    named); or levels (a nested strip). track = true: the directions' own `track` back, with their track_name.
    track = [] (or false): taken down (a later stage brings the same chips back). stage = "<name>": that chip lit
    and the ones before it ticked; it brings the strip up; on a nested strip, `level` says which level's chip (the
    levels inside it start again). A step with both sets the track, then the stage."""
    s = dict(state)
    if "track" in act:
        t = act["track"]
        if t is True:
            if not default:
                raise SystemExit(f"{where}: track = true, but the directions have no top-level track = [...]")
            new_track(s, default, default_name, where)
        elif t is False or t == []:
            s.update(stage=None, on=False)
            if s.get("levels"):
                s["levels"] = [{**x, "stage": None} for x in s["levels"]]
        else:
            new_track(s, t, act.get("track_name"), where)
    if "stage" in act:
        stage, level = act["stage"], act.get("level")
        if not s.get("track"):
            new_track(s, default, default_name, where) if default else None
        if not s.get("track"):
            raise SystemExit(f"{where}: stage = {stage!r}, but there is no strip: give track = [...] at the top of "
                             "the directions (or in this step)")
        if s.get("levels"):
            s["levels"] = [dict(x) for x in s["levels"]]
            names = [x["name"] for x in s["levels"]]
            if level is None and len(names) == 1:
                level = names[0]
            if level not in names:
                raise SystemExit(f"{where}: stage = {stage!r}: this strip has levels ({', '.join(map(repr, names))}); "
                                 f"say level = one of them (not {level!r})")
            i = names.index(level)
            if stage not in s["levels"][i]["track"]:
                raise SystemExit(f"{where}: stage = {stage!r} is not on level {level!r} "
                                 f"({', '.join(map(repr, s['levels'][i]['track']))})")
            unlit = [x["name"] for x in s["levels"][:i] if not x["stage"]]
            if unlit:
                raise SystemExit(f"{where}: stage = {stage!r} on level {level!r}, but the level outside it is not lit "
                                 f"yet: light {unlit[0]!r} first")
            s["levels"][i]["stage"] = stage
            for x in s["levels"][i + 1:]:
                x["stage"] = None
            mirror(s)
            s["on"] = True
        else:
            if level is not None:
                raise SystemExit(f"{where}: level = {level!r}, but the strip has one level: levels are given as "
                                 "track = [{name = ..., stages = [...]}, ...]")
            if stage not in s["track"]:
                raise SystemExit(f"{where}: stage = {stage!r} is not on the strip ({', '.join(map(repr, s['track']))})")
            s.update(stage=stage, on=True)
    return s


def strip_plan(directions: dict, scenes) -> dict[int, dict]:
    """The strip as each scene starts ({scene: state}), worked out from every scene's steps in order, so a scene
    recorded alone (--scenes) starts with the strip it has in the whole video; every `stage` is checked against its
    track before anything is recorded."""
    default, name = directions.get("track") or [], directions.get("track_name")
    if default:
        strip_after({}, {"track": default}, default, "the top-level track")  # its shape checked
        if isinstance(default[0], dict) and name is not None:
            raise SystemExit("track_name goes with a one-level track: a nested track's levels carry their own names")
    state = {"track": [], "stage": None, "on": False, "name": name}
    if default:
        state = new_track(state, default, name, "the top-level track")
        state["on"] = False
    plan = {}

    def walk(acts: list, where: str):
        nonlocal state
        for act in acts:
            if not isinstance(act, dict):
                continue
            if "track" in act or "stage" in act:
                state = strip_after(state, act, default, where, name)
            if isinstance(act.get("cut"), list):
                walk(act["cut"], where)
    for s in sorted(scenes, key=lambda x: x.n):
        plan[s.n] = dict(state)
        d = (directions.get("scene") or {}).get(str(s.n)) or {}
        walk(d.get("prep", []), f"scene {s.n}, prep")
        steps = d.get("steps", [])
        order = sorted(range(len(steps)), key=lambda i: (steps[i].get("at", 1) == "end", steps[i].get("at", 1)
                       if steps[i].get("at", 1) != "end" else 0, bool(steps[i].get("after")), i))
        walk([steps[i] for i in order], f"scene {s.n}, steps")
    return plan


class Actor:
    """Does one action on the recorder's page, the way a person would be seen doing it."""

    def __init__(self, rec, hub, scene, passphrases: dict, log=print, strict: bool = True, base: str | None = None,
                 standin: bool = False, track: list | None = None, order: list | None = None,
                 track_name: str | None = None, files: Path | None = None):
        self.rec, self.hub, self.scene, self.pw, self.log, self.strict = rec, hub, scene, passphrases, log, strict
        self.base = base or hub.base  # the portal's, for a scene on the portal
        self.track = track or []  # the directions' top-level track (the stage strip's chips)
        self.track_name = track_name  # and its name, at the strip's left
        self.files = files  # the video's files folder (out/v3/<slug>/files/): what attach puts on a form
        self.order = order or []  # the scene's actions as they run (in_order), for what a label keeps clear of
        self.pane = "left"  # a split scene: the pane a step with no `pane` of its own runs in (a cut's is its own)
        self.quiet = False  # inside a cut: no cursor, no pauses, nothing typed key by key
        self.misses: list[dict] = []  # every target not found: {sentence, action, target, what}
        self.labels: list[dict] = []  # each callout label that covers something: {sentence, callout, side, covers}
        # A rehearsal's agents are the stand-in, which answers otherwise than the real model: an `expect` it doesn't
        # meet is noted here ({sentence, key, field, got, want}), not failed. A record that isn't there still fails.
        self.standin = standin
        self.answers: list[dict] = []

    def miss(self, act: dict, target: str, what: str):
        self.misses.append({"sentence": self.rec.sentence, "action": {k: v for k, v in act.items() if k != "at"},
                            "target": target, "what": what})

    @property
    def page(self):
        return self.rec.page

    def el(self, target: str, clickable: bool = True, timeout: float = 15000, act: dict | None = None):
        """The target on the page: an element, or (a field's row=, not to be clicked) its label and value. Not there
        within `timeout`: the miss is noted and the take fails (Failed)."""
        from playwright.sync_api import TimeoutError as PageTimeout  # here: the directions check needs no browser
        try:
            if target.startswith("office="):  # in the office document open on the page: its words, or css: an element of the editor's
                doc, what = self.office(), target[7:]
                return doc.proxy(doc.element(what[4:], timeout) if what.startswith("css:") else doc.find(what))
            if target.startswith("css="):
                loc = self.page.locator(target[4:]).locator("visible=true").first
                loc.wait_for(state="visible", timeout=timeout)
                return loc.element_handle()
            h = self.page.wait_for_function("([t, c]) => window.__phv && __phv.el(t, c)", arg=[target, clickable],
                                            timeout=timeout)
            return h.as_element() or h
        except PageTimeout:
            if act is not None:
                self.miss(act, target, f"not on the page after {timeout / 1000:.0f}s")
            raise Failed(f"scene {self.scene.n}, sentence {self.rec.sentence}: nothing on the page matches "
                         f"{target!r}") from None

    def office(self) -> Office:
        return Office(self.page, f"scene {self.scene.n}, sentence {self.rec.sentence}")

    def type_out(self, text: str, cps: float = 24):
        self.page.keyboard.type(text, delay=0 if self.quiet else 1000 / cps * self.rec.slow)

    def show(self, h, cursor: bool = True):
        """Bring the element into view (smoothly) and move the cursor to it."""
        if self.quiet:
            h.scroll_into_view_if_needed()
            return self.page.evaluate("el => __phv.point(el)", h) if cursor else None
        # a proxy for a part of an office file is fixed where it was measured (Office.element has scrolled it into
        # view): scrolling the page now would move the file from under it
        inview = self.page.evaluate("el => el.classList.contains('phv-proxy') || __phv.inView(el)", h)
        if not inview:
            self.page.evaluate("el => __phv.scrollTo(el)", h)
            self.rec.pause(0.9)
        if cursor:
            x, y = self.page.evaluate("el => __phv.point(el)", h)
            self.page.evaluate("([x, y, ms]) => __phv.move(x, y, ms)", [x, y, round(650 * self.rec.slow)])
            self.rec.pause(0.7)
            return x, y

    def near(self, targets: list[str]) -> list:
        """The targets a label keeps clear of, for the overlay: a css= one found here (it may use Playwright's own
        selectors), the rest found by the overlay. Never waited for, never a miss: what isn't on the page is left out."""
        out = []
        for t in targets:
            if not t.startswith("css="):
                out.append(t)
                continue
            try:
                h = next((x for x in self.page.query_selector_all(t[4:]) if x.is_visible()), None)
            except Exception:  # noqa: BLE001 (a selector the page can't take keeps nothing clear)
                h = None
            if h is not None:
                out.append(h)
        return out

    def ripple(self, xy):
        if not self.quiet:
            self.page.evaluate("([x, y]) => __phv.ripple(x, y)", list(xy))

    def settle(self):
        self.page.wait_for_load_state("networkidle")
        self.page.evaluate("() => window.__phv && __phv.raise()")

    def run(self, act: dict):
        verb = next((k for k in act if k not in MODIFIERS), None)
        v = act.get(verb)
        if self.rec.split_names:
            self.rec.use(act.get("pane", self.pane))
        page = self.page
        if verb == "goto":
            self.rec.ready("page")  # what is up to read goes with the page: read first
            page.goto(self.base + v)
            self.settle()
        elif verb == "reload":
            self.rec.ready("page")
            page.reload()
            self.settle()
        elif verb in ("click", "point"):
            h = self.el(v, act=act)
            xy = self.show(h)
            if verb == "point":
                return
            self.ripple(xy)
            if act.get("nav"):
                self.rec.ready("page")
                with page.expect_navigation():
                    h.click()
                self.settle()
            else:
                h.click()
            if act.get("dialog"):  # open, and its form loaded (a diagram's has no submit button)
                page.wait_for_selector("dialog[open]")
                page.wait_for_function("() => { const d = document.querySelector('dialog[open]'); "
                                       "return d && !d.innerText.includes('Loading…'); }")
                self.settle()
        elif verb in ("type", "fill", "passphrase"):
            text = self.pw.get(v) if verb == "passphrase" else fill_in(v).replace("{page}", f"http://{self.hub.reach}/")
            into = act.get("into") or ("css=dialog[open] input[name=passphrase]" if verb == "passphrase" else None)
            if verb == "passphrase" and not text:
                raise Failed(f"{v} has no passphrase for this recording")
            if into:
                h = self.el(into, act=act)
                xy = self.show(h)
                self.ripple(xy)
                if verb == "fill" or self.quiet:
                    if h.evaluate("e => e.tagName === 'IFRAME'"):  # a document in an editor frame: filled in a quiet replay is not typed
                        return
                    h.fill(text)
                    return
                h.click()
            if act.get("end"):
                page.keyboard.press("Control+End")
            if act.get("newline"):
                page.keyboard.press("Enter")
            cps = act.get("cps", 14 if verb == "passphrase" else 24)  # at pace 1; the video's pace speeds it
            page.keyboard.type(text, delay=0 if self.quiet else 1000 / cps * self.rec.slow)
        elif verb == "select":
            h = self.el(act["into"], act=act)
            self.show(h)
            try:
                h.select_option(label=v, timeout=3000)
            except Exception:
                h.select_option(value=v)
        elif verb == "check":
            h = self.el(v, act=act)
            xy = self.show(h)
            self.ripple(xy)
            h.check()
        elif verb == "scroll":
            if isinstance(v, (int, float)):
                page.evaluate("y => window.scrollBy({top: y, behavior: 'smooth'})", v)
            else:
                page.evaluate("el => __phv.scrollTo(el)", self.el(v, clickable=False, act=act))
            self.rec.pause(1.0)
        elif verb == "top":
            page.evaluate("() => window.scrollTo({top: 0, behavior: 'smooth'})")
            self.rec.pause(0.9)
        elif verb == "box":
            c = self.scene.callouts[int(v) - 1]
            self.rec.ready([f"box:{int(v)}"])  # boxed again: the one up has been read first
            target = act.get("on") or c.target
            h = None
            if target:
                try:
                    h = self.el(target, clickable=False, timeout=5000)
                except Failed:
                    self.miss(act, target, "callout target not on the page after 5s" +
                              ("" if self.strict else "; its label was shown alone"))
                    if self.strict:
                        raise Failed(f"scene {self.scene.n}, sentence {self.rec.sentence}: callout {v} "
                                     f"({c.label!r}): nothing on the page matches {target!r}") from None
                    self.log(f"[warn] scene {self.scene.n}: callout {v}: {target!r} not found; label only")
            if h is not None:
                if act.get("most"):  # a tall target: its first px only, as an empty element laid over them
                    h = page.evaluate_handle(TOP_OF, [h, act["most"]]).as_element()
                self.show(h, cursor=False)
            opts = {"place": act.get("place"), "avoid": self.near(ahead(self.order, act, self.scene.callouts))}
            page.evaluate("([id, el, label, kind, opts]) => __phv.box(id, el, label, kind, opts)",
                          [int(v), h, c.label, c.kind, opts])
            self.rec.showing(f"box:{int(v)}", c.label)
            got = page.evaluate("id => __phv.label(id)", int(v)) if h is not None else None
            if got and got["covers"]:
                self.labels.append({"sentence": self.rec.sentence, "callout": int(v), "label": c.label,
                                    "side": got["side"], "covers": got["covers"]})
                self.log(f"[label] scene {self.scene.n}, callout {v}: its label ({got['side']}) covers "
                         f"{', '.join(got['covers'])}")
        elif verb == "unbox":
            self.rec.ready(self.rec.up("box:") if str(v) == "all" else [f"box:{int(v)}"])
            if str(v) == "all" and self.rec.split_names:  # ready() marked every box down: take them down in both panes
                for which in SP.PANES:
                    self.rec.use(which)
                    self.page.evaluate("id => __phv.unbox(id)", v)
                self.rec.use(act.get("pane", self.pane))
            else:
                page.evaluate("id => __phv.unbox(id)", v)
        elif verb == "card":
            if v is True:
                self.rec.cover(*title_card(self.scene))
            else:
                words = [v] if isinstance(v, str) else list(v)
                self.rec.cover(str(words[0]), [str(x) for x in words[1:]])
        elif verb == "uncard":
            self.rec.uncover()
        elif verb == "lower":
            if "lower_at" in act:  # its place from now on in this scene: one up moves there
                self.rec.lower_at(act["lower_at"])
            self.rec.ready(["lower"])
            page.evaluate("t => __phv.lower(t || null)", v)
            if v:
                self.rec.showing("lower", v)
        elif verb == "inset":
            if v is False:
                self.rec.inset(None)
                self.log(f"[inset] scene {self.scene.n}: taken down")
                return
            side, title = v.get("side", "right"), v.get("title")
            if "file" in v:
                path = INS.REPO / v["file"]
                if not path.is_file():
                    raise Failed(f"scene {self.scene.n}: inset file {v['file']!r}: the repository has no such file")
                state = INS.file_state(path, v["file"], v.get("lit", []), side, title)
            else:
                state = self.pdf_inset(act, v["pdf"], v.get("page", 1), side, title)
            self.rec.inset(state)
            self.log(f"[inset] scene {self.scene.n}: {v.get('file') or v.get('pdf')}"
                     + (f", page {v['page']}" if v.get("page", 1) != 1 else ""))
        elif verb in ("track", "stage"):
            self.rec.strip(strip_after(self.rec.strip_state, act, self.track, f"scene {self.scene.n}",
                                       self.track_name))
        elif verb == "attach":
            path = (self.files / v) if self.files else None
            if path is None or not path.is_file():
                raise Failed(f"scene {self.scene.n}: attach {v!r}: no such file in {self.files}")
            into = act.get("into") or ("css=dialog[open] input[type=file]" if page.query_selector("dialog[open]")
                                       else "css=input[type=file]")
            h = self.el(into, act=act)
            box = h.evaluate_handle(FILE_INPUT).as_element()
            if box is None:
                self.miss(act, into, "not a file box (nor a label or field holding one)")
                raise Failed(f"scene {self.scene.n}, sentence {self.rec.sentence}: {into!r} is not a file box")
            xy = self.show(h)
            self.ripple(xy)
            box.set_input_files(str(path))  # as if picked in the file chooser, which is never on screen
            self.log(f"[attach] scene {self.scene.n}: {v}")
            if not self.quiet:
                self.rec.pause(0.6)  # the file's name shows in the box
        elif verb == "tick":
            got = self.hub.tick()
            if got["started"] is None:
                self.log(f"[warn] scene {self.scene.n}: the tick's report, {got['line']!r}, is not one this reads")
            elif not got["started"]:  # what a scene ticks for: a scheduled run started (overdue flags alone aren't)
                c = self.hub.ctl("clock")
                rows = "; ".join(f"{x['workflow']} ({x['schedule']}): " + (
                    "fired in this slot already, or found nothing to start" if x["fired"] else
                    "due, but did not fire" if x["due"] else "not due yet") for x in c["schedules"]) or "none"
                raise Failed(f"scene {self.scene.n}: tick started no scheduled run ({got['line']}). The organization's "
                             f"clock is {c['now']} ({c['zone']}); its schedules: {rows}. A daily schedule fires once "
                             "a day, at or after its time (DIRECTIONS.md, tick)")
        elif verb == "office":  # the document open on the page: {zoom = 12, find = "words"}, or true for its furniture alone
            doc, want = self.office(), v if isinstance(v, dict) else {}
            doc.clear(want.get("zoom"))
            if want.get("find"):
                doc.find(want["find"])
        elif verb == "write":  # typed into the document, at the end of the paragraph that holds `beside`
            doc = self.office()
            doc.after(act["beside"])
            self.type_out(v, act.get("cps", 24))
        elif verb == "comment":  # a comment in the document, typed in the editor's own box: {to = "Name", text = "...", send = true}
            doc = self.office()
            if act.get("beside"):
                doc.find(act["beside"])
            doc.focus()
            doc.uno(".uno:InsertAnnotation")
            doc.post("Collapse_Notebookbar")
            doc.element(".cool-annotation .modify-annotation, .cool-annotation.modify-annotation-container")
            if v.get("to"):
                self.type_out("@" + v["to"][:4], act.get("cps", 24))
                row = doc.frame.locator("#mentionPopupList .ui-treeview-entry", has_text=v["to"]).first
                row.wait_for(state="visible", timeout=10000)  # the hub's own list of who may read the record
                if not self.quiet:
                    self.rec.pause(0.4)
                row.click()
            self.type_out(" " + v["text"] if v.get("to") else v["text"], act.get("cps", 24))
            h = doc.proxy(doc.element("[id^=annotation-save-]"))
            self.ripple(self.show(h) or (0, 0))
            doc.frame.locator("[id^=annotation-save-]").locator("visible=true").last.click()
            doc.uno(".uno:Save")  # the hub tells whoever is named when it keeps a save
            self.log(f"[comment] scene {self.scene.n}: {v.get('to') or ''} {v['text']!r}")
        elif verb == "uno":  # a command to the open document's editor: {command = ".uno:Save", args = {Text = "..."}}
            self.office().uno(v["command"], v.get("args"))
            self.log(f"[uno] scene {self.scene.n}: {v['command']}")
            if not self.quiet:
                self.rec.pause(1.0)
        elif verb == "clock":  # off camera: the hub's timers and collections run once (`nova tick`), whether or not a schedule is due
            got = self.hub.tick()
            self.log(f"[clock] scene {self.scene.n}: {got['line']}")
        elif verb == "export":  # off camera: the lead's export put on the batch's Export field ({batch = "SBIRB-1", file = "name in the files folder"})
            path = (self.files / v["file"]) if self.files else None
            if (not path or not path.is_file()) and self.standin and (FIXTURES / v["file"]).is_file():
                path = FIXTURES / v["file"]   # a rehearsal's own invented export
            if not path or not path.is_file():
                raise Failed(f"scene {self.scene.n}: export {v['file']!r}: no such file in {self.files}")
            self.log(f"[export] scene {self.scene.n}: {self.hub.ctl('export', v['batch'], str(path))}")
        elif verb == "retry":  # off camera: the wait after a failed read of the feed is over (the clock asks again at once)
            self.log(f"[retry] scene {self.scene.n}: {self.hub.ctl('retry')}")
        elif verb == "page":
            self.hub.page(v)
        elif verb == "assign":  # off camera: the lead's picks in the batch's Assignee drop-downs ({batch = "SBIRB-1", topics = {"1" = "ethan"}})
            self.hub.assign(v["batch"], [f"{t}={m}" for t, m in v["topics"].items()])
            self.log(f"[assign] scene {self.scene.n}: {v['batch']}: {v['topics']}")
        elif verb == "finish":  # off camera: the SME writes every field left, and sends the submission to management ({submission, sme, manager})
            self.hub.finish(v["submission"], v["sme"], v["manager"])
            self.log(f"[finish] scene {self.scene.n}: {v['submission']} finished by {v['sme']}, for {v['manager']}")
        elif verb == "take":  # off camera: the SME takes over a fill the analyst agent handed to people ({submission, sme})
            got = self.hub.ctl("take", v["submission"], v["sme"])
            self.log(f"[take] scene {self.scene.n}: {v['submission']}: {got}")
        elif verb == "propose":  # off camera: a change proposed from the chat, as the setup server's propose_change ({member, kind, id, ops, note})
            got = self.hub.propose(v["member"], {k: x for k, x in v.items() if k != "member"})
            self.log(f"[propose] scene {self.scene.n}: {v['id']} version {got['version']}: {got['link']}")
        elif verb == "switch":
            self.rec.ready("page")

            def go():
                self.rec.sign_in(v)
                if act.get("to"):
                    page.goto(self.base + act["to"])
                self.settle()
            self.rec.cut(go)
        elif verb == "cut":
            if leaves(act):
                self.rec.ready("page")

            def quietly():
                was, self.quiet, in_pane = self.quiet, True, self.pane
                self.pane = act.get("pane", self.pane)  # what is in the cut runs in the cut's pane
                try:
                    for each in v:
                        self.run(each)
                finally:
                    self.quiet, self.pane = was, in_pane
                self.settle()
            self.rec.cut(quietly)
        elif verb == "press":
            page.keyboard.press(v)
        elif verb == "wait":
            self.rec.pause(float(v))
        elif verb == "hold":  # the timeline's (pace.plan): on --live, the next sentence waits this much longer
            if not self.rec.timing:
                self.rec.pause(float(v))
        elif verb == "agents":
            self.hub.agents(None if v is True else v)
        elif verb == "ack":
            self.hub.ctl("ack", *v)
        elif verb == "expect":
            got = self.hub.record(v["key"])
            have = None if not got else got["record"].get(v["field"])
            want = v["value"]
            ok = (str(have) in [str(w) for w in want]) if isinstance(want, list) else str(have) == str(want)
            if not ok and got and self.standin:
                self.answers.append({"sentence": self.rec.sentence, "key": v["key"], "field": v["field"],
                                     "got": None if have is None else str(have), "want": want})
                self.log(f"[stand-in] scene {self.scene.n}: {v['key']}.{v['field']} is {have!r}, the stand-in's "
                         f"answer; the final build's agents must give {want!r}")
                return
            if not ok:
                raise Failed(f"scene {self.scene.n}: {v['key']}.{v['field']} is {have!r}, the scene needs {want!r}"
                             + ("" if got else f" ({v['key']} is not there)"))
            self.log(f"[ok] {v['key']}.{v['field']} = {have!r}")
        else:
            raise SystemExit(f"scene {self.scene.n}: unknown action {act}")

    def pdf_inset(self, act: dict, src: str, page: int, side: str, title: str | None) -> dict:
        """A PDF's page for the inset: from the files folder, or fetched from the hub as the person signed in (a target
        on the page: the link it is or holds; or a path), as their click on the link would open it."""
        where = f"scene {self.scene.n}, sentence {self.rec.sentence}: inset pdf {src!r}"
        if INS.pdf_from(src) == "file":
            path = (self.files / src) if self.files else None
            if path is None or not path.is_file():
                raise Failed(f"{where}: no such file in {self.files}")
            data, name = path.read_bytes(), path.name
        else:
            words = ""
            if INS.pdf_from(src) == "target":
                got = self.el(src, clickable=False, act=act).evaluate(LINK_OF)
                if not got:
                    self.miss(act, src, "no link there (a pdf target is the file's link, or holds it)")
                    raise Failed(f"{where}: no link there to fetch the file by")
                url, words = got
            else:
                url = self.base + src if src.startswith("/") else src
            r = self.page.request.get(url)
            data = r.body()
            if not r.ok or not data.startswith(b"%PDF"):
                raise Failed(f"{where}: {url} gave " + (f"HTTP {r.status}" if not r.ok else
                                                        f"no PDF ({r.headers.get('content-type')})"))
            name = INS.pdf_name(r.headers.get("content-disposition"), words or url.rsplit("/", 1)[-1])
        room = self.page.evaluate("() => __phv.insetRoom()")
        try:
            return INS.pdf_state(data, page, title or name, side, room)
        except INS.Unreadable as e:
            raise Failed(f"{where}: {e}") from None
