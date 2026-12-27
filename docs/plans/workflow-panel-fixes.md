# Plan: fixes from the workflow panel

> Nova has no demo now (#83): what this plan says of `--demo`, a demo's people or its data is how it was then. An organization
> starts empty, and Nova is shown from a saved one (README, "Showing Nova").

Status: implemented on branch `plans-int` on 2026-12-11, except 6.2; the end walk is pending. Written for whoever implements it; read `AGENTS.md` first.

On 2026-12-10 a panel of 17 walkers took Nova's workflows the way a person would, in the browser, each on its own
scratch database. The walk ran on main `adeefc94`. The causes in phase 1 were checked again on main `1c384e18`;
every other line number is from `adeefc94`. Find code by name if the lines have moved.

## How the panel ran

Each lane ran `nova init --overlay openteams --demo` (one lane also loaded the generic proposal template) on its own
database and port, then signed in as the demo people with `serve --dev`. Two-person controls were signed both halves
by demo people, on scratch databases only. The lanes:

| Lane | What it walked |
|---|---|
| sbir | the SBIR month, collecting topics to the agency's answer, analyst on Opus |
| docs | controlled documents in dms: space, folder, Word file in Collabora, review, release, revise, supersede, templates, packages |
| records | adding records of every shipped type and of two new types; checks, keys, search, import |
| wfcreate | a new workflow for a new type, in the diagram and as text |
| wfedit | editing a workflow while records are in it |
| wfdelete | retiring workflows and the types that name them |
| assign | assigning work: named picks, reassigning, parallel work, child items, switch-off |
| links | link definitions in the structure editor, linking records, change kind, cross-space access |
| agency | adding an SBIR agency and what it changes |
| skills | a skill made in the browser and given to an agent |
| automation | a purchase-request process: blocks, a real agent, conditions, waits, due dates, `on_fail` |
| views | tables, boards and dashboards over new types |
| modules | installing, upgrading and removing modules |
| agents | adding an agent, its model, skills, hosted models, switching it off |
| settings | every setting, for anything hardcoded |
| audit | code read of core and modules for anything domain-specific |
| generic | a new overlay written from scratch (an invented calibration lab), with no core code |

## What the panel showed

**Nova is generic, with gaps.** The new overlay ran a calibration process end to end with no core code: scheduled,
in calibration, an agent's check, a signed quality review, then a certificate on a pass or a repair job and a
quarantined instrument on a fail. Nothing in the engine, the states or the blocks names a shipped type. What breaks
for a new process is in three places: the editors and setup pages, a handful of engine bugs that hit any workflow
written by hand, and clinic, accounting and SBIR leftovers.

**23 blockers, 11 distinct problems:**

| # | Problem | Lanes | Item |
|---|---|---|---|
| 1 | A finished or locked record starts its workflow again | wfdelete, wfcreate, assign, automation, settings | 1.1 |
| 2 | A send-back restarts at the start, not the state it was sent to, and drops the person picked | automation, generic | 1.2 |
| 3 | One finished task moves the record on while other work in the same state is open | assign | 1.3 |
| 4 | Records in a workflow strand when it is edited or retired, and cannot move to a fixed version | wfedit, wfdelete, generic | 1.4 |
| 5 | Updating a record crashes on a reference value | generic | 1.5 |
| 6 | The person a task is given to cannot finish it on the record page | assign | 2.1 |
| 7 | A workflow cannot be retired | wfdelete | 3.3 |
| 8 | Skills made in the browser cannot be given to an agent, and saving its profile strips them | skills, agents, automation | 3.4 |
| 9 | The link picker is empty for a record that sits under an owner | links | 5.1 |
| 10 | A removed module's records cannot be opened | modules | 5.4 |
| 11 | Clinic and accounting leftovers in core and on main | audit | 6.1, 6.2 |

Close to a blocker: in dms a keeper can approve their own revision, and whoever proposes superseding a document can
decide it (4.1).

**Gaps many lanes hit:**
- Data classes and roles can only be made in files (seven lanes). New types borrow the SBIR class and read "Kept with
  SBIR agencies". This breaks the promise in `docs/customizing.md` that nothing needs a file.
- The diagram editor's "About" lists only the organization's main subject, which openteams does not have (six lanes).
- Several settings cannot be changed in the browser: the SBIR settings, roles, grants, hosted models, internet access,
  file reading, jurisdiction.
- Raw ids, "runs None" and TOML syntax show to people.

**The owner's 2026-12-10 SBIR decisions are not built**: required package fields, `{REQUIRES INPUT}` in red, and
per-month folders (phase 7).

## Decisions for the owner

| # | Question | Recommendation |
|---|---|---|
| D1 | A state with no edge out of it in the record's workflow: is it an end by itself, or must the type list it in `lifecycle.final`? | An end by itself. The engine never starts a next pass there, and the type form shows it as final. |
| D2 | When an automation on an edge fails, do the edge's later automations still run? | No, by default. One that should run anyway says so. |
| D3 | When a state holds several pieces of work, who picks the people for the next state's work? | The holder of the state's first task (the investigator), not whoever finishes last. |
| D4 | Removing a module | A second policy owner approves it, as every other retirement; people keep their roles. |
| D5 | openteams' SBIR roles override privacy on every document space | Only on the SBIR documents space: the override moves onto the space record. |
| D6 | Are signed decisions offered to agents that hold the role? | No. A gate is offered to people only; a task to agents only when the step allows agents. |
| D7 | "Change kind" promises the record keeps its key, but keys belong to the type | The record gets the new type's key; the old key still opens it; the dialog says both. |
| D8 | Data classes and roles made in the browser | Under Settings, proposed by one policy owner and approved by another, as types are. |
| D9 | Links made by hand in views and conditions | `via` reads them, as `docs/overlays.md` already says. |
| D10 | A record stuck on a workflow version that was fixed | A policy owner may move the run to the version in force, matched by state id. |

## How to run it

- One Opus sub-agent per item, each in its own worktree. Group items that touch the same functions into one lane
  (1.1 with 1.2, 3.2 with 3.9).
- Targeted tests only: `-k` on the tests that exercise the change, one run at a time. Then merge to main and push.
- Check in with the owner after each phase. After phases 1 and 2, walk the assign, automation, generic, wfedit and
  wfdelete lanes again on the new main, then the full panel at the end.
- Keep a hand-written process under test: add the panel's calibration-lab overlay (invented; kept outside the repo
  with the panel reports) as a test-only organization under `tests/packs/`. It has end states, a send-back, parallel
  work, `on_fail`, links and a real agent step.
