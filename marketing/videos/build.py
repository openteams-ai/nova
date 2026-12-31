"""Build one narrated video from its script, or rehearse it.

    <video-venv>/bin/python marketing/videos/build.py marketing/videos/scripts/dms.md
    ... build.py marketing/videos/scripts/dms.md --rehearse [--scenes 4,5] [--loose] [--voiced] [--keep-footage]
    ... build.py marketing/videos/scripts/dms.md --rehearse --voiced --footage <a kept rehearsal's folder>

A final build, in order:
1. Reads the script (the series format, FORMAT.md) and its directions (directions/<slug>.toml, if any).
2. Finds every scene's voice in out/tts-scenes, spoken there by sweep.py (Kokoro af_heart, a scene in one
   generation, with each sentence's start and end). It speaks nothing itself: a scene not yet spoken stops the build at
   once, with the list ("run sweep.py first"). It lays each scene on its timeline (pipeline/pace.py): a lead, the
   voice at its own speed with the director's holds, a tail; the video's pace (1.5 by default) divides all that isn't
   speech. Then it takes one of the build slots and the GPU lock, shared (pipeline/gpu.py): it waits while narration
   has the GPU, or while NOVA_BUILD_SLOTS final builds are running (4 unless set), and says for whom.
3. Sets up the video's own hub: a fresh organization from the directions' overlay (no demo: `init --overlay --owner`, the directions' [org]) in the database
   scratch_video_<slug>, served in dev mode on the first free port from 8340 (or, with `dev = false` in the directions, as it is used: people sign in
   with their passphrase; and the portal beside it, for a scene on the portal). A final build's people get passphrases for
   this recording only, kept in memory and never shown (no command sets them from the command line any more).
   --install NAME records from a shared install instead (scratch_video_NAME): set up by the first video that names
   it, used as the earlier recordings left it by the next, and dropped by the one given --drop.
4. Records each scene in headless Chromium, each sentence's steps starting as it starts on the timeline, with the
   callouts drawn over the page, then fits the recording to the timeline (pipeline/conform.py): still frames held or
   shortened, slow stretches sped up (at most 4x), past that a cut with a dissolve; words up to read keep their
   reading time. So the video is as long as its timeline under any load. Agent scenes run the real agents (the local
   Ollama model their profiles name) before the scene is recorded, and the build stops if the hub does not then hold
   what the scene shows.
5. Writes out/<slug>/<slug>.mp4 (soft captions), <slug>-captioned.mp4 (burned in) and <slug>.srt, and a report
   (<slug>.json: each scene's length and words a second against the video's, where each sentence fell, what the
   conform did, the longest silence, what a director should change, the voice, the loudness).
6. Stops the hub and drops its database (--keep leaves both, to look around afterwards).

A rehearsal (--rehearse) is the same recording without the voice, the GPU or Ollama, so several can run at once:
- the demo is installed with the stand-in model (its agents answer at once, from no model), in the database
  scratch_rehearse_<slug>, state under ~/.cache/practicehub-video/rehearse/<slug>/;
- nothing is spoken: a scene is timed by its voice if sweep.py has spoken it, else as the voice speaks; either way
  on the same timeline as the final, so a rehearsal is as long as the final will be;
- it writes out/<slug>/rehearsal.mp4 (1280x720, captions burned in, silent), a contact sheet per scene
  (out/<slug>/rehearsal/sceneNN.png: the screen as each sentence starts, a beat in, and as it ends, just before the
  next one or at the scene's end, labelled scene.sentence with its caption) and out/<slug>/rehearsal.json (the same
  report as a final build's, with every target not found and a story card's step at each sentence);
- --voiced (every scene spoken) also writes rehearsal-voiced.mp4: full size, the narration under it, captions burned
  in. --keep-footage keeps the recording (<out>/rehearsal/footage.json); --footage <that folder> fits it again, with
  no hub and no recording (to the voice once spoken, or at another --pace);
- it takes no lock: it uses neither the GPU nor a build slot;
- a scene that fails is reported with what it recorded; --loose goes on to the next scene, else the rehearsal stops
  there (its report, sheets and video still written).

--scenes 5,6 records only those scenes; the hub scenes left out before them are played in their places, off camera
and at speed (only what changes the hub: no callouts, cards or waits), so the chosen scenes start from the state the
whole video would give them. A shared install that already stands is not played again.

Options: --install NAME, --fresh (set the shared install up again), --drop (drop it after this video), --scenes,
--pace P (default: the directions' pace, else 1.5), --voice chatterbox (the pilot's voice, a clip a sentence, cached by
sweep.py --voice chatterbox), --live (the old path, kept until the timeline has made a clean final build: Chatterbox,
the voice waiting for the screen, pauses widened to 2.5 words a second, `min` honoured), --port N (default: the first
free from 8340),
--db NAME (another scratch database), --keep, --no-burn, --loose (a final build: a callout with nothing to box shows
its label alone, instead of stopping the build), --files DIR (where attach, and an inset's pdf, take files from).
--keep-footage and --footage work on a final build too (its recording kept in <out>/footage.json, its frames in
<out>/frames): a scene taken again on its own (--scenes N --keep-footage --out ANOTHER) and the final fitted from a
footage.json naming each scene's recording, with no hub. Card scenes are recorded as cards.py records them
(cards.card_scene), so a video and its cards agree: a story card from the directions' [scene.N] card
(pipeline/storycards.py), else a draft card from its first quoted shot.
"""
import argparse
import dataclasses
import fcntl
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cards as C  # noqa: E402
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from playwright.sync_api import Error as PageError  # noqa: E402
from pipeline import assemble as A  # noqa: E402
from pipeline import conform as CF  # noqa: E402
from pipeline import directions as D  # noqa: E402
from pipeline import gpu as G  # noqa: E402
from pipeline import inset as INS  # noqa: E402
from pipeline import loading as LOAD  # noqa: E402
from pipeline import narration as N  # noqa: E402
from pipeline import overlap as OV  # noqa: E402
from pipeline import pace as P  # noqa: E402
from pipeline import script as S  # noqa: E402
from pipeline import seedcache as SEED  # noqa: E402
from pipeline import sheets as SH  # noqa: E402
from pipeline import split as SP  # noqa: E402
from pipeline import themes as T  # noqa: E402
from pipeline.hub import CACHE, ScratchHub  # noqa: E402
from pipeline.recorder import GAP, Failed, Recorder, Shot  # noqa: E402

VIDEOS = Path(__file__).resolve().parent
TTS_CACHE = VIDEOS / "out" / "tts-cache"
HUB_LEAD, HUB_TAIL = 0.6, 1.0  # --live: Recorder.scene's silence before a hub scene's first sentence and after it
LATE = 1.0  # --live: a sentence whose steps hold the next one back by more than this is reported: the viewer waits
CUT_NOTE = 2.0  # seconds of screen cut from one stretch: the directions should give that sentence more room
PACE = (0.227, 0.0495)  # the narrator's seconds a sentence: plus, and per character spoken (164 clips, 2026-11-30)
PACE_CLIPS = 30  # fewer cached clips than this, and usual_pace() keeps PACE rather than fit them
LONGEST = 360  # seconds: STORY.md's longest walk (a video past six minutes says why); the projection is held to it
DRAWN = {"box", "unbox", "point", "card", "uncard", "wait", "hold"}  # actions a scene played off camera leaves out


def log(msg: str):
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def kind(s: S.Scene) -> str:
    return "portal" if s.portal else "card" if s.member is None else f"hub, as {s.member}"


