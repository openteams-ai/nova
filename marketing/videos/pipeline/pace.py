"""A video's pace, and its audio-first timeline.

A scene's voice decides its time. The voice speaks the scene (a recipe, below) and says where each sentence starts and
ends; the scene's lead, its holds and its tail are laid around that (plan()), and that gives every sentence its start
and the scene its length. The recording is then fitted to that timeline (pipeline/conform.py), never the other way
round: where the screen took longer than its sentence, that stretch is sped up (or cut, past a limit); where it took
less, its last frame holds. So no silence is longer than the voice's own pauses and the gaps below, on any machine
under any load, except a hold a director asks for (a `hold` step).

The voice is spoken at its own speed: pace never stretches or speeds it. One setting, `pace` (PACE; a directions
file's top-level `pace`; build.py --pace), governs what is not speech, each divided by it:
- a scene's lead and tail (a hub scene's 0.6 and 1.0 s, a card scene's 0.8 and 1.2 s), between scenes on cards.py's
  track (1.0 s), a director's holds, and the gaps the sentence-by-sentence voice leaves (0.25 s after a sentence,
  0.6 s at an ellipsis or a paragraph's end);
- the recording: typing, the cursor's glide, scrolling, the settling pauses and a director's waits run `pace` times
  faster (Recorder.slow = 1 / pace);
- the least time a callout, a lower third or a card laid over a page stays up: its reading time, read_time().

The voice is pluggable (speak(): a scene's sentences in, its audio and each sentence's start and end out), chosen by
the voice's engine:
- kokoro, the series' narrator: a whole scene in one generation (pipeline/kokoro_voice.py, in its own CUDA venv; sweep.py
  speaks them), its pauses the voice's own. Each sentence's start and end come from Kokoro's own token timestamps
  (the module's JSON numbers the sentences as narration.sentences does; where it can't, the words are matched to the
  script's). Where a director holds after a sentence, the scene's audio is cut in the pause there, so it is still
  one take. A scene is parsed as the module parses it: on its own, with a fresh lexicon (scene_sentences()).
- chatterbox: a clip a sentence (sweep.py), laid end to end with the gaps above (the pilot's voice).
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from . import narration as N

VIDEOS = Path(__file__).resolve().parent.parent
PACE = 1.5  # the series' pace: 1.0 is the pilot's gaps
SENTENCE, LONG = N.PAUSE_SENTENCE, N.PAUSE_LONG  # the sentence-by-sentence voice's gaps: after a sentence, at "..."
HUB_LEAD, HUB_TAIL = 0.6, 1.0  # a hub scene's silence before its first word and after its last
CARD_LEAD, CARD_TAIL = 0.8, 1.2  # a card scene's
BETWEEN = 1.0  # between scenes on a narration track of their own (cards.py)
CLOSE_LEAST = 7.0  # seconds: the close (the supernova) is at least this long at any pace, never sped up
# seconds: each of the close's lines starts to come up this long before its sentence. A line fades in over 0.6 s
# (pipeline/closing.py), and called as its sentence started it read about half a second after its caption.
REVEAL_AHEAD = 0.2
READ_LEAST, READ_BASE, READ_WORD = 1.0, 1.0, 0.25  # reading time: a second, and a quarter second a word, / pace
SCENES = VIDEOS / "out" / "tts-scenes"  # a scene spoken whole: <voice>-<key>.wav, and its timings, <...>.json
# Kokoro af_heart at speed 1.0 (the voice lab): about 215 words a minute inside a sentence, 0.45 s between sentences,
# 0.5 s at "...". A rehearsal times a scene not yet spoken by these.
KOKORO_WPS, KOKORO_GAP, KOKORO_LONG = 215 / 60, 0.45, 0.50


def gap(seconds: float, pace: float) -> float:
    return seconds / pace


def read_time(words: int, pace: float) -> float:
    """How long words on screen stay up at least: about a second and a quarter second a word, scaled by pace, and
    never under a second (nothing flashes)."""
    return max(READ_LEAST, (READ_BASE + READ_WORD * words) / pace)


# ---------------------------------------------------------------------------------------------- the voice
@dataclass
class Spoken:
    """A scene's voice: clips [(wav, seconds from its first word, the index of the first sentence in it)], and each
    sentence's start and end (from the first word), and the last word's end."""
    clips: list[tuple[str, float, int]] = field(default_factory=list)
    starts: list[float] = field(default_factory=list)
    ends: list[float] = field(default_factory=list)
    seconds: float = 0.0


def sentences_recipe(items: list[N.Sentence], pace: float, voice: N.Voice, breaks: set[int]) -> Spoken:
    """The sentence-by-sentence voice (Chatterbox): each sentence's own clip (sweep.py spoke it; a rehearsal times one
    not yet spoken by the voice's usual pace, its .seconds), laid end to end with the gaps after each, / pace. Every
    sentence is a clip of its own, so it breaks wherever a hold asks."""
    out, at = Spoken(), 0.0
    for k, x in enumerate(items):
        secs = sf.info(x.wav).duration if x.wav else x.seconds
        if x.wav:
            out.clips.append((x.wav, at, k))
        out.starts.append(at)
        out.ends.append(at + secs)
        at += secs + (gap(x.pause, pace) if k < len(items) - 1 else 0.0)
    out.seconds = out.ends[-1] if out.ends else 0.0
    return out


def scene_sentences(narration: str, voice: N.Voice, lex: N.Lexicon) -> list[N.Sentence]:
    """A scene's sentences as its voice is given them. Kokoro is given a scene whole and parses it on its own with a
    fresh lexicon (pipeline/kokoro_voice.py), so a [form] one scene teaches is not carried into the next; Chatterbox's
    sentences share the script's lexicon (`lex`), as its clips were spoken."""
    return N.sentences(narration, N.Lexicon(engine=voice.engine) if voice.engine == "kokoro" else lex)