- Docs change with the code that makes them true (phase 8 lists them to check off).

## Phase 1: workflow runs

### 1.1 A run that reaches an end ends for good

Seen in four lanes: a request reached Ordered, an incident Closed, a calibration Passed, and each began its workflow
again at the start state; start automations ran again and agents screened again. In settings, approving a type that
started naming a workflow moved a signed, locked inspection from Passed back to Scheduled.

Cause:
- `Engine._walked_again` (`nova/engine.py:1447`) checks only that the record moved during the run. Its docstring says
  "and is back where its workflow starts", but the code does not check that.
- `schema.starts_workflow` and `sealed` (`nova/schema.py:2533-2566`) stop only for `final` and closing states.
- `Hub._pick_up` (`nova/hub.py:6804`) starts every unwalked record at the start edge, whatever state it is in.

Resolution:
- `_walked_again` holds only when the record's state is one the workflow takes it up in: the state its start edge
  leads to, or a state with work of its own (1.2).
- A state with no edge out in the record's workflow is an end (D1): no pass starts there. The workflow check lists
  the end states; the type form shows them as final.
- `_pick_up` takes a record up where it is (`at_state`) when its state has work in the workflow. A record in an end
  state, or a locked state the workflow has no work in, is not started.

Tests: a hand-written workflow whose end state is not in `final` ends once; a type that starts naming a workflow does
not move a locked record; the document revise loop still goes round.

### 1.2 A send-back resumes in the state it was sent to

Seen: a requester answered the manager's question and the request should have gone back to Manager review; a new run
started at Being screened. In the calibration lab, the person picked in the send-back dialog was dropped and the
work went to the role's queue.

Cause: `_pass_enters_at` (`nova/engine.py:1429`) gives a state only after an `on_fail`.

Resolution: any pass whose record ends in a state with work of its own enters there, as `docs/workflows.md:200`
says. The person picked in the move dialog holds that work in the new run.

Tests: an edge back to an earlier status resumes there with the picked person holding the work.

### 1.3 A state's work moves the record only when all of it is done

Seen: finishing the investigation moved an incident into review while a witness statement was still open; finishing
one of two parallel reviews closed it with the other open.

Cause: `nova/states.py:449-452` gives every task of a state with one edge out that edge's move (`state`, `on_edge`).

Resolution: only a state's only task carries the move. When a state has several tasks or child items, the edge's own
move step waits for all of them, as an automated state's route does. Each task's button then says "Done…", not the
edge's label, which also fixes a witness statement reading "Send for review…" (`states.py:453-454`).
`docs/workflows.md:673` already describes this.

Tests: two parallel tasks in one state, the first finished leaves the record where it is; the same for `for_each`
children.

### 1.4 Records finish on their own workflow version

Seen:
- After a workflow edit, a vendor record stuck with "does not move from checking to approved"; renaming a state id
  did the same.
- Retiring a type's own workflow stranded records mid-decision and gave new records no moves.
- A calibration stuck on a broken version kept rerunning that version after the fix was approved.

Cause:
- The type's moves come from the active version only (`nova/catalog.py:302` `_own_workflow`, `:365`
  `_with_workflow_moves`), and a run's move is checked against them (`nova/moves.py`, around 298).
- `_retirable` and `_followed_by` (`catalog.py:1891`, `:1938`) count only `records.workflow`, which is empty when a
  type names its workflow directly.