def hold(path: Path, what: str):
    """An exclusive lock for this process's life (the file stays open), or stop: `what` is already running."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit(f"{what} is already running (it holds {path})") from None
    return fd


def enter(rec: Recorder, s: S.Scene, directions: dict):
    """Off camera, before a hub scene: its person signed in on a full-size page, or, if it is split, its two people on
    a pane each (pipeline/split.py)."""
    split = SP.split_of(directions, s.n)
    if split:
        rec.open_split(split, SP.labels(directions, split))
        rec.sign_in_split()
    else:
        rec.close_split()
        rec.sign_in(s.member)


def play_through(rec: Recorder, hub: ScratchHub, s: S.Scene, prep: list, steps: dict, passphrases: dict, loose: bool,
                 standin: bool = False, track: list | None = None, track_name: str | None = None,
                 files: Path | None = None, directions: dict | None = None):
    """A scene's actions, off camera and at speed (no pauses, nothing typed key by key): the state a later scene
    starts from. Returns the targets it did not find, and the stand-in's answers an `expect` didn't want."""
    actor = D.Actor(rec, hub, s, passphrases, log=log, strict=False,
                    base=hub.portal_base if s.portal else None, standin=standin, track=track,
                    track_name=track_name, files=files)
    actor.quiet, rec.fast = True, True

    def run(act):
        if not DRAWN.intersection(act):  # what is only drawn over the page changes nothing a later scene sees
            actor.run(act)
    try:
        if s.portal:
            rec.leave()
        else:
            enter(rec, s, directions or {})
        rec.sentence = "prep"
        for act in prep:
            run(act)
        for k in sorted(x for x in steps if x != "end"):
            rec.sentence = k
            during, after = steps[k]
            for act in during + after:
                run(act)
        rec.sentence = "end"
        for act in steps.get("end", ([], []))[0]:
            run(act)
    except (Failed, PageError) as e:
        if not loose:
            raise
        log(f"[warn] scene {s.n}, played off camera: {e}")
    finally:
        actor.quiet, rec.fast, rec.sentence = False, False, None
        rec.member = None  # whatever page it ended on, the next scene signs in afresh
    return actor.misses, actor.answers


def timing_report(s: S.Scene, items: list, starts: list[float], shot, lead: float, tail: float) -> dict:
    """A recorded scene against its plan: each sentence's planned and actual start, and how long the steps of the one
    before held it back (the screen was still busy: the viewer waits in silence)."""
    planned = [lead + t for t in starts]
    rows = []
    for k, x in enumerate(items):
        row = {"n": k + 1, "text": x.written, "seconds": round(x.seconds, 2), "spoken": bool(x.wav),
               "planned_at": round(planned[k], 2)}
        if k < len(shot.marks):
            row["actual_at"] = round(shot.marks[k], 2)
            row["late"] = round(shot.marks[k] - planned[k], 2)
            if k + 1 < len(shot.marks):
                held = (shot.marks[k + 1] - shot.marks[k]) - (planned[k + 1] - planned[k])
                row["held_next_by"] = round(held, 2)
        rows.append(row)
    want = (planned[-1] + items[-1].seconds + tail) if items else lead + tail
    return {"planned_seconds": round(want, 1), "actual_seconds": round(shot.seconds, 1),
            "over_seconds": round(shot.seconds - want, 1), "sentences": rows,
            "waits": [{"after_sentence": r["n"], "seconds": r["held_next_by"]} for r in rows
                      if r.get("held_next_by", 0) > LATE]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("script")
    ap.add_argument("--rehearse", action="store_true",
                    help="no voice, no GPU, the stand-in model: the picture, a contact sheet per scene and a report")
    ap.add_argument("--directions", help="default: directions/<slug>.toml beside this file")
    ap.add_argument("--voice", default="", help="engine[:voice[:exaggeration[:cfg]]]; default: the narrator")
    ap.add_argument("--scenes", help="only these scenes, e.g. 2,3 (the hub scenes before them played off camera)")
    ap.add_argument("--out", help="default: out/<slug>")
    ap.add_argument("--port", type=int, help="default: the first free port from 8340")
    ap.add_argument("--db", help="another scratch database (scratch_video_*, scratch_rehearse_*, scratch_pipe_*)")
    ap.add_argument("--keep", action="store_true", help="leave the hub's database in place (and say where it was)")
    ap.add_argument("--install", help="record from this shared install (scratch_video_<install>); kept afterwards")
    ap.add_argument("--fresh", action="store_true", help="with --install: set it up again, from a fresh demo")
    ap.add_argument("--prepared", action="store_true", help="with --install: it already holds what the scenes' `once` "
                    "prep steps do (a restored state, or an earlier take): leave those steps out")
    ap.add_argument("--drop", action="store_true", help="with --install: drop it after this video")
    ap.add_argument("--seed-cache", metavar="FOLDER", help="keep the organization, once it is set up ([org], people, [load]), as a "
                    "seed in this folder, outside any repository, and start the next build with the same setup from it "
                    "(pipeline/seedcache.py)")
    ap.add_argument("--no-burn", action="store_true", help="no burned-in captions copy")
    ap.add_argument("--loose", action="store_true", help="a rehearsal goes on after a failed scene; a final build "
                    "shows a callout's label alone when its target is not on the page")
    ap.add_argument("--tone", type=float, default=-64.0, help="room tone level in dB; --tone 0 for none")
    ap.add_argument("--files", help="the folder attach and an inset's pdf take files from (default: "
                    "out/v3/<slug>/files)")
    ap.add_argument("--pace", type=float, help=f"the video's pace (default: the directions' `pace`, else {P.PACE}): "
                    "what is not speech: leads, tails, holds, waits, typing, the cursor and reading times "
                    "(pipeline/pace.py); the voice keeps its own speed")
    ap.add_argument("--live", action="store_true", help="the old path: the pilot's pace, the voice waiting for the "
                    "screen, pauses widened to 2.5 words a second, `min` honoured (until the timeline has made a "
                    "clean build)")
    ap.add_argument("--voiced", action="store_true", help="a rehearsal with its voice: every clip already spoken "
                    "(sweep.py), the narration muxed in, full size: rehearsal-voiced.mp4, as long as the final")
    ap.add_argument("--keep-footage", action="store_true", help="keep the recording (its frames and timings: "
                    "footage.json in a rehearsal's <out>/rehearsal, a final's <out>), to be fitted again (--footage)")
    ap.add_argument("--footage", help="a rehearsal or final from a kept recording (the folder with footage.json): no "
                    "hub and no recording, the picture fitted to this voice and pace")
    a = ap.parse_args()
    if a.rehearse and a.install:
        raise SystemExit("a rehearsal installs its own demo (scratch_rehearse_<slug>); --install is for final builds")
    if a.seed_cache and a.install:
        raise SystemExit("--install keeps a whole install and is used as it stands: no --seed-cache with it")
    if a.live and (a.pace or a.voiced):
        raise SystemExit("--live is the old path at the pilot's pace: no --pace or --voiced with it")
    if a.voiced and not a.rehearse:
        raise SystemExit("--voiced is a rehearsal's (a final build is voiced anyway)")
    if (a.footage or a.keep_footage) and a.live:
        raise SystemExit("--footage and --keep-footage are on the timeline (not --live)")
    footage = json.loads((Path(a.footage) / "footage.json").read_text()) if a.footage else None
    if a.pace is not None and not D.PACES[0] <= a.pace <= D.PACES[1]:
        raise SystemExit(f"--pace {a.pace}: a pace is from {D.PACES[0]} to {D.PACES[1]}")

    sc = S.parse(a.script)
    slug = sc.slug
    out = Path(a.out) if a.out else VIDEOS / "out" / slug
    out.mkdir(parents=True, exist_ok=True)
    directions = D.load(Path(a.directions) if a.directions else VIDEOS / "directions" / f"{slug}.toml")
    D.check_file(directions, sc.scenes)
    directions = D.for_mode(directions, a.rehearse)  # `only` steps and `final_org`: this mode's
    org = D.org(directions)
    load = LOAD.plan(directions, a.rehearse)  # a final build without its folders refuses before the hub starts
    live = a.live
    pace = C.pace_of(directions, a.pace, live)
    files = Path(a.files) if a.files else VIDEOS / "out" / "v3" / slug / "files"  # what attach puts on a form
    if lost := [f for f in D.attachments(directions) if not (files / f).is_file()]:
        raise SystemExit(f"the directions attach files {files} does not have: {', '.join(lost)}")
    if bad := INS.problems(INS.wanted(directions), files):  # an inset's file, page or lit line that isn't there
        raise SystemExit("the directions' insets: " + "; ".join(bad))
    only ={int(x) for x in a.scenes.split(",")} if a.scenes else None
    if only and not only <= {s.n for s in sc.scenes}:
        raise SystemExit(f"{slug} has no scene {sorted(only - {s.n for s in sc.scenes})}")
    scenes = [s for s in sc.scenes if not only or s.n in only]
    # the hub and portal scenes left out before the last one chosen: played off camera, each in its place
    last = max(s.n for s in scenes)
    unseen = [s for s in sc.scenes if s.n < last and s not in scenes and (s.member is not None or s.portal)]
    voice = N.Voice.parse(a.voice) if a.voice else (N.CALM if a.live else N.NARRATOR)
    if a.live and voice.engine != "chatterbox":
        raise SystemExit("--live speaks a sentence at a time: Chatterbox (--voice chatterbox), the pilot's voice")
    lex = N.Lexicon(engine=voice.engine)
    mode = ("voiced rehearsal" if a.voiced else "rehearsal") if a.rehearse else "build"
    log(f"{sc.title} ({mode}): {len(scenes)} scenes"
        + (f" ({len(unseen)} more played off camera, for their state)" if unseen else "")
        + f", voice {voice.engine}:{voice.voice}"
        + (f" (exaggeration {voice.exaggeration}, cfg {voice.cfg})" if voice.engine == "chatterbox" else ""))
    # a rehearsal's own folder (its hub's state, its lock): the slug's, or its database's when --db names another
    where = CACHE / "rehearse" / (a.db or slug)
    if footage:
        if footage["script"] != slug:
            raise SystemExit(f"{a.footage} is a recording of {footage['script']}, not {slug}")
        if lost := [s.n for s in scenes if str(s.n) not in footage["scenes"]]:
            log(f"scenes {lost} are not in the recording: left out")
        scenes, unseen = [s for s in scenes if str(s.n) in footage["scenes"]], []
    if a.rehearse and not footage:
        lock = hold(where / "lock", f"a rehearsal of {slug} ({where})")  # noqa: F841 (held till the process ends)

    # ---- the narration: every clip from the cache (sweep.py speaks them); a rehearsal times the missing ones
    said = {s.n: P.scene_sentences(s.narration, voice, lex) for s in sc.scenes}
    recorded = [x for s in scenes for x in said[s.n]]
    if voice.engine == "kokoro":  # a scene spoken whole (pipeline/pace.py)
        gone = P.spoken_scenes({s.n: said[s.n] for s in scenes if said[s.n]}, voice)
        missing = [x for n in gone for x in said[n]]
        if gone and (not a.rehearse or a.voiced):
            raise SystemExit(f"scenes {gone} are not spoken yet in {voice.engine}:{voice.voice}; run sweep.py "
                             f"{a.script} first")
    else:
        missing = N.lengths(recorded, voice, TTS_CACHE)
        if missing and (not a.rehearse or a.voiced):
            scene_of = {id(x): s.n for s in scenes for x in said[s.n]}
            lines = "\n".join(f"  scene {scene_of[id(x)]}: {x.written}" for x in missing)
            raise SystemExit(f"{len(missing)} of {len(recorded)} sentences are not spoken yet; run sweep.py first:\n"
                             f"{lines}")
    if a.rehearse:
        if missing and not live and voice.engine != "kokoro":  # as the voice would speak them: as long as the final
            usual = usual_pace(voice)
            for x in missing:
                x.seconds = usual["plus"] + usual["per_character"] * len(x.spoken)
        log(f"{len(recorded) - len(missing)} of {len(recorded)} sentences spoken already; {len(missing)} timed "
            + (f"at words / {N.MAX_WPS} + 0.3 s" if live else "as the voice would speak them"))
    capture = None
    if not a.rehearse:  # a final build: one of NOVA_BUILD_SLOTS at once (4 unless set), sharing the GPU (its agents'
        # Ollama) with builds only (pipeline/gpu.py)
        slot = G.build_slot(f"build.py {slug}", log=log)
        G.take("shared", f"build.py {slug}", log=log)
        # what the machine was doing as the recording started: the report sets it beside what the conform had to do
        capture = {"slot": slot, "slots": G.slots(), "builds_running": len(G.slots_held()),
                   "load_at_start": [round(x, 1) for x in os.getloadavg()]}  # 1, 5 and 15 minutes
        log(f"[gpu] build slot {slot} of {capture['slots']}; {capture['builds_running']} final builds running (this one "
            f"included), load {capture['load_at_start'][0]:g}")
    if live:
        log("the old path (--live): the pilot's pace, the voice waiting for the screen")
    else:
        log(f"pace {pace:g}: the voice at its own speed ({P.recipe_of(voice)}); leads, tails, holds, waits, typing "
            f"and reading times / {pace:g}")
    cards = {s.n: C.story_card(directions, s) for s in sc.scenes}  # each card = {...} checked before the hub starts
    timing, floors, plans = {}, {}, {}
    for s in sc.scenes:
        items = said[s.n]
        prep, steps, least = D.scene_steps(directions, s, len(items))
        if a.prepared:
            prep = [act for act in prep if not act.get("once")]
        starts = N.plan(items, least) if s in scenes and live else []
        if s in scenes and not live:  # the scene on its timeline: the voice sets every sentence's start
            plans[s.n] = C.scene_plan(s, items, directions, pace, voice, spec=cards[s.n])
        gaps = [starts[k + 1] - starts[k] - items[k].seconds for k in range(len(starts) - 1)]
        timing[s.n], floors[s.n] = (items, gaps, prep, steps, starts), least
    track, track_name = directions.get("track") or [], directions.get("track_name")
    strips = D.strip_plan(directions, sc.scenes)  # the stage strip as each scene starts (each stage checked)
    if old := [s.n for s in scenes if s.member is None and not s.portal and cards[s.n] is None]:
        log(f"card scenes {old}: no [scene.N] card in the directions, so each shows a draft card from its first "
            f"quoted shot")

    # ---- the hub and the recording
    if footage:  # a kept recording, fitted to this voice and pace
        hub, rec, shots, results, fitted = None, None, {}, {}, {}
        work = out / "rehearsal" if a.rehearse else out
        work.mkdir(parents=True, exist_ok=True)
        for s in scenes:
            got = footage["scenes"][str(s.n)]
            if got["sentences"] != len(timing[s.n][0]):
                raise SystemExit(f"scene {s.n} has {len(timing[s.n][0])} sentences now; the recording had "
                                 f"{got['sentences']}: rehearse it again")
            shots[s.n], results[s.n] = Shot(**got["shot"]), got["result"]
            if s.n in plans and shots[s.n].frames:
                close = s.member is None and not s.portal and C.is_close(cards[s.n])
                fitted[s.n] = CF.conform(shots[s.n], plans[s.n], protect_all=close)
        log(f"the recording in {a.footage} ({footage['when']}, pace {footage['pace']:g}), fitted to this voice "
            f"at pace {pace:g}")
    else:
        if a.rehearse:
            hub = ScratchHub(slug, org['overlay'], out, owner=org['owner']['name'], owner_id=org['owner']['id'], log=log, port=a.port,
                             db=a.db or "scratch_rehearse_" + re.sub(r"[^a-z0-9_]", "_", slug.lower()),
                             state=where / "state", model="standin")
            work = out / "rehearsal"
        else:
            hub = ScratchHub(slug, org['overlay'], out, owner=org['owner']['name'], owner_id=org['owner']['id'], log=log, port=a.port, install=a.install, db=a.db)
            work = out
        dev = directions.get("dev", True)
        rec = None
        shots, results, fitted = {}, {}, {}
        try:
            cache = SEED.Cache(Path(a.seed_cache), directions, load, org["overlay"]) if a.seed_cache else None
            kept = cache.found() if cache else None
            fresh = hub.init(fresh=a.fresh, seed=kept)
            if not fresh and unseen:
                log(f"[hub] scenes {', '.join(str(s.n) for s in unseen)} are not played again: the shared install "
                    "stands as the earlier recordings left it")
                unseen = []
            listed = D.people(directions)
            if listed or directions.get("theme"):
                hub.people(listed, directions.get("theme"))
            if fresh and not kept:  # (a kept setup holds them)
                hub.load(load)  # [load]: local documents and the template, once the people are there (never on a shared install that stands)
                if cache:
                    cache.keep(hub)
            if directions.get("final_org"):   # a final take's organization settings (the real feed, not the overlay's stand-in)
                log(f"[hub] organization settings for the final take: {hub.ctl('settings', json.dumps(directions['final_org']))}")
            if a.rehearse:
                hub.ctl("standin")  # an overlay's pinned model is set aside in this scratch database
            models = hub.ctl("models")
            stand = sorted(m for m, model in models.items() if not model or str(model).startswith("standin"))
            if a.rehearse:
                real = {m: x for m, x in models.items() if m not in stand}
                if real:
                    raise SystemExit(f"these agents name a real model, so a rehearsal would reach Ollama: {real}")
                log(f"[hub] agents answer with the stand-in: {stand}")
            elif stand:
                raise SystemExit(f"these agents would answer with a stand-in, not a model: {stand}")
            else:
                log(f"[hub] agents answer with: {models}")
            people = sorted({s.member for s in sc.scenes if s.member})
            hub.serve(dev=dev, reach=D.uses_page(directions))
            if any(s.portal for s in scenes + unseen):
                portal = directions.get("portal") or {}
                if not portal.get("member") or not portal.get("issuer"):
                    raise SystemExit("a scene is on the portal: the directions name its member and issuer (portal = "
                                     "{member = ..., issuer = ...})")
                hub.serve_portal(portal["member"], portal["issuer"])
            theme = T.theme_of(directions)
            sign = sorted(set(directions.get("sign", people)) | set(people))
            # whoever signs has a passphrase made for this recording (setup code, redeemed in hubctl), dev mode or not,
            # so the sign dialog never reads "optional in dev mode"; both panes of a split screen (the listed people
            # too) have one. It comes back over a pipe into this memory only.
            passphrases = hub.passphrases(sorted(set(sign) | {p["id"] for p in listed}))
            ack = directions.get("ack", people)
            if ack:
                log(f"[hub] the demo's earlier notices cleared: {hub.ctl('ack', *ack)}")
            rec = Recorder(hub.base, work / "frames", log=log, passphrases=passphrases, dev=dev, slow=1.0 / pace,
                           theme=theme)
            for s in sorted(scenes + unseen, key=lambda x: x.n):
                rec.close_split()  # a split scene opens its two panes when it starts (enter)
                rec.strip(strips[s.n])  # off camera: the strip as the scenes before this one left it
                rec.inset(None)  # an inset goes with its scene
                rec.lower_at(D.lower_at(directions, s.n))  # where this scene's lower thirds go
                if s in unseen:
                    t = time.time()
                    _, _, prep, steps, _ = timing[s.n]
                    misses, answers = play_through(rec, hub, s, prep, steps, passphrases, loose=a.loose,
                                                   standin=a.rehearse, track=track, track_name=track_name, files=files,
                                                   directions=directions)
                    results[s.n] = {"status": "played off camera", "not_found": misses, "stand_in_answers": answers}
                    log(f"scene {s.n} {s.name!r}: played off camera in {time.time() - t:.0f}s"
                        + (f"; {len(misses)} targets not found" if misses else ""))
                    continue
                items, gaps, prep, steps, _ = timing[s.n]
                durs = [x.seconds for x in items]
                t = time.time()
                actor, shown = None, {}
                try:
                    if s.portal:
                        actor = D.Actor(rec, hub, s, passphrases, log=log, strict=not a.loose or a.rehearse,
                                        base=hub.portal_base, standin=a.rehearse, track=track,
                                        order=D.in_order(prep, steps), track_name=track_name, files=files)
                        rec.leave()
                        rec.sentence = "prep"
                        for act in prep:
                            actor.run(act)
                        shots[s.n] = record(rec, f"scene{s.n:02d}", plans.get(s.n), durs, gaps, steps, actor.run)
                    elif s.member is None:
                        shots[s.n], shown = C.card_scene(rec, slug, s, durs, gaps, spec=cards[s.n], plan=plans.get(s.n))
                    else:
                        actor = D.Actor(rec, hub, s, passphrases, log=log, strict=not a.loose or a.rehearse,
                                        standin=a.rehearse, track=track, order=D.in_order(prep, steps),
                                        track_name=track_name, files=files)
                        enter(rec, s, directions)
                        rec.sentence = "prep"
                        for act in prep:
                            actor.run(act)
                        shots[s.n] = record(rec, f"scene{s.n:02d}", plans.get(s.n), durs, gaps, steps, actor.run)
                    results[s.n] = {"status": "ok"}
                    if "reveal" in shown:  # a story card: the step it builds to as each sentence starts
                        results[s.n]["card"] = {"kind": shown["card"]["kind"], "steps": shown["steps"],
                                                "reveal": shown["reveal"], "drawn_by": shown.get("drawn_by")}
                except Exception as e:  # noqa: BLE001 (a rehearsal reports whatever stopped a scene, and goes on)
                    if not a.rehearse:
                        if a.keep_footage:  # the scenes recorded before it are kept, to take the rest again
                            keep_footage(work, slug, pace, scenes, shots, results, timing)
                        raise
                    if os.environ.get("NOVA_VIDEO_TRACE") and not isinstance(e, Failed):
                        import traceback
                        traceback.print_exc()
                    shots[s.n] = rec.abort()
                    first_line = (str(e).strip().splitlines() or [""])[0]
                    what = first_line if isinstance(e, Failed) else f"{type(e).__name__}: {first_line}"
                    at = f"sentence {len(shots[s.n].marks)}" if shots[s.n].marks else "its prep (before recording)"
                    results[s.n] = {"status": "failed", "at": at, "error": what}
                    rec.member = None
                    log(f"scene {s.n} {s.name!r}: FAILED at {at}: {what}")
                    if not a.loose:
                        log("the rehearsal stops here (--loose would go on to the next scene)")
                        break
                finally:
                    rec.sentence = None
                    if s.n in results:  # the scene that stopped a rehearsal too: what it missed is often why
                        results[s.n]["not_found"] = actor.misses if actor else []
                        results[s.n]["stand_in_answers"] = actor.answers if actor else []
                        results[s.n]["labels_cover"] = actor.labels if actor else []
                    if s.n in plans and s.n in shots and shots[s.n].frames:  # the picture fitted to the voice
                        close = s.member is None and not s.portal and C.is_close(cards[s.n])
                        fitted[s.n] = CF.conform(shots[s.n], plans[s.n], protect_all=close)
                if s.n in fitted:
                    f = fitted[s.n].stats
                    log(f"scene {s.n} {s.name!r}: {fitted[s.n].seconds:.1f}s on the timeline (plan {f['plan']}s; recorded "
                        f"{shots[s.n].seconds:.1f}s, {len(shots[s.n].frames)} frames, in {time.time() - t:.0f}s); "
                        f"{f['sped_up']} stretches sped up" + (f" (to {f['fastest']}x)" if f["sped_up"] else "")
                        + f", {f['cuts']} cut ({f['cut_seconds']}s), stills shortened {f['stills_trimmed']}s"
                        + (f"; {f['end_over']}s past its end" if f["end_over"] else ""))
                else:
                    log(f"scene {s.n} {s.name!r}: {shots[s.n].seconds:.1f}s on screen, {len(shots[s.n].frames)} frames "
                        f"(recorded in {time.time() - t:.0f}s)")
            if a.rehearse:
                sheets(rec, sc, scenes, shots, timing, results, work, full=not only, fitted=fitted, plans=plans)
            if a.keep_footage:
                keep_footage(work, slug, pace, scenes, shots, results, timing)
        finally:
            if rec:
                rec.close()
            keep = a.keep or (a.install and not a.drop)
            hub.stop(drop=not keep)
            if keep:
                log(f"[hub] kept: {hub.db_name}, state {hub.state}")

    if live and a.rehearse:
        rehearsal_files(sc, a, scenes, shots, timing, results, out, work, only, hub, floors, voice)
    elif live:
        final_files(sc, a, scenes, shots, timing, out, only, voice)
    else:
        timeline_files(sc, a, scenes, shots, fitted, plans, timing, results, cards, out, work, only, hub, voice,
                       pace, floors, capture=capture)


def keep_footage(work: Path, slug: str, pace: float, scenes, shots, results, timing):
    """The recording, kept for --footage: each scene's frames (left where they are) and timings."""
    kept = {str(s.n): {"shot": dataclasses.asdict(shots[s.n]), "result": results.get(s.n, {}),
                       "sentences": len(timing[s.n][0])} for s in scenes if s.n in shots}
    (work / "footage.json").write_text(json.dumps({"script": slug, "when": time.strftime("%Y-%m-%d %H:%M"),
                                                   "pace": pace, "scenes": kept}, ensure_ascii=False))
    log(f"the recording is kept: {work / 'footage.json'} (build.py --footage {work})")


