# Plan: fixes from the UI review panel

> Nova has no demo now (#83): what this plan says of `--demo`, a demo's people or its data is how it was then. An organization
> starts empty, and Nova is shown from a saved one (README, "Showing Nova").

Status: implemented on branch `plans-int` on 2026-12-11; the end walk is pending. Written for an agent to carry out: start with "How to run it", then read
`AGENTS.md`. Progress is kept in the table at the end.

Read it beside `docs/plans/workflow-panel-fixes.md`, the workflow panel of the same day. Where both panels found the
same thing, this plan names that plan's item ("workflow 4.1") and adds only what it lacks. Give each pair to one lane.

The review ran on main `adeefc94`. The line numbers below were checked on `1daebe9f`. Find code by name if the lines
have moved.

## How the panel ran

Nine Opus reviewers each walked the web UI through one lens. They used scratch instances of the openteams overlay
(`nova init --overlay openteams --demo`, plus the generic proposal template) with stand-in agents, signed in as the
demo people with `serve --dev`. No real data was used.

| Lens | What it looked at |
|---|---|
| visual | layout, type, colour, spacing, every page at 1280, 900 and 375 px |
| record | the record page for every kind: strip, content, tabs, comments, the transition dialog |
| nav | sidebar, breadcrumbs, search, Home, Your work, how a person finds the next thing to do |
| robust | edge cases: conflicts, double submits, empty and huge input, refusals, roles that should not reach a thing |
| words | every word on screen: names, help, refusals, history |
| a11y | keyboard, screen reader roles, focus, contrast (WCAG 2.2 AA) |
| config | changing types, workflows, views and roles in the browser |
| dms | controlled documents: release, revise, supersede, templates, packages (ISO 13485 4.2.4 as the yardstick) |
| sbir | one SBIR month end to end, as the lead, the SMEs, the analyst agent and management |

## What the panel showed

**185 findings: 5 blockers (4 distinct), 62 major, 91 minor, 27 polish.** Merged across lenses, they come to the 32
items below (C-01 to C-32) plus the grouped minors in phase 8. Severity is the reviewers', except C-03, which was raised
to a blocker because the record is left half moved, people are told about a withdrawal that did not happen, and nothing
on screen recovers it.

The blockers:

| # | Problem | Item |
|---|---|---|
| C-01 | Settings says no file goes to Anthropic; the analyst agent reads documents there | 1.1 |
| C-02 | Revising a released document hides the revision in force and shows the draft as effective | 2.1 |
| C-03 | A move is not all-or-nothing: a reason of spaces leaves a proposal half withdrawn | 1.3, 2.2 |
| C-04 | The type form cannot add a field to a type that extends another (SbirProposal) | 2.3 |
| C-05 | A new workflow state cannot go between two others without editing JSON | 2.4 |

Issues more than one lens found:

| Issue | Lenses | Item |
|---|---|---|
| The tree pane | 7 | 1.6 |
| The Collabora welcome dialog | 6 | 1.2 |
| The strip hides the workflow or draws future stages in full colour | 5 | 5.1 |
| Locked template content, and its mixed status words | 5 | 3.7 |
| No content area; the document squeezed | 4 | 5.4 |
| Change kind | 4 | 3.1 |
| Work leads off the record page | 4 | 5.2 |
| People are not told | 4 | 5.3 |
| Location fields and pickers | 4 | 5.6 |
| The data residency text | 3 | 1.1 |
| Version vs revision | 3 | 6.1 |

**What works, and must keep working.** Every fix below keeps these:
- Comments sit below the tabs on every record kind, and record pages have no side column.
- The transition dialog requires a named person, the role limits the list, and it says "It goes to this person, not
  to everyone who holds the role".
- Refusals name the reason and the person and keep what was typed.
- History reads as a story, with decisions and their signatures.
- Two-person approval is enforced by the server, and signatures carry their meaning.
- Definition changes have plain impact notes, signed one-click approval, versions with rollback, and refuse a stale
  approval.
- Escaping holds everywhere, a double submit sends once, and a conflict is caught and explained the first time.
- The page structure: a skip link, landmarks, native modal dialogs, status in words, `aria-current` on the strip.
- Word and Excel files open live inside the record, sheet tabs included.

## Already on main, or under way

Re-check each before starting its item.

| Finding | Where | What is left |
|---|---|---|
| Withdraw asked its reason and a Note; a reason in the Note left the required box empty | main `d910b583` | the spaces-only reason (1.3) and the half move (2.2) |
| Drafts under a withdrawn package offered work and moves that then failed | main `7e31e200` | none |
| The batch's Word file was reached through an upload form | main `143ed012` (`attach = false`) | the content area (5.4) |
| A locked record listed "Not filled in" | main `143ed012` | none |
| The Edit form offered every folder of every space, by name only | main `804765a1` | one Location field (5.6) |
| A released package still offered Edit | main `db0c76c4` | its contents (3.7) |
| The tree's state chip squeezed the title to "SB I…" | main `02d4b7ab` | the rest of 1.6 |
| Outcomes read differently on lists, boards and "came from" | main `deacab57` | counts (7.1) |
| "Give it back" showed before a step was taken | main `1c384e18` | the box on every task page (phase 8) |
| The office editor named a person twice | main `fc3cc534` | none |
| SMEs were picked in the batch's Edit form | main `1d90b86d`: the topics workbook's Assignee column | one track per SME (4.3) |
| Package fields optional, no `{REQUIRES INPUT}`, no per-month folders | branch `sbir-months`, workflow 7.1-7.3 | plain fill-in labels (4.1) |
| A return has no reason | main `6c6e8bac` (declines unsigned, with `say_why`); the reason itself is workflow 4.1 | Revise and Send for review (3.6) |
| Accounting and clinic still on main, offered at `/modules` | branch `drop-clinic`, being landed on 2026-12-10 (workflow 6.1): check `git log main` | none |

## Decisions for the owner

| # | Question | Recommendation |
|---|---|---|
| U1 | Anyone with document write access may edit someone else's draft. Intended? | No: its authors, its keeper and a document controller edit it; others comment. The package's assignees count as its authors. |
| U2 | The SBIR batch inherits the dms training signature, "I have read and understood this document" | The batch gets its own: the lead signs "I close this month's batch" at close. A batch has no read-and-understood. |
| U3 | New documents and exports are OpenDocument; the organization works in Word | Word (`.docx`, `.xlsx`) by default, as an organization setting; OpenDocument stays a choice. |
| U4 | While a revision is drafted, what is the record's face? | The revision in force (its status, file and dates) until the new one is approved; the draft shows beside it as "Revision 2 (draft, not in force)". |
| U5 | Who may change a record's kind? (with workflow D7) | Its keeper or a controller of its type; never while a run is open on it, and never between types whose lifecycles differ. |

## How to run it

This section is for the agent that carries the plan out: the lead. It briefs one sub-agent per item, checks their
work, merges it and reports to the owner.

### Before you start

1. See what has moved since the plan was written: `git log --oneline 3d8d9e7f..main`, `git worktree list`,
   `git branch --no-merged main`. Check the table "Already on main, or under way" and each item's "Seen" against main.
   Drop or shrink an item that main already settles, and say so in Progress.
2. Read the status of `docs/plans/workflow-panel-fixes.md`. Another session may be carrying it out. A pair of items
   (this plan's item and the one it names there) is done once, in one lane, by whichever plan reaches it first; the
   other plan's item then only checks it. When both are under way, ask the owner which leads.
3. Other sessions may be working in this repository at the same time. A branch or worktree you did not make is not
   yours to change.
4. Ask the owner U1 to U5 at once, in one message, with the recommendations. Until they answer, build nothing that
   depends on one: 2.1 (U4), 3.1 (U5), the third bullet of 3.2 (U1), the last bullet of 6.1 (U2), the Files row of
   phase 8 (U3). Everything else goes ahead.

### The machine

- **Python:** the main checkout's `.venv/bin/python`. Worktrees have no venv of their own. Install nothing.
- **Test MongoDB:** `scripts/test-mongo.sh` (127.0.0.1:27118). It is on tmpfs, so a reboot removes it: run the script
  again. Collabora for tests and scratch instances: `docker start nova-test-collabora` (127.0.0.1:19981).
- **Tests:** `scripts/test-parallel.sh 12 tests/test_<x>.py -k '<names>'`. Run only the tests that exercise the change,
  never the whole suite, and one run at a time on the machine. A failure that slips through is accepted and fixed
  after.
- **Browser checks:**
  - `scripts/ui-instance.sh init <lane> <port>` makes a scratch openteams demo in the database `nova_ui_<lane>`.
  - `serve <lane> <port>` serves it; run it in the background.
  - `agents <lane> <port>` answers the analyst agent's waiting work with stand-ins.
  - Use ports 8320 to 8339, one per lane.
  - Take screenshots with `scripts/ui_shot.py`, under a Python that has Playwright (on the owner's machine:
    `~/.cache/practicehub-video/video-venv/bin/python`), and look at every one.
  - When done, stop the server by its task or process id. Do not use `pkill -f`: it matches its own shell. Then drop
    `nova_ui_<lane>`.
- **Templates:** items about templates and packages (3.4, 3.7, 5.4, 5.6) need a released proposal template. Set
  `NOVA_UI_TEMPLATE` to the generic template's loader before `init`. The loader is kept outside the repository; on the
  owner's machine it is `~/.claude/plans/nova-projects/folder-packages/load-generic-template.py`. Without it, make one
  in the browser with the dms "Folder to template" workflow.

### Off limits

- Never bind ports 8080, 9980 or 11434 (`AGENTS.md`).
- Never open 8090/8091 or 27200/27201, and never use a database named `nova` or `nova_demo_*`: they hold the owner's
  real documents.
- Scratch databases are `nova_ui_<lane>` only. `init --force` drops the database it is pointed at.
- The main checkout may be on another branch with uncommitted work: never check out, reset or commit there.
- Never use a bare `git stash`: the stash is shared between worktrees. Commit work in progress instead.
- The repository is public. Use demo people and demo data only, in code, tests, commits and anything committed.

### Each item

1. Make a worktree from main on its own branch:
   `git worktree add .claude/worktrees/ui-<item> -b ui-<item> main`. One Opus sub-agent per item (or per pair). The
   lead briefs it with the item's text and this section.
2. Fix the cause, not only what was seen. Add the item's tests. Change the docs that describe it (`docs/*.md`, and
   `AGENTS.md`'s table when a rule moves).
3. Version bumps:
   - A changed module or overlay definition bumps that module's `version` in `module.json` and adds a `changes` line.
   - A new definition key bumps the core contract.
   - Other sessions bump versions too (dms, inventory and others moved on 2026-12-10). Read the version on main when
     you merge, and take the next free one.
4. Run the targeted tests, and `tests/test_core_is_neutral.py` when core words change. Check in the browser: a
   screenshot of each page changed, at 1280×800, light and dark (and at 375 and 320 px for 7.4). Look at each one.
5. Commit. A message says what now holds, in plain words, and ends with the session's Co-Authored-By line.
6. Merge:
   - Rebase on main. Run the tests again if the rebase touched the same files.
   - `git fetch . ui-<item>:main` updates main without checking it out.
   - `git push github main`. If the push is refused, main moved: rebase and repeat.
   - Remove the worktree and the branch.
7. Fill in the item's row in Progress, in the same commit or the next.

### Order

Phase 1 can start at once: it touches nothing the workflow plan changes. Then run the phases in order. Within a phase,
items run at once, each in its own lane, except where two change the same thing and share one lane:

- 3.2 with 3.6: both change the dms document workflow.
- 5.1 with 5.8: both change the top of the record page.
- 5.4 with 5.5: both change the document frame.

### After each phase

- Report to the owner: what was merged (commit ids), the tests run, the screenshots looked at, and what is left or was
  moved. Then wait until the owner says to go on.
- After phases 2, 3 and 5, walk the record, dms, sbir and nav lenses again on the new main: one Opus reviewer each, on
  its own scratch instance, with findings backed by screenshots. Walk the whole panel (the nine lenses in "How the panel
  ran") at the end.
- Report the count of findings and its trend. When the count does not go down, stop and offer options rather than
  another round.

## Phase 1: quick fixes

### 1.1 The data statement says what goes outside (C-01)

Seen: `/settings` says "A record's values go there, never a file, which is read here." The sidebar on every page says
"some values are worked on by Anthropic, outside Canada". Connections says "Data stays in the organization." But the
openteams `models.hosted` entry sets `"files": true` for `sbir-analyst` (owner, 2026-12-10).

Cause: `_residency_facts` (`nova/web/server.py:1350`) says "never a file" whatever the entry says; `_residency_line`
(`:1361`) and the Connections banner (`nova/web/mcp_pages.py:169`) do not read the hosted entries at all.

Resolution:
- Build each sentence from the hosted entries: the agents, named as agents; the provider; where it is; and, from
  `files`, whether documents go too. For openteams: "The SBIR analyst agent sends record text and the documents it
  reads to Anthropic, outside Canada."
- The sidebar line is a whole sentence that links to Settings: "Some data goes to Anthropic, outside Canada. See
  Settings."
- Connections names the hosted exception after "Data stays in the organization".

Tests: Settings, the sidebar and Connections for an entry with `files: true` and one without.

### 1.2 Collabora opens without its welcome dialog

Seen by six lenses: the welcome dialog covers the document in every new browser, read-only previews included (also
workflow phase 9).

Resolution: switch it off where coolwsd is started: `--o:welcome.enable=false` in `extra_params`
(`deploy/docker-compose.yml:144`), in `scripts/tapas-start.sh` (the coolwsd line, ~183-187) and in the test
Collabora's start. Check it on the CODE build the image ships (26.04.5.2); if CODE ignores the setting, find the
supported switch before anything else, and say so in the commit.

Tests: the Collabora tests that open a document (`tests/test_office.py`) look for no welcome frame; a screenshot of a
fresh browser.

### 1.3 A required value of only spaces is empty (C-03, first part)

Seen: Withdraw took the reason "   "; the batch's "What to change" took spaces and sent the analyst an empty
instruction.

Cause: `nova/fields.py:151` checks `val in (None, "", [])` before the value is stripped.

Resolution: strip text before the required check, everywhere a field is checked (forms, moves, `say_why`, actions).

Tests: a required text field, a move's required field and a `say_why` comment each refuse spaces in words.

### 1.4 An upload over the limit gets a page (C-30)

Seen: a 26 MB file gives a blank white page with no way back, after the whole file is sent.

Cause: `make_handler` answers 413 with an empty body (`nova/web/server.py:6053`, limit `MAX_BODY` at `:102`).

Resolution: the 413 is the normal error page, in words ("This file is 26 MB; a file may be at most 25 MB"), with a link
back to the record. File inputs carry the limit, and the page script refuses a larger file before it is sent.

Tests: an oversized post gets the page and the link.

### 1.5 Text slips

- "a agency", "1 signatures", help text cut off mid-word.
- `nova/web/assets.py`'s docstring still says "details on the right" and "TOML".
- The `.issue` side column is still in use; the `.cal-*` and `.risk-*` rules are dead.
- Wiki-era hints ("who keeps the page").

Tests: the existing page tests; the article and plural come from one helper with a test.

### 1.6 The tree pane reads, and is a tree (C-24)

Seen by seven lenses: names break mid-word ("Capture_Pla n"); "DRAFT FROZEN" on every row of a template; counts with
no label; no tree roles.

Cause: `.ot-title` wraps with `overflow-wrap:anywhere` (`nova/web/outline_assets.py:40`); rows are plain lists
(`nova/web/outline.py:128-132`).

Resolution:
- The title wins: one or two lines, broken at word ends, with an ellipsis; the whole title in the tooltip.
- A state is a small coloured dot with its name in the tooltip and for screen readers. A template's lock shows once,
  on the template, not on every row inside it.
- A count says what it counts ("3 documents").
- Native structure, not tree roles: nested lists and `<details>`/`<summary>` give the open or shut state, and arrow-key movement
  between the links (a tree role on the list item would announce the wrong element, as the focus sits on the link inside it).

Tests: the outline tests check the nested lists, the native open and shut state and that no half-made tree roles are drawn; screenshots at 1280 and 900 px.

## Phase 2: blockers

### 2.1 A draft revision does not hide the revision in force (C-02, U4)

Seen: after Revise, SOP-001 shows "DRAFT, Revision 1, Effective from 2026-12-10, Review by 2027-12-10". The file is
the same file, open for editing together. The Documents view counts "Released 0". Revision 0, the one in force, cannot
be found. ISO 13485 4.2.4 asks that the current revision is identified and available where it is used.

Cause: the `revised` edge (`modules/dms/workflows/dms-document.json:265`) moves the whole record back to draft.
`Hub.in_use_version` (`nova/hub.py:5352`) already keeps the released version, but only a card in the Details tab shows
it (`nova/web/records_pages.py:3093-3102`).

Resolution:
- While a record of a lifecycle with `in_use` is revised, its header, its status in views and counts, its file for
  readers and its dates are those of the version in use. Views count it as Released.
- The draft shows beside it, as "Revision 2 (draft, not in force)", with its own file. People who may edit it work on
  that file; readers get the released file.
- Revise clears the draft's effective and review dates, and the release sets them again.

Tests: revise a released document; its page, the Documents view, a download by a reader, and the counts show the
released revision; the draft is reachable from the page.

### 2.2 A move happens whole or not at all (C-03, with workflow 1.6)

Seen: Withdraw with a reason of spaces ran three automations (wrote the note into the Word file, withdrew package
DPKG-3, told the lead) and then the move failed on "fill in Why discard it". The proposal stayed at "DRAFT · TO KEEP
OR DROP" and the page said Stuck. The notice said to "retry the step from the run's page", which does not exist; "Try
it again" changed nothing.

Cause: `_refused_move` (`nova/engine.py:1870`) checks the move after the edge's automations, which write what it
cannot see in advance.

Resolution:
- Before an edge's first automation runs, check what the move requires against the values the person gave and the
  fields the automations will write (their `set` and `params`). Refuse in the dialog, before anything runs.
- An automation that fails stops the edge (workflow 1.6). What already ran is listed in History as done, and the
  record says plainly that it did not move.
- The Stuck panel asks for a missing value and retries with it. The failure notice goes to the person who made the
  move, and names no run page.

Tests: the withdraw case refuses in the dialog and runs nothing; a failing middle automation leaves the record where
it was, with the history saying what ran; the Stuck panel retry moves it.

### 2.3 The type form edits a type that extends another (C-04, with workflow 3.5)

Seen: adding a required Due date to SbirProposal and pressing Check gives "lifecycle is Document's: a type under it
adds to it, never changes it". It passes only after hand-editing the JSON: the form had copied every inherited
transition into the type.

Cause: the form posts the whole resolved type; `nova/schema.py:3147` refuses any fixed key (`FIXED_KEYS`, `:3095`)
that differs from the parent's.

Resolution: on a type that extends another, the form sends back only the type's own definition: its own fields and
the keys it narrows. Inherited fields show read-only, marked "from Document".

Tests: add a field to SbirProposal through the form; Check passes and the saved definition holds only the new field.

### 2.4 A new state goes where its edges put it (C-05, with workflow 3.2)

Seen: "+ State" adds the state at the end. The engine then treats the move from the new state onward as a loop and
reports "no edge leads into it". It works only after moving the state's JSON up in the Text tab.

Cause: `_loops` (`nova/states.py:199`) reads the forward order from the list order.

Resolution: forward order comes from the graph (a walk from the initial state; an edge back to a state already
reached is a loop). The editor also inserts a new state after the state its first edge comes from. If a problem
remains, its message says what to do.

Tests: a workflow whose list order differs from its graph order has no false loops; "+ State" between two states
passes Check.

## Phase 3: control and integrity

### 3.1 Change kind is for the keeper, and keeps the record whole (C-06, U5, with workflow 5.3 and D7)

Seen: chloe, a plain SME, turned priya's running SBIR batch into a controlled document. It became DOC-22, its strip
still said "Collecting topics", and it left the SBIR batches view. The reverse worked too. The dialog promises the
record "keeps its key", but the key changes. Comments, followers and older history drop out of view.

Cause: `Hub.change_kind` (`nova/hub.py:965`) checks only the write grant on both types. The dialog's words are fixed
(`nova/web/records_pages.py:2839`).

Resolution:
- Only the record's keeper or a controller of its type may change its kind, and the button moves into the header's
  "…" menu.
- Refused while a run is open on the record, and between types whose lifecycles differ.
- The dialog names the new key and says the old one still opens the record (workflow D7).
- Comments, followers, history and links (workflow 5.3) carry across.

Tests: an SME is refused; a run open is refused; a change keeps comments, followers, history and links, and the old
key opens it.

### 3.2 Document control's people rules (C-07, with workflow 4.1)

Workflow 4.1 covers the approve gate (keeper and reviser excluded), the supersede decision (proposer excluded) and the
return reason. Also:
- Revise is for the keeper or a document controller. Today an SME could pull the released template back to draft.
- An approval task is reassigned only by a document controller or its assignee. Today the author could move it off
  the named reviewer.
- Others' drafts, as the owner decides in U1.

Tests: each refusal, in words.

### 3.3 An edit conflict cannot overwrite (C-08)

Seen: after a conflict, the form shows again with the person's old values but the new version number. A second Save
goes through and silently loses the other person's edit.

Cause: on `Invalid`, the edit page is rendered again (`nova/web/records_pages.py:3830`), and `page_record` takes the
version from the current record (`:3072`).

Resolution: the conflict form shows, for each field the other person changed, their value beside this person's, with
who and when. A field only one side changed takes that side's value. A field both changed must be chosen. Save then
carries the new version.

Tests: two edits of the same field conflict and the second Save without a choice is refused; edits of different
fields both survive.

### 3.4 A superseded document reads as superseded (C-09)

Seen: a superseded document keeps its effective and review dates, has no superseded date, a green badge, downloads with
no mark, and nobody is told. Folder-to-template copied superseded SOP-001 in as a new draft. ISO 13485 4.2.4: prevent
the unintended use of obsolete documents.

Resolution:
- The page says "Superseded on <date> by <key> <title>", linked; the badge is muted; no review date.
- Downloads and prints are stamped "OBSOLETE" (or the file's name says so for a format that cannot be stamped).
- Its readers are told.
- Making a template skips superseded and discarded documents.

Tests: the page, the badge, the stamp, the notice; folder-to-template leaves superseded documents out.

### 3.5 Document numbers are unique (C-10)

Seen: two live drafts, both "FRM-002 Calibration cost log".

Resolution: the document number is unique within the organization's documents. The refusal names the document that
holds it.

Tests: a second FRM-002 is refused with the first one's title.

### 3.6 Control points ask why (C-11)

The return reason is workflow 4.1; declines are unsigned since `6c6e8bac`. Also:
- Revise asks "What changes, and why", kept on the revision and shown to its reviewer.
- Send for review asks what changed since the last revision, prefilled from Revise.
- A required comment shows as required (also workflow phase 9).
- The author is told of a return, with its reason (5.3).

Tests: Revise without a reason is refused; the reviewer's page shows it.

### 3.7 Locked template content offers nothing it would refuse (C-12)

Seen: a document inside a released template offers Edit, Attach, Change kind and "+ New". Each is refused after
submitting, and a chosen upload is lost. The page says DRAFT and FROZEN in the tree, "Part of TPL-1, released" in the
banner, and "Read-only" in the viewer.

Cause: `editable` (`nova/web/records_pages.py:3074`) reads the record's own lock, not its package's hold. The refusal
is at `nova/hub.py:8071`.

Resolution:
- A package hold that locks a record locks it on its page as its own lock does: no Edit, Attach, Change kind or "+ New".
- One banner: "Locked: part of released template TPL-1. Revise TPL-1 to change it." The word is "Locked", and the lock
  marker shows once, on the template.

Tests: a document in a released template offers none of the four and shows the banner.

## Phase 4: the SBIR month

### 4.1 The package's fill-in form is in words (C-13)

Required fields, prefill and `{REQUIRES INPUT}` are on `sbir-months` (workflow 7.1, 7.2). After it lands, the fill-in
form's labels are the field titles, not "Tag proposal_key. It says now:". A prefilled value says where it came from
("from SBIR-12").

### 4.2 Submit waits for the released package (C-14)

As workflow 7.4: a proposal is Submitted only after its package is released, and the package's reviewer is picked by
name in the submit dialog. Nothing more here.

### 4.3 One SME, one track (C-15)

Seen: each SME sees two or three parallel tracks per proposal: the package items, the proposal, and a "Fill in its
fields" track per document.

Resolution: one task per SME per proposal, on the proposal: "Write the SBIR-12 package". Its checklist is the
package's documents and fields left. Per-document fill-in stays on each document's page, and is not a task.

Tests: an assigned SME's Your work lists one row per proposal.

## Phase 5: the record page and work

### 5.1 The strip shows the workflow (C-17)

Seen: the batch shows "Now: Draft · Collecting topics → Next: Released by its workflow". Its real stops never appear
(Waiting for the export, Being reviewed, the 3-day timeout). Nothing says who or what it waits on. Next states are in
full colour, against the owner's rule. View workflow uses other names. A never-released draft offers "Propose
superseding it".

Cause: `nova/web/record_work.py:57-71` fuses status and stage; `:684` writes "by its workflow"; the colours are in
`nova/web/assets.py` (~6553).

Resolution:
- The strip shows the workflow's stages. The current one is ringed with the slow pulse, past ones are plain, and
  future ones are grey.
- Under the strip: what it waits for and who, in a sentence ("Priya attaches the topics export"), with its due date.
- View workflow draws the same stages with the same names (workflow 7.4 for the batch).
- Moves are offered only where they can happen.

Tests: the batch's strip in each of its stages; no supersede on a never-released document.

### 5.2 Work opens on the record page (C-18, with workflow 2.1 and 2.2)

Seen: a board card opens `/items/…`, and a Work tab row opens `/runs/…`; both pages have a Details side column. Every
work row lands on `#work`, which scrolls to the attach form. "Review a month's new topics" has no link.

Cause: `run_href` and the item links (`nova/web/records_pages.py`, `nova/web/record_work.py:50`, `:336-337`;
`nova/web/server.py:551`).

Resolution: every work link opens the record's Work tab with that work expanded (`#work-<item>`). `/runs` and `/items`
stay only for work with no record, laid out like a record page, with no side column.

Tests: links from boards, Your work and the Work tab point at the record; `/items/<id>` for a record's work redirects
there.

### 5.3 People are told (C-19, with workflow 2.5 and 3.8)

Seen: Home shows three empty boxes for priya, who leads a waiting batch. Assignments, send-backs and review hand-offs
never reach Notices. The second policy owner is not told a definition change waits; role requests do tell. A returned
author is not told.

Cause: `nova/web/server.py:1852-1885` (Home); notices exist for role requests (`nova/hub.py:3761`) but not for
definition changes (`:9078`).

Resolution:
- Every hand-off, return (with its reason) and pending definition change sends a notice to the person who must act.
- Home shows the records the person leads or follows, recent ones, and, for a new organization, a "Get set up" card.

Tests: each hand-off writes a notice; priya's Home lists her batch.

### 5.4 Every record page has a content area (C-20, with workflow 5.7)

Seen: template, folder and package pages list none of their contents; type lists say only "Pick something in the tree."
At 1280×800 the Collabora frame starts at y≈494, leaving about 300 px of document; on a draft the file starts about
800 px down, below the step panel. The embedded view is always read-only, so editing is on another page, and the file
is listed twice.

Resolution:
- A record page always draws its content area: the main file; a placeholder saying what will come and from whom when
  it is missing; a contents table on templates, folders, spaces and packages.
- The header is one compact band. Below about 1366 px the tree starts collapsed. The step panel sits under the content,
  not above it.
- On a draft the person may edit, the embedded view is the editable one. The file is listed once.

Code: `nova/web/assets.py` (~6787, ~6829); `nova/web/records_pages.py` (~2940-2955 for the frame);
`nova/web/office_pages.py:129-170`.

Tests: screenshots at 1280×800 show at least 500 px of document; contents tables on each container kind.

### 5.5 Collabora: focus, and after editing (C-21)

Seen: focus jumps into the frame as the page loads. Leaving takes 13 presses of Tab and skips the header, strip and
moves; Shift+Tab never gets out. After "Edit together" and back, the embedded view says "the record does not hold that
file now".

Cause: Collabora takes focus on load. The second message is `nova/integrations/wopi.py:150`: the frame's address names
the file as it was before the editor saved a new one.

Resolution:
- The page keeps focus on load: the frame does not take focus until the person clicks into it or presses Enter on a
  "Work in the document" control. A "Skip the document" link sits before and after it.
- Back from the editor, the embedded view opens the record's file as it is now (address it by field, or refresh it on
  return).

Tests: the page's first Tab goes to the skip link; the view after an editor save opens the new file.

### 5.6 One Location, with places that work (C-22, with workflow 5.7)

Seen: "In folder" and "Kept in" are both required, with help text about the owner chain. Pickers were flat lists of
keys (now paths, `804765a1`) and still include a released template's own frozen folders and the source folder.
"Use this template" into a frozen folder failed, left a red Stuck banner on the released template for good, and paged a
policy owner.

Resolution:
- One "Location" picker (a space, or a folder shown by its path); "Kept in" follows from it.
- It offers only places the record may go: no frozen or locked folder, not the source itself.
- The dialog checks the choice before anything runs.
- The Stuck banner clears once a retry works.

Tests: the picker leaves out frozen folders; a bad choice is refused in the dialog; a retried move clears the banner.

### 5.7 Making a record takes one path (C-23)

Seen: Start offers a bare SBIR batch and proposal beside the workflow that makes one; the bare form skips the workflow
and the template. Every folder's "+" offers every type, including an SBIR batch inside the quality manual. Start's
labels ("Fill in its fields", "Use this template") only make sense on a record, descriptions are cut at 160
characters, and Start shows when there is nothing to start.

Cause: `nova/web/server.py` (~2180).

Resolution:
- A type made by a workflow is started only by that workflow.
- A folder's "+" offers the types its space takes.
- Start lists only what can be started from there, with whole descriptions, and is hidden when empty.

Tests: the Start list for the SBIR space; a folder's "+" in the quality space.

### 5.8 One header (C-28)

Seen: batch, document, folder and template lay out their headers four ways. Status shows three times (pill, "Now:",
strip). Pages have two or three primary buttons. Follow is in the header and in Details.

Resolution: one header for every kind: key and title, one action row with one primary move, the rest in "…". Status
shows only in the strip. Follow only in the header.

Tests: one header test per kind.

## Phase 6: words

### 6.1 Engine wording off the screen (C-25, with workflow 3.9)

- Conditions in words on workflow pages every member opens: "when it is in review", not `record.status == 'review'`.
  Raw text only behind "For builders", for owners.
- Signatures in words: "A document controller signs this while it is in review", not "by document-controller while
  review".
- One revision number: "Revision 2", never "Version 4" or "v2" beside it.
- "Waiting for the SBIR analyst agent".
- Editor problems name the state and work by title, not "state-1: work work-1".
- The batch's signature, as the owner decides in U2.

Code: `nova/web/flow_details.py` (`_cond`); `nova/web/records_pages.py` (~3510); `nova/web/server.py` (~3399).

### 6.2 One idea, one name (C-26)

Seen: the responsible person has six names (Keeper, Lead, Responsible member, Who holds it, Sponsor, author).
Withdraw, supersede, retire and discard are mixed. Status, stage, task and hold are mixed. "Work" means a run, a task
and a page.

Resolution: adopt this glossary on screen and in docs. Ids and keys do not change; only what people read.

| Idea | Say | Not |
|---|---|---|
| Anything kept | record | item, page |
| Sort of record | type | kind, data class |
| What a role may read or change | access class | data class |
| Controlled file | document | |
| Where it lives | location (a space, then folders) | kept in, in folder, owned by, parent |
| Reusable set of folders | template | package |
| What a template makes | package | |
| Lifecycle value | status: Draft, In review, Released, Proposed for withdrawal, Withdrawn, Superseded, Discarded | retiring, retirement, frozen |
| Where the workflow is | stage | state, step, stop |
| One pass of a workflow | workflow | run, work |
| A person's or agent's piece | task | item, step |
| Changing stage | move (the button is a verb) | transition |
| Answers for the record | owner | keeper, lead, responsible member, who holds it |
| Does a task | assignee | held by |
| Controlled issue | revision | version |
| Took effect | released on | effective from, in use from |
| Read-only because of a template | locked | frozen |
| An agent | "<role> agent" | the bare role |
| What an agent hands back | draft (Keep it, Ask for another draft, Drop it) | |

Tests: `tests/test_core_is_neutral.py`-style word check over rendered pages for the "Not" column.

## Phase 7: lists, configuration, access, narrow screens

### 7.1 Counts agree, and boards are by stage (C-27)

Seen: one batch shows "Batch work open 0", "Waiting 1", "IN PROGRESS" and "Collecting topics" in four places. "Now at"
is blank on All work. Board columns are To do / In progress / Waiting / Done, or whole sentences by step.

Code: `overlays/openteams/views/openteams-sbir-batches.json` (the status filter); `nova/web/server.py` (~1991,
~2125-2145).

Resolution: one reader for "where is it" (`stops_of`, `deacab57`) feeds every count and column. Boards are columned by
stage, named as the strip names them. "Now at" is filled.

### 7.2 Configuration gaps (C-29, with workflow 3.5 and 3.6)

- Type pages open on the form, not JSON; the form shows inheritance correctly (not "Owner type: Nothing").
- The view designer can build a "mine" filter: it writes the current member, not the string `'me'`.
- "Who may release" is shown in one place on the type, not spread over three workflows and their prose.
- A member admin can issue a new member's passphrase in the browser; today only the server's command line can.

### 7.3 Accessibility (C-31)

- Focus is never hidden (WCAG 2.4.11): the sticky header leaves room (`scroll-padding-top`) for focused breadcrumbs.
- Faded stage pills and diagram labels reach 4.5:1 (3:1 for large text and graphics); today 2.6-3.5:1.
- The All work filters have labels.

### 7.4 Narrow screens (C-32)

- At 900-1300 px the content gets the room: the tree collapses (5.4) and the sidebar becomes icons.
- Search is reachable at 900 px and below.
- On phones, tables become stacked rows and boards scroll by column, not the page.
- Nothing overflows at 320 px (`/runs`, Document spaces).

Tests: screenshots at 1280, 900, 375 and 320 px of a record, a view, a board and Document spaces.

## Phase 8: minor and polish

In one or two lanes, after the phases above:

| Group | What to do |
|---|---|
| Details tab | One table of the record's values; no cards repeating the header and Signatures |
| Linked tab | Each record once, under "Contains" or by the link's name, not under both "owned by" and "parent" |
| Tabs and comments | Counts on every tab; the comment box as wide as the tabs |
| Edit page | The page title says "Editing SBIR-12"; Cancel returns to where the person was |
| Team and member pages | The record layout; the token input labelled; Recent actions only to the member and admins; one of "Your" or "My"; the passphrase form closed |
| Navigation | Breadcrumbs by location; search finds people and work, with suggestions as one types; the sidebar by role; template skeletons out of Documents |
| Errors | One error page style; refused moves answer 4xx; errors reached by link go back to where the person was; a friendly 404 |
| Speed | Templates (about 2 s), the Documents view (2.4 s) and moves (2.6-4.6 s) profiled and brought under 1 s |
| Files | A list of allowed file types per field; no review without the main file; export as the document's own file (Word); print marked "Uncontrolled copy"; U3 |
| Agent sign-in | The dev picker leaves agents out |
| History | Names the person picked; records retries; no "for a moment" or "1 other way out not taken" |
| Empty states | Each says what to do next |
| Accessibility | The "W" waiting mark visible; form errors tied to fields (`aria-describedby`); the assignee note out of the label; the mention list a combobox; dark placeholders at 4.5:1; available moves not by colour alone |
| Configuration | The editor shows where a named person comes from; the preview says what changes, not "485 lines change" or "runs None"; diagrams not clipped; pending role requests once; a stale proposal offers no Approve; work-panel lists not repeated |
| Task panel | "Why you give it back" only on a taken task; "What you may not do here" closed by default and in words |
| Templates | "Use this template" goes to the new package; a shorter fill-in form |
| Visual system | A type scale (at most 6 sizes); radii, shadows and breakpoints from the tokens; one icon per meaning; one brand mark |
| Polish | Title length limit; `_back_link` honours `X-Forwarded-Host` and the portal's `/done/` links take the prefix; the sidebar toggle clear of "Expand all"; a title on the Document spaces landing; Settings and start-card copy; one case and spelling; the batch's title made, not typed; "Propose" with problems says so |

## Limits of round 1

- Stand-in agents only: the real analyst's output was not judged.
- The config lens could not see its new field and state on a proposal's page: its database had no proposals.
- The editable embed on a draft (5.4) was found in the code, not tried: every document on the shared instance was
  locked.

## Progress

The lead keeps this table: one row per item, filled in as each one is merged.

| Item | State | Commit on main | Notes |
|---|---|---|---|
| 1.1 | done | 91d7d093, 5ab1e568 | Settings, the sidebar line and Connections are built from the `models.hosted` entries (agents as agents, provider, place, and whether files go too); the sidebar line is one sentence that links to Settings |
| 1.2 | done | 91d7d093 | The switch is `--o:home_mode.enable=true` (`welcome.enable` does nothing on CODE 26.04.5.2, recorded in a test); in the compose file, `tapas-start.sh` and a new `scripts/test-collabora.sh` |
| 1.3 | done | a900a6a4 | A required value of only spaces is empty wherever it is checked: text, list, table column, tool argument, move, `say_why` |
| 1.4 | done | 91d7d093, 5ab1e568 | An upload over the limit gets the normal error page with both sizes and a link back; file inputs carry the limit and the page script refuses a larger file; `/api` and `/mcp` get JSON |
| 1.5 | partly | a900a6a4 | Article and plural come from `schema.a_an` and `schema.counted` with a test; help text is cut at a word end; the `assets.py` docstring is fixed. The workflow and block pages have no side column now (re-walk, 2026-12-11). Not done: `.cal-*` rules stay because the calendar uses them |
| 1.6 | done | 4fc4efc2, 5ab1e568 | tree roles, dot, counted noun, Locked once |
| 2.1 | done | 4e42b6bd, 76b1dde6 | While a document is revised its header, dates, file, counts and views are those of the revision in force; the draft shows beside it with its own file for whoever may see it; Revise clears the draft's dates |
| 2.2 | done | 8ded9500, 2e2084ec | The move an edge makes is checked before its first automation runs, with what `record.update` will write; a failed automation stops the edge and History says what ran; the Stuck box asks for a missing value and retries with it |
| 2.3 | done | b87c4794 | A type under another shows the parent's fields read only and saves only its own part; saving a type unchanged is the same text |
| 2.4 | done | 6e067fd1, 407c171b | Forward order and loops come from a walk of the graph; "+ State" goes after the state its first way in comes from; a state with no way in says what to add |
| 3.1 | done | 38fd1237, aeb63121 | `change_kind_by` (core 1.26): only the keeper or a controller; refused while a run is open and between kinds with other stages; the new key shown, the old one still opens; comments, followers, history and links carry across; the button is in the header menu |
| 3.2 | done | 3d717fa3 | Revise is the keeper's or a controller's; the approval task is reassigned only by a controller (`reassign_by`); a draft is edited only by its keeper, authors and a controller (`edit_by`, core 1.26) |
| 3.3 | done | 54c20616 | merged edit with a choice per field both changed |
| 3.4 | done | 3d717fa3, 890392b7 | A superseded document says when and by what, has a muted badge and no review date, its readers are told, PDFs are stamped OBSOLETE (other files say so in the name), and templates and sources leave it out |
| 3.5 | done | 40c7003f, f0e4cb72 | Document numbers are unique across controlled documents and the refusal names the holder; a discarded document frees its number |
| 3.6 | done | 3d717fa3, 5fc9564c | Revise asks what changes and why, shown to the reviewer; Send for review asks what changed, prefilled from Revise; a return needs its reason and tells the author; a required comment shows an asterisk |
| 3.7 | done | 40c7003f | A record a released or reviewed template holds offers no Edit, Attach, Change kind or add-under (the tree's "+" too) and shows one banner: "Locked: part of released template ..." |
| 4.1 | done | e0ad0e91, 3d6658b8 | The package fill-in form uses field titles and says where a prefilled value came from; a field Nova filled loses its mark once a person writes different words |
| 4.2 | done | e0ad0e91, 3d6658b8 | Submitting asks for the portal confirmation and a document controller picked by name; the proposal is Submitted only once its package is released; a package withdrawn by document control withdraws the proposal |
| 4.3 | done | e0ad0e91 | One task per SME per proposal, with the package left to fill as its checklist |
| 5.1 | done | 6b7195e9, e0ad0e91, d9531cb9 | The strip draws the workflow's stages: the current one ringed with the slow pulse, past plain, future grey, one sentence on what it waits for and who; the batch shows its own stages; no supersede on a never-released document; re-walk 4: every move a person may make stays in the strip at 390 to 1440 px, back moves on earlier stages included, with no stage cut at the box's start, and a person holding two open steps on one record sees the moves of both (bffab8b4) |
| 5.2 | done | a1d0cf23 | Every link to work opens its record's Work tab with that work expanded (`#work-<item>`); `/items` and `/runs` of work on a record redirect there; the pages that stay are one column |
| 5.3 | done | a1d0cf23, 3c17ae74, e0337759 | Every hand-off and return notifies the person who must act, a pending definition change reaches the approvers, Home lists records a person leads or follows and a "Get set up" card for a new organization |
| 5.4 | done | 6b7195e9, 5f1e5ded | A record page always draws its content area (file, placeholder, or a contents table on containers) with the open work under it; the embedded view is the editable one where the person may edit; the tree starts folded below 1366 px |
| 5.5 | done | 6b7195e9, 2e2084ec | The frame takes focus only on a click or Enter, with skip links before and after it; back from the editor the view opens the record's file as it is now; an old editor address redirects to it |
| 5.6 | done | 17e0e84d, 549fe3e4, 3b05de86 | one Location (a space or a folder by its path) that leaves out places the record may not go; Use this template and Make a template from this folder refuse a locked place in their dialog; a retried step that works clears Stuck (tested); re-walk 4: a Location choice leads with its own title and key, then where it is |
| 5.7 | done | 17e0e84d, 549fe3e4 | `made_by` (core 1.35): the SBIR batch and proposal are made only by their workflow; Start lists only workflows about no record or that make one, whole descriptions, and is hidden when empty; a folder's "+" follows `made_by` |
| 5.8 | done | 6b7195e9 | One header for every kind: key and title, one primary move, the rest in a "..." menu (Follow, Export, Change kind); status only in the strip |
| 6.1 | done | 0963cb83 | Conditions and signatures are said in words (raw text behind "For builders"); one issue number (Revision, or Version only where the type has none); "Waiting for the SBIR analyst agent"; problems name states and work by title |
| 6.2 | done | 0963cb83 | The glossary is on screen and in docs (Owner, Assignee, Released on, Proposed for withdrawal, Type, stage, records); ids and keys unchanged; `tests/test_glossary_words.py` fails on a word of the Not column |
| 7.1 | done | 5edd5b96, f0e4cb72 | Where a record is is read once (`Hub.stage_of`): boards are columned by stage, Now at is filled, a workflow's work board is by stage, empty lanes read Not set |
| 7.2 | done | b87c4794, 5edd5b96, 5f1e5ded, 08f3feb3 | A type page opens on what it keeps, where it can be, what is signed and who decides, with JSON folded below; the view designer writes `me`; a member admin can issue a passphrase in the browser |
| 7.3 | done | 5f1e5ded | Focus clears the sticky bar; pills and diagram labels reach 4.5:1 with no fading by opacity; the All work filters have labels |
| 7.4 | done | 5f1e5ded, 1d467811, 96fdfdbc, 6855e633 | A rail of icons from 901 to 1300 px, the navigator folded below 1366 px, search and stacked rows on a phone, boards that scroll by column; fixes for stacked cells, flyouts and width queries. Re-walk leftovers fixed in w2-layout: under 641 px a details label is a line over its value and values break between words; the workflow strip is one scrolling row from 641 px (a `min-width` between two breakpoints snaps up to the next one), with a shade at the edge that has more and a stage-aligned scroll; the spaces landing says where the folded tree is; a diagram box scrolls inside the window height; a form in parts has Next on the row of Save and Cancel; re-walk 4 and the owner (2026-12-11): the rail's names are no longer painted over by a board, and the sidebar's look follows its own width (collapsed or dragged narrow it is the rail, widened it is full; the window only sets the default, rail from 901 to 1300 px; a person's choice is kept) |
| 8 | partly | 426ab30c, 5fc9564c, bcea0e15, 6b7195e9, 5f1e5ded, 1d467811, 0963cb83 | Done: Details, Linked and tab counts, Edit page, Team and member pages, Navigation, Errors, Speed (under 1 s), Files, Agent sign-in, History, Empty states, Accessibility, Task panel, Visual system (six type sizes), most Polish rows. Not found on plans-int: the batch title made rather than typed, "Propose" with problems saying so, Settings and start-card copy, a shorter fill-in form for templates, the work-panel lists not repeated |