Resolution:
- A run's moves are checked against the edges of its own version. The record page of a record in a run shows that
  version's strip and moves.
- Retiring a workflow is refused while a type names it ("change the type first", with a link) or runs are open on it.
- A policy owner can move a stuck run to the version in force (D10), matched by state id; states that no longer exist
  are named in the refusal.

Tests: a run started on v1 finishes after v2 is approved; retiring a type's own workflow is refused; a stuck run
moves to v2.

### 1.5 Actions take a record named either way

Seen: `record.update` with `"ref": "{{record.owned_by}}"` crashed with a Python error after the certificate had been
issued.

Cause: `act_record_update` (`nova/engine.py:239-244`) treats the ref as text; a reference field holds
`{"reference": ...}`. `record.create` accepts both.

Resolution: one helper reads a record from text or a reference value, used by every action parameter that names a
record. The failure shows in words.

### 1.6 A failed automation stops the edge (D2)

Seen: creating the purchase order failed and `on_fail` routed the request correctly, but the requester was still told
"approved and ordered".

Cause: an edge's later automations run unless each says it waits on the earlier one (documented at
`docs/workflows.md:191-193`).

Resolution: later automations on an edge wait on the earlier ones by default. The editor's "Also waits for" shows
them ticked. An automation that should run anyway says so.

## Phase 2: work on the record page

### 2.1 The person a task is given to finishes it on the record page

Seen: Chloe held the investigation. The record page's dialog asked for the reviewers but not the required Findings,
then refused "Findings is required". The task's own page had Findings but not the picks.

Cause: `nova/web/record_work.py` (around 621) sends the holder to the move screen, which renders only the move's
questions (`records_pages.py` around 3726, built in `moves.py` around 385). `record_work.py` changed after the panel:
check this first.

Resolution: the dialog for a holder's task has the task's own fields and the picks for the next work; one submit
answers and moves. The task's own page gets the picks too.

### 2.2 Child items show on the record page

- The record page lists each child item, who holds it and its state; the holder gets its button there.
- History names the people who hold child work, not "the role, no one has taken it" (`nova/journey.py:736-749`).
- "Waiting on 2 of 4" counts only what is still open (`engine.py` around 3442).

### 2.3 Who picks the next people (D3)

When a state has several pieces of work, the holder of its first task picks the people for the next state's work.

### 2.4 Work in the queue goes to a named person

- Whoever may reassign (the escalation role, a policy owner) can give queued work to a named person.
  `Engine.may_reassign` (`engine.py:4267`) needs a holder today, and the reassign dialog offers only "Anyone who can"
  (`server.py` around 2541).
- Switching off a person asks who takes each piece of their work; back to the queue is one of the choices.

### 2.5 History and notices for assigned work

- History shows reassignments, claims, releases, escalations and missed deadlines. `moves.py:621-622` leaves out
  `item.taken_over`, `claimed`, `released` and `escalated`.
- The person given work gets a notice and follows the record (`nova/following.py`).
- A switch-off reads as a switch-off, not "Daniel gave the work back".

### 2.6 Escalated work goes to the right person

- Escalated work honours the step's `not_by`. It went to the claimant, who then checked his own claim
  (`Engine._to_people`, `engine.py:4410`).
- An agent that escalates keeps its draft for whoever takes over; today only its one-line reason passes on
  (`nova/agents/runner.py` around 520).
- Refusals name people, not ids ("…holds document-controller: chloe does not", `engine.py` around 2907).

### 2.7 Signed decisions are for people (D6)

A gate is never offered to an agent, and a task only when its step allows agents. Today an agent holding the role at
low risk is offered a purchase approval.

## Phase 3: setting up in the browser

### 3.1 Data classes and roles under Settings (D8)

Seen in seven lanes. Cause: data classes and roles are inserted from packs only (`nova/hub.py:618`, `:667`,
`:2725-2730`; listed at `nova/catalog.py:760`).

Resolution:
- Settings → Data classes and Settings → Roles, proposed and approved like types, with their grants.
- The type form's data class picker lists them.
- A role marked "people only" is enforced; today it is advice, and an agent was given a people-only role.

### 3.2 The diagram editor works for any type

- "About" lists every type the person may define workflows for. Today it lists only the main subject
  (`server.py:160-161`, `:3426`, `:5930`; `assets.py:3042`).
- A workflow imported as text keeps its type when the diagram is touched; today it shows "nothing in particular" and
  the type would be lost.
- The new-workflow and new-block starters are valid JSON (`server.py:5931`, `:5858`, `:4584`). The workflow starter
  opens with 5 problems today.

### 3.3 Retiring workflows and blocks

The backend is ready (`catalog.retire`, `approve_retirement`, `withdraw_retirement`). Add workflows and blocks to
`KINDS` (`nova/web/definitions_pages.py:21`), with the refusals from 1.4. Then:
- A pending retirement shows on the workflow's page and in the second owner's Your work.
- Record pages say when their workflow was retired.
- `/track` names the workflow.
- A module's own workflow is left out through the overlay's `leave_out`, not retired as if it were the organization's.
- `docs/overlays.md` says how an overlay drops one of its own workflows.

