"""The card scenes of the videos, and each video's narration and timeline. No hub is needed.

    <video-venv>/bin/python marketing/videos/cards.py SCRIPT.md ...      # the narrator (Kokoro), on the timeline
    <video-venv>/bin/python marketing/videos/cards.py --live SCRIPT.md  # the old path: Chatterbox, 2.5 words a second

Every scene must be spoken first (sweep.py SCRIPT.md). For each script, under out/<slug>/:
- narration/sceneNN.wav: the scene's voice on its timeline (pipeline/pace.py: its lead, its voice with the
  director's holds, its tail; a hub scene's length is its voice's, as the final's will be), and
  narration/<slug>-narration.wav: the whole video's narration, scene after scene (BETWEEN / pace apart), -16 LUFS.
- cards/sceneNN.mp4, sceneNN-captioned.mp4 and sceneNN.srt: every card scene, recorded with its narration as
  build.py records it (Recorder.timed, then the conform). A story card (pipeline/storycards.py) is drawn from the
  scene's `card` in the directions, and builds step by step as storycards.plan() times it; the close is the supernova
  (pipeline/closing.py), at least pace.CLOSE_LEAST long; it keeps a line for the call to action (CTA), blank until
  the owner gives one. A card scene with no `card` in the directions shows a draft card from its first quoted shot.
- timeline.json and timeline.md: each scene's sentences on its timeline, its words a second against the video's (a
  scene more than 10 % off is flagged: the pace isn't even).

build.py records its card scenes with card_scene() below, so a video and its cards agree.
"""
import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline import assemble as A  # noqa: E402
from pipeline import conform as CF  # noqa: E402
from pipeline import directions as D  # noqa: E402
from pipeline import narration as N  # noqa: E402
from pipeline import pace as P  # noqa: E402
from pipeline import script as S  # noqa: E402
from pipeline import storycards as SC  # noqa: E402
from pipeline import themes as T  # noqa: E402
from pipeline.recorder import Recorder, cards_html  # noqa: E402

try:  # the close's supernova (pipeline/closing.py), when it is there; else storycards' close draws it
    from pipeline import closing as CL  # noqa: E402
except ImportError:
    CL = None

VIDEOS = Path(__file__).resolve().parent
LEAD, TAIL, BETWEEN = 0.8, 1.2, 1.0  # --live: a card scene's silence before and after its words; between scenes

# The closing cards' call to action, on the line their shot keeps for it ("[CTA line: owner supplies; blank until
# then]"): blank until the owner gives one, its space kept so the card does not move when it is filled.
CTA = ""
SILENT_FROM, SILENT_EACH = 1.4, 0.8  # a card with no words over it: when its first step shows, and between steps

def log(msg: str):
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


# ---------------------------------------------------------------------------------------------- one script
def render_scene(rec: Recorder, out: Path, name: str, shot, items: list[N.Sentence]) -> dict:
    placed, entries = [], []
    for k, (x, at) in enumerate(zip(items, shot.marks)):
        placed.append((x.wav, at))
        nxt = shot.marks[k + 1] if k + 1 < len(shot.marks) else shot.seconds
        entries += A.cues(x.written.replace("...", "…"), at, min(at + x.seconds + 0.35, nxt - 0.05))
    picture = A.video([(shot.frames, shot.seconds)], out / f"{name}.picture.mp4")
    loud = A.audio(placed, shot.seconds, out / f"{name}.wav")
    captions = A.srt(entries, out / f"{name}.srt")
    A.mux(picture, out / f"{name}.wav", captions, out / f"{name}.mp4", out / f"{name}-captioned.mp4")
    picture.unlink()
    picture.with_suffix(".ffconcat").unlink(missing_ok=True)
    (out / f"{name}.wav").unlink()
    return {"seconds": A.probe(out / f"{name}-captioned.mp4")["seconds"], "loudness": loud,
            "files": [str(out / f"{name}.mp4"), str(out / f"{name}-captioned.mp4"), str(captions)]}


