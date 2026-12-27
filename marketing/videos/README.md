# Nova videos

This folder makes the narrated marketing videos: one for the medical device pack and one for each module. STORY.md sets out the series (storyboard.md was its first plan). The scripts
follow the series format (FORMAT.md), and each video's directions (`directions/<slug>.toml`) say how it is filmed:
DIRECTIONS.md is their cookbook. One command builds one video from its script, against a real hub driven in a browser.

In the videos the platform is called Nova: the cards, the close and the scripts' narration say so. The name is
one setting, `NAME` in `pipeline/brand.py`. The product's own pages, its code and this repository keep their names.

Nothing here is part of the product. The tools run in venvs of their own and never in the project's `.venv`, whose
runtime stays stdlib, pymongo and pypdf. Rendered videos, audio, the speech cache, frames and footage go in `out/`,
which is gitignored. The venvs, model caches and Chromium's libraries go in `~/.cache/practicehub-video/`.

## Commands

Run these from `marketing/videos/`. `VV` is the video venv's python, `~/.cache/practicehub-video/video-venv/bin/python`.
Chromium finds the libraries the system lacks in `~/.cache/practicehub-video/chromelibs` by itself; no
`LD_LIBRARY_PATH` to set. `scripts/` holds the series' scripts.

```
# rehearse one video: no voice, no Whisper, no GPU, the stand-in model; eight can run at once
$VV build.py scripts/dms.md --rehearse
$VV build.py scripts/dms.md --rehearse --scenes 4,5 --loose

# speak every scene of the scripts (Kokoro, a scene in one generation, on the GPU), hear each one back with Whisper
$VV sweep.py scripts/*.md

# a rehearsal with its voice (its scenes spoken first): the pacing as the final will have it, without a final build
$VV build.py scripts/dms.md --rehearse --voiced

# keep a rehearsal's recording, then fit it to the voice (or another pace) again, with no hub and no recording
$VV build.py scripts/dms.md --rehearse --keep-footage --out ~/somewhere/dms
$VV build.py scripts/dms.md --rehearse --voiced --footage ~/somewhere/dms/rehearsal --out ~/somewhere/voiced

# how Kokoro says a phrase, as written and with a spoken form after a "|" (as [say.kokoro] would give it), before
# the form goes in lexicon.toml; inline phonemes go after the "|", where the text would read them as a bracket
$VV sweep.py --try "The work is routed to Omar." --try "The work is routed to Omar.|routed=[routed](/ɹˈWtᵻd/)" --ref "The work is routed to Omar."

# the card scenes, each video's narration track and its timeline (no hub needed; its scenes spoken first)
$VV cards.py scripts/dms.md

# one video, start to finish: every scene must be spoken first (sweep.py)
$VV build.py scripts/dms.md

# the review panel's kit from that render: a contact sheet per scene, the captions and the timeline (out/dms/review/)
$VV review_kit.py dms
```

`build.py` works through these steps:

1. It reads the script and its directions (`directions/<slug>.toml`, if any). Every action is checked first: an
   unknown one, or a step at a sentence the scene doesn't have, stops it before anything is recorded.
2. It takes each scene's voice from the speech cache (`out/tts-scenes`), where `sweep.py` put it, with each
   sentence's start and end. A final build (or a `--voiced` rehearsal) that finds a scene not yet spoken stops at
   once and lists them. A silent rehearsal times those as the voice speaks instead. A final build then takes one of
   the build slots (`NOVA_BUILD_SLOTS`, 4 unless set) and shares the GPU lock with other builds, never with narration
   (see "The GPU"). A rehearsal takes no lock.
   Each scene is then laid on its timeline (`pipeline/pace.py`): a short lead, the voice at its own speed with any
   hold the director asks for, a short tail. Every sentence's start comes from that, never from the screen.
3. It sets up a fresh organization from the directions' `[org]` overlay (`init --overlay --owner`, no demo) in its own database, `scratch_video_<slug>` (a rehearsal:
   `scratch_rehearse_<slug>`, with its state in `~/.cache/practicehub-video/rehearse/<slug>/`), and serves it in dev
   mode on the first free port from 8340.
4. It runs the agents where the directions say so. In a final build these are the real agents: their profiles name
   the local Ollama model, the build only connects to Ollama as a client, and `NOVA_DEFAULT_MODEL` must be
   unset. A rehearsal's agents answer with the stand-in, and an `expect` the stand-in doesn't meet is reported, not
   failed.