### 3.4 Agents get every skill the organization runs

- The agent page, the workflow editor and the step details list `hub.skills_now()` and approved prompt blocks, by
  title. Today they list pack skills only: `server.py:5268`, `:3422`; `flow_details.py:552`.
- Saving a profile keeps skills the form did not list. Today changing only the model removed a browser-made skill;
  lowering the risk did it with no review.
- An agent may not propose a change to a skill on its own profile (`catalog.py:1678` checks only that it is active).
- The sponsor is not shown "Approve and sign" for a proposal they cannot approve (it ends in 403).

### 3.5 The type form says what a process needs

- End states (D1), locked states, tables, decimal places, unique, defaults (choices too), identifiers and checks.
  Today these need "Edit as JSON".
- The "Kind of" picker shows labels, and a type page's heading is its label, not its id.
- The "Edit as JSON" button posts `json`, not `toml` (`definitions_pages.py:792`, `:973`).
- A missing `choices` gives one clear problem, not a cascade of "there is no field 'status'".

### 3.6 Organization settings in the browser

- An overlay declares its own settings with a schema (openteams: `organization.sbir`), and Settings shows and proposes
  them. `ORGANIZATION_EDITABLE` (`hub.py:2837`) becomes the core keys plus the declared ones.
- Hosted model listings, internet access, file reading per agent and jurisdiction get the same treatment.
- `NOVA_ALLOW_EXTERNAL_MODELS` stays a server guard, and pages say what it means in words, not its name.

### 3.7 Checks catch mistakes before approval

The checks refuse:
- a condition that names a field the type does not have;
- a `record.update` of a field not on the type;
- unknown keys and duplicate output names in a skill (`pack.py:318` `parse_skill`);
- a state id the type does not hold.

They warn on a workflow approved for a type that does not name it; today its first move gets stuck at run time.

### 3.8 Pending changes are visible and do not overwrite each other

- A second structure change builds on the pending one, or waits for it. Today it is built from the version in force
  and silently drops the first (`structure_pages.py:288`).
- Proposed type, view, skill and workflow changes reach the approver's Your work.

### 3.9 Words, not internals

One lane of small edits:
- No TOML syntax in messages: `[[models.hosted]]` (`server.py:5106`), `[internet] agents` (`web_access.py`), and
  `schema.py:1004-1006`.
- No module paths ("nova/web_access.py plain_role_problems" on `/team`).
- No "runs None" or "Agents holding None" (`hub.py:9240-9245`).
- Role names, not ids, on approval pages and signature refusals.
- No Python class names in failures (`sandbox.py:195`, `:213`).
- No raw choice and state ids in the view condition picker.
- The `/team/new` id pattern is valid in the browser (`server.py:4871`).
- "they write", not "they writes".

### 3.10 Duplicates for any type

`"match": true` works on a type with no base. `Catalog.duplicates` (`catalog.py:703-711`) returns nothing unless the
type has one, so duplicate agencies went unnoticed.

## Phase 4: controls

### 4.1 Document control keeps its separation of duties

- The approve gate in `modules/dms/workflows/dms-document.json:99` also excludes whoever revised or
  sent the document. `record.editors` counts only people who changed fields, and revise and send change none
  (`hub.py:5261-5300`).
- The supersede decision excludes whoever proposed it.
- A return needs a reason (`say_why`), and stays unsigned, as decided on 2026-12-10.
- The keeper defaults to the author, so an author can discard her own never-released draft, or is told why not.
- 2026-12-11, owner: the keeper may approve a revision someone else wrote. Only whoever wrote, revised or sent this
  revision is barred.

### 4.2 Removing a module (D4)

A second policy owner approves the removal (`Hub.uninstall_module`, `hub.py:2631`, needs one today). People keep
their roles: `retire_undefined_role_assignments` (`hub.py:3062`) took a role from Priya, and reinstalling did not give
it back. The refusal for running work names the work.

### 4.3 Private spaces are private (D5)

`overlays/openteams/types/DocumentSpace.json:29` lets the four SBIR roles read every private space. The override
moves onto the SBIR documents space, so a Quality space private to two people stays private.

### 4.4 Sending less outside applies at once

Moving an agent from a hosted model back to the local default needs no second approval (`profile_reduction`,
`hub.py:4332`).

## Phase 5: records, links and modules

### 5.1 The link picker offers what the person may read

`_link_choices` (`nova/web/records_pages.py:3612`) offers a record under an owner only records already linked to the
same owner, a clinic rule ("a referral's results are its patient's"). It should offer every readable record of the
target types, with a search box; a link narrows to the same owner only when it says `"same_owner": true`.

Also:
- The empty picker names the owner type ("instrument"), not "person" (`hub.py:3375`).
- The address input's `pattern` is valid under the `v` flag.

### 5.2 Links read both ways (D9)