def kind(s: S.Scene) -> str:
    return "portal" if s.portal else "card" if s.member is None else f"hub, as {s.member}"


def scene_rows(sc: S.Script, said: dict, plans: dict, specs: dict) -> list[dict]:
    """A scene each on its timeline: its words, its voice's seconds and the scene's, its sentences."""
    rows = []
    for s in sc.scenes:
        items, p = said[s.n], plans.get(s.n)
        if p is None:
            continue
        rows.append({
            "scene": s.n, "name": s.name, "kind": kind(s), "shots": len(s.shots), "sentences": len(items),
            "words": sum(x.words for x in items), "seconds": round(p.seconds, 2),
            "speech_seconds": round(sum(p.spoken(k) for k in range(len(items))), 2),
            "lead": round(p.lead, 2), "tail": round(p.tail, 2), "held": round(p.held(), 2),
            "floor": p.least or None, "close": is_close(specs.get(s.n)),
            "sentence_times": [{"n": k + 1, "at": round(p.starts[k], 2), "seconds": round(p.spoken(k), 2),
                                "words": x.words, "text": x.written} for k, x in enumerate(items)]})
    return rows


def timeline_md(sc: S.Script, rows: list[dict], even: dict, total: dict, pace: float, voice: N.Voice) -> str:
    out = [f"# {sc.title}: narration timeline", "",
           f"Voice {voice.engine}:{voice.voice} at its own speed ({P.recipe_of(voice)}); pace {pace:g} sets what is "
           f"not speech. {total['speech']:.1f} s of speech; {total['track']:.1f} s as one track, scenes "
           f"{P.gap(BETWEEN, pace):.2f} s apart. A scene's length is its lead, its voice with the director's holds, "
           "and its tail: a hub scene's recording is fitted to it (build.py), so this is the final's length. The "
           f"video's pace is {even['words_per_second']} words a second (the close left out: its length is its "
           f"floor's); a scene more than {even['within']:.0%} off it is flagged.", "",
           "| Scene | Kind | Sentences | Words | Speech s | Scene s | Held s | Words/s | Off | Flag |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        off = f"{r['off']:+.0%}" if "off" in r else ""
        flag = "uneven" if r.get("uneven") else ("close (floor)" if r["close"] and r["floor"] else "")
        out.append(f"| {r['scene']}. {r['name']} | {r['kind']} | {r['sentences']} | {r['words']} | "
                   f"{r['speech_seconds']} | {r['seconds']} | {r['held']} | {r['words_per_second']} | {off} | "
                   f"{flag} |")
    out += ["", "## Sentences", ""]
    for r in rows:
        out.append(f"**Scene {r['scene']}. {r['name']}** ({r['seconds']} s)")
        out.append("")
        for x in r["sentence_times"]:
            out.append(f"- {x['at']:6.2f} s, {x['seconds']:.2f} s, {x['words']} words: {x['text']}")
        out.append("")
    return "\n".join(out)


def render_timed(out: Path, name: str, fitted, plan: P.Plan, items: list[N.Sentence], pace: float) -> dict:
    """A card scene on its timeline: the picture fitted to its plan, its clips and captions where the plan put
    them."""
    ends = P.caption_ends(plan, pace)
    entries = [c for k, x in enumerate(items) for c in A.cues(x.written.replace("...", "…"), plan.starts[k], ends[k])]
    picture = A.video([(fitted.frames, fitted.seconds)], out / f"{name}.picture.mp4")
    loud = A.audio([(w, at) for w, at, _ in plan.clips], fitted.seconds, out / f"{name}.wav")
    captions = A.srt(entries, out / f"{name}.srt")
    A.mux(picture, out / f"{name}.wav", captions, out / f"{name}.mp4", out / f"{name}-captioned.mp4")
    picture.unlink()
    picture.with_suffix(".ffconcat").unlink(missing_ok=True)
    (out / f"{name}.wav").unlink()
    return {"seconds": A.probe(out / f"{name}-captioned.mp4")["seconds"], "loudness": loud,
            "files": [str(out / f"{name}.mp4"), str(out / f"{name}-captioned.mp4"), str(captions)]}


def one(path: str, rec: Recorder | None, voice: N.Voice = N.NARRATOR, given_pace: float | None = None):
    """A script's narration on its timeline, and its card scenes (see the docstring)."""
    sc = S.parse(path)
    slug = sc.slug
    root = VIDEOS / "out" / slug
    (root / "narration").mkdir(parents=True, exist_ok=True)
    for old in (root / "narration").glob("scene*.wav"):  # a scene an earlier cut of the script had, gone from this
        old.unlink()
    lex = N.Lexicon(engine=voice.engine)
    directions = D.load(VIDEOS / "directions" / f"{slug}.toml")
    D.check_file(directions, sc.scenes)
    if rec:
        rec.use_theme(T.theme_of(directions))  # the video's look: its cards are drawn in it
    pace = pace_of(directions, given_pace)
    specs = {s.n: story_card(directions, s) for s in sc.scenes}  # checked before anything is spoken or recorded
    said = {s.n: P.scene_sentences(s.narration, voice, lex) for s in sc.scenes}
    if voice.engine == "kokoro":
        if gone := P.spoken_scenes({n: v for n, v in said.items() if v}, voice):
            raise SystemExit(f"{slug}: scenes {gone} are not spoken yet in kokoro:{voice.voice}; run sweep.py "
                             f"{path} first")
    else:
        N.synthesize([x for v in said.values() for x in v], voice, VIDEOS / "out" / "tts-cache", log=log)
    plans = {s.n: scene_plan(s, said[s.n], directions, pace, voice, spec=specs[s.n]) for s in sc.scenes
             if said[s.n]}

    # the narration, scene by scene and whole
    track, offset, between = [], 0.0, P.gap(BETWEEN, pace)
    for s in sc.scenes:
        p = plans.get(s.n)
        if p is None:
            continue
        placed = [(w, at) for w, at, _ in p.clips]
        A.audio(placed, p.seconds, root / "narration" / f"scene{s.n:02d}.wav", tone_db=None)
        track += [(w, offset + at) for w, at in placed]
        offset += p.seconds + between
    whole = root / "narration" / f"{slug}-narration.wav"
    loud = A.audio(track, max(0.0, offset - between), whole, tone_db=None)

    rows = scene_rows(sc, said, plans, specs)
    even = P.consistency(rows)
    total = {"speech": round(sum(r["speech_seconds"] for r in rows), 2),
             "scenes": round(sum(r["seconds"] for r in rows), 2), "track": round(max(0.0, offset - between), 2)}
    report = {"title": sc.title, "script": str(Path(path).resolve()), "path": "timeline", "pace": pace,
              "voice": {**vars(voice), "recipe": P.recipe_of(voice)}, "words_per_second": even,
              "narration": {"file": str(whole), **total, "loudness": loud}, "scenes": rows, "cards": {}}
    log(f"{slug}: {total['speech']:.1f}s of speech, {total['track']:.1f}s as one track at pace {pace:g}; "
        f"{even['words_per_second']} words a second; uneven scenes: {even['uneven'] or 'none'}")

    # the card scenes, on their timeline
    if rec:
        cards = root / "cards"
        cards.mkdir(exist_ok=True)
        rec.work = cards / "frames"
        rec.slow, rec.pace = 1.0 / pace, pace
        for s in sc.scenes:
            if s.member is not None or s.portal or s.n not in plans:
                continue
            name = f"scene{s.n:02d}"
            shot, report["cards"][name] = card_scene(rec, slug, s, spec=specs[s.n], plan=plans[s.n])
            fitted = CF.conform(shot, plans[s.n], protect_all=is_close(specs[s.n]))
            report["cards"][name].update(render_timed(cards, name, fitted, plans[s.n], said[s.n], pace))
            report["cards"][name]["conform"] = fitted.stats
            log(f"{slug} {name}: {report['cards'][name]['seconds']}s -> {cards / (name + '-captioned.mp4')}")
        shutil.rmtree(cards / "frames", ignore_errors=True)
    (root / "timeline.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    (root / "timeline.md").write_text(timeline_md(sc, rows, even, total, pace, voice))
    return report


def timeline_live(sc: S.Script, said: dict, starts: dict) -> list[dict]:
    rows = []
    for s in sc.scenes:
        items = said[s.n]
        words = sum(x.words for x in items)
        speech = sum(x.seconds for x in items)
        natural = sum(x.seconds + x.pause for x in items[:-1]) + (items[-1].seconds if items else 0)
        planned = (starts[s.n][-1] + items[-1].seconds) if items else 0
        shots = max(1, len(s.shots))
        rows.append({
            "scene": s.n, "name": s.name,
            "kind": "portal" if s.portal else "card" if s.member is None else f"hub, as {s.member}",
            "shots": len(s.shots), "sentences": len(items), "words": words,
            "speech_seconds": round(speech, 2), "natural_seconds": round(natural, 2),
            "planned_seconds": round(planned, 2), "seconds_per_shot": round(planned / shots, 2),
            "words_per_second": round(words / natural, 2) if natural else 0,
            "planned_words_per_second": round(words / planned, 2) if planned else 0,
            "fast": bool(natural) and words / natural > N.MAX_WPS,
            "sentence_times": [{"at": round(t, 2), "seconds": round(x.seconds, 2), "words": x.words,
                                "text": x.written} for x, t in zip(items, starts[s.n])],
        })
    return rows


def timeline_md_live(sc: S.Script, rows: list[dict], total: dict) -> str:
    out = [f"# {sc.title}: narration timeline", "",
           f"Narration: {total['speech']:.1f} s of speech; {total['planned']:.1f} s with the planned pauses; "
           f"{total['track']:.1f} s as one track (scenes {BETWEEN:.0f} s apart). A scene's pace as spoken is its "
           f"words over its natural length (speech and the voice's own pauses); one above {N.MAX_WPS} words a second "
           "is flagged. The build widens such a scene's pauses (never the voice) until it plays at "
           f"{N.MAX_WPS}: that is the planned length and pace. A hub scene's shots may need longer than its words; "
           "its directions then hold it longer still.", "",
           "| Scene | Kind | Shots | Sentences | Words | Speech s | Natural s | Planned s | s per shot | "
           "Words/s spoken | Words/s planned | Flag |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['scene']}. {r['name']} | {r['kind']} | {r['shots']} | {r['sentences']} | {r['words']} | "
                   f"{r['speech_seconds']} | {r['natural_seconds']} | {r['planned_seconds']} | "
                   f"{r['seconds_per_shot']} | {r['words_per_second']} | {r['planned_words_per_second']} | "
                   f"{'over ' + str(N.MAX_WPS) + ' spoken' if r['fast'] else ''} |")
    out += ["", "## Sentences", ""]
    for r in rows:
        out.append(f"**Scene {r['scene']}. {r['name']}** ({r['shots']} shots)")
        out.append("")
        for x in r["sentence_times"]:
            out.append(f"- {x['at']:6.2f} s, {x['seconds']:.2f} s, {x['words']} words: {x['text']}")
        out.append("")
    return "\n".join(out)


def one_live(path: str, rec: Recorder | None):
    """--live: the old path (Chatterbox calm, a clip a sentence, pauses widened to 2.5 words a second)."""
    sc = S.parse(path)
    slug = sc.slug
    root = VIDEOS / "out" / slug
    (root / "narration").mkdir(parents=True, exist_ok=True)
    for old in (root / "narration").glob("scene*.wav"):  # a scene an earlier cut of the script had, gone from this
        old.unlink()
    voice = N.CALM
    lex = N.Lexicon(engine=voice.engine)
    directions = D.load(VIDEOS / "directions" / f"{slug}.toml")
    D.check_file(directions, sc.scenes)
    if rec:
        rec.use_theme(T.theme_of(directions))  # the video's look: its cards are drawn in it
    specs = {s.n: story_card(directions, s) for s in sc.scenes}  # checked before anything is spoken or recorded
    said = {s.n: P.scene_sentences(s.narration, voice, lex) for s in sc.scenes}
    N.synthesize([x for v in said.values() for x in v], voice, VIDEOS / "out" / "tts-cache", log=log)
    starts = {}
    for s in sc.scenes:
        _, _, least = D.scene_steps(directions, s, len(said[s.n]))
        starts[s.n] = N.plan(said[s.n], least)

    # the narration, scene by scene and whole
    track, offset = [], 0.0
    for s in sc.scenes:
        items = said[s.n]
        if not items:
            continue
        end = starts[s.n][-1] + items[-1].seconds
        placed = [(x.wav, LEAD + t) for x, t in zip(items, starts[s.n])]
        A.audio(placed, LEAD + end + TAIL, root / "narration" / f"scene{s.n:02d}.wav", tone_db=None)
        track += [(w, offset + t) for w, t in placed]
        offset += LEAD + end + TAIL + BETWEEN
    whole = root / "narration" / f"{slug}-narration.wav"
    loud = A.audio(track, offset - BETWEEN, whole, tone_db=None)

    rows = timeline_live(sc, said, starts)
    total = {"speech": sum(r["speech_seconds"] for r in rows), "planned": sum(r["planned_seconds"] for r in rows),
             "track": round(offset - BETWEEN, 2)}
    report = {"title": sc.title, "script": str(Path(path).resolve()), "voice": {**vars(voice), "build": voice.build},
              "narration": {"file": str(whole), **total, "loudness": loud}, "scenes": rows, "cards": {}}
    log(f"{slug}: {total['speech']:.1f}s of speech, {total['planned']:.1f}s planned; "
        f"fast scenes: {[r['scene'] for r in rows if r['fast']] or 'none'}")

    # the card scenes
    if rec:
        cards = root / "cards"
        cards.mkdir(exist_ok=True)
        rec.work = cards / "frames"
        for s in sc.scenes:
            items = said[s.n]
            durs = [x.seconds for x in items]
            gaps = [starts[s.n][k + 1] - starts[s.n][k] - items[k].seconds for k in range(len(items) - 1)]
            name = f"scene{s.n:02d}"
            if s.member is not None or s.portal:
                continue
            shot, report["cards"][name] = card_scene(rec, slug, s, durs, gaps, specs[s.n])
            report["cards"][name].update(render_scene(rec, cards, name, shot, items))
            log(f"{slug} {name}: {report['cards'][name]['seconds']}s -> {cards / (name + '-captioned.mp4')}")
        shutil.rmtree(cards / "frames", ignore_errors=True)
    (root / "timeline.json").write_text(json.dumps(report, indent=2))
    (root / "timeline.md").write_text(timeline_md_live(sc, rows, total))
    return report


def story_card(directions: dict, s: S.Scene) -> dict | None:
    """A card scene's story card (pipeline/storycards.py): the directions' `[scene.N] card = {...}`; else, for a scene
    whose page line is "a story card (close)", the series' close ("Nova" / "Agents prepare. People decide.
    Nova does the rest.", its call to action's line kept, blank until CTA is given; drawn by pipeline/closing.py
    when it is there). None: the scene shows a draft card from its first quoted shot (card_shots). A spec on a scene
    that isn't a card, or of no known kind, stops the build before anything is recorded."""
    spec = ((directions.get("scene") or {}).get(str(s.n)) or {}).get("card")
    if spec is None:
        m = re.search(r"\bstory card \((\w+)\)", s.page or "")
        return {"kind": "close", "cta": CTA} if s.member is None and not s.portal and m and m[1] == "close" else None
    where = f"[scene.{s.n}] card"
    if s.member is not None or s.portal:
        raise SystemExit(f"{where}: a story card is a scene of its own (sign in as: none); over a hub page, use the "
                         f"card action (a cover)")
    if not isinstance(spec, dict):
        raise SystemExit(f"{where}: a table, card = {{kind = ...}} or [scene.{s.n}.card]")
    if spec.get("kind") not in SC.KINDS:
        raise SystemExit(f"{where}: kind = {spec.get('kind')!r}; a card's kind is one of {', '.join(SC.KINDS)}")
    m = re.search(r"\bstory card \((\w+)\)", s.page or "")
    if m and m[1] in SC.KINDS and m[1] != spec["kind"]:  # most likely a card written under the wrong scene number
        raise SystemExit(f"{where}: kind = {spec['kind']!r}, but the script's scene {s.n} is a story card ({m[1]}): "
                         f"is it under the right scene?")
    known = story_fields()
    if unknown := sorted(set(spec) - known):
        raise SystemExit(f"{where}: no field {', '.join(unknown)} on a story card (its fields: "
                         f"{', '.join(sorted(known))}; pipeline/storycards.py says which kind takes which)")
    return {"cta": CTA, **spec} if spec["kind"] == "close" else spec


def story_fields() -> set[str]:
    """The fields a story card's spec may have: each one pipeline/storycards.py (or the close's closing.py) reads, so a
    misspelt field stops the build rather than leaving part of a card blank."""
    src = Path(SC.__file__).read_text()
    out = set(re.findall(r'spec(?:\.get\(|\[)"(\w+)"', src)) | set(re.findall(r'"(\w+_at)"', src))
    if CL is not None:
        out |= set(re.findall(r'spec(?:\.get\(|\[)"(\w+)"', Path(CL.__file__).read_text()))
    return out


def is_close(spec: dict | None) -> bool:
    return bool(spec) and spec.get("kind") == "close"


def drawn_by(spec: dict):
    """What draws a story card: the close is pipeline/closing.py's supernova when that is there; the rest, and the
    close without it, pipeline/storycards.py. Both give html(spec), plan(spec, n), window.STEPS and window.reveal."""
    return CL if is_close(spec) and CL is not None else SC


def pace_of(directions: dict, given: float | None = None, live: bool = False) -> float:
    """The video's pace: --pace, else the directions' `pace`, else the series' (pipeline/pace.py); 1.0 on --live."""
    return 1.0 if live else float(given or directions.get("pace") or P.PACE)


def scene_plan(s: S.Scene, items: list[N.Sentence], directions: dict, pace: float, voice: N.Voice,
               spec: dict | None = None) -> P.Plan:
    """A scene on the timeline (pipeline/pace.py): its voice as spoken, its lead and tail (a card's, or a page's) and
    the director's holds at the pace, and the close's floor (the supernova goes on after its last word)."""
    card = s.member is None and not s.portal
    lead, tail = (P.CARD_LEAD, P.CARD_TAIL) if card else (P.HUB_LEAD, P.HUB_TAIL)
    holds = {k: P.gap(v, pace) for k, v in D.holds(directions, s, len(items)).items()}
    spoken = P.speak(items, pace, voice, breaks={k for k in holds if k != "end"})
    return P.plan(spoken, P.gap(lead, pace), P.gap(tail, pace), holds,
                  least=P.CLOSE_LEAST if card and is_close(spec) else 0.0)


def card_shots(scene: S.Scene) -> list[tuple[str, list]]:
    """A card scene's cards, one a shot: the shot's first quoted phrase is its title, the rest its lines; a line the
    shot calls smaller is set small, and a shot that keeps a CTA line ends on it (CTA, blank until given)."""
    out = []
    for shot in scene.shots:
        quoted = re.findall(r'"([^"]+)"', shot)
        if not quoted:
            continue
        small = "smaller" in shot.lower()
        lines = [(q, "small") if small else q for q in quoted[1:]]
        if re.search(r"\[CTA\b", shot):
            lines.append((CTA, "cta"))
        out.append((quoted[0], lines))
    return out or [S.card_text(scene)]


def card_scene(rec: Recorder, slug: str, s: S.Scene, durs: list[float] | None = None,
               gaps: list[float] | None = None, spec: dict | None = None, plan: P.Plan | None = None):
    """Record one card scene: (the shot, what it showed). On the timeline (`plan`, a pace.Plan: Recorder.timed), or
    on --live paced to its sentences (durs and gaps: Recorder.scene). A story card (`spec`, from story_card()) builds
    step by step as its drawing's plan() times it (drawn_by: the close is the supernova); a card scene without one
    shows a draft card from its first quoted shot (card_shots)."""
    name = f"scene{s.n:02d}"
    n = len(plan.starts) if plan is not None else len(durs or [])

    def record(steps: dict):
        if plan is not None:  # the close's lines start to come up just before their sentences (pace.REVEAL_AHEAD)
            return rec.timed(name, plan, steps, run=lambda act: act(),
                             ahead=P.REVEAL_AHEAD if is_close(spec) else 0.0)
        return rec.scene(name, durs, gaps, steps, lead=LEAD, tail=TAIL, run=lambda act: act())
    if spec:
        draw = drawn_by(spec)
        rec.show(name, draw.html(spec, rec.theme))
        at = draw.plan(spec, n)
        last = rec.page.evaluate("() => window.STEPS")
        if at and max(at.values()) != last:
            log(f"[card] {slug} scene {s.n}: its plan reaches step {max(at.values())} of the card's {last}")
        steps = {k: ([lambda step=step: rec.page.evaluate("n => window.reveal(n)", step)], [])
                 for k, step in at.items()}
        if not at and plan is not None:  # a card with nothing said over it builds by itself, a step at a time
            def by_itself(step):
                rec.until(SILENT_FROM + SILENT_EACH * (step - 1))
                rec.page.evaluate("n => window.reveal(n)", step)
            steps["end"] = ([lambda step=step: by_itself(step) for step in range(1, last + 1)], [])
        return record(steps), {"card": spec, "steps": last, "reveal": {str(k): v for k, v in at.items()},
                               "drawn_by": draw.__name__.rsplit(".", 1)[-1]}
    texts = card_shots(s)[:1]
    rec.show(name, cards_html(texts, rec.theme))
    return record({}), {"cards": texts}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scripts", nargs="+")
    ap.add_argument("--no-cards", action="store_true", help="the narration and timeline only")
    ap.add_argument("--voice", default="", help="engine[:voice...]; default: the narrator (kokoro:af_heart)")
    ap.add_argument("--pace", type=float, help=f"default: the directions' `pace`, else {P.PACE} (what is not speech)")
    ap.add_argument("--live", action="store_true", help="the old path: Chatterbox calm, a clip a sentence, pauses "
                    "widened to 2.5 words a second")
    a = ap.parse_args()
    voice = N.Voice.parse(a.voice) if a.voice else N.NARRATOR
    rec = None if a.no_cards else Recorder("about:blank", VIDEOS / "out" / "frames", log=log)
    summary = {}
    try:
        for p in a.scripts:
            if a.live:
                r = one_live(p, rec)
                summary[S.parse(p).slug] = (f"{r['narration']['speech']:.1f}s speech, {r['narration']['planned']:.1f}s "
                                            f"planned, {r['narration']['track']}s track; fast: "
                                            f"{[x['scene'] for x in r['scenes'] if x['fast']] or '-'}")
            else:
                r = one(p, rec, voice, a.pace)
                summary[S.parse(p).slug] = (f"{r['narration']['speech']:.1f}s speech, {r['narration']['track']}s "
                                            f"track at pace {r['pace']:g}, {r['words_per_second']['words_per_second']} "
                                            f"words a second; uneven: {r['words_per_second']['uneven'] or '-'}")
    finally:
        if rec:
            rec.close()
    for slug, line in summary.items():
        log(f"{slug}: {line}")


if __name__ == "__main__":
    main()