def record(rec: Recorder, name: str, plan, durs, gaps, steps, run):
    """A page scene: on its timeline (plan), or on --live paced to its sentences."""
    if plan is not None:
        return rec.timed(name, plan, steps, run)
    return rec.scene(name, durs, gaps, steps, run=run)


def sheets(rec, sc, scenes, shots, timing, results, work: Path, full: bool, fitted=None, plans=None):
    """A contact sheet per recorded scene, made while the browser is open: rehearsal/sceneNN.png. On the timeline,
    the picture as fitted to the voice, at each sentence's start on it."""
    if full:
        for old in work.glob("scene*.png"):
            old.unlink()
    for s in scenes:
        if s.n not in shots or not shots[s.n].frames:  # not reached, or stopped before it was recorded
            continue
        shot, items = shots[s.n], timing[s.n][0]
        r = results[s.n]
        notes = {}
        for m in r.get("not_found", []):
            k = m["sentence"] if isinstance(m["sentence"], int) else "end"
            notes[k] = (notes.get(k, "") + f" not found: {m['target']}").strip()
        for m in r.get("stand_in_answers", []):
            k = m["sentence"] if isinstance(m["sentence"], int) else "end"
            notes[k] = (notes.get(k, "") + f" stand-in: {m['key']}.{m['field']} is {m['got']}").strip()
        if r["status"] == "failed":
            notes["end"] = (notes.get("end", "") + " stopped: " + r["error"]).strip()
        path = work / f"scene{s.n:02d}.png"
        frames, marks, seconds = shot.frames, shot.marks, shot.seconds
        if fitted and s.n in fitted:
            f = fitted[s.n]
            frames, marks, seconds = f.frames, plans[s.n].starts[:len(shot.marks)], f.seconds
        try:
            SH.render(rec.browser, SH.tiles_for(s.n, frames, marks, [x.written for x in items], seconds, notes),
                      path, f"{sc.title}: scene {s.n}, {s.name}",
                      f"rehearsal, {time.strftime('%Y-%m-%d %H:%M')}; {kind(s)}; {seconds:.1f}s on screen; "
                      + (r["status"] if r["status"] == "ok" else f"{r['status']} at {r.get('at')}"))
            r["sheet"] = str(path)
        except Exception as e:  # noqa: BLE001 (a sheet that cannot be made is reported, not fatal)
            log(f"[warn] scene {s.n}: no contact sheet: {e}")


