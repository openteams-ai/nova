"""A still of every step of every story card: what the recording will hold on, before anything is recorded.

    LD_LIBRARY_PATH=<chromium libs> <video-venv>/bin/python marketing/videos/storycards_preview.py [NAME ...]

Writes out/v3/cards-preview/<name>-step<K>.png (K from 0, the card as it opens, to its last step, the finished
card) and <name>.html, the page itself. The cards are STORY.md's three examples (problem, map, recap), the problem
card with its clock, a chapter, a close and a title card, and every `[scene.N] card = {...}` in directions/*.toml
(named <slug>-scene<NN>). With --stress, also the long cases the cards must hold: a 60-character title,
70-character lines, seven stages, five items in a column. NAME limits it to the cards whose name starts so.

Each card is opened as the recorder opens it (headless Chromium, 1920x1080, the overlay on the page), built with
window.reveal(k) a step at a time, and measured at each step. A line marked [!] says what to look at: type under
30 px, something outside the frame's 5 percent margin, content lower than the captions leave free, a reveal() that
changed something when called again, or a finished card (a fresh page, reveal(1e9)) that is not the last step's
picture. A card from a directions file is listed against its scene's sentences, so its `reveal` can be read against
the words. The exit status is 1 when anything is marked.

No hub, no GPU, nothing recorded.
"""
import argparse
import json
import sys
import tomllib
from pathlib import Path

VIDEOS = Path(__file__).resolve().parent
sys.path.insert(0, str(VIDEOS))
from pipeline import storycards as SC  # noqa: E402
from pipeline import themes as T  # noqa: E402

OUT = VIDEOS / "out" / "v3" / "cards-preview"

# STORY.md's three examples, as written there.
PROBLEM = {"kind": "problem", "title": "A complaint comes in.", "lines": [
    "Someone writes it down.", "Someone works out how serious it is.",
    "Someone decides: does the regulator have to be told?", "Someone files the report. Within 30 days."],
    "foot": "Four inboxes. One spreadsheet. Whoever remembers to chase.",
    "reveal": [2, 2, 3, 3], "foot_at": 4}
MAP = {"kind": "map", "title": "Complaint handling", "stages": [
    {"name": "Triage", "who": "agent", "does": "reads and sorts it"},
    {"name": "Reportability", "who": "person", "does": "decides, and signs"},
    {"name": "Investigation", "who": "person", "does": "finds the cause"},
    {"name": "Reporting", "who": "agent", "does": "drafts; a person files"},
    {"name": "Closing", "who": "person", "does": "reviews, and signs"}],
    "between": "Schooner routes each step, opens its records and sets its deadline.",
    "reveal": "sentences"}
RECAP = {"kind": "recap", "title": "One complaint, start to finish", "columns": [
    {"who": "person", "head": "People", "items": ["3 decisions", "4 signatures"]},
    {"who": "agent", "head": "The agent", "items": ["1 reading", "2 drafts"]},
    {"who": "hub", "head": "Schooner", "items": ["Routed 7 steps", "Opened 3 records", "Set 6 deadlines",
                                                  "Wrote the audit trail"]}],
    "line": "Nobody chased anything.", "reveal": "sentences"}

EXAMPLES = {
    "problem": PROBLEM,
    # the same card timed to a scene of ten sentences as it is spoken, with its deadline at the right
    "problem-clock": {**PROBLEM, "clock": "30 days", "clock_at": 4, "reveal": [5, 6, 7, 8], "foot_at": 9},
    "map": MAP,
    "recap": RECAP,
    "chapter": {"kind": "chapter", "title": "The complaint opens a corrective action.",
                "line": "Closing it was the signature. Opening the action was Schooner.",
                "from": "Complaint handling", "to": "Corrective action"},
    "close": {"kind": "close"},
    "title": {"kind": "title", "title": "One core, packs and modules",
              "lines": [["Written to ISO 13485 and 21 CFR 820. You validate it for your own use.", "small"]]},
}
# what is spoken over an example, where the series fixes it: the close's line, as the build splits it
SPOKEN = {"close": ["Schooner.", "Agents prepare.", "People decide...", "Schooner does the rest."]}