- A link definition has words for the other side ("back"), set in the structure form.
- The target's Linked tab and "Linked here" use those words and include types with `part_of`
  (`records_pages.py:2500`). Today a reference instrument shows "Calibration jobs 0".
- A link row shows the target's state; a link may refuse targets in given states.
- Unlink is offered from either side, with a confirm.
- `via` in views reads links made by hand (`views_query.py:415`).
- "This record points at" lists the record's own hand links.
- A link to Document says "Link a controlled document", not "Link a record".

### 5.3 Change kind keeps the links (D7)

`Hub.change_kind` (`hub.py:965`) swaps refs only inside record data; hand links are in `links`, so links to the
record dangle and its own are deleted. Repoint both. The old key opens the record and the dialog names the new one.

### 5.4 A removed module's records stay readable

`record_type` returns None for a retired type (`catalog.py:265`), and the record page raises "there is no record type"
(`records_pages.py:2947`). Its own docstring says such records "can be read, not written". Resolve a retired type to
its last version for reading, so the record page, its key and search work. Writes are refused in words.

### 5.5 Titles say references and people in words

`said()` (`catalog.py:103-110`) turns only choices into words, so "Calibrate {instrument}" reads "Calibrate
Instrument/d6bcb7704305". References are shown by their title, members by their name.

### 5.6 Adding from a record others point at

Back sections (`records_pages.py:2472`) offer "+ New <type>" with the reference filled in. An ended or locked owner
does not offer "Add calibration job".

### 5.7 dms for any kind of document

- `summarize` uses `is_a(rtype, "Document")` (`modules/dms/pack.py:19`), so a new kind shows its document number.
- `check_never_released` reads the record's own type (`pack.py:452`).
- Folders and templates create the source's own type, not always "Document" (`lib/folders.py:296`, `:311`;
  `lib/templates.py:337`, `:344`, `:426`).
- "Kept in" follows from the folder (`pack.py:429` checks they agree today); folder and space pages list what they
  hold, as `docs/dms.md` says.
- "New document" offers Word files, and the help says Word files edit in the browser, which they do.

### 5.8 The module pages tell the truth

- The install page shows what this install does, not the module's whole changelog ("Its code is changed" on a first
  install, "Upgrade to version 14" when 14 is installed).
- It says which of the module's roles no one holds and offers to give them.
- A module's page explains what it needs installed first.
- The reinstall page says what arrives active and what waits for approval.
- The list shows a finished review and who installed a module.
- The home page and the module's record pages say when a module stops running (`docs/overlays.md:2182`).
- A definition retired in the browser stays retired: `module plan` does not propose it again unless the module
  changed it.
- The project form counts the lead as a member, and a project's Tasks tab has "Add a task".

### 5.9 Workflows can notify people in the app

Add a core action that gives members or a role a notice, written as the workflow, not as a person (`CORE_ACTIONS`,
`engine.py:578`; authors at `engine.py:344-358`). Today `message.send` to a member waits for a connector, and the
only workaround is a comment that @mentions them as a person.

### 5.10 Prompt blocks read the record

Prompt block parameters accept `{{record.x}}` (`web_access.py:736-766`). Until then, `docs/workflows.md` documents
`context.set`.

### 5.11 Views

- A choice sorts in its own order, not alphabetically.
- Headings use field labels (`views.py:432`).
- A condition on a reference matches a key or title, not only the internal address.
- A board card's heading is the record's title, and the empty lane reads "Not set".

### 5.12 Decimals keep their places

A scale-3 value reads "0.040" (`decimals.py:87-96`), as `docs/overlays.md:1241` says.

## Phase 6: leftovers and hardcoding

### 6.1 Land the accounting and clinic removal

Under way elsewhere: do not start it from this plan. The UI review panel session is landing it on branch
`drop-clinic` (from main `1c384e18`). It merges all five 2026-12-09 lane branches, moves the remaining tests and
deletes the modules and overlays, and that session merges it to main itself. Its own plan is
`docs/plans/ui-review-fixes.md`. It covers all of the list below, and the inventory part categories in 6.4; not 6.2, 6.3 or the rest of
6.4. Once it is on main, check the list below against it and close what it covered.

The owner decided this on 2026-12-09, but it had not reached main when the panel ran. The work covers:
- `modules/accounting`, `modules/clinic`, `overlays/harbourview` and `overlays/tidewater`, with their tests and docs.
- The deploy defaults: `deploy/helm/nova/values.yaml:9`, `deploy/nebari/nova.nebari-config.yaml:27` and
  `deploy/docker-compose.yml:3` move to openteams.
- The CLI help (`nova/cli.py:3`, `:10-23`).
- Medplum (`nova/records.py:380-497`) and the portal's 911 screen (`nova/portal.py:116`, `:120`).
- `docs/customizing.md:24`, `:46-47` and `docs/overlays.md:19`.

### 6.2 Subject leaves the core