def scene_text(items: list[N.Sentence]) -> str:
    """What the voice is given for a whole scene: its sentences' spoken forms, "..." kept, one line."""
    return " ".join(x.spoken for x in items)


def scene_files(items: list[N.Sentence], voice: N.Voice, cache: Path = SCENES) -> tuple[Path, Path]:
    """Where a scene spoken whole is cached: its audio and its timings, keyed by the voice and the text."""
    stem = f"{voice.tag}-{voice.key(scene_text(items))}"
    return cache / f"{stem}.wav", cache / f"{stem}.json"


_MARKUP = re.compile(r"\[([^\]]+)\]\(/[^)]*/\)")  # Kokoro's inline phonemes: [routed](/ɹˈWtᵻd/) says routed


def said_words(text: str) -> list[str]:
    """The words a voice says, for matching: markup out, lower case, letters, digits and apostrophes."""
    text = _MARKUP.sub(r"\1", text).replace("’", "'").lower()
    return [w for w in re.findall(r"[a-z0-9']+", text) if w.strip("'")]


def timed_words(timings: dict) -> list[tuple[str, float, float]]:
    """The spoken words in a scene's timings (pipeline/kokoro_voice.py's JSON): (word, start, end), in order."""
    out = []
    for w in timings.get("words") or []:
        text = w.get("text", w.get("word", ""))
        start, end = w.get("start"), w.get("end")
        if start is None or end is None:
            continue
        for part in said_words(text):
            out.append((part, float(start), float(end)))
    return out


def timings(items: list[N.Sentence], doc: dict) -> tuple[list[float], list[float]]:
    """Each sentence's start and end in a scene spoken whole (seconds into its audio), from its timings: the
    module's own sentences when they are these (as many, each spoken alike, each timed); else its words matched to
    the script's (align())."""
    got = doc.get("sentences") or []
    if (len(got) == len(items) and all(g.get("start") is not None and g.get("end") is not None for g in got)
            and all(g.get("spoken", x.spoken) == x.spoken for g, x in zip(got, items))):
        return [float(g["start"]) for g in got], [float(g["end"]) for g in got]
    return align(items, timed_words(doc))


