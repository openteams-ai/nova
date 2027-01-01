# The SBIR work as an organization's own: the map (#770, phase 5). Removed when done.

Goal: an organization with document control and **not** this module has the same record types, workflows, views, skills,
settings, schemes and agents, behaving the same. The measure: `tests/test_sbir*.py` pass there.

One source: each piece of code becomes a file in `modules/sbir` that the module itself uses; the organization puts the same
file in as its own (`sbir.<x>` becomes `own.<x>`).

Harness: `tests/builders/sbir_own.py` puts the files through the doors. `pytest -p tests.builders.sbir_own_on` (or
`NOVA_SBIR_OWN=1`) runs the module's tests on that organization. `tests/test_sbir_own.py` holds what is taken and refused.

Today: with the module, `tests/test_sbir*.py` 832 pass. On the own organization 244 pass, 549 fail, 39 error; 355 of the
failures' lines are the month's batch refusing to start (its workflow is not in: its start check and providers are code).
In some of those runs the refusal says the module's start check is not running, where a direct start says there is no such
workflow; not looked into.

To check once the providers exist: `sbir-submission` was also refused with "no group may take" on its one-person steps.

## The way it goes: once, and whole (2027-01-01)

The module is not moved action by action: each piece would be an upgrade that touches work under way, for about one per cent of
its Python. It switches once, when the two workflows written as an organization's own, the month (`own/sbir-batch.json`) and the
submission, pass the module's tests (`-p tests.builders.sbir_own_on`).

1. A new version of the module ships the new workflows with their actions in two files (`actions/<name>.json` and `.py`, the files of
   `own/` moved there) and its Python as it is. **Runs under way finish on the workflow version they began with, and on its Python.**
2. The version after that drops the Python, when no run needs it. An organization with a submission under way is not upgraded without
   its owner.

It waits for: the two workflows passing the module's tests; the owner's answer on what the approval compares (below).

### What work under way needs

- **The old names keep their Python.** A run of the old workflow has no pin for an action that was Python: were `sbir.<x>` to become a
  file action, that run would take the new file at once, run as whoever set the step going rather than with the module's reach, with
  the old step's parameters and no `reads`/`writes`. So a new two-file action gets a **new id** wherever the old one's Python is still
  there (an id is written once: `actions/` and `ACTIONS` may not both have it), and the new workflows name the new ids.
- **Skills keep their guard.** A run pins its skill versions, and an old version names no `check:`: a guard taken out of `GUARDS` leaves
  that run's answers unchecked. The guard goes with the Python, in the second version.
- Providers, their `PROVIDER_GIVES`, `UNREAD` lines, panels, pages, the clock and `OUTSIDE` stay for the same runs, and go then.
- An organization's own workflows that name `sbir.<x>` go on working while the Python is there; before the second version they name the
  new id, or the upgrade says which of them would stop.
- An organization's own version of `sbir.<x>` (#769) was made of the module's declared parameters and outputs. It goes on standing in for
  `sbir.<x>`; it does not stand in for the new id, and the upgrade's review says so.
- An organization that approved `own/facts-agent` keeps it: the module's and its own then both hold, each narrowing.

### What the approval compares (the owner's question)

A module's action is approved with its module, and `check_definition` asks of it the comparison of who may open what is read and what is
written (`actions.class_flows`), as of any action. One refused action fails the whole install or upgrade. On the module's own access lines
it refuses `own/collect`, `own/load-export` and `own/accept-batch` ("Who may read the agencies and solicitation profiles", below). Nothing
here plans to loosen it.

### What differs

- **The workflows' shape**, which is why work under way keeps the old ones: a write of an agent's words is a step that works the words out
  with `dms.write-words`, `dms.write-table` or `dms.fill-document` writing them (`through`): write-draft, keep-review, write-research,
  write-summary, write-dossier, fill-document; close-fill is two actions with the fill between them; start-scoring, save-score,
  save-changes and leave-suggestions are document control's; a step before the research picks the topics (`own/research-topics`);
  write-profile and supersede-profile add `as: workflow` and a `record.update`; use-template and new-template are followed by
  `dms.use-template`.
- **Parameters**: a file action's must be declared as it takes them (`by` for a comment; `kept`, `weights`, ...), and an organization's
  version takes what it declares.
- **Settings**: the research areas are a setting (`organization.sbir.research_areas`) the module's form has to gain, or the research is skipped.
- **Each form's own differences** are listed where it is described: the Actions table and its notes, and "What the review and the research
  are shown", "The month's table and summary", "The round of changes", "What the fill and the deep research are shown", "The month's
  workflow".

### What would be noticed