def captions(scenes, shots, timing):
    """The caption cues and each scene's picture, scene after scene, at the times the sentences started."""
    offset, entries, pictures, placed = 0.0, [], [], []
    for s in scenes:
        if s.n not in shots or not shots[s.n].frames:  # not reached, or stopped before it was recorded
            continue
        shot, items = shots[s.n], timing[s.n][0]
        for k, (x, at) in enumerate(zip(items, shot.marks)):
            placed.append((x.wav, offset + at))
            nxt = shot.marks[k + 1] if k + 1 < len(shot.marks) else shot.seconds
            end = min(at + x.seconds + 0.35, nxt - 0.05)
            entries += A.cues(x.written.replace("...", "…"), offset + at, offset + end)
        pictures.append((shot.frames, shot.seconds))
        offset += shot.seconds
    return entries, pictures, placed, offset


def on_timeline(scenes, shots, fitted, plans, timing, cards, pace):
    """The video on its timeline: the caption cues, each scene's picture as fitted, the clips where they fall, its
    length, a row a scene, and each silence before a sentence (with the director's hold in it)."""
    offset, entries, pictures, placed, rows, silences = 0.0, [], [], [], [], []
    last_end, carry = None, 0.0  # the voice's last word so far, on the video's clock; a hold at a scene's end
    for s in scenes:
        if s.n not in fitted:  # not reached, or stopped before it was recorded
            continue
        f, p, items, shot = fitted[s.n], plans[s.n], timing[s.n][0], shots[s.n]
        reached = min(len(shot.marks), len(items))
        ends = P.caption_ends(p, pace)
        for k in range(reached):
            start = offset + p.starts[k]
            if last_end is not None:
                silences.append({"before": f"{s.n}.{k + 1}", "seconds": round(start - last_end, 2),
                                 "held": round(p.holds.get(k, 0.0) if k else carry, 2)})
            last_end = offset + p.ends[k]
            entries += A.cues(items[k].written.replace("...", "\u2026"), start, offset + ends[k])
        carry = p.holds.get("end", 0.0)
        placed += [(w, offset + at) for w, at, first in p.clips if first < reached]
        pictures.append((f.frames, f.seconds))
        speech = sum(p.spoken(k) for k in range(reached))
        words = sum(x.words for x in items[:reached])
        rows.append({"scene": s.n, "start": round(offset, 2), "seconds": round(f.seconds, 2), "words": words,
                     "speech_seconds": round(speech, 2),
                     "speech_words_per_second": round(words / speech, 2) if speech else 0.0,
                     "close": s.member is None and not s.portal and C.is_close(cards.get(s.n)),
                     "sentences": [{"n": k + 1, "at": round(offset + p.starts[k], 2), "seconds": round(p.spoken(k), 2),
                                    "words": items[k].words, "spoken": bool(items[k].wav), "text": items[k].written}
                                   for k in range(reached)]})
        offset += f.seconds
    return entries, pictures, placed, offset, rows, silences


