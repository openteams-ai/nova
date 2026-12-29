# Directions: the cookbook

A video is two files. The script (`scripts/<slug>.md`, FORMAT.md) says what the viewer sees and hears. The directions
(`directions/<slug>.toml`) say what the browser does, sentence by sentence. The voice comes first: each scene is
spoken whole, and when its sentences start sets the scene's timeline. The build records the hub doing it for real, each
step starting as its sentence starts, then fits the recording to that timeline (see "Timing").

This file is for the people and agents writing directions. It covers the format, every action with an example, the
targets that work on the hub's common page parts, timing, what fails a take, and how to rehearse.

## Quick start

Run these from `marketing/videos/`. Nothing here needs the GPU.

```sh
VV=~/.cache/practicehub-video/video-venv/bin/python

$VV tools/sentences.py scripts/<slug>.md          # each scene's numbered sentences: what `at = k` means
$VV build.py scripts/<slug>.md --rehearse         # the whole video, rehearsed
$VV build.py scripts/<slug>.md --rehearse --scenes 4,5 --loose
```

Then look at `out/<slug>/rehearsal.json` and the contact sheets in `out/<slug>/rehearsal/` (see "Rehearsing" below).
Chromium's missing libraries are found in `~/.cache/practicehub-video/chromelibs` without `LD_LIBRARY_PATH`.

## The file

```toml
# directions/<slug>.toml (an example: every value is one video's)
sign = ["omar", "kayla"]         # who types a passphrase on camera (default: every scene's member)
ack = ["omar", "kayla"]          # whose notices from the demo's seed are cleared first (default: every scene's member)
dev = true                       # false: people sign in with their passphrase, as the hub is used
portal = {member = "client-portal", issuer = "anne"}    # serve the portal beside the hub, for a portal scene
track = ["Received", "Triage", "Reportability", "Investigation", "Reporting", "Closing", "Closed"]   # the stage strip
track_name = "Complaint"         # optional: the strip's name, at its left
lower_at = "top"                 # optional: where lower thirds go ("bottom", the default; "top"; or px up: see lower)
pace = 1.5                       # optional: the video's pace (1.5 by default; see "Timing"); --pace overrides it
final_org = {sbir = {agencies = ["DOD"]}}   # optional: organization settings for a final build only (merged over the overlay's own)
rehearsal_org = {sbir = {agencies = ["DOD"]}}   # optional: the same for a rehearsal only
theme = "light"                  # optional: the video's look, "dark" (the series', the default) or "light"; see "Themes"

[scene.4]
lower_at = 420                   # optional: this scene's lower thirds (else the file's)
prep = [{goto = "/CMP-3"}]       # before recording starts: never on screen
steps = [
  {at = 1, box = 1, on = "css=.rec-status"},          # as sentence 1 starts
  {at = 2, unbox = "all"},
  {at = 2, click = "exact=History", nav = true},
  {at = 2, hold = 1.5},                               # 1.5 s more silence after sentence 2 (/ the pace)
  {at = 3, after = true, box = 2, on = "Read the complaint && Complaint agent"},   # once sentence 3 is spoken
  {at = "end", unbox = "all"},                         # after the last sentence, before the scene's tail
]
```

- `at` is a sentence number, counted as the build counts them (`tools/sentences.py`), or `"end"`.
- A step has one action key (`click`, `box`, ...; only `track` and `stage` may go together) and any modifiers (`at`,
  `after`, `on`, `into`, `nav`, `dialog`, `cps`, `end`, `newline`, `to`, `place`, `track_name`, `lower_at`, `level`).
- A scene with no `[scene.N]` signs in as its member, opens the path on its `page:` line, and boxes its callouts in
  turn, each on the first quoted phrase of its `on` description. That's a draft, not a shot list.
- The directions start with an `[org]` table: `overlay = "openteams"` and `owner = { id = "ana", name = "Ana Ng" }`.
  The build runs `nova init --force --overlay <overlay> --owner <name>`, with no demo. `init` makes the owner's id
  from the name (`Ana Ng` is `ana-ng`); the build stops if that isn't the `id` written here. Directions without
  `[org]` are refused. `directions/dms.toml` and `dms-upkeep.toml` predate `[org]` and are refused until they
  get one.
- `[[people]]` (`id`, `name`, `groups`, optional `theme`) are added by the owner after init, in order
  (`hubctl people`). A group that reaches further than the owner (every group of the openteams overlay today) is
  asked for, and the owner approves it alone only when `approve_roles` takes `alone="<reason>"` (#121 Phase 2): the
  step passes `alone=` once the parameter exists. Until then it stops with an error naming #121. The top-level
  `theme = "light"` or `"dark"` is every person's Appearance (a person's own `theme` overrides it); the people step
  sets it, so a build needs no separate theme call.