- open-batch: the templates space is made by hand (SBIR Templates, limited to the lead, manager, SME and analyst groups), as the space SBIR is (every SBIR group).
- open-batch: an empty lead group is said before the month's batches are looked for, so that Nova may tell the words. In the one case of a month that has its batch and a lead group nobody is in, the clock's run now says the group is empty where the module says nothing was made.
- Records say again that nobody has read them after a person kept a draft; a release refuses a document nobody has read.
- Comments are the lead's or a person's, not Nova's, and some are in the document instead of on the submission; with no lead, none.
- Where nobody can do the research, pick-research waits for the lead instead of saying no search is set up.
- `own/tell` tells every lead and manager, not the one lead the settings name, and has no form for the agency's answer yet.
- A start no longer says that no agency is chosen; a refusal after a click opens the work again with the words.
- More than 59 new topics are refused in one accept; more than 200 records in a search refuse a step.
- The agents are shown less where they may not open what the module read for them: the solicitation profile, a batch, the facts workbook.
- The deep research has no addresses from earlier areas and no `again:` marks; a check reads a form's lines, not the template's definitions.
- The collection asks SBIR.gov's website for every open topic; the agencies followed are the module's (records, else the settings' list).

## Gaps of Nova (what "needs" means below)

| | Gap: what a person would try, what happens | What it takes | Who decides |
|---|---|---|---|
| G1 | An action writes a Word or Excel file, or a new version of one. It may write only csv, md, html or json text. | A call that makes a file from bytes, or document-writing calls (fill fields, put a table) | build |
| G2 | An action reads a file field as bytes (the export a person attached, a template). It gets the words only (`nova.text`), and `reads` refuses a file field. | The same call as G1, reading | build |
| G3 | An action reads the organization's settings (`organization.sbir`). It has only the `settings` written in its own definition. | Settings named in the definition (#770 lists this) | build |
| G4 | An agent's step is shown something worked out (`context: ["provider:..."]`), in sections and parts, marked as strangers' words. | **Built** (core 1.315): a step names an organization's own action, `context: ["action:own.<id>"]`, which says `outside` when its words are strangers' (`nova/context_actions.py`). It reads as whoever does the step; a task that says `as: workflow` with `tells_agent` gives an agent what the workflow reads, each type and field named. An earlier agent's answer, and what an automation made of it, is marked for a later agent's step. | built |
| G5 | An agent's answer is written before a person reads it (`"unread": true`). | **Built** for an organization's own action: only into a draft, and the record says so until a person has read it. An action's own `save` script is not built. | decided |
| G6 | An agent's answer is checked and refused with words (skill guards), against what it read and searched. | **Built** (core 1.299): a skill's `check: own.<id>`, an action that only answers `{"ok", "message"}` (`nova/gates.py`). | built |
| G7 | A workflow refuses a start and says why (`start_guard`, `start_note`). | **Built** (core 1.299): `trigger.start_check` and `trigger.start_note_check` name such an action. | built |
| G8 | A step after an agent's work runs an action, which got only what the **agent** may read. | **Built**: the step says `"as": "workflow"` and names with `tells_agent` what flows to where an agent may read. Where an agent's answer is passed to the action, it is given only the run's record, what that belongs to and what belongs to it. | decided |
| G9 | An action moves another record's state (supersede a profile). No action moves a record. | The workflow's `record.update`, for each of a list an action gave | build (no new power) |
| G10 | An action comments on another record, or tells a named person or group. It comments on its own record; a notice goes to whoever has it. | `writes` naming who is told | **owner** |
| G11 | Work on a clock every minute, going on by itself (collection). | Done: `goes_on` and `nova.later`, a form in `fetches`, `nova.group`, `limits_from` (contract 1.310) | built |
| G12 | A card or page worked out from a record's documents (fields still to fill by who answers, a workbook's named cells, pages counted by the office editor, signatures missing, the score). Views show rows, days left, who has the work and words by case (core 1.311); they read no file. | **Built** (core 1.328): an action that says `"gives": "list"`, shown by a list widget of a screen or a view as the person looking, with `nova.fields`, `nova.cells` and `nova.pages`. `sbir.still-open` and `sbir.open-documents` give the card's rows and the view's lists; they read the template's field definitions as they are now, not as at the revision the submission was made from. | built |
| G13 | A type refuses a change with a rule that compares with the record before (`check` with `code`). A check with `code` names module code only. | not needed for sbir-stays-released: final states, the workflow's moves and a required reason on the way out cover it | not needed |
| G14 | An organization declares an access scheme or a settings form in the browser. Only the overlay file can. | A page for both. The settings form is built (core 1.307, Setup > Settings pages); the access scheme is done with the permission specifications (#782, #785), not here | **owner** (schemes) |
| G15 | An action asks who holds a group, or which agents could take a step, or how much a model reads (`active_holders`, `agents_that_could`, `skill_of`). | Who holds a group: done (`nova.group`). Whether an agent could, and how many characters its model holds for that work: `nova.agent_for` (never who or which model). | built |
| G16 | An agent's reading step leads to a step inside the same state (`within`: Being checked, inside Being drafted). The module's install takes it; an organization's proposal of the same workflow was refused. | **Built**: a `within` state counts as the state it is inside, and is refused only where that changes the record's state (`web_access.work_problems`). | built |
| G17 | An action writes a file into a field that changes only through a workflow (a batch's `snapshot` and `research`). `set` takes no file, and `change` takes no `by: workflow` field. | A file in `set`, for a `by: workflow` file field of the action's own record | built |
| G18 | An action, and an answer's check, read the sections the agent kept while it worked (its scratchpad), and an action reads which documents it was shown. | **Built**: `{{<work>.kept}}` and `{{<work>.shown}}` for the unread action after it, and `kept` for its skill's check; recorded nowhere. | built |

## Definitions (no code of their own)

| What | Lines | In today? | Waits for |
|---|---|---|---|
| types Agency, SbirSolicitation, SbirTemplate, SolicitationPage | 465 | yes (SolicitationPage's workflow is named in a second change, once that is in; SbirSolicitation's states wait for its workflow) | |
| types SbirBatch, SbirPackage | 764 | partly: without `workflow`, `check`; `released` added to `lifecycle.abandoned` | their workflows; G13 |
| Space field `holds_templates` | 10 | yes | |
| workflows sbir-page-changed, sbir-solicitation-page | 200 | yes | |
| workflow sbir-solicitation | 156 | yes, with own/write-profile, supersede-profile, solicitation-text, check-profile | |
| workflow sbir-batch | 1101 | yes, as `own/sbir-batch.json` | |
| workflow sbir-submission | 1530 | no | G1 to G10, G15 |
| view sbir-batches | 50 | yes | |
| view sbir-month | 180 | yes, saved on its page | |
| view sbir-submissions | 83 | yes, saved on its page | a chat cannot set whom a view is for |
| view sbir-solicitations | 21 | yes, saved on its page | a chat cannot set whom a view is for |
| skills (8) | 512 | yes | their answers are checked only with G6 |
| scheme `sbir`, settings form `sbir` | module.json | by the overlay file | G14 |
| agents and their skills | overlay | yes, as a page does | |
| `internet.mcp` public-data, `starts_with` (groups' lists) | module.json | by the overlay file | |
| `replaces`, `requires_core` | module.json | a module's only | nothing |

## Actions (27). Lines: the function, then with all it calls.

| Action | Lines | Becomes | Needs |
|---|---|---|---|
| stop-collecting | 15/25 | **action (moved)** | works |
| open-batch | 31/188 | action | not moved: see the order below |
| load-export | 10/328 | action | written (`own/load-export`); the module does not run it yet |
| write-draft | 22/464 | `own/write-draft` through `dms.write-words` (built) | differs: the template has to sit in the batch's own space, or the draft is a plain document; with `known_in: snapshot` the agency's addresses stay, in past work too, where the module keeps only the agency's; without it those the agent didn't open are taken out; a document it was not shown stays as its key in words; a shorter note; no note for a person's own words; the history doesn't say why a template failed; the pages it opened are not kept, so keeping the review may take addresses out of the topics' rows |
| keep-review | 22/370 | `own/keep-review` with `dms.write-words` (written) | reads the draft as written from the batch's `draft_review` |
| pick-research | 19/62 | action + condition | G3, whether web reading is set up (G15), G10 |
| write-research | 39/300 | `own/write-research` through `dms.write-words` (built) | differs: the batch's `research` file keeps the words as Markdown (`keep_as`), where the module keeps them by topic: a submission's fill finds its topic's part under the topic's own heading, and is given the same; the batch says nobody has read it until a person signs or says so; a shorter note; no count of addresses taken out under each topic; where a person goes on and the agent had noted nothing, their own overview is written too, and the note names them beside the agent whose words the batch already holds; with nothing to write the step says it failed |
| write-table | 79/285 | `dms.write-table` (built) | works; G15 for the group's people is the action's own |
| read-assignees | 14/183 | `own/accept-batch` reads the table itself (no step of its own) | works |
| write-summary | 44/201 | `own/write-summary` with `dms.write-words` (written) | works |
| accept-batch | 66/309 | action | G1, G3; written, up to 59 new topics at once (item 3 below) |
| use-template | 64/228 | action + `dms.use-template` | G1, G2 |
| new-template | 62/209 | action + `dms.use-template` | G1; creates spaces |
| tell | 26/104 | action or `notice.send` steps | G10 |
| write-profile | 22/134 | action | G5, G8; sets table fields |
| supersede-profile | 17/17 | action + workflow `record.update` | G9, G10 |
| fill-document | 113/660 | action + `dms.fill-document` | G1, G5, G8, G15 |
| close-fill | 8/83 | action | reads the live comments of files |
| check-dossier | 15/60 | action | G3, G15 |
| write-dossier | 44/636 | `own/write-dossier` through `dms.write-words` into `dossier` (built) | differs, below |
| without-dossier | 8/16 | action | the history's own comment (`update_record(comment=)`) |
| pick-changes | 15/54 | `own/pick-changes` (built) | see the round of changes, below |
| save-changes | 53/414 | `dms.save-changes` (built): no own action | see the round of changes, below |
| start-scoring | 45/131 | `own/start-scoring` and `dms.start-score` (built) | differs: a solicitation profile that a limit holds is not used; something going wrong in it fails the step; weights over 100 are scaled into 100; the organization's own weights are the step's `weights`, not a setting; as `use-template`, it is proposed only where whoever may read a submission may read its profile |
| save-score | 27/340 | `dms.save-score` (built, dms 144): no own action | differs: no check of statements against company documents, and the documents are one provider read again at each visit |
| scoring-next | 11/53 | no own action | only old runs need it |
| leave-suggestions | 12/38 | `dms.leave-suggestions` (built): no own action | see the round of changes, below |

- `own/write-dossier` through `dms.write-words` (`into: dossier`; `tests/test_sbir_dossier_write_own.py`) saves the research under
  the module's headings, so the fill reads it as it reads the module's. It differs:
  - `dossier_note` is not set, so neither the submission's page nor the fill says beside the research who made it or what was not
    finished (the document says both);
  - an area in which every search failed is not named, and what a person wrote sending the work back is not read: which areas they
    asked for is seen from the sections the agent kept, and a name that is no area is not said;
  - an address or document the agent did not have is taken out as `dms.write-words` takes it (a document stays as its name in
    words, and no area says how many were taken out); an address that only the topic or the brief gave, and that the agent did not
    open, is taken out too;
  - the note under the title is document control's, the file is named after the title alone, and the submission says nobody has
    read it until a person signs or presses **I have read it**, where the module marks it as made from outside words;
  - a person finishing the agent's work has its notes written as the agent's, as the module has; where the agent noted nothing, the
    submission goes to "could not be saved", where the module goes on and says so; their Note is not on the submission.
- check-dossier and without-dossier are written as an organization's own (`own/`) and held to the module's tests
  (`tests/test_sbir_dossier_own.py`); the module does not run them yet. Whether an agent here can do the research is asked
  of Nova (`nova.agent_for`, yes or no). They differ: the research areas are read from a setting the organization's own SBIR
  settings form declares (`research_areas`; a form made in the web has only text for it, so it is written there as JSON); the
  line on the submission is a comment by its lead, and none is made where it has no lead.

- close-fill is written as two actions with document control's fill between them (`own/person-fields`, `dms.fill-document`,
  `own/close-fill`), held to the module's words (`tests/test_sbir_close_own.py`); the module does not run them yet. They
  differ: the count is a comment by the submission's lead (none where it has none), written once for the step
  and whoever set it going (`nova.kept`), where the module writes it once for the submission (an own action is not told what
  comments its record has). A document kept closer than its submission is left out, as the module leaves it: both actions
  ask for documents with `leaves_out`.

- fill-document is written as one action that changes nothing (`own/fill-document`) with document control's fill writing what it
  works out (`through`), held to the module's tests (`tests/test_sbir_fill_own*.py`); the module does not run it yet. What an
  agent was shown is asked of Nova (`nova.shown`: keys only). They differ:
  - what the module says in a comment on the submission (what could not be established, documents cited and not shown, rows and
    figures left out) is a comment in the document, and a note that cannot be placed in the file is not said anywhere;
  - a document cited by its number or title is no source: only keys are matched; the month's kept review is not among what was shown;
  - each draft written says nobody has read it, and a release refuses such a document until a person who may edit it says they have
    read it, before the review or while it has the documents locked;
  - what an agent was shown counts as what it may have written from: where fewer may read one of those documents than the draft,
    nothing of that answer is written;
  - a cell of a new row under a column whose heading signs or certifies is not left out (an own action is not told the headings).

With G5 and G8 built, and G1 to G3 and G6, what the table above still waits for on write-draft, write-research, write-profile,
save-changes and save-score is there. None has been moved or tried yet. To check when one is: an action that is passed an
agent's answer and asks for records outside the run's own tree is refused. fill-document also waits for G15.

## The other tables of pack.py

| Entry | Lines (with all it calls) | Becomes | Needs |
|---|---|---|---|
| providers sbir-batch, sbir-topic, sbir-kept-review, sbir-research-topics | 56 to 212 | `own/batch-topics`, `own/topic`, `own/kept-review`, `own/research-topics` (written; the guard sbir-review is `own/check-review`). See the end of this page | built |
| providers sbir-changes, -facts, -asks, -solicitation | 41 to 111 | actions that give context | G4, G2 (facts reads a workbook) |
| providers sbir-research-areas, -dossier, -dossier-notes | 74 to 452 | `own/research-areas`, `own/dossier-shown` (both dossier providers): written; see below | built |
| providers sbir-scoring-documents, -scoring-next, -left-to-score, -left-to-check, -before-approval | 5 to 205 | `dms-scoring` with `own/topic` and `own/scoring-solicitation`, `dms-left-to-score`, `dms-left-to-check`, and a `warn` that lists `dms-left-blank`, `dms-package-score`, `dms-figures-drawn` | see the round of changes, below |
| `AGENT_READS` sbir.bid-workbook | 16/47 | `own/facts-agent`, an action that stands for the file (`agent_reads`): written | built |
| `OUTSIDE` (11) | | in each provider action's definition | G4 |
| `UNREAD` (7) | | in each action's definition | G5 |
| guards sbir-review, -fill, -dossier | 440 to 733 | answer-check actions; simple rules as conditions | G6 |
| guards sbir-research, -improve, -reviewer, -solicitation | 29 to 180 | answer-check actions (`own/check-research` and `own/check-profile` built) | G6; `check-research` differs: it says a problem every time, not once; of addresses it reads only those with `https://` in the overview and gaps, and the write takes the rest out |
| guard sbir-template | 13/17 | `own/use-template` refuses the answer (written) | a gate cannot do it: it is given no answer and asks for no record |
| guards sbir.start, sbir.start-note | 14, 76 | `own/start-check` (the settings' most topics only) and `own/start-note`, which also says when the templates space is not made | built |
| gate sbir-stays-released (its `code` is sbir.final-once-released) | 20 | final states, the workflow's own moves, and a required field (the reason, or `say_why` where it is signed) on the way out that withdraws (tests/test_released_stays_released.py) | exists |
| panel sbir.still-open, page sbir.still-open | removed | **Done**: the card is the screen `sbir-package-beside`, the page the view `sbir-still-open`; both show `sbir.still-open` and `sbir.open-documents`. Its old address redirects |
| page sbir.month | views/sbir-month.json | **view (done)** | works |
| clock sbir.collect | collect.py `collect` | `own/collect`, work of the batch's waiting state (written) | exists |
| upgrades (6) | 68 | not needed by an organization's own | nothing |
| stand-ins (16) | about 500 | stay in the module or move to tests | the harness must give them to the own organization |

The gates the workflows name (`a-person`, `field-value`, `not-earlier`, `dms-agent-changes-settled`) are Nova's and document control's: they work.

## Order, in groups that touch different files

The order the parts were written in. How they reach the module is "The way it goes", above.

First, in `nova/`, one builder each, in this order: **G3** (settings), **G1+G2** (files), **G6+G7** (answer and start checks),
**G4** (context from an action). Ask the owner now for **G5** and **G8**; nothing that writes an agent's words can be
finished without them.

1. **Collection** (`collect.py`, `source.py`, `config.py`): open-batch, load-export, the tick. Waits G3, G2, G11 and 770-fetch.
   Where it stands:
   - open-batch is written as an action of an organization's own (`own/open-batch`) and held to the module's results
     (`tests/test_sbir_open_batch_own.py`). The module does not run it yet. A batch is made by `sbir-batch` alone, so it runs as that
     workflow's own version. It differs in this: a person makes two spaces by hand, SBIR (limited to every SBIR group; the space the work
     is in takes its limit) and SBIR Templates (limited to the four, without the researcher's and the reviewer's), and it makes no
     templates space. Which space SBIR is meant is settled when the action is approved. It finds a space by its name as written.
   - load-export is written as an organization's own (`own/load-export`) and the module's tests of loading run with it
     (`tests/test_sbir_load_export_own.py`); the module does not run it yet. The reading of a file is `source.py`'s and `build` written
     again, held together by a test. The step says no `refuses` (the action's definition does). It differs in this:
     - the agencies are the module's: the Agency records, else the settings' list, else every agency (the form has a field for the list);
     - a topic is left out as held by another batch only where whoever loads may see that batch, and two loads at the same moment can
       both keep one;
     - a CSV file is read by Nova (`nova.table`), which goes by its name: CSV in a file named `.json` is not read, and a quote left open
       is refused;
     - unassigned and private-use characters are dropped with the control characters;
     - past 200 batches or agencies it refuses.
   - the collection is `own/collect` (`goes_on`, `nova.later`, `fetches`), work of the state the batch waits in. It differs in this:
     - the website's file is asked with every open topic, not the followed agencies' (a form's field names are fixed words); past
       10 MB (`megabytes`) it falls back to the API;
     - the API is asked an agency at a time for the 11 agency codes it lists, else for every agency at once; 25 solicitations a page,
       at most 19 pages in one go (20 fetches), where the module reads 40 pages an agency over several ticks: `nova.keep` holds 64 KiB,
       too little to carry topics from one go to the next. A go that fails starts over;
     - the API address is the one named in the definition, not the `api` setting;
     - an export attached while it collects stops it: the lead chooses Load the export, where the module reads it by itself;
     - the first ask is a minute after the month is opened;
     - the parsing of a file and the cleaning of its words are `own/load-export`'s written again (an action imports no other), which
       is why it is some 430 lines.
   - the start guard is `own/start-check` (`trigger.start_check`). A check may ask for no record, so it says only what is wrong with
     the settings' most topics: agencies that are all retired or without a code are said by `own/collect` on the batch, which has then
     been opened. The start's note that no agency is chosen is `own/start-note` (`trigger.start_note_check`), which asks as whoever opens the
     form reads and also says which templates space to make; it has no links.
2. **Views**: the card and the page of what is still open are done (the screen `sbir-package-beside` and the view `sbir-still-open`). (The month's page is a view too.)
3. **Submission setup** (`assign.py`, `solicitation.py`, `tell.py`): accept-batch, use-template, new-template, tell,
   supersede-profile, write-profile. Waits G1, G3, G9, G10; G4 to G6 for its provider and guard.
   Where it stands: setting a submission up, with the lead's ways out of Template missing, is written as an organization's own
   (`own/use-template` chooses the template and then says what bears on the submission, document control's `dms.use-template` makes
   the documents `into` the submission, `own/new-template` with `dms.use-template` or `record.create` makes a new template,
   `own/tell` tells the lead and managers of a withdrawal; `tests/test_sbir_setup_own.py` compares it with the module). The module
   does not run it yet. It differs in this:
   - `asked_phase` (three times) and `heading_problems` (twice) are written again in the actions, held together by table tests;
   - the approval is refused unless everybody who reads documents may read the SBIR agencies and solicitation profiles (their
     scheme's View list);
   - the documents are made only where everybody who may open the submission may open the template (the module asks only that the
     SME may), and a new template is made only where the lead may make one in the templates space (the module makes it as the
     workflow's own automation);
   - its comments are written as the lead's, where the module's are Nova's when it waits in Template missing;
   - where the module refuses the click, the own action refuses the answer a moment later (`refuses`): nothing is written, the
     submission stays where it was, and the lead's work is open again with the same words (cut at 300 characters);
   - `own/tell` tells every lead and manager, where the module tells the one lead the settings name, when they name one;
   - a template that was taken out of use and is being written again is taken as released, and the step is then refused.
   Accepting a batch is written too (`own/accept-batch`, `tests/test_sbir_accept_own.py`): one action, first on its way out, that
   reads the assignees from the Word table, refuses for every topic before it asks for anything, and makes every submission, writes
   the rows and says so in one answer (up to 60 records, `writes.creates`). The module does not run it yet. It differs in this:
   - a refusal opens the lead's work again, as above, and accepting again reads the table anew;
   - the table is read by the words each drop-down shows (no call gives an action its value), so two experts of the same name
     cannot be told apart, and words typed over a choice are refused as a name that is nobody's;
   - the file is read as last saved: what an open editor holds is not saved first;
   - what the batch's history says is a comment of whoever accepted and names the topics, not the submissions' keys, which are not
     known until the answer is written;
   - a topic that has a submission of this batch already gets no second one and its row names that one;
   - where a topic's submission is there already and may be read by fewer people than the batch, nothing is accepted, where the module
     leaves that one out;
   - more than 59 new topics are refused in words, where the module has no limit: all an answer makes is written in one transaction,
     which the database ends after about a minute. 199 topics failed that way (the module made them in 61 s); 59 take about twice the
     module's time.
   One search gives an action at most 200 records. Where the answer rests on them, each own action asks `whole=True`, narrowed by
   what it knows (the batch, the solicitation's number, the phase), and refuses in words where the list would still be cut. So it
   also differs in this: more than 200 submissions of one batch or solicitation, templates of one phase, solicitation profiles of one
   number, folders of one title, agencies or spaces of one name refuse the step where the module goes on; and past 200, a
   solicitation number is found as written, in capitals or in small letters, not in any other mix of the two.
   A solicitation's profile is written and superseded as an organization's own too (`own/write-profile`, `own/supersede-profile`,
   `tests/test_sbir_profile_own.py`, which runs the module's tests of the profile with them). The module does not run them yet. The
   workflow's steps change with them: the write says `as: workflow` and `writes: SbirSolicitation` and passes no `outside`; after the
   supersede, a `record.update` `for_each` over `older` writes `status` and `superseded_by`. The guard is `own/check-profile`, a skill's `check: check-profile`, held to the module's by a test. The provider is
   `own/solicitation-text`, in a task that says `as: workflow`, for the analyst agent may not read the profile's record. So
   `sbir-solicitation` goes in (`builders/sbir_own.py`), and the module's tests of it run on the organization without the module
   but three, which ask the module's provider by its name; `tests/test_sbir_profile_own.py` asks the same of the own action. It differs in this:
   - the text is cut to what the reading model holds (`nova.agent_for`), but from at most 200,000 characters and 50 pages of a PDF, and
     what is left out is said in characters, never in pages (`nova.text` gives no page breaks);
   - the profile is marked **Written by an agent, not read yet** until the lead signs the approval on a page (or presses "I have
     read it"); an approval not signed on a page leaves it, and a newer profile with a comment on it then cannot supersede an
     older one (the step fails in words);
   - "Superseded by ..." is the workflow's comment, not the lead's;
   - a newer profile under a limit supersedes nothing (the module supersedes and says "a newer profile");
   - more than 200 profiles in force with one number supersede nothing;
   - `solicitation.parse` is written again in the action, held together by a test.
4. **Research and review.** `own/pick-research` stands for `sbir.pick-research` (`tests/test_sbir_research_own.py`): it asks
   `nova.agent_for` what the module asks of the server, but where no agent can take the research at all it waits for the lead
   instead of saying that no search is set up. `own/write-draft`, `own/write-research` and `own/check-research` stand for the
   two writes and the research guard (`tests/test_sbir_write_own.py`). A submission's fill reads the batch's `research` file in either form
   (`research.py`). Still waiting: the researcher's provider (G4: the agent may not read the batch).
5. **Review** (`pages.py`, `tables.py`, `summary.py`, `templates.py`, `providers.py`, `research.py`, `guards.py`):
   write-draft, keep-review, pick/write-research, write/read table, write-summary. Waits G1, G4, G5, G6, G7, G8.
6. **Fill** (`fill.py`, `facts.py`, `dossier.py`, `changes.py`). Waits 3 and 4's mends, G15.
7. **Scoring** (`scores.py`). Waits G4, G5, G6, G15.

## The month's workflow as an organization's own (`own/sbir-batch.json`, 2027-01-01)

`modules/sbir/own/sbir-batch.json` names own actions, document control's and Nova's, and no code of the module. The module does not
run it. Beside the module's workflow: the start names `own.open-batch` and `trigger.start_check`; the waiting state has the work
`own.collect`; the review's steps name `action:own.batch-topics`; a state `picking` (a wait that is over at once) comes before the
research, and `own.research-topics` on its way out says which topics; each write of the module's is an own action that works out the
words and document control's `dms.write-words` or `dms.write-table`; `own.accept-batch` stands for reading the assignees and accepting.

Today (2027-01-01), the module's test files (not `*_own`) on the own organization: 334 pass and 594 fail or stop of 928 (244 of 832
before the workflow was written). Most of what fails waits for `own/sbir-submission.json`. Tests that call something of the module by
name, or build their own organization on the module, are left out by name in `builders/sbir_own_on.py`. Differences the month's
tests show that are by design:

- a refusal at accept, at loading an export or at the settings is a step that stands failed, said on the batch and to whoever looks
  after it, where the module refuses the move itself;
- the collection comes a minute after the month is opened and asks an agency at a time, and an export attached meanwhile stops it;
- the topics are picked for research on the way to a stop the module does not have.

### Who may read the agencies and solicitation profiles: the organization's owner chooses

`own/collect`, `own/load-export` and `own/accept-batch` read Agency records (accept-batch the solicitation profiles too) and write
the batch, its submissions and their folders. Nova takes such an action only where everybody who may open what is written may open
what was read. The module has no such bar: it lets the lead, manager and SME open those three types. Two ways, both in the
organization's own permission specification:

1. **Narrow what is written to who may open what is read**: batches and submissions viewed by the SBIR groups, and Agency,
   SbirSolicitation and SolicitationPage by exactly the same groups, the agents' that read a batch among them. Tried in Standard's own
   lines, and **it does not pass today**: `own/collect` and `own/load-export` are taken, but `own/open-batch` is refused ("it asks for
   SBIR batches (scheme documents) and would create Space"), because everybody who may see spaces may not open the batches it reads,
   and `own/accept-batch` is refused ("it asks for agencies (scheme sbir) and would create Document folder"), because Standard gives
   folders and documents to everyone. What is made from a profile stands in the SBIR space, whose limit keeps it to the SBIR groups,
   but the approval looks at the specifications alone. Narrowing a batch in the SBIR space's own specification is refused too: a batch
   may also stand under Standard, where anyone opens it (for the owner, as a question of its own; each write is asked anyway).
2. **Open the three types to everyone.** They hold what agencies publish, and it shows everybody which agencies and solicitations the
   company follows; agents do not gain the group. This is what the tests' organization does (`builders/sbir_own.py`).

## What the review and the research are shown, and the review's check (2027-01-01)

`own/batch-topics`, `own/topic`, `own/kept-review` and `own/check-review` (`tests/test_sbir_shown_own.py`), and `own/research-topics`. The module
does not run them yet. The steps change with them: `context: ["action:own.<id>"]`, and for the review and the redraft `in_parts.over`
`action:own.batch-topics.parts` keyed by `ref`; the skill `sbir-review` says `check: check-review`. Nova has for them: `nova.blocks` (a file's
words with their heading levels), `input["step"]`, a part's `ref` that begins with a word and a colon, an ask's `leaves_out` while showing, and a
check's `once: `. `own/kept-review` is the reader of the batch's research that step 4 of the order above waits for.

**The researcher's topics are picked by an automation.** The researcher agent may not open a batch. `own/research-topics` runs before the
research task and answers a table (an output of `type: "table"`, columns `ref` and `text`) of the agencies' words and nothing of the
review; the task names it in `context` and works through it (`in_parts` over `<step>.topics`, keyed by `ref`). It stands where both ways
of keeping a review come together (a state of its own before the research, in `tests/test_sbir_research_topics_own.py`): a task names one
step's answer, so one step per way would not do.

They differ:
- an analyst agent is shown the month's topics and a submission's files as far as it may open the batch itself (the module shows them to it as the workflow);
- a month whose topics are over 380,000 characters has its long ones cut to an equal share, and those past fifty are given by their head;
  past 200 topics they are not given;
- a topic number with other characters than letters, digits, `. _ / -`, or over 74, names its section with those replaced, and the review
  written from it lists the topic as not assessed;
- a research section's shortened name ends in other letters than the module's, and the topics are as they stood when picked;
- a kept review that rated no topic is not shown to a submission (the module knows from the run whether it was dropped);
- a batch with no Word file, only the old body text, shows nothing;
- a batch is also left out where its words could not be written on the submission for another reason than a limit (a restriction, a draft not yet shown);
- the review given whole has its headings marked, and a person is shown the words unframed;
- the check names an address only in the parts shown (not one in words that were cut off), takes an agent's notes' addresses only with
  `https://` for its notice (the write takes the others out), flags at a redraft a document only its first review was shown, and refuses
  where the topics could not be shown;
- the check asks no assessment lines of an agent, whether or not the step is worked in parts;
- a lead's decisions on the batch are not the check's: `own/load-export` and `own/accept-batch` refuse on the ways out.

## The month's table and summary, as written (own/keep-review, own/write-summary, dms.write-table)

Held to the module's results by `tests/test_sbir_month_own.py`; `dms.write-table` and `dms.write-words`' `fill`, `note` and `after-note` by
`tests/test_dms_write_table.py`. The module does not run them. The draft's write step says `keep_as: draft_review` (a field of the batch only a
workflow writes); the drop edges take it off again (`record.update`). They differ:

- after keeping, the record says again that nobody has read it (an automation wrote the rows from the agent's words);
- a document cited in a row is written by its key, without its title;
- where the draft's own write failed, keeping writes none of the agent's words into the document (it says so, over the topics), and the rows
  get only what a person wrote as assessments; where the redraft's write failed, the rows are of the first draft, whose text the document has;
- a dropped review or a batch with no file is made from the monthly template only where the template is in the batch's own space;
- the summary's steps go to Released when one fails (`on_fail`): the run shows the failure, where the module says it in the step's note;
- the history's comments are document control's words; a lead or expert who left their group is named by id;
- past 200 submissions the summary gives no list;
- `month_of`, `programs_of` and the rows' names are written again in each action that needs them (an own action imports nothing), held by a test.

The guard `sbir-template` needs no gate: the chosen template is in the lead's answer, which a gate's action is not given (it gets the record, and
asks for none), and `own/use-template` already refuses one with no released revision, in the guard's words.

## The round of changes after a score (built; the module does not run it yet)

`own/pick-changes`, `own/scoring-solicitation`, the checks `own/check-score` (`sbir-reviewer`) and `own/check-improve` (`sbir-improve`), and document
control's `dms-scoring`, `dms-changes`, `dms.save-changes` and `dms.leave-suggestions`; held together by `tests/test_sbir_changes_own.py` and
`tests/test_dms_suggestion_changes.py`. It differs in this:

- `pick-changes` may wake the agent when a person has since changed every field a suggestion is about; `dms-changes` then shows nothing.
- What a field's template says beyond its length and choices is asked when the change is written, which leaves it out, not when it is answered.
- `check-score` compares a quote without Unicode compatibility forms (a full-width letter differs), and then says once that it is not there.
- `own/scoring-solicitation` reads as whoever does the step: an organization names it only where its reviewer agent may open solicitation profiles
  (in this module only people's roles may), for an agent that may not waits. `as: workflow` does not serve: its answer may not go to `dms.save-score`.
- `own/scoring-solicitation` writes `own/start-scoring`'s reading of the profile a second time (an own action imports nothing).
- A check is shown no statements of what the submission says of the company, and no reasons of documents left blank beyond their own words.
- `before-approval` is the step's `warn` listing the three providers of document control, which is what the module's provider calls.

## What the fill and the deep research are shown, and the checks of their answers

Written, and not run by the module: `own/facts-shown` (sbir-facts), `own/asks-shown` (sbir-asks), `own/research-areas`, `own/dossier-shown`
(sbir-dossier and sbir-dossier-notes), `own/check-fill` (the guard sbir-fill: a skill's `check: check-fill`) and `own/check-deep-research`
(the guard sbir-dossier). sbir-solicitation was already `own/solicitation-text`. `tests/test_sbir_fill_shown_own.py` and
`tests/test_sbir_checks_own.py` hold them to the module's. Each reads as whoever does the step. They differ in this:

- the facts: an agent that may not open the workbook is shown none; where the module is installed it is given the file only in part by the module's rule, so the action cannot open it for an agent;
- the facts: without the module, `own/facts-agent` is what keeps the rows that may not be cited from agents (on every road), and `own/facts-shown` then gives the agent the same facts. **Approve it before an agent may open the workbook**: until then the agent reads it whole;
- the facts: a workbook being revised gives nothing;
- `own/facts-agent` does not read a hidden tab (no one is given its words), and says the rules of `lib/facts.py` again (`tests/test_sbir_facts_agent_own.py` holds them together, and runs the module's tests of `AGENT_READS` with it in the module's place);
- what the solicitation asks: only to who may read its profile; in the test organization the analyst agent may not, and is told no profile is in force;
- what the solicitation asks: "nobody has written in the document" is judged by its filled fields alone (none but what Nova writes of the topic), so words a person wrote outside them, or over such a value, do not stop it;
- the areas: no addresses earlier areas opened, and no area is marked to be done again from a person's `again:`; what the solicitation asks only to who may read the profile; each is one part of at most 30,000 characters, so the topic is cut sooner;
- the research in full: given at the step called `fill`; the areas are chosen by the document's and fields' titles alone, not by the words around the fields or their definitions;
- the check of a filled part: it reads the form's lines, not the template's definitions; a field only a person answers is refused as one not shown; a figure is checked for its shape, and what draws it says the rest as it is written;
- the check of the deep research: a page counts as opened when it was read in this visit of the step, or the areas shown name it.

## The submission's workflow as an organization's own (`own/sbir-submission.json`, 2027-01-01)

The module does not run it. On it so far: the forward road, from a submission made to its release, with the deep research, the fill,
the score, the round of changes and the second score, and the two ways a gate or the SME needs beside it (send back, return, score
again), a template that is missing or being made, withdrawing before the release, pulling back and cancelling, and what follows the release: the submission to the agency, its answer and a
withdrawal after the release. Every state and way of the module's workflow is on it.
`tests/test_sbir_submission_own.py` compares it with the module's on one invented submission and bid workbook,
with `own/facts-agent` standing for the bid workbook. It differs, beside what each action's line above says:

- a person says they have read what the analyst wrote into the documents before the release takes them (the module asks nothing);
- the research areas are the parts of `own/research-areas`, keyed by their section; under the research's title are document
  control's note and words;
- `sbir.start-scoring` is two steps (`own/start-scoring`, `dms.start-score`); the check of what the submission says of the company
  is not made (`dms.save-score`);
- when the organization's profiles are read by the SBIR groups, **the analyst and reviewer agents' groups must be among them**
  (`own/use-template`, `own/start-scoring` and what a step is shown read as whoever set them going, or as whoever does the step).
  Its agents can then open Agency, SbirSolicitation and SolicitationPage records, which the module's agents can't: the module's
  code reads them for them. Narrower first: batches, submissions and documents for the SBIR groups with the agents', and
  agencies and profiles for exactly the same groups; where the test organization opens them to everyone, it adds the two groups.
- `own/facts-shown` says its words are from outside (it reads a document's file, which may hold them).
- **Template missing:** as in the module, the lead has one piece of work there, with Check again, Use this template, Make a new
  template and Withdraw the submission; Nova moves nothing by itself when a template is released. A way that is refused is refused a
  moment after the click: the work opens again with the words. `pick` and `await-template` are not escalated to the SBIR manager when
  overdue: a proposed workflow may not name an escalation for work no group may take over, and naming one would let every holder of it
  answer where the module lets the lead alone. The lead and managers are told of a withdrawal by `own/tell`, every lead where the
  module tells the one the settings name.
- **Sent back, returned, scored again, withdrawn, pulled back, cancelled:** who may, what is signed, and what becomes of open work and
  documents are the module's. Score again with no agent to score is refused a moment after the click: the work opens again with the
  words. `own/tell` reads no field of the submission, so the reason it says is the one the step gives it (an own action that reads of
  a record an agent wrote on may write only into a draft, which a withdrawn submission is not). A later run of a step must be asked for
  in its condition: an own action that a condition skips leaves its earlier answer (`begin-again` asks `pick-changes.improve` again).
- **Submitted, the agency's answer, withdrawn after the release:** the module's work, fields and order. `own/tell` says the answer as
  the module's does.
- The telling step's history says which groups a notice goes to, not the names of who got it (an own action is not told who may open
  the submission).
- The module's `test_sbir_submission.py` on the organization's own (2027-01-01): 44 of 89 pass as they are, 68 where the test says the
  drafts were read and passes over the note of no deep research. The other 21 fail on what is named above (gaps in the document, the
  notice step's words) or reach into the module's own actions, providers, guards and upgrade.

## Module and own workflows side by side (the switch, #770)

- With the module installed and the organization's own workflows approved beside it, the module's guards and its collecting
  (`sbir.collect`) act only for a run on a version that runs the module's Python (`lib/config.py`: `by_module_code`,
  `checked_otherwise`). A skill with a check of its own is asked that check alone on such a run. The panel and the pages are not
  limited: they read every submission.
- An organization's own other workflow that uses one of the module's skills keeps the module's guard unless its skill has a check.
- Whoever proposes an own workflow over the module's says what becomes of the records that follow it (they stay), and another approves.
- `research_areas` is on the module's settings form, as JSON. A list the organization's file holds is shown there as such and left alone.
- `tests/builders/sbir_switch.py` takes the wide reading of who may view the agencies, profiles and pages. It is not decided.