LONG = "The quality manual says who reviews, releases and reports it"            # 60 characters
LINE = "Someone has to find the lot, count what is left and stop its use today"  # 70
assert (len(LONG), len(LINE)) == (60, 70)
STRESS = {
    "stress-problem": {"kind": "problem", "title": LONG, "lines": [LINE] * 5, "foot": LINE, "clock": "30 days"},
    "stress-problem-plain": {"kind": "problem", "title": LONG, "lines": [LINE] * 5, "foot": LINE},
    "stress-map": {"kind": "map", "title": LONG, "stages": [
        {"name": "Received", "who": "person", "does": "written down as it was told"},
        {"name": "Triage", "who": "agent", "does": "reads and sorts it"},
        {"name": "Reportability", "who": "person", "does": "decides for each regulator, and signs"},
        {"name": "Investigation", "who": "person", "does": "finds the root cause"},
        {"name": "Reporting", "who": "hub", "does": "waits until every report is filed"},
        {"name": "Management review", "who": "person", "does": "reviews the record, and signs"},
        {"name": "Closed", "who": "hub", "does": "opens the corrective action"}],
        "between": LINE},
    "stress-recap": {"kind": "recap", "title": LONG, "columns": [
        {"who": "person", "head": "People", "items": ["3 decisions", "4 signatures", "2 reviews", "12 approvals",
                                                      "1 release"]},
        {"who": "agent", "head": "Agents", "items": []},
        {"who": "hub", "head": "Schooner", "items": ["Routed 17 steps", "Opened 3 records", "Set 6 deadlines",
                                                      "Held 2 lots of stock", "Wrote the audit trail"]}],
        "line": LINE},
    # two columns, neither of them the hub's, with a sub-line, sub-heads, a tag and the line between
    "stress-recap-two": {"kind": "recap", "title": LONG, "sub": LINE, "columns": [
        {"who": "person", "head": "Someone at their own desk", "sub": "starts with what they have open",
         "items": ["4 drafts", "Their own notes", "A model they chose", "A chat they can share"]},
        {"who": "other", "head": "A plug-in someone proposed", "tag": "Proposed",
         "sub": "would add what the team asked for", "items": ["12 connectors", "A general assistant",
                                                                "Approved like every other agent", "On approved servers"]}],
        "between": LINE},
    "stress-problem-sub": {"kind": "problem", "title": LONG, "sub": LINE, "lines": [LINE] * 4, "foot": LINE,
                           "clock": "a year"},
    "stress-chapter": {"kind": "chapter", "title": LONG, "line": LINE, "from": "Internal audit of purchasing",
                       "to": "Corrective and preventive action"},
    "stress-close": {"kind": "close", "cta": "See it run on your own workflow: schooner.example/demo"},
    "stress-title": {"kind": "title", "title": LONG, "lines": [LINE, "A second line, shorter."], "reveal": "sentences"},
    "stress-bare": {"kind": "map"},
}