def what_conform_did(r: dict) -> str:
    bits = []
    if r.get("cuts"):
        bits.append(f"{r['cut']:.1f}s cut")
    elif r.get("speed", 1.0) > CF.NOTICE:
        bits.append(f"sped up {r['speed']:g}x")
    if r.get("over"):
        bits.append(f"{r['over']:.1f}s behind the voice")
    return ", ".join(bits) or "shortened"


def up_in(shot, r0: float, r1: float) -> list[tuple[str, float]]:
    """The words up to read in [r0, r1] of a scene's recording, with the seconds of their reading time in it."""
    names = {"lower": "the lower third", "cover": "the card over the page"}
    ups = {t: key for t, what, key in shot.events if what == "up"}
    out = []
    for a, b in shot.protect:
        inside = min(b, r1) - max(a, r0)
        if inside > 0.05:
            key = ups.get(a, "")
            out.append((names.get(key, key.replace(":", " ") or "words"), inside))
    return out


def hold_for(k: int, n_sentences: int, over: float, pace: float) -> str:
    """The hold that gives sentence k's stretch `over` seconds more (a hold is divided by the pace)."""
    at = '"end"' if k >= n_sentences else str(k)
    return f"{{at = {at}, hold = {math.ceil(over * pace * 2) / 2:g}}}"


def refitted(f, shot) -> dict[int, float]:
    """Sentences that run behind although their steps took less than the voice now gives them, with how far behind:
    a kept recording (--footage) waited for an earlier timeline's sentence, and the words up in that wait keep their
    reading time. Not a director's change: a fresh rehearsal records them to this timeline."""
    out = {}
    for r in f.pieces:
        name = r["piece"]
        if shot is None or not name.isdigit() or r.get("over", 0.0) <= 0.1:
            continue
        k = int(name)
        took = shot.busy[k - 1][0] if k - 1 < len(shot.busy) else None
        if took is not None and took + 0.1 <= r["slot"]:
            out[k] = r["over"]
    return out