def align(items: list[N.Sentence], words: list[tuple[str, float, float]]) -> tuple[list[float], list[float]]:
    """Each sentence's start and end in a scene spoken whole: its words matched to the voice's (difflib), its first
    heard word's start and its last's end. A word not matched is placed by its neighbours."""
    mine = [(w, i) for i, x in enumerate(items) for w in said_words(x.spoken)]
    sm = difflib.SequenceMatcher(None, [w for w, _ in mine], [w for w, _, _ in words], autojunk=False)
    at: dict[int, int] = {}
    for b in sm.get_matching_blocks():
        for j in range(b.size):
            at[b.a + j] = b.b + j
    starts, ends = [], []
    for i in range(len(items)):
        idx = [k for k, (_, u) in enumerate(mine) if u == i]
        hit = [k for k in idx if k in at]
        if hit:
            per = 1.0 / KOKORO_WPS  # words before the first one heard: back at the voice's rate
            starts.append(max(0.0, words[at[hit[0]]][1] - per * idx.index(hit[0])))
            ends.append(words[at[hit[-1]]][2] + per * (len(idx) - 1 - idx.index(hit[-1])))
        else:
            starts.append(None)
            ends.append(None)
    last = words[-1][2] if words else 0.0
    for i in range(len(items)):  # a sentence none of whose words was heard: between its neighbours
        if starts[i] is None:
            before = next((ends[j] for j in range(i - 1, -1, -1) if ends[j] is not None), 0.0)
            after = next((starts[j] for j in range(i + 1, len(items)) if starts[j] is not None), last)
            starts[i], ends[i] = before, max(before, after)
    for i in range(1, len(items)):  # in order
        starts[i] = max(starts[i], starts[i - 1])
        ends[i] = max(ends[i], starts[i])
    return starts, ends


def estimate(items: list[N.Sentence]) -> tuple[list[float], list[float]]:
    """A scene Kokoro has not spoken yet, timed as it would speak it (a rehearsal's)."""
    starts, ends, at = [], [], 0.0
    for k, x in enumerate(items):
        starts.append(at)
        ends.append(at + x.words / KOKORO_WPS)
        at = ends[-1] + (KOKORO_LONG if x.written.rstrip('"”’)').endswith(("...", "…")) else KOKORO_GAP)
    return starts, ends