- Every build makes a passphrase for each person who signs (`sign`, the scenes' members and every `[[people]]` id, so
  a split screen has both panes') for the recording, and keeps it in the build's memory. It's never
  printed, and you never write one in a file.
- Who is signed in comes from the scene's `sign in as:` line. Change person mid-scene with `switch`.
- The recording's browser doesn't enforce a page's content security policy (`bypass_csp`). Without that, the
  portal's policy blocked the overlay's styles, and its boxes and cursor came out as white squares. Only what that
  browser enforces changes, not the hub or the portal. It also means a page that breaks only under its policy (an
  inline script, say) looks fine on camera, so check such a page in an ordinary browser.

### How sentences are counted

Every `.`, `?`, `!` and `...` ends a sentence, except after an initial or "e.g.". A line break ends one too. So
"First stop, triage... and the first reader is an agent." is sentences 1 and 2. Don't count by hand; run
`tools/sentences.py scripts/<slug>.md 4` and read the numbers off.

## Targets

A target names one element on the page. In an open dialog, only the dialog is searched.

| form | finds | example |
| --- | --- | --- |
| `text` | the smallest visible element whose text holds it. Case, spacing and curly or straight quotes don't matter. | `"Decide reportability…"` |
| `A && B` | the smallest element holding both: a row by two of its cells | `"Read the complaint && Complaint agent"` |
| `exact=...` | an element whose whole text is exactly this | `"exact=History"` |
| `row=Label` | a field by its label, with its value or input: a Details row, a form field, a dialog's field | `"row=Received on"` |
| `css=...` | the first visible element the selector matches | `"css=dialog[open] button.primary"` |

The smallest element wins, so a short text can land somewhere you didn't mean ("Due" is in many places). Make it
longer, add `&&`, or use `css=`. For `click`, the target is widened to the link, button, label or input around it.

### The common parts of a page

Record page (`/CMP-3`, or `/records/Complaint/<id>`):

| part | target |
| --- | --- |
| the status line: key, state, step, who holds it, when it's due | `css=.rec-status` |
| the state on its own (the coloured lozenge) | `css=.rec-status .loz` |
| the record's key | `css=.rec-status a.key` |
| the work panel: everything the record's work asks of you now | `css=section.rec-work` |
| the step waiting for you, with its form (only for someone who may act on it) | `css=#work .rw-step` (its title: `css=#work .rw-step h3`) |
| the moves you may make ("Move it on"; again only for someone who may) | `css=#work .rw-moves`; one move by its label: `"Decide reportability…"` |
| what the last move set going (the "After “...”" block) | `css=details.ra-fold`, or its heading: `"After “Triaged”"` |
| why you can't do something here | `css=details.rw-not` |
| a Details row | `row=Received on`, `row=Harm`, `row=May be reportable` |
| the tabs | `exact=Details`, `exact=History`, `exact=Linked`, `exact=Signatures`, `exact=Work` |
| a History row (on the History tab) | the first: `css=li.jr-line`; one by its step and who did it: `"Read the complaint && Complaint agent"` |
| the workflow diagram (opened with `"View workflow"`, `dialog = true`, from the record's "…" menu, which is opened first) | one state: `css=svg.wf-graph g.wf-node[data-state=triage]` |

Who is signed in changes the page. Kayla, who logged the complaint, sees no step or moves while the agent holds
triage; Omar, after it, sees "Decide reportability…". Check a target as the person the scene signs in as.

On a record page that work walks through (a device's `/DEV-1`), the open work on other records is `css=#waiting-now`, and one row
of it `css=#waiting-now tbody tr`, or a row by its text. Who is told when it is late is on the record's Work tab.

Dialogs (a move, a decision):

| part | target |
| --- | --- |
| the dialog | `css=dialog[open]` |
| the "Who does" picker (a named person, required) | `select`, `into = "css=dialog[open] select[name^='assign:']"`; box it (label and picker) with `row=Who does` |
| a field of the dialog | `row=<its label>`, or `css=dialog[open] textarea[name=reportability_reason]` |
| the comment | `css=dialog[open] textarea[name=_comment]` |
| the signature tick | `check = "I have read it, and I sign it"`; box it with `css=dialog[open] .sign-move` |
| the passphrase | `passphrase = "<member>"` types it; box it with `"Your passphrase, to sign"` |
| the primary button (the move's own label) | `css=dialog[open] button.primary`, with `nav = true` |
| Cancel | `css=dialog[open] [data-modal-close]`, or `press = "Escape"` |

An open dialog is kept clear of the captions in the recording: its foot stays above the captions' room (the bottom
250 px: a two-line caption's box reaches 244 px up), between the strip and the captions, and a dialog taller than
that scrolls inside itself. A step on something low in it (a box, a click, a field to type into or a tick) scrolls
it into view inside the dialog first, so a callout never points under the captions. The hub is unchanged;
`tools/page_shot.py --click "<the move>…"` shows the dialog as the recording does.

Forms (a new record, `/records/Complaint/new`): `css=main form [name=summary]`, `css=main form select[name=device]`,
`css=main form input[name=received]`; the button: `css=main form button:text-is('Create')`, with `nav = true`.

Elsewhere: the search box `css=form.search input[name=q]`; the home page's sections by their headings
(`"Agents you sponsor"`); the sidebar by its links (`exact=Complaints`, with `nav = true`).

When a target won't match, look at the page as the scene's person sees it, on your own scratch hub:

```sh
$VV tools/page_shot.py --port 8340 --as omar /CMP-3 --find "row=Harm" --find "css=details.ra-fold" \
    --box "css=details.ra-fold" --out out/cmp3.png
```

It prints what each target matches (or NOT FOUND), draws the boxes as callouts so you can see where a label lands,
and saves the screen. `--click` clicks a target first (a tab, or the button that opens a dialog). Then try the scene
in a rehearsal: it names every target it didn't find, and the sentence it was at.

## Actions

Each with one worked example. "Shows" means the cursor glides to the element (0.65 s) and rests on it (0.7 s); an
element off screen is scrolled to first (0.9 s more).

**Pages**

- `goto`: open a path. `{at = 1, goto = "/settings/analytics"}`
- `reload`: load the page again (after work done in a cut). `{at = 3, reload = true}`
- `scroll`: bring a target into view, or scroll by pixels; 1.0 s. `{at = 2, scroll = "proposed, not made"}`,
  `{at = 2, scroll = 400}`
- `top`: back to the top of the page; 0.9 s. `{at = 4, top = true}`

**Doing things, as a person would**

- `click`: shows the element, ripples, clicks. Add `nav = true` when it loads a page and `dialog = true` when it
  opens one (the build waits until the dialog has loaded). `{at = 1, click = "Decide reportability…", dialog = true}`
- `type`: shows the field, clicks it, types key by key at `cps` (24 a second; a passphrase 14). `end = true` types
  from the end of what's there; `newline = true` presses Enter first. `{today}` and `{today+30}` become dates.
  `{at = 2, type = "Respiratory therapist", into = "css=main form [name=reporter]", cps = 36}`
- `fill`: sets a field at once (for what the viewer needn't watch being typed).
  `{at = 1, fill = "{today}", into = "css=main form input[name=received]"}`
- `select`: picks an option by its label (or value). `{at = 2, select = "Kayla Doucet", into = "css=dialog[open] select[name^='assign:']"}`
- `check`: ticks a box, by its label. `{at = 4, check = "I have read it, and I sign it"}`
- `passphrase`: types that member's passphrase into the open dialog's passphrase box.
  `{at = 4, passphrase = "omar"}`
- `attach`: puts a file on a form's file box, as if it were picked in the file chooser (which is never on screen).
  It shows the box, ripples, and the file's name appears in it (0.6 s). The file is a path inside the video's files
  folder, `out/v3/<slug>/files/` (`--files` gives another). `into` names the box (`row=` with its label works);
  without it, the open dialog's file box, else the page's first. A file the folder doesn't have stops the build
  before the hub starts. `{at = 3, attach = "certificate-LOT-0042.pdf", into = "row=Certificate"}`
- `press`: a key. `{at = 5, press = "Escape"}`
- `point`: moves the cursor to an element and leaves it there. `{at = 6, point = "Due in"}`

**Drawing on the screen**

- `box`: callout N of the scene (the script's callouts, in order, from 1), round its target. `on` gives the target;
  without it, the first quoted phrase of the callout's `on` description is used.
  `{at = 1, box = 2, on = "row=Who does"}`
  Its label goes on the side with the most room: clear of its own box, of what the scene does while the box is up
  (the next callout's target, and what is clicked, typed into or scrolled to before then), of the lower third, the
  strip and the captions' room at the bottom (the bottom 250 px, where a two-line caption is burned in). `place` puts
  it on one side (`above`, `below`, `left` or `right`): `{at = 2, box = 1, place = "below"}`. A label that still
  covers something, the captions' room included, is reported (see "Reading the report"). A target lower than that
  room is scrolled up first, as is one clicked or typed into; at the foot of a page that can't scroll that far, the
  page scrolls past its end (an empty strip under it) just far enough to bring the target above the captions.
  `most` stops the box that many px down a target too tall for the screen (a long table, a prompt):
  `{at = 3, box = 2, on = "css=main pre", most = 560}`
- `unbox`: take a callout down, by number, or `"all"`. `{at = 3, unbox = "all"}`
- `lower`: a lower third. It stays up across pages and people until `lower = ""`.
  `{at = 1, lower = "Fictional complaint. Illustrative decision."}`
  It sits at the left with its foot 290 px up, over the last rows of a long list. `lower_at` puts it elsewhere:
  `"top"` (under the strip) or its foot's height in px (250 to 900: above the captions). Give it at the top of the
  file, in a `[scene.N]` (that scene's), or on a `lower` step (from that step on in the scene); one already up moves
  there.
  Callout labels keep clear of it wherever it is, and with it at the top a target under it is scrolled down clear of
  it first. `{at = 1, lower = "Kayla Doucet, quality engineer", lower_at = "top"}`
- `card`: a title card over the page now showing (`true`: the scene's "Title card" shot; or `["Title", "line"]`).
  Put it in prep so the scene opens on it, and take it off with `uncard` (a 0.6 s fade).
  `prep = [{goto = "/CMP-3"}, {card = true}]`, then `{at = 1, wait = 2.8}, {at = 1, uncard = true}`
- `inset`: a file over the page for a few sentences, in a window at the right (`side = "left"` or `"center"`) from
  under the strip to above the captions, named in its title bar (`title`, else the file's name). It fades in while
  the next step runs, stays across pages and people (over an open dialog too) until `inset = false`, and goes when
  its scene ends. `{at = 4, inset = false}`
  - `pdf`: a page of a PDF (`page`, from 1; the first by default), drawn as the file draws it. A target on the page
    (the file's link, or what holds it: `"exact=SOP-240 Line clearance.pdf"`, `row=File`) or a hub path is fetched
    as the person signed in, as their click on the link would fetch it, so it counts as their view of the record
    (the recorder's browser can't open a PDF by clicking). Any other name is a file in the files folder, as `attach`
    takes. `{at = 2, inset = {pdf = "exact=SOP-240 Line clearance.pdf"}}`
  - `file`: a text file of the repository, its lines in a window; `lit` lights each line that starts (after its
    indent) with one of its entries, and a file longer than the window is shown from just above them.
    `{at = 2, inset = {file = "overlays/ironbound/pack.toml", lit = ["base =", "modules ="]}}`
  - A callout boxes a part of it with an `inset=` target: a line of the file, or the line (or one paragraph's lines)
    of the PDF's page holding the words. `{at = 3, box = 1, on = "inset=A printed copy is not controlled"}`. A PDF's
    small print stays small: a footer is a few pixels high in the picture, and nothing enlarges it, so let the label
    or the narration say its words. The label goes where it hides least of the inset; when it has to sit over some
    of it, `labels_cover` says so (expected, not a fault).
  - Drawing a PDF takes about a fifth of a second on the clock (its fetch and its page drawn), half a second for a
    run's first; a file, none.

**The stage strip**

A slim strip across the top of hub pages shows where the walk is: the stages in order, the ones done ticked, the
current one lit, the ones to come outlined. It stays up across pages, tabs, cuts and switches of person, and slides
in, or lights the next chip, when it changes. It's never drawn on a card, and it fades while a `card` is over the page.
While it's up, the page is moved down 44 px under it (the hub's top bar, side panels and dialogs with it), in the
recording only, so it hides nothing a shot uses. Callout labels keep clear of it. Changing it takes no time on the
clock: it animates while the next step runs.

- `track` at the top of the file: the chips, in order. Nothing shows until a step asks for it.
  `track = ["Received", "Triage", "Reportability", "Investigation", "Reporting", "Closing", "Closed"]`
- `stage`: light this chip, tick the ones before it, and bring the strip up if it isn't. `{at = 1, stage = "Triage"}`
- `track = true`: bring the top-level strip up with nothing lit (the map: "the stages it will walk").
  `{at = 7, track = true}`
- `track = [...]`: a strip of its own (a follow-up record's walk), nothing lit. One step may give `track` and `stage`
  together: `{at = 5, track = ["Drafting", "In review", "Filed"], stage = "Drafting"}`
- `track = []`: take it down. A later `stage` brings back the same chips; `track = true` the top-level ones.
  `{at = "end", track = []}`
- `track_name`: the strip's name, a word or two at its left, for a video that changes strips between workflows. At
  the top of the file it names the top-level strip (`track_name = "Order"`), and `track = true` brings the name back
  with the chips. A step's `track = [...]` takes a `track_name` of its own, or has none; the name cross-fades with the
  chips. `{at = 5, track = ["Drafting", "In review", "Filed"], track_name = "Report", stage = "Drafting"}`

**A nested strip.** A workflow that starts others (a monthly check, its batch, a submission) shows each level's
place at once: `track` may be a list of levels, outermost first, each `{name = "...", stages = [...]}` (names, and
each level's stages, once each). At the top of the file, or in a step (`track = [...]`) as before:

```toml
track = [
  {name = "Monthly check", stages = ["Waiting", "Reviewing", "Done"]},
  {name = "Batch",         stages = ["Draft", "Accepted", "Closed"]},
  {name = "Submission",    stages = ["Drafting", "In review", "Filed"]},
]
```

- `stage` on a nested strip says which level with `level` (its name; it may be left out only with one level):
  `{at = 2, stage = "Reviewing", level = "Monthly check"}`, `{at = 4, stage = "Accepted", level = "Batch"}`. A stage
  or level that isn't there stops the build before it starts. `level` goes with `stage` in the same step (the step may set the track too: `{track = [...], stage = "...", level = "Batch"}`, `{track = true, stage = ..., level = ...}`). A level can be lit only once every level outside it is lit (light the outer one first); the build stops otherwise.
- The strip shows the levels down to the deepest one with a stage lit (the first, before any is): each outer level
  as its name and its current stage, then the deepest as its name and all its stages (done ticked, the current one
  ringed with a slow pulse, the ones to come greyed). Lighting a level starts the ones inside it again (a new batch
  has no submission yet).
- A nested strip names itself through its levels: `track_name` doesn't go with it. `track = []` takes it down and
  clears every level; `track = true` brings the top-level one back.
- The ring's pulse never stops, so the screencast keeps sending frames while a strip is up (more disk and CPU than a still page).
- One-level strips are unchanged (their later chips are now greyed too, as the nested ones are).

A scene starts with the strip as the scenes before it left it, worked out from the directions, so `--scenes 6` starts
right. A `stage` that isn't on the strip at that point stops the build before the hub starts, and names it. To see a
page with the strip up, `tools/page_shot.py ... --track "Received,Triage,Closed" --stage Triage --track-name Order`.

**Cuts: off the clock**

- `switch`: cut to another person, signed in, on the page `to` names. The video jumps; no time passes on screen.
  `{at = 6, switch = "omar", to = "/"}`
- `cut`: do a list of actions off camera, quickly (no cursor, no typing key by key), and cut from before them to
  after them. Use it for long forms and for anything the viewer needn't watch.
  `{at = 3, cut = [{fill = "Respiratory therapist", into = "css=main form [name=reporter]"},
  {fill = "The handle was hot in the morning.", into = "css=main form [name=description]"}]}`

**The hub itself (prep, or inside a cut)**

- `agents`: the agents work until nothing is left for them (`true`), or one agent makes one visit (its id). With the real model this takes minutes, so it goes
  in prep or a cut, never as a bare step. `prep = [{agents = true}]`, or `{at = 2, cut = [{agents = true}, {reload = true}]}`
- `expect`: the hub must hold this, or the take fails at once. Put one after every agent pass, so a model's other
  answer stops the build instead of being filmed. A list is any of its values.
  `{expect = {key = "CMP-3", field = "may_be_reportable", value = ["True", "true"]}}`
  In a rehearsal the agents are the stand-in, which answers otherwise (it set Harm to None and May be reportable to
  No where the real model said True). There an `expect` it doesn't meet is reported, under `stand_in_answers`, and
  the rehearsal goes on; a record that isn't there at all still fails it.
- `tick`: run the hub's schedules once, as cron runs them (`nova tick`): the scheduled workflows that are due
  start, and overdue work is flagged. In prep, or in a cut with a `reload` after it so the page shows what it
  started. The agent steps of the runs it starts need an `agents` pass after it.
  `prep = [{tick = true}, {agents = true}]`, or `{at = 2, cut = [{tick = true}, {reload = true}]}`
- `page`: move the stand-in outside page (`tools/watched_page.py`, "Example Agency (invented)") to a stage: `"rfi"`,
  `"draft-rfp"` (a new closing date and a changed requirement), `"draft-rfp-reflowed"` (the same words, other
  whitespace and a changing script nonce: no change a reader would see) or `"final-rfp"`. In prep or in a cut. The hub must be served
  with `reach` (`hub.serve(reach=True)`), which starts the stand-in and runs `nova` through `pipeline/serve_reachable.py`
  so that one loopback port, and no other, can be read as an outside page. The next `tick` or `clock` reads the watched pages
  that are due (one Check now was chosen for, say), however short a time ago the last one did. `{at = 2, cut = [{page = "draft-rfp"}, {tick = true}, {reload = true}]}`
- `clock`: the hub's timers and collections run once (`nova tick`), whether or not a schedule is due (`tick` fails a take
  when no scheduled run starts; this does not). A month's batch collects its topics there. In prep, or in a cut.
  `prep = [{clock = true}, {agents = true}]`
- `retry`: the wait the clock keeps after a failed read of the feed is over, so the next `clock` asks again at once (in a
  month it is minutes: five, then thirty). Three failed reads in a row make the batch ask for the lead's export.
  `prep = [{clock = true}, {retry = true}, {clock = true}, {retry = true}, {clock = true}]`
- `export`: the lead's export (a file in the files folder: the CSV SBIR.gov's topic search downloads) put on the batch's
  Export field, off camera (the record page has no box for that field). `{export = {batch = "SBIRB-1", file = "sbir-export.csv"}}`
  (a rehearsal also finds the file in `fixtures/`, where the invented one is). Attached before the first `clock`, it is what the clock
  reads: SBIR.gov is asked nothing, and nobody has to load it: `prep = [{export = {…}}, {clock = true}, {agents = true}]`
- `only`: on any step, `only = "final"` plays it in a final build alone and `only = "rehearsal"` in a rehearsal alone.
- `assign`: the lead's pick in the Assignee drop-downs of a batch's Word file, as the office editor saves it (a pick inside
  Collabora has no page element to click). `{assign = {batch = "SBIRB-1", topics = {"1" = "ethan"}}}`; a topic is its
  number or the end of its id. In prep or a cut.
- `finish`: what an SME does with the gaps the analyst agent left: every field still to fill is written, and, if the
  submission is still with the SME, it is sent to management. `{finish = {submission = "SBIR-1", sme = "ethan", manager = "sophie"}}`
- `propose`: a change proposed as a member through the setup server's `propose_change` (the chat's tool), off camera:
  `{propose = {member = "sarah", kind = "workflow", id = "...", note = "...", ops = [...]}}`, or `patch_json` (a JSON
  object: `states` added, `edges` changed by id, `add_edges`) to give the whole text of the workflow in force with that patch.
- `office`: the document open in the office editor on the page, made quiet to film: no toolbar, side panel, ruler or
  status bar. `{office = true}`, or `{office = {zoom = 10, find = "words"}}`: at that zoom (10 is 100%), moved to the
  words. The editor keeps a scroll position of its own, so bring its frame on screen first (`{scroll = "css=iframe.doc-office"}`);
  the page then scrolls by itself when the words are still past its edge. Words in a table bring the toolbar back, and it is put away again.
  The editor draws the document on a canvas, so its words have no elements: a target `office=words` is where the
  editor's search finds them, and `office=css:.selector` is an element of the editor's own (a comment is
  `office=css:.cool-annotation`). Both work for `box` and `point`. `{at = 1, box = 1, on = "office=Ethan Bouchard"}`
- `write`: typed into the open document, at the end of the paragraph that holds the words `beside`.
  `{at = 1, write = " One more sentence.", beside = "This plan covers"}`
- `comment`: a comment in the open document, typed in the editor's own comment box, beside the words `beside`, then saved.
  `to` picks a person or an agent from the editor's list as they are typed, so the hub tells them (a few seconds after the save:
  `wait` in a cut before showing it). `{at = 3, comment = {to = "Chloe Campbell", text = "can you check this?"}, beside = "Budget"}`
- `uno`: a command to the editor, by its name: `{uno = {command = ".uno:Save"}}`
- `once = true`, on a prep step: it changes the hub's records for good. With `--install <name> --prepared` those steps are
  left out, when that install already holds what they do (a database dump put back, or an earlier take): a scene can be
  filmed again without running the agents again.
- `ack`: clear these members' notices. `{ack = ["omar"]}`
- `wait`: let the page sit, on camera, for seconds (divided by the pace). It is recording time, not a silence: where
  the page is still, the conform shortens it to fit the sentence. `{at = 1, wait = 2.8}`
- `hold`: seconds of silence after sentence `at` (`"end"`: before the scene's tail), divided by the pace, at most 6.
  The voice waits; the picture runs on. A step of its own, never `after` or in a cut. `{at = 2, hold = 1.5}`

**The organization's clock decides what a tick starts.** A daily schedule fires once a day, at or after its time on the
organization's wall clock: America/Halifax for the medical-device demo
(this machine's zone too), America/New_York for ironbound (an hour behind). The times are 06:15 (document control
asks for training), 06:30 (training due; calibration due) and 07:00 (document periodic review). The recording's hub
is a fresh demo whose schedules have never fired, and its own clock is off: nothing fires until a step ticks. So:

- A tick made before 07:00 organization time starts nothing from the 07:00 schedules, and before 06:15 nothing at all.
  A recording that ticks has to wait until its ticks fall between 07:00 and midnight organization time: on this
  machine's clock, after 07:00 for the Halifax demos and after 08:00 for ironbound. After midnight the day turns over
  and a tick waits for the times again. The pipeline never moves the hub's clock: `nova tick` takes no time to
  run at, and a recording doesn't fake one.
- Each schedule fires once a day, so a second tick in the same video starts nothing from it. Every build and
  rehearsal starts a fresh demo, so each can tick once. On your own scratch hub, restore a snapshot made before the
  tick to tick again (`tools/snapshot.py`: the day each schedule last fired goes back with it).
- A tick that starts no scheduled run fails the take. Its report gives the organization's clock and, for each
  schedule, whether it wasn't due yet, or had fired already or found nothing to start (a schedule that runs for
  each record starts only on the ones its condition picks).

## Themes

`theme = "light"` at the top of the file gives the whole video a light look; without it the video keeps the series'
dark one, so no existing video changes. Both palettes sit side by side in `pipeline/themes.py`; nothing else knows
which theme it is drawing in. The actors keep their colours (agent violet, person teal, the hub blue, a rule amber);
what changes is the ground and the inks, and the actor tints are one step darker so type keeps its 4.5:1.

With `light`:

- Every listed person's Appearance setting, and the owner's, is set to Light for the recording (the people step, the
  hub's own `set_preferences`, as the settings page saves it; a `[[people]]` `theme` overrides it), and the browser reports `prefers-color-scheme: light`, so Nova's
  pages and Collabora are light whatever the machine prefers.
- The story cards, the map, the recorder's own cards, the lower thirds, the stage strip and the insets are drawn on a
  light ground. The closing is a pale dawn: the star's flash and its shell of light are drawn as a deeper blue glow
  that darkens the ground, not as light added to a night.
- `theme = "bogus"` stops the build before the hub starts, as a misspelt key does.

Check the palettes: `python3 marketing/videos/pipeline/themes.py` (also run by `storycards.py` and `closing.py`) lists
every pair's contrast on its ground, 4.5:1 for type and 3:1 for marks; `storycards_preview.py --theme light` and
`closing_preview.py --theme light` draw the stills.

### Split screen

A hub scene may show two people side by side:

```toml
[scene.7]
split = ["ethan", "chloe"]                       # two different people the directions sign in: left, then right
steps = [
  {at = 1, click = "Edit"},                       # no `pane`: the left one
  {at = 2, click = "Comment", pane = "right"},    # `pane` is "left" or "right", and only in a split scene
]
```

Each person has a browser context of their own (their own cookie), 960 px wide and 1048 px high, under a 32 px bar
with their name (from `[[people]]`, else their id); the two are joined into one 1920 x 1080 frame with a 4 px divider,
both captured on the one clock, so `at = k` keeps its place against the narration. The bars and divider take the
video's theme. Each pane draws its own cursor and callouts. A `cut` takes its own `pane` (its steps run there unless
they name one). A card or a cover covers the pane it is put in. The scene must be a hub scene (it has a member).
pipeline/split.py has the rules and the joining.

- **960 px is not the narrow layout, and not the full one either.** It is above Nova's 900 px narrow layout (no drawer,
  tables don't stack), but inside its mid band: the sidebar is the 56 px icon rail, the navigator is folded, the quick
  button in the header is gone (1100 px and under) and the editor's two columns become one. Collabora has no Nova
  shell, so it gets the whole pane, but Writer's own sidebar takes a third of it unless the scene closes it.
- **Verbs with no `pane` run in the left one.** `unbox = "all"` is the exception: it takes the callouts down in both
  panes (a reading clock marks them all down). A numbered `unbox` and `box` act in the pane they run in.
- **The lower third shows once across the frame:** in the pane the step names (`pane`, default left). The stage strip
  (`stage`, `track`) shows once too, on the left pane only; the right one never draws it.
- **`switch` is refused in a split scene:** each pane's person and name bar are fixed by `split`.
- **The reading clock is one for both panes.** What is put up to read (callouts, the lower third) is counted together,
  so a `goto` or `reload` in one pane waits for what is up in the other as well: expect an extra pause, never a wrong
  frame.

## Story cards

A card scene (`- sign in as: none (a story card)`, `- page: a story card (<kind>)`) shows a card made from its
directions, `[scene.N] card`, drawn by `pipeline/storycards.py`. The kinds are problem, map, chapter, recap, close and
title; STORY.md says what each is for. A card is a scene of its own, with no hub page under it; the `card` action
above is something else (a title over a hub page).

Write a long card as a table of its own, one key a line. TOML closes an inline table (`card = {...}`) on the line it
opens: an array inside it may run over lines, but nothing after the array may. STORY.md's examples run over lines, so
write them in this form (a short card can stay inline, as scene 6 does):

```toml
[scene.1.card]
kind = "problem"
title = "A complaint comes in."
lines = [
  "Someone writes it down.",
  "Someone works out how serious it is.",
  "Someone decides: does the regulator have to be told?",
  "Someone files the report. Within 30 days.",
]
foot = "Four inboxes. One spreadsheet. Whoever remembers to chase."
clock = "30 days"       # a dial beside the lines; clock_at: the sentence it starts at (else it's there from the start)
clock_at = 3
reveal = [2, 2, 3, 3]   # line i comes in as sentence reveal[i] starts; lines may share a sentence
foot_at = 4

[scene.3.card]
kind = "map"
title = "Complaint handling"
stages = [
  {name = "Triage", who = "agent", does = "reads and sorts it"},
  {name = "Reportability", who = "person", does = "decides, and signs"},
  {name = "Reporting", who = "agent", does = "drafts; a person files"},
]
between = "Nova routes each step, opens its records and sets its deadline."
reveal = "sentences"    # a stage a sentence, then the line between

[scene.4.card]
kind = "terms"          # a business's word, another's word for it, and what more it is
title = "The paper's ideas, in business words"
rows = [
  {word = "Controlled documents", paper = "Frames", who = "hub", more = ["context", "templates"]},   # `more` builds after its row
  {word = "Agents", paper = "Cogs", who = "agent"},
]

[scene.5.card]
kind = "workflow"       # whole workflows, every state of them, before a demo walks through them
title = "The whole process"
[[scene.5.card.lanes]]
name = "Monthly check"
states = [{name = "The month began", who = "hub", does = "on the 1st"}]
[[scene.5.card.lanes]]
name = "Batch"
joins = "every topic chosen opens one"   # the words on the line into a lane on a new row
states = [{name = "Being reviewed", who = "agent", does = "drafts"}, {name = "Released", who = "person", does = "accepts", signed = true}]

[scene.6]
card = {kind = "chapter", title = "The reports", line = "Each report walks its own workflow.", from = "Complaint handling", to = "Adverse event reports"}

[scene.11.card]
kind = "recap"
title = "One complaint, start to finish"
columns = [
  {who = "person", head = "People", items = ["3 decisions", "4 signatures"]},
  {who = "agent", head = "The agent", items = ["1 reading", "2 drafts"]},
  {who = "hub", head = "Nova", items = ["Routed 7 steps", "Opened 3 records", "Set 6 deadlines"]},
]
line = "Nobody chased anything."
reveal = "sentences"

[scene.12.card]
kind = "title"
title = "One core, many packs"
lines = ["Medical devices", ["and other kinds of business", "small"]]   # a line, or [text, "small"]
```

`who` is `agent`, `person` or `hub`, in the callout colours. The hub is labelled "Nova" on cards (the map's
legend, a recap's column with no `head`): the marketing name, one setting (`NAME` in `pipeline/brand.py`), while `who =
"hub"` stays the key. A map's legend names only the kinds its stages use (and Nova when it has a `between` line),
so a map with no agent's stage shows no "An agent". A chapter's `from` and
`to` draw the hand-over from one workflow to the next.

A `workflow` card shows every state from the start, quiet, and each takes its actor's colour as it is said (its parts are
the states, lane after lane). Lanes stand side by side while they have eight states or fewer between them, then start a new row.
`signed` puts the rule's shield on a state. Preview the cards without a build: `storycards_preview.py`.

A problem card may open on the close's supernova: `opening = {title = "Nova", beats = ["Built for ..."], reveal = [1], until = 3}`
(each beat's sentence, and the sentence it gives way to the card at).

For a card that quotes someone or sets two things side by side:

- `sub`: a small line under a problem's, map's or recap's title, there with it from the start (where a quote comes
  from, whose words the lines are: `sub = "in its maker's words"`).
- In a recap's column, `sub` is a line under the column's head, and `tag` a label on the column's rule
  (`{who = "other", head = "A plug-in would add", tag = "Proposed", items = [...]}`). Both come in with the column.
- A recap's `between`, in place of `line`: its last line set between its two columns and joined to both. It comes
  last, as `line` does (`between_at` or `line_at`); with more or fewer than two columns it goes under them.
- `who` may be any other word (`"other"`): drawn plain, in slate with a dot, for something that is none of the three.

**The close needs no card.** A scene whose page line is `a story card (close)` gets the series' close: a quiet supernova
brightens and leaves a slow shell of light (`pipeline/closing.py`), then "Nova", then "Agents prepare." / "People decide." / "Nova
does the rest.", a beat on each of the scene's last three sentences, over a call-to-action line kept blank. Each line
starts to come up 0.2 s before its sentence (`pace.REVEAL_AHEAD`), so it is there as its words are said. It lasts at
least 7 s at any pace (the animation runs on after the last word) and is never sped up. Give it a `[scene.N.card]`
with `kind = "close"` only to change that (`beats`, `cta`, `reveal`). Without `closing.py`, `pipeline/storycards.py`
draws a still close.

**How a card builds.** The title (and a chapter's first chip) is there from the start. Each part comes in on a step:

- `reveal = "sentences"`: a part a sentence, from sentence 1.
- `reveal = [2, 2, 3, 3]`: the sentence each part comes in at.
- No `reveal`: the parts are spread over the scene's sentences. A title card without `reveal` shows its lines at once.
- The part that ends a card (a problem's `foot`, a map's `between`, a recap's `line` or `between`, a chapter's
  `line`, the close's `cta`) comes after the last part, or at `foot_at`, `between_at`, `line_at`, `cta_at` (any of
  them, or `last_at`).
- A part timed past the scene's last sentence comes in on its last sentence.

`rehearsal.json` gives each card scene a `card` entry: its kind, its steps, and `reveal`, the step each sentence
brings in (`{"2": 1, "3": 2}`: step 1 as sentence 2 starts). To look at every step of a card without a hub,
`storycards_preview.py` (its docstring says how) draws the cards in `directions/*.toml`.

The build checks the cards before the hub starts. A card on a hub scene, a kind it doesn't know, a field
`storycards.py` doesn't read (a misspelt `tittle`), or a kind other than the script's page line names stops it. So do
a `[scene.N]` the script doesn't have and a key it doesn't know, in the file or in a scene. A card scene with no card
in the directions shows a draft: its first shot's quoted phrases, the first one as the title. The log says which
scenes those are. A close needs no card: without one, it is the series' close.

## Timing

The voice sets the time, and the screen follows it.

- Each scene is spoken whole, in one generation (Kokoro, `af_heart`, at its own speed). The pauses between its
  sentences are the voice's own: about 0.45 s, a little longer at "...". Each sentence's start comes from the voice's
  own timestamps (`out/tts-scenes/*.json`).
- A scene's timeline is a lead, the voice (with any `hold`), and a tail: 0.6 s and 1.0 s on a hub scene, 0.8 s and
  1.2 s on a card, divided by the pace. Scenes play back to back.
- `pace` (1.5 by default; the directions' top-level `pace` or `--pace` changes it, 0.75 to 2.5) sets everything that
  isn't speech: leads, tails, holds, waits, typing, the cursor's glide, and how long words on screen stay up at least.
  The voice always keeps its own speed.
- Steps at sentence k start as sentence k starts on the timeline, or once sentence k - 1's steps are done, whichever
  is later. Steps with `after = true` start as sentence k ends. The last sentence's `after` steps and the `"end"`
  steps run back to back, then the tail: a state an `after` step shows there is seen only if no `"end"` step changes
  it (light the last stage `at` the last sentence, not `after`).
- Then the recording is fitted to the timeline (`pipeline/conform.py`), sentence by sentence. Where the screen took
  less time than its sentence, its last frame holds. Where it took longer, the page's still stretches are shortened,
  then its moving ones are sped up (up to 4 times), and past that the middle of the longest stretch is cut with a short
  dissolve. Words up to read (a callout, a lower third, a card over the page) are never sped up or cut within their
  reading time: about a second and a quarter second a word, divided by the pace, and at least a second.
- So a video is as long as its timeline on any machine, and no silence is longer than the voice's pauses and the
  scene's tail and lead, except a `hold`. Where you want the viewer to look, give it a `hold`.
- What can't be fitted runs over: words that went up late and still need their reading time push the next sentence
  back, and the report says so (see "Rehearsing").
- `min` is ignored, except on the old path (`--live`), kept until the timeline has made a clean final build. On that
  path the voice waits for the screen and `min` stretches the pauses.
- Prep, `switch` and `cut` are off the clock. Everything else is on it: each cursor move, each pause, each key typed.
- What costs time on screen: showing an element about 0.9 s at pace 1.5 (1.5 s if it scrolls); typing, its length /
  `cps` / the pace; a dialog, until it has loaded; a `click` with `nav`, until the page has settled. A page that
  is slow to load costs no screen time: the conform shortens its still frames.

## What fails a take

- A target not on the page within 15 s (5 s for a box's). With `--loose`, a rehearsal goes on to the next scene, and
  a final build shows a missing box's label alone.
- An `expect` that doesn't hold (in a rehearsal, only when its record isn't there: see `expect`).
- A `tick` that starts no scheduled run (see "The organization's clock decides what a tick starts").
- A `passphrase` for someone not in `sign`, or a sign-in that fails.
- An unknown action, a step with two, a step at a sentence the scene doesn't have, or a `stage` that isn't on the
  strip: the build stops before it starts, and names it. So does a story card it can't make (see Story cards), a
  file to `attach` that isn't in the files folder, an inset it can't show (a key it doesn't take, a file or PDF page
  that isn't there, a `lit` entry that starts no line), a `lower_at` it doesn't know, and a directions file that
  isn't TOML (it shows the line).
- An inset's `pdf` target with no link in it, or a fetch that doesn't give a PDF.
- A final build with a sentence not yet spoken: it stops at once and lists them (run `sweep.py` first).
- The wrong model: a final build refuses stand-in agents, and a rehearsal refuses agents that name a real model.

## Rehearsing

`--rehearse` records the video without a voice, Whisper or the GPU, so eight of them can run at once. It is on the
same timeline as the final (see "Timing"), so it is as long as the final will be, whatever the machine's load.

- The hub is a fresh demo of the script's pack, made with the stand-in model, in `scratch_rehearse_<slug>`, with its
  state in `~/.cache/practicehub-video/rehearse/<slug>/`. It's dropped afterwards (`--keep` keeps it).
- It serves on the first free port from 8340 (`--port N` to choose).
- One rehearsal per video at a time; a second one stops at once ("already running").
- Scenes already spoken (by a sweep) are timed by their voice; the rest as the voice speaks (about 215 words a
  minute inside a sentence, 0.45 s between sentences), so they move a little once spoken.
- `--voiced`: the rehearsal with its voice, once every scene is spoken (`sweep.py`; it stops and lists those that
  aren't). It also writes `rehearsal-voiced.mp4`, full size, the narration under it and the captions burned in: the
  pacing as the final will have it, without the real model's answers or a final build.
- `--keep-footage` keeps the recording (`<out>/rehearsal/footage.json` and its frames). `--footage <that folder>` then
  fits it again, with no hub and no recording, in a minute: to the voice once it is spoken (`--voiced`), or at
  another `--pace`. The steps were recorded to the old timings, so a footage fitted to a much faster plan is sped up
  more, and a sentence whose recording waited longer than the voice now gives it runs a little behind where words
  are up in that wait (`refit_behind`; not a director's note). Record again when the directions change.
- `--scenes 4,5` records only those. The hub scenes before them that you left out are played in their places, off
  camera and at speed, so scene 4 starts from the state the whole video would give it.
- `--loose`: a failed scene is reported and the next one runs. Without it, the first failure stops the rehearsal and
  the exit code is 1.

It writes (with `--scenes 4,5`, the names end `-scenes-4-5`):

- `out/<slug>/rehearsal.mp4`: the picture, 1280x720, with the captions burned in.
- `out/<slug>/rehearsal/sceneNN.png`: a contact sheet per scene, two frames a sentence side by side, labelled
  `scene.sentence`. The first, with its caption and the second the sentence started, is taken a beat in (a second,
  or half the sentence if that's shorter), so the frame at `4.3` shows what sentence 2's steps left, with the steps
  `at = 3` under way: a card's part due at sentence 3 is coming in. The second, outlined and marked "as it ends" with
  the second it was taken, is 0.15 s before the next sentence starts, so a box that comes up late in a sentence and
  its `after` steps show; the last sentence's is the scene's end. A tile with a red edge had a target that wasn't
  found, or is where the scene stopped.
- `out/<slug>/rehearsal.json`: the report. The log ends with the same summary and the director's notes.

Reading the report:

- `summary`: `ok`, the scenes that `failed`, those `not_reached`, how many `targets_not_found`, `past_their_end`
  (scenes whose picture outran their timeline: a longer silence after them), `uneven` (scenes more than 10 % off the
  video's words a second), `director_changes` (how many notes), `refit_behind` (with `--footage`: sentences behind
  only because the kept recording waited for an earlier timeline), `unspoken_sentences`, `seconds`,
  `stand_in_answers` (not failures: see `expect`) and `labels_covering` (callout labels that cover something; not
  failures either). A rehearsal is clean when nothing failed, everything was reached and found, and no scene ran past
  its end (a refit's lag doesn't count).
- `seconds` and `length`: the video's length, the final's too. `words_per_second`: the video's, how far a scene may be
  off it (`within`) and the scenes that are (`uneven`): that is how even its pace is. The close is left out.
- `conform`: what fitting the recording to the timeline did, over the video: stretches `sped_up` (and the `fastest`),
  `cuts` and `cut_seconds`, `stills_trimmed`, pieces left `behind` the voice and `end_over`.
- `silences`: the `longest_unheld` (the longest silence that isn't a hold: before which sentence, and how long),
  the `holds` asked for, and the usual `gaps` at this pace.
- `director`: what to change, scene by scene (below).
- Each scene in `scenes` has a `status` (`ok` or `failed`), `at` and `error` when it failed, `not_found` (each with
  its sentence, action and target), `stand_in_answers` (each `expect` the stand-in didn't meet: what it `got`, what
  the scene will `want` of the real model), `labels_cover` (each label that covers something: its sentence, callout,
  the side it went and what it `covers`: its own box, another box, a target the scene uses next, the lower third,
  the captions' room, the strip or the screen's edge), its `start` in the video, `seconds`, `words_per_second` and
  `off`, its `plan` (lead, tail, holds, a close's floor), its `sentences` (each one's `at` on the timeline and
  `seconds` of voice, `recorded_at`, and `steps_took`: its steps and its `after` steps, in seconds), what the conform
  did to it (`conform`, and each piece of it in `pieces`: its `slot` on the timeline, what was `recorded`, the reading
  time it held (`read`), `speed`, `cut` and `over`), `past_its_end`, `refit_behind` (a refit's lagging sentences and
  how far), and its `director` notes.
- `played_off_camera`: the scenes `--scenes` left out, played for their state, with anything they didn't find.

The director's notes say what the timeline can't fix by itself:

- A sentence whose steps fell behind the voice, and the words up in it: "sentence 5's steps took 3.7s for its 1.7s
  (sped up 4x, 1.6s behind the voice; box 3 and box 4 are up in it, 1.7s + 1.5s of reading time that is never sped
  up)". Put a box up a sentence earlier, show less, or hold after the sentence (the note gives the hold).
- `after` steps too slow for their gap: move them into the next sentence's steps, or hold.
- A long cut (2 s or more of screen cut): start the steps a sentence earlier, or give it a hold.
- A scene that runs past its end: what is up near the end still needs its reading time.
- `min` (ignored: use a `hold` where the picture needs a silence) and a `wait` at the end (recording time, not a
  silence: for a pause there, `{at = "end", hold = S}`).

A slow page or a long typed line is not a note any more: the conform shortens and speeds it. Fix a sentence that is
sped up a lot (it shows) by giving the beat a sentence of its own, typing faster (`cps`), filling instead of typing,
or moving the step into a `cut`.

## Lessons from the first renders

- **Typing and dialogs run two to three times their sentences.** A field is about 1.35 s to show and click, plus its
  text at 24 characters a second. Three fields under one short sentence held the next one for six seconds. Give each
  typed field a sentence, keep the text short, raise `cps` for long text (40 to 60 reads as brisk, not frantic), and
  `fill` or `cut` the rest.
- **A dialog is slow to open and slow to finish.** `dialog = true` waits for it to load, and the primary button with
  `nav = true` waits for the page behind it. Give each a sentence.
- **Labels covered things.** A label used to sit above its box, over the button the next step clicked or the field
  the next callout boxed. Now it takes the side with room that keeps clear of those (see `box`), and the report's
  `labels_cover` names any it still covers. When one does, `place` it, `unbox` before the step it is in the way of,
  or scroll what you box into the middle of the screen, where every side has room.
- **The lower third covers the bottom of the screen.** Scroll what you box up into the middle while one is showing,
  or put it at the top (`lower_at = "top"`) for a scene that works the last rows of a list.
- **Click what loads a page with `nav = true`.** Without it, the next step can find its target on the page that's
  leaving, or not at all.
- **Agents in prep or a cut, then `expect`.** The real model takes minutes and its answers can differ from the
  stand-in's. The `expect` stops a final build before it films the wrong state.
- **Don't target what an agent wrote.** The stand-in's words aren't the real model's, and the real model's change
  from run to run. Box the field (`row=Harm`) or the block (`css=details.ra-fold`), not the sentence in it.
- **In a dialog, only the dialog is searched.** Close it (`press = "Escape"`, or its primary button) before you
  target the page behind it.
- **Steps can't go back.** A move made on camera stays made. To film a step again, rehearse the scene again: the
  rehearsal starts from a fresh demo.

## The final build

The final build runs only once the narration is spoken:

```sh
$VV sweep.py scripts/<slug>.md      # speaks every scene on the GPU and hears it back (out/tts-scenes)
$VV build.py scripts/<slug>.md      # a fresh demo, the real local model, the recorded video
```

It refuses to start if a scene isn't spoken, and lists the ones missing. It writes `out/<slug>/<slug>.mp4` with its
`.srt` and timeline. Don't run a sweep or a final build until your rehearsal is clean.

For the review panel, `$VV review_kit.py <slug>` then makes `out/<slug>/review/` from the render: a contact sheet per
scene as a rehearsal's (two tiles a sentence, a beat in and as it ends, at the seconds of the video), the `.srt`, the
build's report and the timeline. It needs no hub and no GPU.

Narration has the GPU to itself (`pipeline/gpu.py`, `~/.cache/practicehub-video/gpu.lock`):

- A sweep holds the GPU alone while it runs (Kokoro, or Chatterbox, then Whisper). It loads the voice once for all
  its scenes.
- A final build shares the GPU with other final builds (their agents use Ollama), at most `NOVA_BUILD_SLOTS` at a time
  (4 when it is not set; `NOVA_BUILD_SLOTS=2 $VV build.py ...` drops back to two once fewer than two are running).
- A final's report has `capture`: its build slot of how many, the final builds running and the load as its
  recording started and as it ended, the seconds recorded against the seconds on the timeline, and what the conform
  had to do (`sped_up`, `sped_up_seconds` taken out, `fastest`, `cuts`, `cut_seconds`, pieces `behind`). The log
  says the same in its "capture: ..." line, just before "build clean". Compare it with the rehearsal's `conform`:
  more speed-up or cuts than the rehearsal had means the recording waited on a busy machine.
- Rehearsals take no lock.
- Whoever has to wait says what for (`[gpu] waiting for ... held by: pid N: sweep.py ...`) and goes on by itself.
  A sweep waits for the builds already running; builds that haven't started wait behind the sweep.

## Tools

Run these from `marketing/videos/` with `$VV`, the video venv's python, except `snapshot.py`.

- `$VV tools/sentences.py scripts/<slug>.md [scenes]`: each scene's sentences, numbered as `at` counts them, each
  with when it starts in its scene and how long its voice is (a * where it isn't spoken yet), the scene's holds and
  its length on the timeline, and the whole video's length at its pace (`--pace` to try another).
- `$VV tools/page_shot.py --port N --as <member> <path> [--click T] [--find T] [--box T] [--out file.png]`: a page as
  the recording sees it, and what each target matches. Any running hub: dev mode by member, or `--passphrase-env`.
  Each `--box` prints the side its label took and what it covers; it keeps clear of the next box's target and of
  each `--avoid T`, and `--place below` puts it on one side. `--track "A,B,C" --stage B` puts the stage strip up, the
  page moved down under it (`--track-name Order` names it). `--lower "words"` puts a lower third up (`--lower-at top`
  or px moves it), and `--inset '{pdf = "row=File"}'` an inset, written as the directions write it (`--files DIR`:
  where a PDF file is), before the boxes, so a `--box "inset=..."` can box a part of it.
- `snapshot.py`, run from the repository root with the project's python (it has pymongo):
  `.venv/bin/python marketing/videos/tools/snapshot.py save|restore|list|drop --db scratch_v3_<slug> --state <state folder> <name>`.
  It saves your scratch hub (database and state folder together, so the track still verifies) and puts it back, to
  try a step again from just before it. Stop the hub first; it refuses while one runs on that state folder. Only
  scratch_v3_*, scratch_rehearse_* and scratch_pipe_* databases.

## Local data: `[load]`

```toml
[load]
documents = { env = "NOVA_VIDEO_DOCS", space = "Documents", keeper = "<id>", approver = "<id>" }
template  = { env = "NOVA_VIDEO_TEMPLATE", starter = "<id>", release_by = "<id>", type = "SbirTemplate", values = {agency = "Agency:name=Navy", phase = "I"} }
records   = [{type = "Agency", by = "<id>", values = {name = "Navy", part_of = "Agency:name=Department of Defense"}}]
```

The organization starts with these loaded, once its people are there (`hubctl load`, which runs `scripts/laptop-dms-load.py`
and `scripts/dms-template-load.py`; both are idempotent and hold no content). Each path comes from the environment variable
the table names, never from the repository: a final build without the variable refuses, and `--rehearse` loads the small
invented fixtures under `marketing/videos/fixtures/` instead. A `space` that is not there is made, open to everyone who may see spaces; one that
the organization's settings name for its SBIR work is made as the SBIR module makes it, limited to the SBIR groups. `template` takes an optional `space` and `title`, and `fixture` (a folder under `fixtures/`, for a rehearsal in place of
`invented-template`). `template` also takes `type` (a record type of the dms template family; default `Template`) and `values` (a table of that
type's own fields, passed as `--value field=value`): a value written `Type:field=X` is the reference of the one `Type` record whose `field` is X
(none, or several, stops the load, in words). `records` is a list of plain records made once, before the template, by the member `by`
(`type`, `by`, `values`, with the same `Type:field=X` references): a record whose given values all match one that already exists is
left alone, so a second load changes nothing. `{page}` in a `type` or `fill` is the stand-in agency page's address (`http://127.0.0.1:<port>/`).

## Office documents in a rehearsal

A rehearsal records Word files inside Collabora when one runs on this machine: set `NOVA_COLLABORA_URL` (the test one,
`scripts/test-collabora.sh`, is on `http://127.0.0.1:19981`) before the build. The hub is then served with `--route-host`
(`NOVA_VIDEO_WOPI_HOST`, 172.17.0.1 by default: the docker bridge) and `NOVA_WOPI_BASE` for its port. The recorder marks
Collabora's first-run tour seen in the browser, so its dialog does not sit over the file. A document is `inert` until its
"Work in the document" is clicked; typing into it is `type` with `into = "css=iframe.doc-office"`.