def director_notes(s: S.Scene, steps: dict, least: float, f, n_sentences: int, shot=None, pace: float = 1.0) -> list[str]:
    """What the scene's directions should change for the timeline: `min` (ignored there), a wait at the end (recording
    time, not a silence), steps that fell behind the voice (and the words up in them, whose reading time is never
    sped up), after steps too slow for their gap, a long cut, a scene that runs past its end."""
    notes = []
    if least:
        notes.append(f"min = {least:g} is ignored on the timeline (the voice sets the scene's length): where the "
                     "picture needs a silence, a hold ({at = N, hold = S})")
    waits = [st["wait"] for st in steps.get("end", ([], []))[0] if isinstance(st, dict) and "wait" in st]
    if waits:
        notes.append(f"wait {', '.join(f'{w:g}' for w in waits)} at the end is recording time, not a silence (the "
                     'conform shortens it where the page is still): for a pause there, {at = "end", hold = S}')
    behind = False
    for r in f.pieces:
        name = r["piece"]
        over = r.get("over", 0.0)
        if name.endswith(" after"):
            k = int(name.split()[0])
            if r["slot"] <= 0.05:  # no gap left: the sentence's own steps ran over (noted with it)
                continue
            if r.get("speed", 1.0) > CF.NOTICE or r.get("cuts") or over:
                where = (f"move them into sentence {k + 1}'s steps, or give the gap a hold "
                         f"({hold_for(k, n_sentences, max(over, 0.5), pace)})" if k < n_sentences
                         else f"or give the end a hold ({hold_for(k, n_sentences, max(over, 0.5), pace)})")
                notes.append(f"sentence {k}'s after steps took {r['recorded']:.1f}s for a {r['slot']:.1f}s gap "
                             f"({what_conform_did(r)}): {where}")
                behind = behind or over > 0.1
            continue
        label = "the lead" if name == "lead" else f"sentence {name}"
        if over > 0.1 and name.isdigit():
            k = int(name)
            if k in refitted(f, shot):  # the steps fit: the recording waited for an earlier timeline (--footage)
                continue
            ups = up_in(shot, r["from"], r["to"]) if shot is not None and "from" in r else []
            why = ""
            if ups:
                why = (f"; {' and '.join(u for u, _ in ups)} {'is' if len(ups) == 1 else 'are'} up in it, "
                       f"{' + '.join(f'{v:.1f}s' for _, v in ups)} of reading time that is never sped up")
            notes.append(f"{label}'s steps took {r['recorded']:.1f}s for its {r['slot']:.1f}s ({what_conform_did(r)}"
                         f"{why}): put words up a sentence earlier, show less, or hold after it "
                         f"({hold_for(k, n_sentences, over, pace)})")
            behind = True
        elif r.get("cut", 0.0) >= CUT_NOTE:
            notes.append(f"{label}: {r['cut']:.1f}s of screen cut (it took {r['recorded']:.1f}s for "
                         f"{r['slot']:.1f}s): start its steps a sentence earlier, or give it a hold")
    if f.stats["end_over"] > 0.1 and (behind or not refitted(f, shot)):
        notes.append(f"so it runs {f.stats['end_over']:.1f}s past its end" if behind else
                     f"it runs {f.stats['end_over']:.1f}s past its end (what is up near the end needs its reading "
                     f"time): put it up earlier, or give the end a hold "
                     f"({hold_for(n_sentences, n_sentences, f.stats['end_over'], pace)})")
    return notes


def voice_faults(placed: list, rows: list, film: Path | None) -> list[dict]:
    """Where the voice and the timeline disagree (pipeline/overlap.py): each piece where it is laid, against the
    planned sentences; and, when there is a film, its own sound too."""
    pieces = []
    for wav, at in placed:
        if wav:  # a sentence not yet spoken has no sound
            samples, rate = sf.read(wav, dtype="float32")
            pieces.append((at, OV.voiced(samples if samples.ndim == 1 else samples.mean(axis=1), rate)))
    if not pieces:
        return []
    mixed = None
    if film:
        pcm = subprocess.run([N.ffmpeg(), "-v", "error", "-i", str(film), "-vn", "-ac", "1", "-ar", "48000", "-f",
                              "f32le", "-"], capture_output=True, check=True).stdout
        mixed = OV.voiced(np.frombuffer(pcm, np.float32), 48000)
    said = [(x["at"], x["at"] + x["seconds"]) for r in rows for x in r["sentences"] if x["spoken"]]
    return [{"what": what, "from": round(a, 2), "to": round(b, 2),
             "scene": next((r["scene"] for r in reversed(rows) if r["start"] <= a), None)}
            for what, a, b in OV.faults(pieces, said, mixed)]