Continue the approved plan (2026-12-07, phases 2-5); phase 2 is under way in the main checkout on `subject-phase-2`,
so coordinate, don't duplicate. It covers:
- Subject itself.
- The `red_flag` and `say_now` output keys and the clinical text in `nova/web/calendar_pages.py:438-440`, `:508-523`.
- Booking defaults in core (`engine.py:589-716`), which move to the portal module.
- Break-glass naming a privacy officer (`nova/restrictions.py:46-50`, `:406`); the reviewing role comes from the pack.

### 6.3 Small hardcodings in core

- `nova/sources.py:57` counts a source as retired by six English state names. Use the lifecycle's tone only.
- `nova/agents/runner.py:56` (`SOURCES_SYSTEM`) says "the organization's own controlled documents". Name the source
  types.
- `nova/models.py:1222` and `runner.py:417` fall back to `standin` when a profile names no model. Use Nova's default.
- The stand-in's "No agent can do this step" (`models.py:746`) says it is a stand-in.
- Field names taken as roles: `title` (`records_pages.py:3353`), `keeper` (`owners.py:238`) and `owner`
  (`defaults.py:76`). Read them through the base.
- Empty the `[[known]]` table in `tests/core_vocabulary.toml` as 6.1 and 6.2 land.

### 6.4 Domain words in generic modules

- inventory: `types/Location.json:54`, `module.json:6`, `pack.py:11`, `:26`, `:1783`. The part categories
  `clinical-supply`, `vaccine` and `medication` (`types/Part.json:43-45`) go with `drop-clinic` (6.1).
- plm: `pack.py:191`.
- crm: `module.json:7`, `:68-71`; `pack.py:443`, `:561`.
- dms: the help example `pack.py:570`.

## Phase 7: SBIR, as decided on 2026-12-10

### 7.1 Every package field is required

The package's approval and the proposal's submit edge are refused while any document still holds template guidance or
`{REQUIRES INPUT}`. Today approval only warns (`modules/dms/pack.py:291-316`), and the submit edge has no guard
(`overlays/openteams/workflows/openteams-sbir-proposal.json:585-612`). A proposal was submitted with 14 of 15
documents still holding guidance.

### 7.2 Unknowns are marked `{REQUIRES INPUT}` in red

The drafting skill and the outline write `{REQUIRES INPUT}` as a red run in the Word file, not "[to be confirmed]"
(`overlays/openteams/skills/openteams-sbir-application.json:30`, `scripts/sbir_drafts.py:126-129`). The check in 7.1
finds them.

### 7.3 Per-month folders

Each month gets Topics, Proposals and Submissions folders. Today everything goes into one flat "Proposals" folder
(`scripts/sbir_assign.py:50`, `sbir_demo.py:34-35`). `docs/openteams-sbir.md` changes with it.

### 7.4 The submission path

- The package's fields are filled from the proposal, as template TPL-1 says.
- Submitting asks for the portal confirmation (`openteams-sbir-proposal.json:243` covers only send-back and
  withdraw).
- A proposal is marked Submitted only after its package is approved.
- The package review goes to a document controller picked in the submit dialog.
- The batch's "View workflow" shows the batch's own stages, not the document lifecycle.

### 7.5 SBIR settings and agencies

- The default lead and space (`scripts/sbir_config.py:13-14`) and the folder names come from the settings in 3.6.
- Agency records drive collection. Today `organization.sbir.agencies` does (`sbir_collect.py:226`, `:235`,
  `:102`; `sbir_source.py:169`).
- An agency can be retired.
- The stand-in honours the chosen agencies (`sbir_collect.py:272`).
- The lead sees the hosted-model refusal in words, not `NOVA_ALLOW_EXTERNAL_MODELS`.

## Phase 8: docs

Each change lands with the code that makes it true:
- `docs/customizing.md` §1 ("nothing needs a file"): true after phase 3. Until then it lists what still needs a file.
  §3 shows adding an agent in the browser.
- `docs/workflows.md`:
  - `:673` (an early finish sets nothing going, after 1.3);
  - `:200` (a send-back resumes, after 1.2);
  - `:1637` (runs finish on their own version, after 1.4);
  - end states (1.1);
  - a failed automation (1.6);
  - `context.set` (5.10);
  - reassigning, "Anyone who can", taking over and switch-off (2.4).
- `docs/overlays.md`:
  - `via` and the links index (5.2);
  - decimals (5.12);
  - the two "1." items around 505-512;
  - the hosted listing text that contradicts the second-owner path;
  - a module that stops running (5.8).
- `docs/dms.md`: folder pages (5.7), Word files edit in the browser.
- `nova/views.py:71-165` docstrings: JSON, not TOML.
- The dialogs: "Change kind" (5.3) and module Remove's "Records stay" (5.4).

## Phase 9: polish

Smaller findings, in one or two lanes once the phases above are in:
- The Collabora welcome dialog covers every read-only preview.
- The batch's topics table runs past the right edge.
- Required comment fields have no asterisk.
- The sidebar is flat (about 60 entries, "Requirements" twice).
- Grants show as raw tuples.
- A record is offered as a link to itself.
- A package shows FROZEN in the tree but WITHDRAWN on its page.
- A superseded document still shows "Review by", and revision 1 keeps "What changed: First issue".
- The Signatures tab's "Covers" leaves out a return and resend.
- Imports say "a instrument".
- "Lab A" shows as "Lab a" (`server.py:4040`).
- A refused form reopens on the Details tab with no field marked.
- History on a type with no lifecycle says "Before its first stage".