5. It records each scene, its steps starting as their sentences start on the timeline, then fits the recording to
   the timeline (`pipeline/conform.py`): where the screen took longer than its sentence, that stretch is sped up (up
   to 4 times; past that it is cut, with a short dissolve); where it took less, its last frame holds. So the video is
   as long as its timeline, on any machine under any load, and no silence is longer than the voice's own pauses and
   the gaps the pace sets, except a director's hold. The callouts are drawn over the page and exist only in the
   recording; a callout stays up at least its reading time. Card scenes are recorded as `cards.py` records them, so a
   video and its cards agree: a story card (`pipeline/storycards.py`) from the scene's `card` in the directions, else
   a draft card from its first quoted shot. The close is a quiet supernova (`pipeline/closing.py`),
   at least 7 s long at any pace and never sped up. A scene on the portal's public pages is filmed from the portal,
   signed in as the member the directions name.
6. It writes the outputs to `out/<slug>/`:
   - `<slug>.mp4`, with soft captions;
   - `<slug>-captioned.mp4`, with the captions burned in;
   - `<slug>.srt`;
   - a report, `<slug>.json`.

   A rehearsal writes `rehearsal.mp4` (1280x720, captions burned in), a contact sheet per scene in `rehearsal/` and
   its report, `rehearsal.json` (DIRECTIONS.md, "Rehearsing", says how to read it). It is on the same timeline as
   the final, so it is as long as the final. A `--voiced` rehearsal also writes `rehearsal-voiced.mp4`, full size,
   with the narration and the captions burned in.
7. It stops the hub and drops its database.

Its options:

- `--rehearse`: the rehearsal above.
- `--scenes 2,3`: cut a few scenes. The hub scenes before them that are left out are played off camera, at speed,
  for the state they leave.
- `--loose`: a rehearsal goes on after a failed scene; a final build shows a missing callout's label alone.
- `--keep`: leave the hub and its database up.
- `--db NAME`: another scratch database (scratch_video_*, scratch_rehearse_* or scratch_pipe_*).
- `--files DIR`: where `attach` takes its files from (by default `out/v3/<slug>/files/`).
- `--port N`: use another port. Never use 8080, 9980 or 11434. 8200 belongs to another dev hub.
- `--install NAME` (with `--fresh` and `--drop`): record from a shared install, `scratch_video_<NAME>`, kept afterwards.
- `--seed-cache DIR`: keep the organization as a seed once it is set up (`[org]`, `[[people]]`, `[load]`), and start the
  next build with the same setup from it (`pipeline/seedcache.py`). A final build's seed holds the real documents it
  loaded, so a folder inside a git repository is refused.
- `--no-burn`: skip the burned-in copy.
- `--pace P`: the video's pace (by default the directions' `pace`, else 1.5). It sets everything that isn't speech:
  each scene's lead and tail, the director's holds and waits, typing, the cursor's glide and how long words on screen
  stay up at least. The voice always keeps its own speed.
- `--voiced`: a rehearsal with its voice (every scene spoken first).
- `--keep-footage`: a rehearsal keeps its recording (`<out>/rehearsal/footage.json` and its frames), so that
  `--footage <out>/rehearsal` can fit it again to the voice or another pace with no hub and no recording.
- `--voice chatterbox`: the pilot's voice (Chatterbox calm, a clip a sentence) instead of the narrator.
- `--live`: the old path, kept until the timeline has made a clean final build: Chatterbox, the voice waiting for the
  screen, pauses widened to 2.5 words a second, `min` honoured.
- `--tone DB`: the room tone's level (-64 by default; 0 for none).

`cards.py` writes these files under `out/<slug>/`:

- `narration/sceneNN.wav` and `narration/<slug>-narration.wav`, each scene on its timeline and the whole narration,
  at -16 LUFS;
- `cards/sceneNN*.mp4` and `.srt` for every card scene (no one signs in). A story card is drawn from the scene's
  `card` in the directions (DIRECTIONS.md, "Story cards"). Each video's close is the story card of kind "close"
  ("Nova" / "Agents prepare. People decide. Nova does the rest.", with the call-to-action line kept blank
  until it is supplied), with or without a `card` in the directions. `pipeline/closing.py` draws it as a quiet supernova;
  without that file, `pipeline/storycards.py` draws it. A card scene with no `card` in the
  directions gets a draft card from its first quoted shot;