def timeline_files(sc, a, scenes, shots, fitted, plans, timing, results, cards, out: Path, work: Path, only, hub,
                   voice, pace: float, floors: dict, capture: dict | None = None):
    """The video, or its rehearsal, on its timeline: the picture fitted to the voice (pipeline/conform.py), the
    captions and clips where the plan put them, and a report: each scene's words a second against the video's (a
    scene more than 10 % off is flagged), what the conform did, the longest silence, and what a director should
    change. A rehearsal is as long as the final (a sentence not yet spoken: at the voice's usual pace). A final's
    report also has `capture`: its build slot, the builds running and the load as its recording started and ended,
    beside what the conform had to do to that recording (to see whether builds running at once slowed it)."""
    if capture is not None:  # the recording has just ended
        capture.update({"builds_running_at_end": len(G.slots_held()),
                        "load_at_end": [round(x, 1) for x in os.getloadavg()]})  # 1, 5 and 15 minutes
    entries, pictures, placed, total, rows, silences = on_timeline(scenes, shots, fitted, plans, timing, cards, pace)
    even = P.consistency(rows)
    tag = "" if not only else f"-scenes-{'-'.join(map(str, sorted(only)))}"
    name = ("rehearsal" if a.rehearse else sc.slug) + tag
    by = {r["scene"]: r for r in rows}
    report = {"title": sc.title, "script": str(Path(a.script).resolve()), "when": time.strftime("%Y-%m-%d %H:%M"),
              "path": "timeline", "pace": pace, "voice": {**vars(voice), "recipe": P.recipe_of(voice)},
              "seconds": round(total, 2), "length": clock(total), "words_per_second": even, "scenes": []}
    if a.rehearse and hub:
        report["hub"] = {"database": hub.db_name, "port": hub.port, "kept": a.keep}
    if a.footage:
        report["footage"] = str(Path(a.footage).resolve())
    totals = {"sped_up": 0, "fastest": 1.0, "sped_up_seconds": 0.0, "cuts": 0, "cut_seconds": 0.0,
              "stills_trimmed": 0.0, "behind": 0, "end_over": 0.0}
    director, refit = [], {}
    for s in scenes:
        r = {"scene": s.n, "name": s.name, "kind": kind(s), **results.get(s.n, {"status": "not reached"})}
        if s.n in fitted:
            f, p, shot, row = fitted[s.n], plans[s.n], shots[s.n], by[s.n]
            r.update({k: row[k] for k in ("start", "seconds", "words", "words_per_second", "off", "uneven",
                                         "speech_seconds", "speech_words_per_second", "close") if k in row})
            r["plan"] = {"lead": round(p.lead, 2), "tail": round(p.tail, 2), "seconds": round(p.seconds, 2),
                         "holds": {str(k): v for k, v in p.holds.items()}, "floor": p.least or None}
            r["sentences"] = [{**x, "recorded_at": round(shot.marks[x["n"] - 1], 2),
                               "steps_took": list(shot.busy[x["n"] - 1]) if x["n"] - 1 < len(shot.busy) else None}
                              for x in row["sentences"]]
            r["conform"] = f.stats
            r["pieces"] = f.pieces
            st = f.stats
            totals["sped_up"] += st["sped_up"]
            totals["fastest"] = max(totals["fastest"], st["fastest"])
            totals["sped_up_seconds"] += st["sped_up_seconds"]
            totals["cuts"] += st["cuts"]
            totals["cut_seconds"] += st["cut_seconds"]
            totals["stills_trimmed"] += st["stills_trimmed"]
            totals["behind"] += len(st["behind"])
            totals["end_over"] += st["end_over"]
            rf = refitted(f, shot)
            if rf:  # behind only because the kept recording waited for an earlier timeline
                r["refit_behind"] = {str(k): round(v, 2) for k, v in rf.items()}
                refit.update({(s.n, k): v for k, v in rf.items()})
            real = [b for b in st["behind"] if not (b["piece"].isdigit() and int(b["piece"]) in rf)]
            r["past_its_end"] = st["end_over"] > 0.1 and (bool(real) or not rf)
            r["director"] = director_notes(s, timing[s.n][3], floors[s.n], f, len(timing[s.n][0]), shot=shot,
                                           pace=pace)
            director += [{"scene": s.n, "note": x} for x in r["director"]]
        report["scenes"].append(r)
    totals = {k: round(v, 2) if isinstance(v, float) else v for k, v in totals.items()}
    report["conform"] = totals
    if capture is not None:
        recorded = sum(shots[s.n].seconds for s in scenes if s.n in shots)
        capture.update({"recorded_seconds": round(recorded, 1), "timeline_seconds": round(total, 1),
                        **{k: totals[k] for k in ("sped_up", "sped_up_seconds", "fastest", "cuts", "cut_seconds",
                                                  "behind")}})
        report["capture"] = capture
    longest = max(silences, key=lambda x: x["seconds"] - x["held"], default=None)
    report["silences"] = {"longest_unheld": longest, "holds": round(sum(x["held"] for x in silences), 2),
                          "gaps": {"sentence": (P.KOKORO_GAP if voice.engine == "kokoro"
                                                else round(P.gap(P.SENTENCE, pace), 2)),  # Kokoro: its own pauses
                                   "ellipsis": (P.KOKORO_LONG if voice.engine == "kokoro"
                                                else round(P.gap(P.LONG, pace), 2)),
                                   "page_to_page": round(P.gap(P.HUB_TAIL + P.HUB_LEAD, pace), 2),
                                   "card_to_card": round(P.gap(P.CARD_TAIL + P.CARD_LEAD, pace), 2)}}
    report["director"] = director
    report["played_off_camera"] = [{"scene": n, **r} for n, r in results.items()
                                   if r.get("status") == "played off camera"]
    over = [r["scene"] for r in report["scenes"] if r.get("past_its_end")]
    bad = [r["scene"] for r in report["scenes"] if r["status"] != "ok" or r.get("not_found")]
    unspoken = sum(1 for s in scenes for x in timing[s.n][0] if not x.wav)
    report["summary"] = {
        "ok": not bad and not over,
        "failed": [r["scene"] for r in report["scenes"] if r["status"] == "failed"],
        "not_reached": [r["scene"] for r in report["scenes"] if r["status"] == "not reached"],
        "targets_not_found": sum(len(r.get("not_found", [])) for r in report["scenes"]),
        "past_their_end": over, "uneven": even["uneven"], "director_changes": len(director),
        "refit_behind": len(refit), "unspoken_sentences": unspoken, "seconds": round(total, 2),
        "stand_in_answers": sum(len(r.get("stand_in_answers", []))
                                for r in report["scenes"] + report["played_off_camera"]),
        "labels_covering": sum(len(r.get("labels_cover", [])) for r in report["scenes"])}
    tone = None if a.tone == 0 else a.tone
    if pictures:
        log(f"assembling {total:.1f}s")
        if a.rehearse:
            srt = A.srt(entries, work / f"{name}.srt")
            if a.voiced:
                report["loudness"] = A.voiced(pictures, placed, srt, out / f"{name}-voiced.mp4", tone_db=tone)
                report["files"] = [str(out / f"{name}-voiced.mp4"), str(srt)]
            else:
                A.rehearsal(pictures, srt, out / f"{name}.mp4")
                report["files"] = [str(out / f"{name}.mp4"), str(srt)]
        else:
            picture = A.video(pictures, out / f"{name}.picture.mp4")
            report["loudness"] = A.audio(placed, total, out / f"{name}.wav", tone_db=tone)
            caps = A.srt(entries, out / f"{name}.srt")
            final, burned = out / f"{name}.mp4", (None if a.no_burn else out / f"{name}-captioned.mp4")
            A.mux(picture, out / f"{name}.wav", caps, final, burned)
            picture.unlink()
            picture.with_suffix(".ffconcat").unlink(missing_ok=True)
            (out / f"{name}.wav").unlink(missing_ok=True)
            info = A.probe(final)
            report.update({"seconds": info["seconds"], "streams": info["streams"]})
            report["files"] = [str(final), str(caps)] + ([str(burned)] if burned else [])
    heard = Path(report["files"][0]) if pictures and (a.voiced or not a.rehearse) else None  # the film with a voice
    faults = voice_faults(placed, rows, heard)
    report["voice_faults"] = faults
    report["summary"]["voice_faults"] = len(faults)
    report["summary"]["ok"] = report["summary"]["ok"] and not faults
    if not (a.keep_footage or a.footage):
        shutil.rmtree(work / "frames", ignore_errors=True)
    (out / f"{name}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    sm, ct = report["summary"], report["conform"]
    log(f"{name}: {clock(total)} ({total:.1f}s) at pace {pace:g}, {voice.engine}:{voice.voice}; {even['words_per_second']} "
        "words a second" + (f", scenes {even['uneven']} more than {even['within']:.0%} off it" if even["uneven"]
                            else f", every scene within {even['within']:.0%} of it")
        + f"; conform: {ct['sped_up']} stretches sped up"
        + (f" ({ct['sped_up_seconds']:.1f}s taken out, to {ct['fastest']:g}x)" if ct["sped_up"] else "")
        + f", {ct['cuts']} cuts ({ct['cut_seconds']:.1f}s), stills shortened {ct['stills_trimmed']:.1f}s"
        + (f"; longest silence {longest['seconds']:.2f}s before {longest['before']}"
           + (f" (a {longest['held']:g}s hold in it)" if longest["held"] else "") if longest else "")
        + (f"; {unspoken} sentences not yet spoken, at the voice's usual pace" if unspoken else "")
        + (f"; {len(refit)} sentences up to {max(refit.values()):.1f}s behind only because the kept recording waited "
           "for an earlier timeline (a fresh rehearsal records them to this one)" if refit else ""))
    if capture is not None:
        c = capture
        log(f"capture: build slot {c['slot']} of {c['slots']}; {c['builds_running']} final builds running (this one "
            f"included) as the recording started, {c['builds_running_at_end']} as it ended; load {c['load_at_start'][0]:g} then "
            f"{c['load_at_end'][0]:g} (over the last 15 minutes {c['load_at_end'][2]:g}); recorded "
            f"{c['recorded_seconds']:g}s for {c['timeline_seconds']:g}s on the timeline: {c['sped_up']} stretches sped "
            f"up ({c['sped_up_seconds']:g}s taken out, to {c['fastest']:g}x), {c['cuts']} cuts ({c['cut_seconds']:g}s), "
            f"{c['behind']} pieces behind the voice")
    log(f"{'rehearsal' if a.rehearse else 'build'} {'clean' if sm['ok'] else 'NOT clean'}: failed "
        f"{sm['failed'] or '-'}, not reached {sm['not_reached'] or '-'}, {sm['targets_not_found']} targets not found, "
        f"past their end {sm['past_their_end'] or '-'}"
        + (f"; {sm['stand_in_answers']} expects the stand-in answered otherwise (not failures)"
           if sm["stand_in_answers"] else "")
        + (f"; {sm['labels_covering']} callout labels cover something" if sm["labels_covering"] else "")
        + f"; {out / (name + '.json')}" + (f", sheets in {work}" if a.rehearse else ""))
    for d in director:
        log(f"  director, scene {d['scene']}: {d['note']}")
    for f in faults:
        log(f"  VOICE FAULT, scene {f['scene']}: {f['what']} from {f['from']:g}s to {f['to']:g}s")
    if faults or (a.rehearse and sm["failed"] and not a.loose):
        sys.exit(1)


def usual_pace(voice: N.Voice) -> dict:
    """How fast the voice speaks, from its clips in the cache: seconds = plus + per_character x the characters of the
    sentence as spoken, fitted (least squares) over every cached sentence of the series' scripts. With fewer than
    PACE_CLIPS of them, or a fit that makes no sense: PACE, the narrator's as measured when this was written."""
    xs, ys = [], []
    for f in sorted((VIDEOS / "scripts").glob("*.md")):
        try:
            lex = N.Lexicon(engine=voice.engine)  # a lexicon a script, as a build makes it (its [forms] are its own)
            items = [x for s in S.parse(str(f)).scenes for x in N.sentences(s.narration, lex)]
        except (Exception, SystemExit):  # noqa: BLE001 (a script being written: its clips are left out of the measure)
            continue
        N.lengths(items, voice, TTS_CACHE)
        for x in items:
            if x.wav:
                xs.append(len(x.spoken))
                ys.append(x.seconds)
    n = len(xs)
    if n >= PACE_CLIPS:
        mx, my = sum(xs) / n, sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        per = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0
        plus = my - per * mx
        if per > 0 and plus > -1:
            return {"plus": round(plus, 3), "per_character": round(per, 5), "clips": n}
    return {"plus": PACE[0], "per_character": PACE[1], "clips": n, "measured": False}


def projection(items: list, least: float, shot, lead: float, tail: float, pace: dict) -> dict:
    """The scene as the voice will make it: each sentence as long as its clip (spoken) or at the voice's usual pace
    (not yet), the pauses planned again from those as a final build plans them (N.plan, with the scene's `min`), and
    the steps as long as they took in this rehearsal (Shot.busy): a sentence's steps that outlast its new length hold
    the next sentence back, as Recorder.scene does. A sentence the rehearsal didn't reach counts its voice alone."""
    voiced = [x.seconds if x.wav else pace["plus"] + pace["per_character"] * len(x.spoken) for x in items]
    starts = N.plan([dataclasses.replace(x, seconds=v) for x, v in zip(items, voiced)], least)
    busy = list(shot.busy) if shot else []
    t, held = lead, 0.0
    for k, v in enumerate(voiced):
        took, after = busy[k] if k < len(busy) else (0.0, 0.0)
        if k + 1 < len(voiced):
            free = starts[k + 1] - starts[k]  # the voice and its pause, with nothing on screen to wait for
            slot = max(free, max(took, v) + after + GAP)
        else:  # the last: then the scene's `end` steps, and its tail
            free = v + GAP
            slot = max(took, v) + after + max(GAP, shot.end if shot and len(busy) == len(voiced) else 0.0)
        held += slot - free
        t += slot
    return {"seconds": t + tail, "held": held, "voiced": voiced, "timed": len(busy) >= len(voiced)}


def clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(round(seconds % 60)):02d}" if seconds % 60 < 59.5 else \
        f"{int(seconds // 60) + 1}:00"


def rehearsal_files(sc, a, scenes, shots, timing, results, out: Path, work: Path, only, hub, floors, voice):
    name = "rehearsal" if not only else f"rehearsal-scenes-{'-'.join(map(str, sorted(only)))}"
    entries, pictures, _, total = captions(scenes, shots, timing)
    report = {"title": sc.title, "script": str(Path(a.script).resolve()), "when": time.strftime("%Y-%m-%d %H:%M"),
              "hub": {"database": hub.db_name, "port": hub.port, "kept": a.keep}, "seconds": round(total, 1),
              "scenes": []}
    pace = usual_pace(voice)
    projected = {"seconds": 0.0, "held": 0.0, "spoken": 0, "paced": 0, "untimed": []}
    for s in scenes:
        items, _, _, _, starts = timing[s.n]
        r = {"scene": s.n, "name": s.name, "kind": kind(s), **results.get(s.n, {"status": "not reached"})}
        card = s.member is None and not s.portal
        lead, tail = (C.LEAD, C.TAIL) if card else (HUB_LEAD, HUB_TAIL)
        if s.n in shots:
            r.update(timing_report(s, items, starts, shots[s.n], lead, tail))
        p = projection(items, floors[s.n], shots.get(s.n), lead, tail, pace)
        r["projected_seconds"] = round(p["seconds"], 1)
        for row, v in zip(r.get("sentences", []), p["voiced"]):
            row["voiced_seconds"] = round(v, 2)
        projected["seconds"] += p["seconds"]
        projected["held"] += p["held"]
        projected["spoken"] += sum(1 for x in items if x.wav)
        projected["paced"] += sum(1 for x in items if not x.wav)
        if not p["timed"]:
            projected["untimed"].append(s.n)
        report["scenes"].append(r)
    report["projected"] = {
        # the video as the voice will make it, against the rehearsal's own clock (an unspoken sentence there is
        # words / MAX_WPS + 0.3 s: slower than the voice, so the rehearsal runs long)
        "seconds": round(projected["seconds"], 1), "length": clock(projected["seconds"]),
        "rehearsal_seconds": round(total, 1), "rehearsal_length": clock(total),
        "sentences_spoken": projected["spoken"], "sentences_at_the_voice_pace": projected["paced"],
        "under_six_minutes": projected["seconds"] <= LONGEST if not only else None,  # a part says nothing of the whole
        "covers": "the whole video" if not only else f"scenes {', '.join(map(str, sorted(only)))} only",
        "pace": pace, "steps_hold_the_voice_by": round(projected["held"], 1),
        # scenes not recorded to their end: what is left of them counts the voice alone, so the steps there add to it
        "steps_not_timed_in": projected["untimed"]}
    report["played_off_camera"] = [{"scene": n, **r} for n, r in results.items()
                                   if r.get("status") == "played off camera"]
    bad = [r["scene"] for r in report["scenes"] if r["status"] != "ok" or r.get("not_found")]
    report["summary"] = {
        "ok": all(r["status"] == "ok" for r in report["scenes"]) and not bad,
        "failed": [r["scene"] for r in report["scenes"] if r["status"] == "failed"],
        "not_reached": [r["scene"] for r in report["scenes"] if r["status"] == "not reached"],
        "targets_not_found": sum(len(r.get("not_found", [])) for r in report["scenes"]),
        "waits_over_1s": sum(len(r.get("waits", [])) for r in report["scenes"]),
        "unspoken_sentences": sum(1 for s in scenes for x in timing[s.n][0] if not x.wav),
        # not failures: the stand-in answered otherwise than the scene's `expect` (the real model must, in the build)
        "stand_in_answers": sum(len(r.get("stand_in_answers", []))
                                for r in report["scenes"] + report["played_off_camera"]),
        # not failures either: a callout's label had no clear place, and covers what labels_cover says
        "labels_covering": sum(len(r.get("labels_cover", [])) for r in report["scenes"]),
        "projected_seconds": report["projected"]["seconds"]}
    if pictures:
        srt = A.srt(entries, work / f"{name}.srt")
        log(f"assembling the rehearsal's {total:.1f}s")
        A.rehearsal(pictures, srt, out / f"{name}.mp4")
        report["files"] = [str(out / f"{name}.mp4"), str(srt)]
    shutil.rmtree(work / "frames", ignore_errors=True)
    (out / f"{name}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    sm = report["summary"]
    log(f"rehearsal {'clean' if sm['ok'] else 'NOT clean'}: failed {sm['failed'] or '-'}, not reached "
        f"{sm['not_reached'] or '-'}, {sm['targets_not_found']} targets not found, {sm['waits_over_1s']} waits over "
        f"{LATE:.0f}s" + (f"; {sm['stand_in_answers']} expects the stand-in answered otherwise (not failures)"
                          if sm["stand_in_answers"] else "")
        + (f"; {sm['labels_covering']} callout labels cover something" if sm["labels_covering"] else "")
        + f"; {out / (name + '.json')}, sheets in {work}")
    pj = report["projected"]
    log(f"projected voiced length {pj['length']} ({pj['covers']}; the rehearsal's clock: {pj['rehearsal_length']}): "
        f"{pj['sentences_spoken']} sentences at their clips, {pj['sentences_at_the_voice_pace']} at the voice's pace; "
        + ("a part of the video (rehearse it whole for its length)" if pj["under_six_minutes"] is None else
           "under six minutes" if pj["under_six_minutes"] else "OVER six minutes (STORY.md: say why, or cut)")
        + (f"; scenes {pj['steps_not_timed_in']} not recorded to their end count their voice alone"
           if pj["steps_not_timed_in"] else ""))
    if sm["failed"] and not a.loose:
        sys.exit(1)


def final_files(sc, a, scenes, shots, timing, out: Path, only, voice):
    entries, pictures, placed, offset = captions(scenes, shots, timing)
    report = []
    t = 0.0
    for s in scenes:
        shot, items = shots[s.n], timing[s.n][0]
        words = sum(x.words for x in items)
        spoken = (shot.marks[-1] + items[-1].seconds - shot.marks[0]) if items else 0
        report.append({"scene": s.n, "name": s.name, "start": round(t, 2), "seconds": round(shot.seconds, 2),
                       "words": words, "words_per_second": round(words / spoken, 2) if spoken else 0,
                       "sentences": [{"at": round(t + m, 2), "seconds": round(x.seconds, 2), "text": x.written}
                                     for x, m in zip(items, shot.marks)]})
        t += shot.seconds
    name = sc.slug if not only else f"{sc.slug}-scenes-{'-'.join(map(str, sorted(only)))}"
    log(f"assembling {offset:.1f}s")
    picture = A.video(pictures, out / f"{name}.picture.mp4")
    loud = A.audio(placed, offset, out / f"{name}.wav", tone_db=None if a.tone == 0 else a.tone)
    caps = A.srt(entries, out / f"{name}.srt")
    final, burned = out / f"{name}.mp4", (None if a.no_burn else out / f"{name}-captioned.mp4")
    A.mux(picture, out / f"{name}.wav", caps, final, burned)
    picture.unlink()
    picture.with_suffix(".ffconcat").unlink(missing_ok=True)
    shutil.rmtree(out / "frames", ignore_errors=True)
    info = A.probe(final)
    summary = {"title": sc.title, "script": str(Path(a.script).resolve()), "seconds": info["seconds"],
               "streams": info["streams"], "voice": vars(voice), "loudness": loud, "scenes": report,
               "files": [str(final), str(caps)] + ([str(burned)] if burned else [])}
    (out / f"{name}.json").write_text(json.dumps(summary, indent=2))
    log(f"done: {final} ({info['seconds']}s)" + (f", {burned}" if burned else "") + f", {caps}")


if __name__ == "__main__":
    main()