## Progress

One row per item, filled in as each one landed on `plans-int`.

| Item | State | Commit on main | Notes |
|---|---|---|---|
| 1.1 | done | 1be0cfe6 | A state with no edge out is an end by itself (D1); no pass starts there, and a locked state the workflow has no work in is left alone; the check lists the end states |
| 1.2 | done | 1be0cfe6 | Any pass that ends in a state with work resumes there, and the person picked in the move dialog holds that work |
| 1.3 | done | 433c936e, 407c171b | The edge's own move waits for all of a state's work; each task's button says Done; a lone task still carries the move |
| 1.4 | done | fe248ca4, f5b6ef53 | A run's moves, strip and page are those of the version it began on; a workflow is not retired while a type names it or runs are open; a policy owner moves a run to the version in force by state id, with a reason (D10) |
| 1.5 | done | 8ded9500 | One reader (`schema.ref_text`, `record_named`) takes a record named as text or as a reference value, for every action that names a record; a bad name fails the step in words |
| 1.6 | done | 8ded9500 | An edge automation waits for every earlier one unless it says `run_anyway` (D2); History says what ran stays done and the record did not move |
| 2.1 | done | a1d0cf23 | The dialog of a step a move does asks the step's own fields beside the picks; one submit answers and moves |
| 2.2 | done | 433c936e, 407c171b | The record page lists each piece of work done side by side, who holds it and its button; History names the people; "Waiting on n of m" counts only open work |
| 2.3 | done | 433c936e | Where a state holds several pieces of work, the holder of the first task picks the people for the next work (D3) |
| 2.4 | done | a1d0cf23, e0337759 | Whoever may reassign can give queued work to a named person; switching a person off asks who takes each piece, or the queue; the pick needs the right to reassign |
| 2.5 | done | a1d0cf23, e0337759 | History and the record timeline tell claims, releases, reassignments, escalations, passing up and missed deadlines; a person given work gets a notice and follows the record; a switch-off reads as one |
| 2.6 | done | bccc5f3c, 93cf9378, a6a173f1, 652e42ab | Escalated work respects `not_by`, an escalating agent's draft stays for whoever takes over, refusals name people and the role, and the policy owners are told when no one may take it; re-walk 4: work an agent gives up goes to the person the step's `assign_to` names when they hold its role (the proposal's SME, the batch's lead), its draft reads as text and the deciding steps no longer say no person checked a draft a person wrote |
| 2.7 | done | bccc5f3c, 93cf9378 | A gate is never offered to an agent and a task only when its step allows agents (D6); the agent decision paths and their tests are removed |
| 3.1 | done | 08f3feb3, 447ee4e5 | Data classes and roles are proposed and approved under Settings (D8); the type form lists them; a people-only role is refused to agents and services |
| 3.2 | done | 6e067fd1 | The About list offers every type the person may read and keeps a workflow's own; the new workflow and block starters open with no problems |
| 3.3 | done | fe248ca4 | Workflows and blocks have a Retire section; a pending retirement shows on the page and in Your work; the record page and track name the retired workflow; a module's own workflow is left out through `leave_out` |
| 3.4 | done | bccc5f3c, 93cf9378 | The agent page, workflow editor and step details list every skill and approved prompt block by title; saving a profile keeps skills the form did not list; an agent may not propose a change to a skill on its own profile; the sponsor is not offered Approve and sign |
| 3.5 | done | b87c4794 | The type form shows end states, decimal places, units, identifiers, defaults, tables, unique keys and checks; types are named by label; Edit as JSON posts `json`; a choice with no choices is one problem |
| 3.6 | done | 08f3feb3, a9514399 | An overlay's own settings (core 1.26), hosted models, internet addresses, file reading and the law are proposed and approved under Settings; pages say what the server's switch means in words |
| 3.7 | done | 3c17ae74 | Checks refuse a condition, a move or a `record.update` that names a field or state the type lacks, and a skill with unknown keys; an approver is warned of a workflow the type does not name |
| 3.8 | done | 3c17ae74, ec68d403 | A change built on a waiting proposal records which one (`based_on`) and closes it; pending changes reach the approver's Your work |
| 3.9 | done | a900a6a4 | No TOML syntax, module paths, "None", class names or raw ids in messages; the `/team/new` pattern is valid; role names on approval pages |
| 3.10 | done | 19fe28b6 | A type with no base finds duplicates by its match fields |
| 4.1 | done | 3d717fa3, 2e2084ec, 55c52556 | The approval excludes whoever wrote, revised or sent the document (the keeper may approve a revision someone else wrote, owner 2026-12-11); the supersede decision excludes its proposer; a return needs a reason and stays unsigned; the keeper starts as the maker; chains of passes for `not_by` stop where a pass put the record in use |
| 4.2 | done | 77918f1c | Removing a module needs a second policy owner (D4); people keep a removed module's roles; the refusal for running work names it |
| 4.3 | done | 77918f1c, 447ee4e5 | A scope record may list the roles that reach it alone (`members.roles`); the SBIR documents space lists the four SBIR roles (D5), so another private space stays private; upgrade fills the roles in only when none are listed |
| 4.4 | done | 08f3feb3 | Moving an agent from a hosted model back to one on the premises needs no second approval |
| 5.1 | done | b37b9dc7, f0e4cb72 | The picker lists every readable record of the link's types with a search box and narrows to the same owner only when the link says `same_owner`; the empty picker names the owner type |
| 5.2 | done | b37b9dc7 | Back words, the other record's state and `refuse_states`, Unlink from either side with a confirm, `via` and `for_each` read hand links, "Link a controlled document" (D9) |
| 5.3 | done | 38fd1237 | Links made by hand, to and from the record, follow it to its new ref; the old key still opens it and the dialog says both (D7) |
| 5.4 | done | 77918f1c | A removed module's record opens by its type's last version and says it was removed; writes are refused in words |
| 5.5 | done | 19fe28b6 | A title names a reference by its record's title and a member by name |
| 5.6 | done | b37b9dc7 | Back and part sections offer "+ New" with the reference filled in, never on an ended or locked owner |
| 5.7 | done | 40c7003f | A kind of document shows its number and is checked by its own history; folders, templates and filled documents are made as the source's own kind; folders, spaces, templates and packages list what they hold; New document offers a blank Word file |
| 5.8 | done | 77918f1c | The module pages say what an install does and needs, which roles no one holds, who installed and reviewed it, and when a module stopped; a definition retired in the browser stays retired. The project form and Tasks tab went with project management |
| 5.9 | done | 5edd5b96 | `notice.send` tells members or a role in the app, worded as the workflow; later it tells only people in reach |
| 5.10 | done | 5edd5b96 | A prompt block's parameters read `{{record.x}}` as the member doing the work may see it |
| 5.11 | done | 5edd5b96 | A choice sorts in its own order, headings use field labels, a reference matches a key or title, board cards are headed by the title and an empty lane reads Not set |
| 5.12 | done | 19fe28b6 | A decimal reads with its places (0.040) |
| 6.1 | done | cb418b79 | Accounting, clinic, harbourview and tidewater, Medplum and the portal's 911 screen are gone, with their tests and docs; deploy defaults and CLI help use openteams; then inventory, plm, qms, crm, project management and the github connector went too, so only dms stays |
| 6.2 | not done |  | Not found on plans-int: Subject is still a core base, `red_flag` and `say_now` are still in `calendar_pages.py`, booking defaults are still in `engine.py` and break-glass still names a privacy officer. Only the portal's red-flag screen went (6.1) |
| 6.3 | done | 19fe28b6, 890392b7 | A source is retired by its lifecycle, not by English state names; the sources prompt names the source types; the default model replaces the stand-in, which says it is one; field roles are read through the base; the `[[known]]` list is empty |
| 6.4 | done | cb418b79, 19fe28b6 | The inventory, plm and crm modules went with the module removal; the dms help example is neutral |
| 7.1 | done | e70039cf, 8ddd14eb, 3f121e8f | A package made with every field required is not sent for review, approved or released while a field is empty, shows guidance or holds `{REQUIRES INPUT}`; "Submit it to the agency" is refused before signing while one is left (already on main when the lanes began); re-walk 4: the refusal is one sentence and a list, every sender of a package is warned what is left (`dms-package-left`) |
| 7.2 | done | e70039cf, 8ddd14eb | What the analyst agent cannot answer is written as `{REQUIRES INPUT}` in red (Word) or a red font (Excel); a later fill takes the red off |
| 7.3 | done | e70039cf | Each month gets Topics, Proposals and Submissions folders, found by reference (`sbir_months`), never by name |
| 7.4 | done | e0ad0e91, 3d6658b8, e70039cf | Package fields are filled from the proposal; submitting asks for the portal confirmation and a document controller by name; Submitted only once the package is released; the batch page shows its own stages first |
| 7.5 | done | e0ad0e91, a9514399 | Agency records drive collection and an agency can be retired; the space and folder names come from the SBIR settings; the hosted-model refusal is in words |
| 8 | done | 1d9475bd | The docs say what the code does: what still needs a file, agents added in the browser, reassigning, `context.set`, hosted listings under Settings, a module that stops running, Word files in the browser, JSON view docstrings |
| 9 | partly | 5fc9564c, 91d7d093, 6b7195e9 | Done: Collabora welcome dialog, required-field asterisk, sidebar grouping, grants in sentences, no link to itself, signature "Covers", "Lab A", marked fields on a refused form, History for a type with no lifecycle. Not found on plans-int: a fix for the batch's topics table running past the right edge |