- `timeline.json` and `timeline.md`: each scene's sentences on its timeline, and its words a second against the
  video's own. A scene more than 10 % off is flagged: that is how even the pace is. The close is left out of the
  average, since its length is its floor's.

## Tools

`tools/` holds what the people writing directions use beside a rehearsal (DIRECTIONS.md, "Tools"):

- `sentences.py`: a script's sentences, numbered as the directions' `at` counts them, each with when it starts in
  its scene and how long its voice is, each scene's length on the timeline and the video's at its pace.
- `page_shot.py`: a hub page as the recording sees it, what each target matches, and where a callout's label lands.
- `snapshot.py`: save a scratch hub (its database and state folder together) and put it back.

## The voice

The narrator is Kokoro-82M (Apache-2.0) with its `af_heart` voice at speed 1.0, chosen by ear from the voice lab
(`out/voice-lab/`). It speaks each scene whole, in one generation, so its intonation and its pauses between sentences
are its own; "..." is kept as written, where it pauses a little longer. It runs locally on the GPU, from its own venv
(`pipeline/kokoro_voice.py`, run by `~/.cache/practicehub-video/kokoro-cuda-venv`):

- It stops if torch has no CUDA. Nothing falls back to the CPU.
- Each scene's audio (`out/tts-scenes/kokoro-<key>.wav`) comes with a JSON of each sentence's start and end and each
  word's, from Kokoro's own token timestamps: the build places the sentences, the directions' `at = k` steps and the
  captions by them. The key holds the voice, its speed, its seed and the scene's text, so a scene spoken any other way
  is never reused.
- The voice's speed is never changed afterwards. The video's `pace` sets only what isn't speech.

Whisper (faster-whisper medium.en, MIT, also on the GPU) hears every scene back after a sweep, and `sweep.py` reports
any word heard wrong (`out/sweep-kokoro.json`). The comparison (`pipeline/hear.py`) counts spellings that sound the
same as the same word: numbers in words or digits ("five hundred", 500), "kappa" for CAPA, "cue" for queue. A word
heard as the voice was told to say it ("part eleven" for 21 CFR 11) is right too.

`lexicon.toml` says how the voice should say what the scripts write, such as "ISO 13485", "CAPA" and record keys. The
spoken forms are per engine: `[say]` for both, `[say.kokoro]` and `[say.chatterbox]` for one (Kokoro takes inline
phonemes, `[CAPA](/kˈæpʌ/)`). The captions keep the written form. When Whisper hears a word wrong, try spellings with
`sweep.py --try` and put the one heard right under the engine's table; the scene is then spoken again on the next
sweep.

Chatterbox (Resemble AI, MIT licence) stays available as the pilot's voice (`--voice chatterbox`, and `--live`): its
default voice, exaggeration 0.45, cfg 0.3, seed 7, a clip a sentence (`out/tts-cache`), re-taken until Whisper hears it
right (`takes.toml` records any seed other than 7). It marks its audio with Resemble's Perth watermark, which can't be
heard. A sweep with it loads Chatterbox once for its first pass, every re-take round and every script on its command
line (`pipeline/narration.py`, `Speaker`; `speech_worker.py --serve`).

## The GPU

Narration runs on the GPU alone. `pipeline/gpu.py` keeps a lock, `~/.cache/practicehub-video/gpu.lock`:

- Whatever loads Kokoro, Chatterbox or Whisper (a sweep, `pipeline/kokoro_voice.py` run on its own; `cards.py` or
  `ab.py` when they have a Chatterbox sentence to speak) holds it exclusively until it ends. `kokoro_voice.py` run by
  a sweep uses the sweep's hold.
- A final build holds it shared: it loads neither model, but its agents use Ollama on the same GPU. At most
  `NOVA_BUILD_SLOTS` final builds run at once, 4 when it is not set (`build-slot-1.lock` to `build-slot-N.lock` beside
  it). A build waits while that many are running, counting builds started with a higher setting, so
  `NOVA_BUILD_SLOTS=2` drops back to two as the builds already running finish. Each final's report says how much its
  recording had to be conformed, beside its slot and the load (`capture`).