def directions_cards() -> dict:
    """Every scene's `card` in the directions files: {<slug>-scene<NN>: (the spec, the scene's sentences or None)}."""
    found = {}
    for path in sorted((VIDEOS / "directions").glob("*.toml")):
        try:
            scenes = tomllib.loads(path.read_text()).get("scene") or {}
        except tomllib.TOMLDecodeError as err:
            print(f"[skip] {path.name}: {err}")
            continue
        for n, scene in sorted(scenes.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
            card = scene.get("card") if isinstance(scene, dict) else None
            if isinstance(card, dict) and n.isdigit():
                found[f"{path.stem}-scene{int(n):02d}"] = (card, spoken(path.stem, int(n)))
    return found


def spoken(slug: str, n: int):
    """The sentences of a script's scene as the build counts them, or None when they cannot be read here."""
    try:
        from pipeline import narration as N, script as S
        scene = next(s for s in S.parse(VIDEOS / "scripts" / f"{slug}.md").scenes if s.n == n)
        return [s.written for s in N.sentences(scene.narration, N.Lexicon())] or None
    except Exception:  # no script, no such scene, or the narration's own imports are not in this venv
        return None


def shows(spec: dict, steps: int) -> list[str]:
    """What each step brings in, in a few words: for the listing against the sentences."""
    b = SC._steps(spec)
    kind = spec.get("kind") or "title"
    first = lambda x: str(x[0] if isinstance(x, (list, tuple)) and x else x)  # noqa: E731
    parts = {"problem": spec.get("lines"),
             "terms": [w for r in spec.get("rows") or [] for w in [{"name": r.get("word")}, *(r.get("more") or [])]],
             "workflow": [x for lane in spec.get("lanes") or [] for x in lane.get("states") or []],
             "map": [s.get("name") if isinstance(s, dict) else s for s in spec.get("stages") or []],
             "recap": [(c.get("head") or SC.HEADS.get(SC._who(c.get("who")), "")) if isinstance(c, dict) else c
                       for c in spec.get("columns") or []],
             "close": [text for _, text in SC._beats(spec)], "chapter": [f"to {spec.get('to')}"],
             "title": [first(x) for x in spec.get("lines") or []]}[kind]
    out = [[] for _ in range(steps + 1)]
    for text, step in zip(parts or [], b["parts"]):
        out[step].append(str(text))
    if b["clock"]:
        out[b["clock"]].append("the clock")
    if b["last"]:
        out[b["last"]].append({"problem": "the foot", "map": "the line between", "terms": "the line between",
                               "workflow": "the line between",
                               "recap": "the line between" if spec.get("between") else "the line",
                               "chapter": "the line", "close": "the call to action"}[kind])
    return ["; ".join(x) for x in out]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("names", nargs="*", help="only the cards whose name starts with one of these")
    ap.add_argument("--stress", action="store_true", help="also the long cases")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--theme", default="dark", choices=T.THEMES, help="the look to draw in (pipeline/themes.py)")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    cards = {k: (v, SPOKEN.get(k)) for k, v in EXAMPLES.items()}
    cards.update(directions_cards())
    if a.stress:
        cards.update({k: (v, None) for k, v in STRESS.items()})
    if a.names:
        cards = {k: v for k, v in cards.items() if any(k.startswith(n) for n in a.names)}
    a.out.mkdir(parents=True, exist_ok=True)

    marked = 0
    for what, colour, on, ratio, least in SC.colours(a.theme):
        if ratio < least:
            marked += 1
            print(f"[!] {what}: {colour} on {on} is {ratio}:1, and needs {least}:1")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--hide-scrollbars", "--force-color-profile=srgb"])
        ctx = browser.new_context(viewport={"width": SC.W, "height": SC.H}, device_scale_factor=1,
                                  reduced_motion="no-preference")
        overlay = VIDEOS / "pipeline" / "overlay.js"
        if overlay.exists():
            ctx.add_init_script(script="window.__phvPalette = " + json.dumps(T.OVERLAY[a.theme]) + ";")
            ctx.add_init_script(path=str(overlay))

        def opened(file: Path):
            page = ctx.new_page()
            page.goto(file.as_uri())
            page.evaluate("() => window.__phv && __phv.hideCursor(true)")
            page.wait_for_timeout(1600)  # the title's own fade, and a plain card's lines after it
            return page

        for name, (spec, sentences) in cards.items():
            for old in a.out.glob(f"{name}-step*.png"):
                old.unlink()
            file = a.out / f"{name}.html"
            try:
                file.write_text(SC.html(spec, a.theme))
            except ValueError as err:
                marked += 1
                print(f"{name}:\n    [!] {err}")
                continue
            page = opened(file)
            steps = page.evaluate("() => window.STEPS")
            notes, last, m = [], b"", {}
            smallest, lowest, outside = 1e9, 0, set()  # over every step: said once, not once a step
            for k in range(steps + 1):
                if k:
                    page.wait_for_timeout(page.evaluate("n => window.reveal(n)", k) + 150)
                    if page.evaluate("n => window.reveal(n) + window.reveal(n - 1) + window.reveal(0)", k):
                        notes.append(f"step {k}: reveal() changed something when called again")
                last = page.screenshot(path=str(a.out / f"{name}-step{k}.png"))
                m = page.evaluate("() => window.audit()")
                smallest, lowest = min(smallest, m["smallest"] or 1e9), max(lowest, m["lowest"])
                outside |= set(m["outside"])
            if smallest < SC.SMALLEST:
                notes.append(f"type at {smallest:g} px (the least is {SC.SMALLEST})")
            if outside:
                notes.append(f"outside the margin: {'; '.join(sorted(outside))}")
            if lowest > SC.CAPTIONS + 1:
                notes.append(f"content down to y = {lowest} (the captions leave {SC.CAPTIONS})")
            page.close()
            whole = opened(file)  # the finished card in one call is the card the steps end on
            whole.wait_for_timeout(whole.evaluate("() => window.reveal(1e9)") + 150)
            if whole.screenshot() != last:
                notes.append("reveal(1e9) on a fresh page is not the last step's picture")
            whole.close()

            reveal, when = spec.get("reveal"), SC._steps(spec)["when"] or []
            n = len(sentences) if sentences else max([steps, 1] + when)
            at = SC.plan(spec, n)
            if steps and max(at.values(), default=0) != steps:
                notes.append(f"plan() for {n} sentences ends at step {max(at.values(), default=0)} of {steps}")
            if isinstance(reveal, (list, tuple)) and len(reveal) != SC._parts(spec)[0]:
                notes.append(f"reveal times {len(reveal)} parts, and the card has {SC._parts(spec)[0]}")
            if sentences and when and when[-1] > n:
                notes.append(f"timed to sentence {when[-1]}, and the scene has {n}: that comes in on its last")
            if spec.get("clock") and spec.get("clock_at") and not SC._steps(spec)["clock"]:
                notes.append("clock_at needs a reveal (a list, or \"sentences\"): the clock is there from the start")
            print(f"{name}: {spec.get('kind') or 'title'}, {steps} step{'' if steps == 1 else 's'}, type from "
                  f"{smallest if smallest < 1e9 else 0:g} px, scale {m['scale']:.2f}, down to y = {lowest}; reveal = "
                  f"{reveal!r}, plan for {n} sentence{'' if n == 1 else 's'}: {at}")
            if sentences:
                said, done = shows(spec, steps), 0
                for k, text in enumerate(sentences, 1):
                    new = "; ".join(x for x in said[done + 1:at.get(k, done) + 1] if x)
                    done = max(done, at.get(k, done))
                    print(f"    {k:>2} {text[:72]:<72} {'-> ' + new if new else ''}")
            for note in dict.fromkeys(notes):
                marked += 1
                print(f"    [!] {note}")
        browser.close()
    print(f"{len(cards)} cards in {a.out}" + (f"; {marked} marked [!]" if marked else "; nothing marked"))
    return 1 if marked else 0


if __name__ == "__main__":
    sys.exit(main())