def cut_at(wav: Path, at: float, upto: float | None, stem: str) -> str:
    """The stretch [at, upto) of a scene's audio, as a clip of its own (a hold falls between): faded 5 ms at each
    cut so it doesn't click (the cuts fall in the voice's pauses)."""
    out = wav.with_name(f"{wav.stem}-{stem}.wav")
    if not out.exists():
        x, sr = sf.read(str(wav), dtype="float32")
        a, b = int(round(at * sr)), (len(x) if upto is None else int(round(upto * sr)))
        y = x[a:b].copy()
        f = min(len(y) // 2, int(0.005 * sr))
        if f and a > 0:
            y[:f] *= np.linspace(0, 1, f, dtype=np.float32)
        if f and upto is not None:
            y[-f:] *= np.linspace(1, 0, f, dtype=np.float32)
        part = out.with_suffix(".part.wav")
        sf.write(str(part), y, sr)
        part.replace(out)
    return str(out)


def scene_recipe(items: list[N.Sentence], pace: float, voice: N.Voice, breaks: set[int]) -> Spoken:
    """A scene spoken whole (Kokoro): its audio, and each sentence's start and end from the voice's word timings. A
    break (a hold after sentence k) cuts the audio in the pause between k and k + 1. A scene not spoken yet (a silent
    rehearsal's) is timed by estimate()."""
    wav, js = scene_files(items, voice)
    out = Spoken()
    if not items:
        return out
    if wav.exists() and js.exists():
        starts, ends = timings(items, json.loads(js.read_text()))
    else:
        starts, ends = estimate(items)
        wav = None
    s0 = starts[0]
    out.starts, out.ends = [s - s0 for s in starts], [e - s0 for e in ends]
    out.seconds = out.ends[-1]
    if wav is not None:
        cuts = sorted(k for k in breaks if 0 < k < len(items))  # after sentence k (1-based): before index k
        edges = [0.0] + [(ends[k - 1] + starts[k]) / 2 for k in cuts] + [None]
        firsts = [0] + cuts
        if not cuts:
            out.clips.append((str(wav), -s0, 0))
        for j, first in enumerate(firsts):
            if cuts:
                a, b = edges[j], edges[j + 1]
                # the name says where the cut ends too: a cut to other breaks is another file, not this one from the cache
                end = cuts[j] if j < len(cuts) else len(items)
                clip = cut_at(wav, a, b, f"from{first}to{end}")
                out.clips.append((clip, a - s0, first))
    return out


RECIPES = {"kokoro": scene_recipe, "chatterbox": sentences_recipe}


def recipe_of(voice: N.Voice) -> str:
    return "a scene in one generation" if voice.engine == "kokoro" else "a clip a sentence"


def speak(items: list[N.Sentence], pace: float, voice: N.Voice, breaks: set[int] = frozenset()) -> Spoken:
    """A scene's voice, by its engine's recipe: breaks are the sentences (1-based) after which its speech must stop
    (a hold follows them)."""
    return RECIPES[voice.engine](items, pace, voice, set(breaks))


def spoken_scenes(said: dict[int, list[N.Sentence]], voice: N.Voice) -> list[int]:
    """For a voice that speaks scenes whole: mark each sentence of a scene already spoken (.wav: the scene's audio)
    and time the others as the voice would (.seconds); return the scenes not spoken yet."""
    missing = []
    for n, items in said.items():
        wav, js = scene_files(items, voice)
        done = wav.exists() and js.exists()
        if done:
            starts, ends = timings(items, json.loads(js.read_text()))
        else:
            starts, ends = estimate(items)
            missing.append(n)
        for x, a, b in zip(items, starts, ends):
            x.wav, x.seconds = (str(wav) if done else ""), b - a
    return missing


# ---------------------------------------------------------------------------------------------- a scene's plan
@dataclass
class Plan:
    """A scene on the timeline: each sentence's start and end (seconds into the scene), the clips there (wav, seconds
into the scene, the index of the first sentence it speaks), the holds, and the scene's length."""
    lead: float
    tail: float
    starts: list[float]
    ends: list[float]
    clips: list[tuple[str, float, int]]
    holds: dict
    seconds: float
    least: float = 0.0  # the scene's floor (the close's), when it set the length

    def spoken(self, k: int) -> float:
        """Sentence k's (0-based) voice."""
        return self.ends[k] - self.starts[k]

    def held(self) -> float:
        return sum(self.holds.values())


def plan(spoken: Spoken, lead: float, tail: float, holds: dict | None = None, least: float = 0.0) -> Plan:
    """The scene's timeline: its lead, the voice (each hold's silence after its sentence), its tail; at least `least`
    long (the close's floor: its last words, then the picture runs on). holds: {sentence k (1-based) or "end":
    seconds}, already at the pace."""
    n = len(spoken.starts)
    given, holds = holds or {}, {}
    for k, v in given.items():  # after the last sentence (or past it) is the scene's end
        if float(v) > 0:
            key = "end" if k == "end" or int(k) >= n else int(k)
            holds[key] = holds.get(key, 0.0) + float(v)

    def before(i: int) -> float:  # the holds before sentence i (0-based): after sentences 1..i
        return sum(v for k, v in holds.items() if k != "end" and k <= i)
    starts = [lead + spoken.starts[i] + before(i) for i in range(n)]
    ends = [lead + spoken.ends[i] + before(i) for i in range(n)]
    clips = [(wav, lead + at + before(first), first) for wav, at, first in spoken.clips]
    voice_end = ends[-1] if n else lead
    seconds = voice_end + holds.get("end", 0.0) + tail
    return Plan(lead, tail, starts, ends, clips, holds, max(seconds, least), least if least > seconds else 0.0)


FLAG = 0.10  # a scene whose words a second are more than this off the video's own is flagged: the pace isn't even


def consistency(rows: list[dict], within: float = FLAG) -> dict:
    """How even a video's pace is. rows: a scene each, {"scene", "words", "seconds", "close"}: each gets its words a
    second ("words_per_second") and how far that is off the video's ("off", a fraction); a scene more than `within`
    off is flagged ("uneven"). The video's is its words over its seconds, the close left out (its length is its
    floor's: a few words over a picture that runs on), as is a scene with no words."""
    counted = [r for r in rows if not r.get("close") and r["words"] and r["seconds"] > 0]
    words, seconds = sum(r["words"] for r in counted), sum(r["seconds"] for r in counted)
    mean = words / seconds if seconds else 0.0
    for r in rows:
        r["words_per_second"] = round(r["words"] / r["seconds"], 2) if r["seconds"] > 0 else 0.0
        if r in counted and mean:
            r["off"] = round(r["words_per_second"] / mean - 1, 3)
            r["uneven"] = abs(r["off"]) > within
    return {"words_per_second": round(mean, 2), "within": within,
            "uneven": [r["scene"] for r in rows if r.get("uneven")]}


def caption_ends(p: Plan, pace: float) -> list[float]:
    """When each sentence's caption goes: a beat after its voice, and before the next one's."""
    out = []
    for k in range(len(p.starts)):
        nxt = p.starts[k + 1] if k + 1 < len(p.starts) else p.seconds
        out.append(min(p.ends[k] + 0.35 / pace, nxt - 0.05))
    return out