- A rehearsal takes no lock.
- Narration goes first: while a sweep waits for the lock, builds that haven't started yet wait behind it.
- Whoever waits says what for, and for whom (`gpu-holders/<pid>`). The locks are flock(2), so a run that dies lets go.

## Other voices

The second voice is Chatterbox (above). The next best voice for the series is Kyutai TTS 1.6B (CC-BY-4.0). Two voices are not allowed because their licences don't permit commercial use: XTTS-v2
(Coqui Public Model Licence) and F5-TTS (CC-BY-NC).

## Setup

All of these are outside the repository. Run pip with `TMPDIR=$HOME/.cache/pip-tmp`, because /tmp is held in
memory.

- **Video venv** (Python 3.12, `~/.cache/practicehub-video/video-venv`). It holds playwright, faster-whisper
  (ctranslate2 4.9 for CUDA 12), numpy, soundfile, imageio-ffmpeg and pypdfium2 (Apache-2.0 or
  BSD-3-Clause; it draws a PDF inset's page: `TMPDIR=$HOME/.cache/pip-tmp .../video-venv/bin/pip install pypdfium2`).
  Then run `playwright install chromium`.
- **Chromium's libraries** (when the system lacks them):
  `conda create -p ~/.cache/practicehub-video/chromelibs -c conda-forge nss nspr alsa-lib`. The recorder puts its
  `lib` on the browser's library path.
- **Kokoro venv** (Python 3.12, `~/.cache/practicehub-video/kokoro-cuda-venv`): kokoro and misaki with a torch
  built for CUDA, the model and its voices in the local Hugging Face cache (`hexgrad/Kokoro-82M`).
  `pipeline/kokoro_voice.py` runs offline (`HF_HUB_OFFLINE=1`) and never downloads. `VIDEO_KOKORO_PYTHON` names
  another python.
- **Chatterbox venv** (Python 3.11, `~/.cache/practicehub-video/chatterbox-cuda-venv`):

  ```
  ~/.cache/practicehub-video/py311/bin/python -m venv ~/.cache/practicehub-video/chatterbox-cuda-venv
  TMPDIR=$HOME/.cache/pip-tmp .../chatterbox-cuda-venv/bin/pip install chatterbox-tts==0.1.7
  TMPDIR=$HOME/.cache/pip-tmp .../chatterbox-cuda-venv/bin/pip install --index-url https://download.pytorch.org/whl/cu132 \
      torch==2.15.0 torchaudio==2.11.1
  ```

  - Chatterbox pins torch 2.6.0, and this installs over the pin on purpose. pip warns about it, and Chatterbox
    runs on 2.15. torchaudio 2.11.1 is the last torchaudio release, and it is the one that index serves with
    torch 2.15.
  - cu132 suits a driver that reports CUDA 13.2 or later. It covers the RTX 50 series (sm_120).
  - Don't uninstall the CUDA 12 nvidia packages pip leaves behind: they share files with the CUDA 13 ones.
- **Whisper's CUDA 12 libraries**. Torch 2.15 brings CUDA 13, but ctranslate2 needs 12:

  ```
  TMPDIR=$HOME/.cache/pip-tmp pip install --target ~/.cache/practicehub-video/whisper-cuda12 \
      nvidia-cublas-cu12==12.8.3.14 nvidia-cuda-runtime-cu12==12.8.57 nvidia-cudnn-cu12==9.7.1.26
  ```

  `pipeline/hear.py` loads them before Whisper starts.
- **ffmpeg** comes from imageio-ffmpeg. Set `VIDEO_FFMPEG` to use another.

## Rules the videos keep

- **Claims:**
  - Say "written to ISO 13485 and 21 CFR 820". Never call the pack compliant, certified, validated or approved by
    a regulator.
  - Nothing in the videos is regulatory advice.
  - Agents read, draft and suggest. People decide and sign. An agent never signs.
  - A video shows only what the hub does. Anything it can't show yet goes in its script's "UI gaps" section.
- **Names:** the companies and people are made up. Don't use real company names, logos or trademarks.
- **Databases:** each run uses its own scratch database: `scratch_video_*` for a build, `scratch_rehearse_*` for a
  rehearsal. `init --force` is only ever given one of those.
- **Git:** commit only the scripts, the directions, the pipeline, the tools, the series' guides (STORY.md,
  FORMAT.md, DIRECTIONS.md, the storyboard) and this README.
