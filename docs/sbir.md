# SBIR proposals: the `sbir` module

The module `sbir` (`modules/sbir`, on top of document control, `dms`) finds the US government's open SBIR and STTR topics once a
month, has an analyst agent measure each new topic against what the company has already done, and, once the lead has accepted the
month's batch, makes a complete submission for each topic the lead assigned: the analyst agent fills it field by field, the SME
finishes it, management signs it off, document control releases it, and the lead submits it to the agency and records the agency's
answer. Its types, workflows, skills, views, scheme, settings and code are the module's, held to the review every module is
(docs/overlays.md); a changed workflow comes into force with the module's upgrade, unless the organization changed it itself.

## What an organization brings

Installed by itself (**Setup, Modules**), the module makes the groups it names and says who may do what
([Overlays and modules](overlays.md), "Who may do what at the start"). The agents, what it looks for and the documents are then still to be
added, by people, in this order: the three agents, with the **+** beside Setup; what each may read outside, under **Settings > Where data goes** ("Read a page" for all three,
"Public awards and papers" for the analyst and the researcher); each one's group, then its skills, on its own page (below); the agencies
(**Agencies**), and what a topic must name (**Settings > SBIR work**). Then **Start work** offers "Review a month's new topics". An overlay that wants the work says `"requires": ["dms", "sbir"]` and gives, in its own `pack.json`:

- **The groups the module names** (`needs_groups` in `modules/sbir/module.json`): `sbir-lead`, `sbir-manager`, `sbir-sme` (people only), `sbir-analyst`,
  `sbir-researcher`, `sbir-reviewer` (agents only) and document control's `document-controller`, each with a name and a description of its own. An overlay that
  leaves one out is refused, in words.
- **Who may do what** (`access`): the lists of the schemes `documents`, `spaces` and `sbir`, and of each workflow's start and ways out.
- **The agents** (`members`): an analyst, a researcher and a reviewer, each with its group, its model and its skills (`sbir-review`, `sbir-dossier`, `sbir-fill`, `sbir-improve`
  and `sbir-solicitation`; `sbir-research`; `sbir-reviewer`), the hosted models they may use, and what they may do on the web (`internet`).
- **What it looks for** (`organization.sbir`, below).
- **Its documents**: the templates and the company's own documents, loaded by people. The module ships none.

`overlays/openteams` is the overlay the work was first written in, and does just that; `tests/packs/dunmarrow` is an invented company that does the same, which the
module's tests run on.

## What it holds

| What | Is |
|---|---|
| SBIR batch (`SbirBatch`, key `SBIRB`), a kind of the document control module's `Document`, kept in its month's `Topics` folder (below) | "SBIR topics: December 2026": one month's new topics, who leads the review, and one document: a Word file ("Topics, summary and review"), made from the monthly summary template (below): a note on who drafted and who kept it, then the template's fields (the month, the number of new topics, their programs, the lead and the date), a table of the month's topics (one row a topic: its number as a link, title, agency, program, closing date, the analyst's fit, recommendation and reason once the review is kept, the Assignee drop-down the lead picks from, and the key of the submission made for it), the summary of what people decided and the review. The batch also holds a `topics` table, Nova's own copy of what was collected, written by the workflow alone and shown nowhere. It is a draft while the analyst and the lead work, and released, signed by the lead ("I close this month's batch": the batch has no read-and-understood signature), when it closes |
| SBIR submission (`SbirPackage`, key `SBIR`, as in SBIR-12), a kind of the document control module's `DocumentPackage`, kept in the `Submissions` folder of its batch's month | The complete submission for one topic: a package of the documents of the released "SBIR submission template", made when the lead accepts the batch and kept by the topic's SME. It holds the topic's fields (the batch it was picked from, the topic's number, solicitation, agency, branch, program, phase, closing date, link, the analyst's fit and reason), its SME and manager, when it was submitted and the agency's answer. The record is the package: there is no other record for the topic. It is a draft while the analyst agent and the SME fill it, in review for management and then for document control, released when document control releases it, or withdrawn |
| `sbir-batch` | A month's batch, from its opening to the submissions made of it. It is started with no record, and its first act makes the batch: on the first of the month by the clock (which does nothing when the month already has a batch, so a tick never makes a duplicate; a lead may start it by hand at any time, and there is no limit of one batch a month: the first run keeps the plain label, "December 2026", and the second is labelled "December 2026-2", the third "December 2026-3" ... by `batch_label` in `modules/sbir/lib/config.py`, the number kept in the batch's `run` field; a second batch opened before module version 17 stays "December 2026-1", and its month goes on with "-3". All of a month's runs share the month's folders. A batch's topics are those no earlier batch holds, so a further run in a month finds only what is new since). Then: collecting, the analyst's review written into the batch's Word file, the lead keeping it, the researcher agent looking up on the web the topics worth a closer look (below, "The web research"), the lead assigning the topics in the table of its Word file and accepting the batch (a submission for each assigned topic) or rejecting it |
| `sbir-submission` | A submission's own workflow, started when it is made: the analyst agent fills it one chunk of one document at a time, the reviewer agent scores it and the analyst agent makes the changes it may, once ("The score", below), the SME finishes it, management signs it off for the agency, document control signs its release, the lead submits it and records the agency's answer, and the withdrawals (below) |
| `sbir-lead`, `sbir-manager`, `sbir-sme` | The people's groups. They reach the private SBIR space (below: the space is limited to the four SBIR groups, and no other private space is open to them) and may view, create, edit, delete and move the records of the scheme `sbir` (the agencies); put people only in them. The lead and each SME also need `document-author` to write on a batch or a submission |
| `director` | The escalation group. It may also delete what the schemes `documents`, `spaces` and `sbir` hold, saying why, and view the agencies. Deleting puts a record aside, never erases it, and a director, who owns policy, may restore it ([Deleting a record](overlays.md#deleting-a-record-and-restoring-it)). A document goes by Discard draft: only while it was never released (a released one is superseded by a document controller). A folder, a space or a submission goes only once it is empty and no work is open on it. It is not in the Move lists, so it takes no step of a document's workflow. The private SBIR space stays closed to it unless the space lists the group |
| `sbir-analyst`, `sbir-review`, `sbir-fill`, `sbir-improve` | The agent's group and skills. The group reaches the private SBIR space so the analyst can do its batch and submission work, and may read SBIR batches and submissions as company documents |
| `sbir-researcher`, `sbir-research` | The researcher agent's group and skill. It searches the open web and reads nothing of the company's. The group is for agents only, is in no list that views, creates or edits anything, and reaches the SBIR Documents space only so that the agent may take its one step about a batch there |
| `sbir-reviewer`, `sbir-reviewer` | The reviewer agent's group and skill ("The score", below). The group is for agents only, reaches the SBIR Documents space, and may read submissions and the documents its check compares them with. It has no web access |
| `sbir-batches`, `sbir-submissions` | The views of each |
| SBIR topics and submissions (`/views/sbir-month`) | A view: the open topics and the submissions by closing date (below, "Topics and submissions by closing date") |
| The card "Ready in time?" on a submission, and the view `/views/sbir-still-open` | What is still open in a submission ("What is still open", below) |
| Agency (`Agency`, key `AGY`), a plain record | The agency a solicitation comes from (name; code: DOE, NSF, NASA), under **Records** in Setup. Until the organization has Agency records, the `organization.sbir.agencies` setting names the agencies; a submission links to its agency (`agency_record`) when its topic's agency matches one by name or code, and leaves it blank when none does |

The batch and each submission are controlled documents (a submission a package of them), so they have the document lifecycle (draft, review, released and the rest),
the document tree and the record page with its workflow strip. The batch's words are its own Word file
(the document's `file`), which people edit in the office editor while the record is a draft and only read once it is in review or
released, as with any controlled document. A submission's words are the Word files and the workbook of its package, which the analyst agent
and the SME fill while it is a draft. The workflow stages inside a draft (collecting, being reviewed, to keep or drop, assigning topics; for a submission, the analyst filling it and the SME finishing it) are
stops of the workflow, not statuses: the record stays a draft and the strip says where it is. Once a record is released it is
never edited, revised or superseded (the check `sbir.final-once-released` refuses it, and a released submission is withdrawn only by its workflow, which asks why);
the agency's answer is recorded on the submission in its `result` field while it stays released.
A released batch may be archived and brought back by who may move it; nothing in it changes meanwhile, and it reads as closed.

| Batch | Is |
|---|---|
| Collecting topics, Waiting for the export, Being reviewed, Being redrafted, Being researched, Assigning topics | Draft, the stage a stop of the workflow |
| Released | Released at every close: topics accepted, all rejected, released without topics (each a decision of the lead, signed by the lead), or no new topics found (no one decides, so there is no signature) |

### A submission's states

The workflow `sbir-submission` starts when the submission is made. A state says where the submission is; the scripts around someone's work, and work done over and over, are inside it.

**The template.** The submission is made with no documents, and the start finds its template: `sbir.use-template` looks up the released `SbirTemplate` for its agency and phase (its parent agency's when the agency has none) and makes its documents from it, into the package it already is (document control's `copy_tree`, as the release was signed), sets `made_from` and `made_from_revision`, fills what Nova knows, the submission's own key and then the fields whose definitions name a fact of the company's bid workbook, and says when the template does not match the solicitation's sections. With none, the submission lands in Template missing, with a comment naming the agency and phase. A general template is never used by itself.

**The web check.** With its documents made, `sbir.check-dossier` sees whether the submission can be researched in depth. When an active agent of the analyst group may search the web here, it lands in Being researched. When none can, the submission says "No deep research was made" and why, and lands in Being filled, so it is never shown as researched when it was not. Check again and Use this template, the two ways out of Template missing that make the documents, ask the same.

| State | Status | Who | What happens |
|---|---|---|---|
| Template missing | Draft | the submission's lead (a person) | No released template is for its agency and phase. The lead chooses one of four: **Check again** (after a template for them is released; with none it is refused in words, and this stays open), **Use this template** (a released template of any agency, the general one included; a template not released is refused), **Make a new template** (`sbir.new-template`: a draft `SbirTemplate` in the SBIR Templates space for the submission's agency and phase, titled "<agency> Phase <X> submission template", kept by the lead, a copy of the released revision of the template named in Start from, else of the general "SBIR submission template", else empty; the template's own workflow takes it to revise, review and release, and a person must approve it before it is used; the submission links it as `new_template` and a comment names it; a second one while a draft is open is refused, naming it; the submission goes on to Template being made), or **Withdraw** the submission with a reason |
| Template being made | Draft | the submission's lead (a person) | A new template for its agency and phase is being revised and reviewed. The lead chooses **The template is released** (refused in words until it is), or **Choose another way**, which goes back to Template missing |
| Being researched | Draft | the analyst agent (skill `sbir-dossier`) | Researches this one proposal, one area at a time ("The deep research" below). Its one way out saves the notes on the submission and goes on to the fill. Work the agent gives up is its SME's, and an SME may take over work past its due date (twelve hours): **Go on to the fill** with nothing filled in, which saves what the agent had kept. After the agent gave it up, **Ask the agent again** too: it finishes what is missing, and `again: awards, market` (or `again: all`) in the words to it has finished areas researched again. A small slip in a name is understood; what is no area is said on the submission, with the names there are |
| Research not saved | Draft | the SME, a task due in a day | Only when the notes could not be saved. **Try again** has the agent finish what is missing (a finished area is not researched again, unless the Note says `again:` and its name) and Nova save it; **Go on without it** goes to the fill, and the submission says it has none |
| Being filled | Draft | the analyst agent (skill `sbir-fill`) | Fills the documents a chunk at a time (below). Each chunk is a sub-task, named by its document and its first and last field, and shown as planned, in progress, done or failed ("3 of 12 done"); it is written into its document as it is answered. When none is left, Nova marks the fields a person answers, says on the submission what is left, and starts the review: the submission goes to Agent review, or, with no reviewer agent or nothing to review it by, says so and goes to the SME. A chunk the agent cannot fill, or hands up, is the SME's task, due in two hours and shown with the agent's draft: **Done…** hands in the draft (or the SME's own words) and **Ask the agent again…** sends it back to the agent. Why a field is left empty is a comment in the document at the field; what concerns a chunk as a whole is a comment on the submission |
| Agent review | Draft | the reviewer agent (skill `sbir-reviewer`), and once the analyst agent (skill `sbir-improve`) | All of the review, in this one state, one piece after the other ("The score" below): the reviewer scores each criterion, then makes each check; the first time, the analyst agent makes the suggested changes it may, and the criteria are scored again; Nova leaves each suggestion still open as a comment at its place. Each criterion and each check is a sub-task of its own, shown as planned, in progress, done or failed ("2 of 5 done"). A sub-task the agent gives up is the SME's, and one past its due date (two hours) the SME may take over: handed in with no score, the scoring ends there and says so. With no approved criteria there are checks and no score |
| With the SME | Draft | the SME, a task due ten days before the topic closes | The SME writes what is left and reads the rest. **Send to management** is refused, in words, while any field is empty, still shows the template's guidance or is marked `{REQUIRES INPUT}`. **Score again** has the agents' review made once more, and the submission comes back here. The SME may also withdraw it, with a reason |
| Management review | In review (locked) | a manager, due three days before the topic closes, then the lead | **Approve** (signed: "I approve this submission for the agency") records the manager and goes to With document control. **Send back** (unsigned, with a comment) goes to With the SME, with the SME's task open and the manager's note on it. **Withdraw** (signed: "I withdraw this submission") ends it |
| With document control | In review | a document controller who wrote none of it, and is neither the submission's SME nor the manager who approved it | **Approve** (signed: "I approve these documents for release") goes to Approved. **Return** (unsigned, with a comment) goes to With the SME, with the SME's task open and the controller's note on it. **Withdraw** (signed: "I withdraw this submission") ends it |
| Approved | Approved | automation | Releases every document of the package (`dms.release-package`) and goes on |
| Released, to submit | Released | the lead who accepted the batch (the submission's `lead`), a task "Submit it to the agency and write down the confirmation" | **Submitted to the agency** asks for the portal's confirmation, with the parts the portal asks to be typed in to tick (where the solicitation names any, and the lead may edit the submission), sets the day submitted and goes to With the agency. **Withdraw** (unsigned, with a reason) is a withdrawal of a released submission that was not sent: it ends in the same place as one withdrawn later, Withdrawn after it was submitted, with the result "withdrawn", though nothing was ever sent |
| With the agency | Released | the same lead, a task for the answer | **Selected for award** records the result "selected" and the day, tells the lead and the managers, and ends. **Not selected** records "not selected" and the day, tells the lead and the managers, and ends. **Withdraw** (unsigned, with a reason) records "withdrawn", tells the lead and the managers, and goes to Withdrawn after it was submitted |
| Selected for award, Not selected, Withdrawn after it was submitted | Released | (end) | |
| Withdrawn | Withdrawn | (end) | Withdrawn before release, by the SME, in management review or at document control: the package is withdrawn (`dms.withdraw-package`) with the reason, any work open on its documents (a fill-in) is closed, and the lead and the managers are told. A withdrawal after release does not come here: the package stays released |

Send back and Return are declines, so they are not signed and keep their comment; the approvals are signed. Each exit lists the groups that may take it.

### A folder for each month

The SBIR Documents space holds a folder for each month, named for it, with two folders in it:

```
SBIR Documents
└── December 2026
    ├── Topics        the month's batch (SBIRB-1)
    └── Submissions   a submission for each topic assigned (SBIR-1 .. SBIR-N)
```

Opening the month's batch makes the month's folders (`month_folders` in `modules/sbir/lib/pages.py`, which gives the month, its `topics` folder and its `submissions` folder), and accepting the batch makes the submissions in them. Nova remembers the folders of each month by their
reference (the setting `sbir_months`), never by their names: a folder a person renames is still the month's, a folder of the same
name somewhere else is not, and one that was removed or moved out of the month is made again the next time the month needs it.
Making them twice makes nothing new. A space made before this layout keeps its old `Proposals` folder as it was; nothing new is put in it.

An organization that opens the month with the action `own/open-batch` in place of the module's first makes a space named SBIR by hand and
limits it to the SBIR groups: the action takes the two SBIR spaces' limit from it, and refuses without it.

The SBIR space is private: the module makes it with a [limit](spaces.md#private-spaces) on who may see it, the four SBIR groups. Whoever may edit the space changes that on its page, and the monthly collection never puts it back. A space of that name that is there already and that everybody may see is not used: the collection stops and says who has to limit it first. No other private space is open to these groups, so a Quality space kept to two people stays theirs. Only the lead, the managers, the SMEs and the analyst agent reach it and everything in it (its folders,
batches and submissions); reading and writing still need the document grants (`documents`), so a person who is in none of the SBIR groups
sees neither the space, nor a batch, nor a submission, nor a mention of them in a tree, a search, a title link or by key. A document
controller who holds no SBIR role cannot release the space's packages. The analyst may read SBIR batches and submissions as company documents.

## Settings: `organization.sbir`

```json
{
  "organization": {
    "sbir": {
      "name": "SBIR",
      "api": "https://api.www.sbir.gov/public/api",
      "agencies": ["DOE", "NSF", "NASA"],
      "programs": ["SBIR", "STTR"],
      "keywords": ["open-source", "python", "machine learning"],
      "max_topics": 30,
      "lead": "alex",
      "space": "SBIR Documents",
      "templates_space": "SBIR Templates",
      "topics_folder": "Topics",
      "submissions_folder": "Submissions",
      "summary_template": "SBIR monthly summary template",
      "research_areas": [
        {"id": "cost", "name": "Cost, schedule and staffing benchmarks", "questions": ["What have similar awards cost?"], "words": ["budget", "rate"]}
      ]
    }
  }
}
```

- `lead` is optional: the month's lead is the one active person in the `sbir-lead` group. With several, a policy owner names one in this setting; with none, or with several and none named, the clock's run stops before it makes a batch, says why, and tells the owners (the clock does not try again until a person starts the month from the work's page). The first month made on a new organization also makes both SBIR spaces; the agencies are the setting's until there are Agency records.
- `name` begins each batch's title; `space` is the private space (name or key) that holds each month's batch and its submissions (SBIR Documents), and `templates_space` the private space the SBIR templates are kept in (SBIR Templates, with the same SBIR groups); each is made when it is not there.
- `research_areas` is what each submission is researched in before it is filled, at most 12, in order: an `id` of its own, a `name`, the `questions` to start from, and `words` that help Nova match the area to the solicitation's sections and the template's fields. The openteams overlay has eight. An area taken out is not researched; with none, no submission is. An overlay writes it in `pack.json`; where it does not, a policy owner may write it as JSON in the settings' form.
- `criteria_weights` (optional) is what each place in the order of importance weighs when a solicitation names its evaluation criteria without a weight for each: the first number is for the most important, the last also for every place after it. Left out, it is `[3, 2, 1]`. Wherever a score made with these weights is shown, Nova says that they are the organization's own and not the agency's. The criteria are part of the solicitation's profile (its table What the agency scores by): the analyst agent drafts them, and the SBIR lead checks them with the rest. A profile approved before there were criteria has none until a newer one is made.
- **In the browser.** The module declares these keys' schema (`settings` in its `module.json`): under Settings, **SBIR work** shows
  `name`, `lead`, `keywords` (Words a topic must name), `programs`, `max_topics` (The most topics a batch holds), `space`, `templates_space` (Template space), the names of a month's two folders (`topics_folder`, `submissions_folder`; Topics
  and Submissions when left empty) and the title of the monthly Word template (`summary_template`; the default
  above when left empty) and `research_areas` (as JSON), and a policy owner proposes a change that another approves. What the overlay
  writes is what holds until then; what is approved on the page stands over it from then on, and the page says of each which of the two holds.
  The rest of the table (the API, the research areas, the weights of the criteria) stays as the overlay writes it. The agencies are the Agency records
  as soon as there is one. While none is chosen at all, the form that starts a batch says that it takes the topics of every agency, with links to
  add one and to this page. A folder already made keeps its name: the new name is
  used for the folders of the months that follow. Nothing of these is fixed in the module's code: it reads the settings, and
  the words above are only what is used when a setting is left empty (the lead is then the one person in the lead group; with
  several, the month is not opened, and the notice says to name one). The spaces the settings name are made when the lead opens the first month (when they are not there), never a second one.
- The groups `sbir-lead`, `sbir-manager` and `sbir-sme` are **people only** (`"people_only": true`): an agent or a service is refused them. The groups `sbir-analyst`, `sbir-researcher` and `sbir-reviewer` are **agents only** (`"agents_only": true`): a person is refused them. Work of theirs that is past due may be taken over by the group its step escalates to.
- The batch has no document package. Each submission is made by the accept edge of `sbir-batch`: `sbir.accept-batch` makes one `SbirPackage` for each topic with an assignee, into the month's `Submissions` folder, with **no documents**, kept by the topic's SME, with every field required and no task of the package's own (its workflow's first state makes the documents from the template of its agency and phase, and fills the fields Nova knows: below). The package's own fields (the batch, the topic's number, title, solicitation, agency, branch, program, phase, closing date, link, fit, reason and the SME) are set as it is made. A submission that cannot be made raises, so that nothing is made and the refusal says why.
  Its workflow starts at once, and finds the template. A topic with no template does not refuse the accept; two released templates for one agency and phase do.
- Each edge of `sbir-batch` that releases the batch (accept, reject, no new topics found, release without topics) runs `sbir.write-summary`,
  which fills the summary fields of the batch's Word file (made from the monthly summary template, below): the month in words, the number of topics, their programs,
  the lead, the date and two or three sentences made only of what people decided (who kept or dropped the review and their note, who was given which topic by submission
  key, or who rejected the batch and why) with the number of topics the analyst recommended. A field a person wrote in stays as they wrote it. A file with no such fields
  (a plain document, written when there was no released template) has a "Monthly summary" section put right after its note instead. A batch with no file yet gets the
  template with those fields filled and a body saying no topics were reviewed (with no released template, a plain document holding the summary alone, and a note that says so).
  The analyst's own words are never copied into it. The batch closes whether or not the summary could be written, and a step tried again does not write it twice.
- `agencies`: the agencies asked for topics, until the organization has an Agency record. From then on the Agency records are the agencies
  followed (each by its code, else its name), those not **archived** (Archive on the agency's page, Bring back to follow it again: it stays
  on record and the submissions that link to it keep the link; with every agency archived, collecting says so in words and nothing is asked).
  An agency that was marked as retired by an earlier version is archived when the module is upgraded.
- `lead`: who keeps each month's review (a person holding `sbir-lead`). There is no setting for what the company has done:
  the analyst draws on the company's controlled documents (below).

## Where the topics come from

Once a minute the clock work (`sbir.collect`, outside any database transaction) takes the oldest batch that is waiting. There
are three ways in, in this order:

1. **SBIR.gov's website.** The Download button of its topic search (`https://www.sbir.gov/topics`, a form posted through the hub's public
   outside client) gives every topic as one CSV, read the way an attached export is. Nova asks for the open topics of the agencies
   followed (the Agency records not archived, or the setting's `agencies` while there is none), and of the program when exactly one is
   followed.
2. **SBIR.gov's public API** (`/solicitations?open=1`, no key), in the same minute, when the website refuses or answers with something that is
   not a file of topics: one page for one agency at a time, until every agency is done.
3. **The month's export**, attached by the lead (the website's CSV, or JSON in the API's shape), when neither answers.

A try in which neither the website nor the API answered is counted on the batch and waited out (5 minutes, then 30), and the next one
starts with the website again. When either says how long to wait, it is not asked before then. After three in a row, or three days with nothing
read, the batch says what each of them said and how to get the file, and the lead has the work: attach it, then choose Load the export
(or Release without topics).

Only the solicitations of the programs the organization follows are kept, and of those the topics that name one of its `keywords`; a
batch holds at most `max_topics`, and says what it was narrowed by and how many topics it left out. A topic another batch holds is left out:
it is known by its solicitation's number and its own, and by its page on SBIR.gov, so one whose closing date the agency moved does not
come back as new. Runs of a month started close together are collected one after the other, in the order they were opened: the first holds
the topics, and a later one what is new since (none: it closes by itself, as No new topics). A batch whose work was cancelled is not collected.

SBIR.gov's file writes `BOTH` for a topic open to both programs, or to both phases. Nova says "SBIR and STTR" and "Phase I and II" wherever a person or an agent reads it, and counts the topic for each program.
A submission of a topic open to both phases is a Phase I proposal: its template, its criteria, and what its research and its analyst are told the solicitation asks for are those of Phase I.

A lead who has the topics already attaches the file to the batch (**The month's export**, on its Details tab) **before** they are collected: the batch then holds what the file holds, and SBIR.gov is not asked.
It is the way in for a topic SBIR.gov does not list yet, such as one in pre-release. A file that cannot be read says why on the batch, which then waits for another.

## The two Word templates

What the batch's own Word file and a submission's documents look like is document control's to own, not this code's. Each is made from a **template**: a
controlled document marked as a template (`Template` ticked on it), whose file is a Word file with fill-in fields (Word content controls), kept
directly in the **SBIR Templates** space (a private space of its own, apart from SBIR Documents; no folder in it), reviewed and released like any other. A template is found by its title wherever it is kept, so one an organization still keeps in an old Templates folder keeps working. A document is made from the template's **latest
released revision**, never a draft one, so a new revision applies to the next batch review or submission made, and what was made already is not changed.

| Template | Is |
|---|---|
| SBIR monthly summary template (the setting `summary_template`) | A Word file with the fields `month`, `topic_count`, `programs`, `lead`, `date` and the places `topics` (the table of the month's topics, written when the review is kept or dropped), `summary` (what people decided, written when the batch closes) and `review` (the analyst's kept review: headings, paragraphs, lists and tables) |
| SBIR template for an agency (`SbirTemplate`, key `STPL`), a kind of `Template` | The same as the general one below, for one agency and one phase (I, II or III; both required). A submission's first state (`sbir.use-template`) finds the released one for the topic's agency (its branch first, then its agency: the Navy is a branch of the Department of Defense) and phase (a row with none is Phase I), else the one of the agency it is part of (`Agency.part_of`), else none: there is no general fallback, and the submission waits in Template missing. Two released for one agency and phase refuse the accept in words and the batch stays open. Each submission says **Copied from**, with a link to the template (`made_from`). An agency that is part of another is not asked for topics |
| SBIR submission template | A document package template: the Word skeletons and the cost workbook of a submission, each field a tag (a Word content control) or a `fill_` name (a workbook cell). It is never used by itself: it is the default start of a new template made in Template missing, and a lead may choose it there |

- **The batch.** The analyst's review draft is written into a copy of the monthly template (`sbir.write-draft`, and again for a redraft, and
  for a review the lead drops: the month's topics): the month, the number of topics, their programs and the lead are filled, the review goes in its place, and the
  summary and date wait for the close. The draft note ("no person has checked it") and the outside-words mark are kept, what people are typing in the office editor
  is saved first, and History keeps each version. The batch says **Copied from**, with a link to the template, and its history says of which revision.
- **The submission.** The package is made from the latest released revision of the submission template when the lead accepts the batch (below).
  Each document of it is a draft copy of one of the template's skeletons, with its fields still to fill. They are written under the submission's workflow and released
  together by document control's approval of it; none is reviewed by itself, as a document package's are (`SbirPackage` says `"own_workflows": []`). The skeletons in
  the template are: each is released by itself, and the template once all of them are ([dms.md](dms.md)).
- **No released template.** When the monthly template is missing, was never released, or cannot be used (its file has no place for the body), the plain document is
  written as before and says so in words, in the action's note and the record's comment: "No released SBIR monthly summary template, so the review was written as
  a plain document." A batch is never held back for it. Accepting a batch with no released submission template makes no submission: nothing is made and the refusal says why.
- **Made by.** Nobody at install: installing or upgrading the module makes no template and no other record. An organization loads its own Word file as the summary template into its templates space, and one person who may write documents keeps it and another who may release them releases it through document control's own path (the two-person rule holds). Until one is released a batch is a plain document. No Word file is kept in the repository.
- The templates are controlled documents in force once released, but they are forms, not company knowledge: a document ticked as a template is left out of the analyst's `type:Document@in_use` source (document control's `Document` says `pattern_field = "template"`, core 1.37), as are the skeleton documents a template package holds. So the analyst reads none of them and cannot cite a blank form as a capability. A source that names a template (`record:Document/<id>`) would still read it.

## The agent only drafts

A solicitation's words were written by strangers. The analyst reads them only through the module's providers
(`sbir-batch`, `-topic` and `-kept-review`, listed in the literal `OUTSIDE` of `modules/sbir/pack.py`), framed as untrusted,
and has no write of its own on a batch or a submission. The agent is one of `internet.agents` (an agent whose role reads an `OUTSIDE`
provider must be a web agent: `web_access.plain_role_problems`), given by `internet.only` a web search, pages and the public award and paper tools, and the only one
`internet.comments` lets answer an @ of it on batches and submissions. Asked in a comment inside the batch's Word document, it answers in that comment's thread there. Each of its steps is a low-risk task whose state has one way
out, to a person's own decision on the draft (for a submission, to the SME's review of every field, then management's and document control's signatures).

On the one edge out of each drafting step (the review and its redraft, the web research, each chunk of a submission, each answer of the reviewer agent and the one round of changes) the workflow runs one
automation that says `unread = true`, the core's one exception to "a person decides first" (`web_access.work_problems`; an
action the module lists in `UNREAD`, each parameter one placeholder over that step's output): `sbir.write-draft` writes the review straight into the batch's Word file
while the batch is a draft, and `sbir.fill-document` writes a chunk's answers straight into a submission's document while it is a draft. The batch's file is written under
a note: drafted by the SBIR analyst agent on that day from the agencies' own words (and the web, when it fetched pages), no person
has checked it yet, and an agent wrote it after reading words from outside the organization. The record is marked as made of an
agent's words from outside (`keep.mark_kept`), so an agent that reads it later is given it framed as content. The person's next
step names the drafting step in its context and says in one line (its `context_note`) where the draft is; the box "What this step
reads" shows none of the draft's words. Then, for the batch, a person decides:

- Keep it: the note is stamped with who kept it and when, after saving what is still being typed in the office editor; what
  people changed in the file before keeping it stays. The rows get the analyst's fit, recommendation and reason.
- Ask for another draft: the second draft replaces the file; the first stays in the record's History.
- Drop it: the batch's file becomes a short document of the month's topics (who dropped the review, then the table). The agent's draft stays in the History, and the mark stays.

Release still needs people: the lead signs the batch, and for a submission management and document control sign. A hard rule (`GUARDS`) holds the review: every topic assessed once and no
other, only addresses the solicitations gave or pages it opened, only documents it found cited as `[[KEY]]`, no picture or HTML. In its notes on a topic, a document it was not shown is told once and then
written as "(a document could not be confirmed)". The submission has its own hard rule, below.

## The web research

When the lead keeps the review (the first draft or a second one), an automation (`sbir.pick-research`) counts the topics the
review rated strong or possible. With some, the batch goes to **Being researched**, where the SBIR researcher agent looks each one up on the
open web, and then to Assigning topics. It goes straight to Assigning topics, with a comment on the batch that says no topic was
researched and why, when the review rated none so, when the group holds no active agent, when the server lets no agent read the web
(`NOVA_ALLOW_INTERNET`), or when no web search is set up (`NOVA_SEARCH_URL`, the address of the SearXNG that answers; the overlay names the
provider, not the address). A dropped review is never researched. At most 20 topics are researched, the strong ones first; the document names the rest.

**What the agent is given.** Only what the agencies published of those topics: number, title, solicitation, dates, address and
description (the provider `sbir-research-topics`). Not how the review rated a topic, why, what past work matches, or
any other word of the analyst's, the lead's or the company's. Its step names no `sources`, its entry under the hosted models has no `files`, its group may view
nothing, and core shows an agent only its own steps of a run and only its own sections of a work item's scratchpad. What it searches for goes to
outside search engines, and all it could put there is public already. The one thing it can work out is that the topics it was given are the ones somebody
wants to know more about. `tests/test_sbir_research.py` tries every page, tool and file as this agent.

**Where it looks.** Web search and web pages, and the four read-only tools of Nova's own outside server over public data (`public-data` under `internet.mcp`):
awards (USAspending), NIH projects (NIH RePORTER), grant opportunities (Grants.gov) and papers (OpenAlex and arXiv). A record one of them gave counts as a page opened.

**What it writes.** For each topic, a section of its scratchpad named `research: ` and the topic, with eight parts: the questions it set itself, the
need, related awards and who holds them, the state of the art, who would use it and who would buy it, the evidence against pursuing it, what could not be
found, and the sources. It is asked again until each of its questions is answered or dropped with a reason. Then the edge's unread automation,
`sbir.write-research`, adds a part, **Research from the web**, to the end of the batch's Word document: a section for each topic with the
same headings each time, under a note that an agent which reads the web wrote it, that no person has checked it, and that nothing in it says what the
company has done. The review and the topics table with its drop-downs are not touched. The batch keeps the same words by topic (its `research` file).

**Sources.** An address reaches the document only if the agent opened that page in this step. The agent is told once of any other; one
that is still there is taken out, and "(a source could not be confirmed)" stands in its place. That an address was opened does not show that the page says what the agent
wrote: open it before you rely on it. Pictures, HTML, headings and record links of the agent's never reach the document.

**It never holds a batch.** Work the agent passes up goes to the lead, and a lead may take over work past due (four hours), who goes on without filling
anything in: what the agent had kept by then is added under its name, and when it had kept nothing, nothing is written. When the write fails, the batch goes on to Assigning topics and the lead is
shown the agent's overview there.

**What a submission gets.** The analyst agent that fills a submission is given its own topic's section, as it stands in the batch's document (so what the
lead corrected or took out holds), without the agent's questions, at most 12,000 characters, marked as outside evidence that never shows what the company has done.

## The deep research

The month's review gives each promising topic a short brief. Once a submission is made, the analyst agent looks much further for that one proposal, before the first field is filled. It has both the web (search and fetch) and the company's released documents, read as the submission's SME may read them. `modules/sbir/lib/dossier.py` holds all of it.

**In parts.** The step `dossier` works through the areas of `research_areas` one at a time (`in_parts` over the provider `sbir-research-areas`). Each area is given the topic, its starting questions, the brief or review of the topic from the month, the sections of the solicitation's approved profile that bear on it, and the fields of this submission's documents that ask about it. Each has its own budget: 40 reading calls, 5 prompts, 150,000 characters of web pages. The agent keeps ten notes for it: `questions`, `summary`, `findings`, `evidence`, `fit`, `against`, `use`, `open`, `sources` and `pages`. `pages` is the list of pages worth opening again: each area reads the one before it had, and may open every page an earlier area opened without a search (Nova takes those addresses from the track, never from the agent's words). It stays in the scratchpad. One last prompt writes the strongest argument, the main risks, where the areas disagree and what a person must decide.

**Few searches.** The step may also use the public award and paper records (`mcp:public-data`), which need no search engine. Search engines refuse a server that asks too often, so the skill aims at six to ten searches an area and spends the other calls on opening pages, following their links and reading the company's documents. A search that failed is not "nothing found": the agent writes it in `open`, and an area in which every search failed is named at the top of the document, on the submission's page and in what the fill is given.

**Saved at once, checked by nobody.** `sbir.write-dossier` writes the notes, as the agent wrote them, into one Word document in the submission's own field `dossier` (shown on its page as "Deep research (internal, not checked by a person)"), and says who made it, when and which areas were finished in `dossier_note`. The fill uses it with no person's approval in between; the owner approved that on 2026-12-23. People finish, review and sign the documents afterwards, as before. The document is a file of the submission's record and not one of the package's documents, so it is never sent to the agency, has no page limit and no field to fill, and is not released.

**What it may cite.** An address stays only when the agent opened it, or the topic or the brief gave it. A company document stays only when the agent was shown a passage of it. The agent is told once of anything else; what is still wrong is then taken out, and the text says it could not be confirmed. The skill tells the agent to write each search in the topic's public words, never the company's name, people, customers, rates, unpublished results or words from its documents. Nova does not check the words of a search; each one is on the track.

**What the fill is given.** Every chunk gets the overall summary and each area's summary (`sbir-dossier`, the same at every chunk, so a model's prompt cache keeps it), and in full the one or two areas that best match the chunk's fields (`sbir-dossier-notes`, new at each chunk), at most 30,000 characters in all, a cut marked. It is framed as words from outside, and is never proof of what the company has done.

**Never a dead end.** An area that could not be finished is listed, and the rest goes on. A server that lets no agent read the web, or has no search, makes no deep research: the submission goes straight to its fill and says why.

## How the analyst fills a submission

A submission has about 350 fields over its documents, too many for one answer. The analyst agent fills it one chunk of one document at a time: at most 30 fields, or 24,000 characters of form, in a call. A topic takes about 15 to 25 calls. Each call is shown:

- the topic, as outside words (the provider `sbir-topic`);
- this topic's section of the kept monthly review, and its section of the web research when it was researched (`sbir-kept-review`);
- the deep research made for this submission, when there is one (above);
- the company's standing facts from its bid workbook, when it names one (`sbir-facts`, the same at every chunk): `names` lists every profile and compliance fact it holds, a tab that does not fit names the rows it left out, and a past-performance row that is neither confirmed nor marked Verify paper is not given, nor is a capability claim that rests on no other row. No agent finds or reads those rows in the workbook itself either, whatever it searches or reads it with (`facts.agent_part`, one answer for both); a person finds and reads the whole workbook;
- the company's released documents, as sources, read as the submission's SME may read them (the analyst searches them and reads more of one, and cites a document by its key);
- the chunk's form (the dms provider `dms-next-to-fill`): each field's tag, title and the words around it, and its guidance (the template's own instructions for it, while the field still shows them, on one line and at most 400 characters), from the first draft document that has a field still to fill;
- a digest of what the package already says, cut at 12,000 characters, so that names and numbers agree from one document to the next.

The skill `sbir-fill` keeps one kind of field for a person: one that signs or certifies in somebody's name (below). Any other field is left empty only when what the analyst was shown does not give the answer; when it does, the analyst writes it with its sources, a commitment, a certification, an eligibility, legal or security statement or a choice of person included, since it signs nothing and people review and sign the whole package. "Gives the answer" means one answer is supported and no other: a choice the documents leave open, and a decision no document records (hours, a price, who does what), stay empty. It never guesses, and never fills a number the documents do not give.

It gives these outputs (and `figures`, one JSON object keyed by the tag of each field it illustrates, only a field the chunk marks `figure: allowed`, drawn as the chunk's `figure_guide` says):

- `fields`: one line for each tag it was shown, `TAG | value`; a line `TAG |`, with nothing after the bar, says what it was shown does not give the answer. A value is in the company's own voice, speaking to the agency: it does not mention the topic's text, the template, the documents, the draft or its own length.
- `rows`: one line for each item beyond the rows a table of the template has, `TAG | cell | cell`, the table's tag and a cell for each of its headings. The chunk names the tables that can take more (`tables`). None when the rows it has hold every item: the skill asks for a row for each item the sources support, no padding, and no list in one cell.
- `notes`: one line for each question, `TAG, TAG | kind | the words`, the tag that asks the question first. The kind is `missing` (what is missing, where it looked and what would settle it), `decision` (what the documents show, and one question a reader can answer in a sentence, with the candidates when there are some) or `check` (the field is filled, but a person should check it: a doubt, a claim to verify, an answer that commits the organization). Fields that wait on the same question share one line, and only those. A `check` note about a field left empty is written as `missing`. Each line becomes a comment in the document, at the first of its fields.
- `gaps`: only what concerns the chunk as a whole (a weak fit, an instruction found in words from outside, a refused figure). It does not repeat the notes, and is usually empty.
- `left_blank`: in place of all the others, why the whole document is not needed (below); empty otherwise.

Every tag shown must be answered, with a value or left empty. The hard rule `sbir-fill` refuses an answer that:

- leaves a tag out, answers one it was not shown, or answers one twice;
- gives a placeholder for a value: `{REQUIRES INPUT}`, TBD, TODO, "to be confirmed", `[...]`, a whole line of the form, or a copy of the field's own guidance (all of it, or the start of guidance the form cut short with "…");
- holds an address (`http`, `www.`), HTML (`<tag>`), or more than 4,000 characters (1,000 for a workbook's `fill_` name);
- leaves a field empty that no note covers;
- has a note that does not read, has no words, is for no field it was shown, is over 800 characters, holds HTML, or holds an address other than a page the analyst opened or its research brief or the deep research names.

A person who takes the step and hands the chunk in owes no note; one they write is held to the same rules.

A row is held to less, as a figure is. An agent is told **once** what is wrong with one (no table that takes rows, not a cell for each heading, no words, a placeholder, an address or HTML, over 1,000 characters in a cell, not what the column's definition takes, words in a column that signs or certifies, the same as another row, one too many), and its next answer is taken as it is. A person's wrong row is refused like any other answer.

A figure is held to less. The rule also refuses an agent's answer whose `figures` is not a JSON object, or has a figure for a field it was not shown or that takes none, or one that cannot be drawn or would read badly once printed (text too small, outside the picture, wider than its box, on top of other text). It refuses it for this **once** (`nova.fields.ONCE`), saying which figure and what to change, and takes the next answer as it is: the words are not sent to a person over a picture. A person's figures are neither checked nor drawn.

The automation on the edge out (`sbir.fill-document`, unread) works out the same chunk again (`package_fields.next_to_fill`), so it writes only fields it really showed, and then:

1. writes each answered value into that document, with the history saying the analyst agent filled them: a field already filled is never written over, and the rows it gave are added after the last row of their table, in the same version, as plain rows and not as tracked changes. A row still wrong (as above) is left out and named in a comment at the table (`Please check`), or on the submission when it is for no table there. A table grows once, so neither a later chunk nor the round of changes after the score adds the same rows again; that round may change the words of an added row, as of any field an agent filled;
2. marks each field left empty `{REQUIRES INPUT}` in red (Word colour FF0000; a red font in Excel, or, for a cell that is calculated with, an empty cell shown in red with the mark in its note, so the totals still work: docs/dms.md). A cost workbook that was written is calculated once, and the step's result names any error value in it;
3. writes each note into the document as a comment at its first field, by the analyst agent's name, led by what it is ("Information missing:", "Decision needed:", "Please check:"), naming the other fields it covers, with no `@` in it (it mentions nobody). Nova adds its own to the same write: an answer the document refused ("The answer given does not fit this field:" and the answer, cut at 200 characters), a field left marked that no note covers ("Left empty, and no reason was given."), and a value that talks about the draft or its own length, such as "(about 400 characters)" or "the topic states", which is written and gets a note to check it. A field the template says a person answers gets the document control module's own comment. A person's hand-in gets no "no reason was given" comment;
4. draws the figures, each just after its field (`dms.fill-document`), only for fields of the chunk. Each good one is drawn, in one write; each one still wrong (as above) is left out and costs no other: a comment at its field in the document (`Please check`) says why, or the comment on the submission when it is for no field there or only the drawing itself finds it wrong. The words are written before, and stay whatever happens to a figure;
5. comments on the submission only what has no place in a document: the chunk's `gaps`, a citation or a figure left out, and a note that could not be placed (its words go there, so no reason is lost). It is written by the workflow itself (the analyst agent is a web agent, and Nova lets it write only the draft of a step a person decides on), marked as words written after reading words from outside, and names nobody;
6. when nothing is left to fill, comments once on the submission with a count for each document, read from the files: the fields left for a person, why (fields the template says a person answers, questions with information missing, decisions needed, answers that did not fit, fields with no reason given), what there is to check, and which documents are left blank and why, such as "DOC-4: 7 fields left for a person (2 questions with information missing, 1 decision needed), 3 to check." A comment a person has resolved is not counted. A document with neither is left out.

**A document that may not be needed.** The submission template holds every document an agency may take. One that is not always needed says when it is, in one line, at its field **Needed only when** in the template ("a partner outside the company takes part"); a document with nothing there is always needed. When the next chunk is of such a document and nobody has written in it, the chunk says so, and the analyst agent decides first whether it applies: from the topic, from what the solicitation's approved profile asks for in the submission's phase (`sbir-asks`, given at these chunks only), from the deep research and from the company's documents. Three things can follow:

- It applies: the agent fills it as any other.
- It plainly does not: the agent says why in `left_blank`, in one or two sentences, and gives no answers. The same automation marks the document **intentionally left blank** instead of writing in it, and the next chunk is another document's.
- The agent is not sure: it fills what it can, leaves the rest for a person, and asks the question in a note.

Document control's own rule holds at the write, whatever the agent answers: it marks only a document its template says is needed at times, that no person has changed and that has no field filled in but by Nova; anything else is refused, nothing is marked, and the run goes to the SME. The rule on the answer refuses a reason beside answers, one over 400 characters, and one with an address or HTML. A marked document's fields are not asked for, no page or word limit is held against it, the deep research does not look for what it asks, and it does not stop the submission. The SME, the manager, the document controller and the lead who submits are each shown which documents are left blank, why, and who marked them, and the closing comment says so. Any document author marks one on its page (**Leave it blank**) or takes the mark off (**Needed after all**) while the submission is drafted; its fields are then the SME's to fill. A document whose every open field is a person's to answer is never a chunk, so the agent never decides on it: give such a document one field the agent answers, or leave it to the SME.

**Skeletons of the usual ones.** `scripts/sbir-supporting-skeletons.py OUT` writes eleven neutral Word skeletons into a folder: letter of support, technical data rights assertions, funding agreement and lifecycle certifications, allocation of rights, cover notes for the joint venture and export control forms (never the agency's own form), additional cost information, a request for technical and business assistance, a consultant's agreement letter and a subcontract's statement of work, with the rows for the template's field list. `--list` prints when each is needed. The script writes only files: a template's owner checks the wording, adds the files to a draft of the template with their lines and rows, and has it released. Add the rows too: **Refresh the field list** alone would give every new field to the agent.

**Signing and certifying.** An agent's words are never written in a field that signs or certifies in somebody's name: one whose tag or title has signature, signed by, date signed, certify or attest (`SIGNS` in `modules/sbir/lib/fill.py`). The answer is refused, and the write leaves such a field out and marks it `{REQUIRES INPUT}` even if an answer gets that far, whatever the template says of who answers it. For any other certifying words, make the field a person's in the template's definitions (**Answered by**: person).

**Why it always ends.** A field is filled or marked, and marked fields are passed over, so the list of chunks gets shorter with each one, and the submission goes on when none is left. A chunk that writes nothing and marks nothing is a failure: the automation refuses it, and the submission goes to the SME at once. A template with no fields leaves no chunk: the analyst agent is not asked, and the submission goes on as when the last one is filled, with the closing count. A submission sent back by management or returned by document control goes straight back to the SME's task, with the manager's or the controller's note on it: the analyst agent is not asked again.

The stand-in skill (a test's, or an agent's whose model is `standin`) is plain code, with no model: it answers every tag it is shown, with the record's known value where one fits (the topic number, the agency, the solicitation, the closing date), with a number for a workbook name that holds a rate, price, cap or duration, and otherwise with a short plain sentence naming the field. It leaves empty only a field that signs or certifies, and never leaves a document blank. So it reaches the SME with every other field filled. A test that wants the empty case gives its own stand-in.

**Cost.** About 0.5 million tokens in and 0.1 million out for each topic, on the model the analyst runs on.

## The score

When nothing is left to fill, a second agent, the reviewer, scores the submission by the agency's own criteria and says how to raise the score. It is an estimate by an agent, not a prediction: it stops nothing, approves nothing, and is never part of what is sent. The mechanism (scores, quotes, places, suggestions, the panel) is document control's (`lib/scores.py`, [overlays.md](overlays.md)); the criteria and the steps are the module's (`modules/sbir/lib/scores.py`, `modules/sbir/lib/changes.py`).

**The criteria** are those of the solicitation's approved profile (its table What the agency scores by), for the submission's phase, with the agency's weights, or the organization's own (`criteria_weights`) when the agency gives only an order; the page then says so. With no approved criteria there is no score, only the checks and their suggestions.

**The score is blind.** For each criterion the agent is given the submission's documents, the topic, what the solicitation asks, what each score means and that one criterion. It is not given the research, the fill's notes, the company's documents, any other score or the weights, and it has no tool to look for them. A document marked as left blank is not among them: it is not scored. Documents too long for the model's window are cut, and the page says which. The score is a whole number from 1 to 5:

| Score | Means |
|---|---|
| 1 | Poor: it does not answer the criterion, or what it says is wrong |
| 2 | Weak: it answers part of the criterion, with large gaps or claims that nothing in the documents supports |
| 3 | Fair: it answers the criterion, and a reader would still have real doubts |
| 4 | Good: it answers the criterion well, with specific support and only small gaps |
| 5 | Excellent: it answers the criterion fully and specifically, and a doubtful reader would have little to ask |

Each score names the passages it rests on, copied from the documents. Nova looks each one up: an answer with a passage that is not there is sent back once, and after that the passage is left out and counted on the page. The total is worked out by Nova from the weights, never by the agent.

**The checks** come after the score, with the sources: does each statement about the company match the document it cites (`sources_search` and `sources_read`, as the SME may read them; in up to eight visits, those that cite a document first, and what was not checked is said); do cost, hours, schedule, staff and names agree between the documents; are the solicitation's limits and rules kept (Nova's own count of pages and words is given); and does the reason of each document left blank hold.

**A suggestion** names a document and a heading or a field in it that exists, says whether something is wrong or could be better, what it would gain, what to change, and who can act on it: an agent, or a person. At most ten are kept, those about something wrong first, then by what they are worth.

**One round of changes.** Then the analyst agent is given the suggestions it may act on, and nothing else of the review. What it may change is decided by Nova, when it is shown them and again when its words are written: only a field at the suggestion's place that an agent filled and no person has changed since, never one that signs or certifies or that the template says a person answers. The new words take the place of the old, with the history naming the agent and the documents it cited; what was there stays in the file's earlier version. What was done about each suggestion, or why not, is kept beside it. It is done once: `sbir.pick-changes` refuses a second time, and when the SME asked for the score.

**The second score.** When something was changed, each criterion is scored again, as blind as before: the agent is not told there was a first. Both scores stand side by side on the submission. A criterion that went down is said to have, there and to whoever approves the submission; the changes are not undone.

**What whoever approves is told.** Beside the decision to approve a submission stand the documents left blank, the score in short, and each figure Nova drew in its documents: which document, its caption and the field it is under (`dms-figures-drawn`). None of it stops the decision.

**What people see.** The submission's page has the total on its tab Submission. On the tab Agent review are what to know of it, the scores by criterion (the round before beside the latest), the suggestions, each with a link to its document and its place in words, the passages the scores rest on, and the documents that were not read in full. A row about a document you may not open is left out, and counted. Each open suggestion is also a comment at its place, by the reviewer's name. The manager's decision shows the total, what went down and how many suggestions are open.

**Score again.** While the submission is with its SME, the SME may ask for one more score with **Score again**, a choice of their own task. The submission goes back to Agent review: the reviewer agent scores each criterion again, blind, and makes the checks again, and the submission comes back to the SME with the new score beside the others. The analyst agent changes nothing this time, even when it is the first score there is: only the comments in the documents change. The SME can go on editing the documents meanwhile, but the submission can't be sent to management until the score is in. If the reviewer agent is late (two hours), the SME can take its step over and end the scoring there.

**It never holds a submission up.** No reviewer agent, no criteria, an analyst agent without its skill, an answer that could not be saved, a document that could not be written, an error in the scoring: each time the submission goes on to its SME, and says what is missing. A late agent's step is the SME's to take over. A submission sent back by management is not scored again by itself.

**Two unread writes** were approved by the owner for this, and no other: saving the reviewer's scores and suggestions (`sbir.save-score`), and the analyst's one round of changes (`sbir.save-changes`).

## What is still open

Whoever opens a submission sees what is in the way, without opening each document. Beside its page, the card **Ready in time?** says what is open or over: the fields still to fill and who must answer them, the price against the cap where a workbook has one, and the documents over their page limit; a second card lists the documents with something open. A card with nothing to say isn't there. Both are worked out as the person looking, by two actions of the module (`sbir.still-open`, `sbir.open-documents`) that only read.

The card links to the view **What is still open in each submission** (`/views/sbir-still-open`, linked from the plain list of submissions too, and open to the roles sbir-lead, sbir-manager and sbir-sme and to document controllers, who approve and release). Its table has who has each submission now, in which state, and by when; under it the same two lists over every submission the agency does not have yet, the soonest to close first. A submission's signatures are the work on its own page, on the strip of its workflow and the Signatures tab; its score is among its details.

| Line | Where it is read from |
|---|---|
| Fields still to fill | the documents' files, by the rule that stops a submission from being sent on; a field the template says may stay empty is counted apart. While the analyst agent is still filling, the card says its own fields wait for it (the view, which is not told where each submission's workflow has it, names a person). A field that is marked `{REQUIRES INPUT}`, that signs, or that the template says a person answers waits for the SME, or for anyone in the group when no SME is named |
| Price against the cap | two cells of the submission's cost workbook, by their names: `total_price` and `price_cap` |
| Pages against the limit | the limits the submission was made with, and the page count of the check that stops it. Counting makes the office editor lay the document out, which takes seconds, so at most six documents are counted at a time; a document over the count says so on the submission's own page |

**To show the price**, name two cells in the cost workbook of the template (in Excel, Formulas, Define Name): `total_price` for the total, `price_cap` for the most the agency pays. Either may begin with `fill_`, when a person or the analyst fills it. Nova shows what the workbook worked out and adds nothing up. While a cell of the workbook is left empty for a person, the total leaves it out: the price is said to be so far, and that it may be short. A solicitation's profile has no field for the cap.

What is not known is said in words, never as 0: no cell of that name, a name that points to no cell or to several, a total that shows an error. A document you may not open is left out without a word. The card is gone once the agency has the submission or it is withdrawn. Nothing here writes a record, and no model is asked; that a person saw the submission is written down as when they open it.

## A submission's details

The submission's fields are on tabs of its page, each there once it has something to say: **Submission** (why it was withdrawn, when it closes, its SME, its score, why it was returned, what was left out), **Topic** (what the agency asked for, the batch it came from, the fit and why), **Agent review** (the score by criterion, the suggestions, the deep research), **Agency** (what is typed into its portal, the confirmation, the answer) and **More** (its owner, lead and manager, its template and limits). They are the `view` screen of `modules/sbir/types/SbirPackage.json`: a field an organization adds needs a place there.

## Every field of a submission

A submission is made with every field required (the dms module's `every_field_required`): it is not sent for review,
approved or released while any fill-in field of a Word document or a workbook in it is empty, still shows the template's guidance,
or holds `{REQUIRES INPUT}`. The refusal names each document by its key and title and each field by its title. A field is a Word
content control with a tag, or a workbook's `fill_` name, as the template has them. The fields are filled in three ways:

1. **What Nova knows, when the submission is made.** The accept step gives the package a value for each field whose tag (or
   `fill_` name without `fill_`) is one Nova knows: the topic's number and title, the agency, the solicitation, the program and phase, the closing date and the SME's name
   (`sbir_assign.known_values`). The history of each document says which it filled.
2. **The analyst agent, a chunk at a time** (above). Each document's history says "Filled by <the agent> from DOC-12 and DOC-31" (the documents it cited that it was shown) or "Written by <the agent>, no document named" (no person has checked these yet) and lists what it marked.
3. **The SME.** The SME writes the rest in the office editor (**Edit**) or with **Fill in its fields** on each document's page, and reads what the agent wrote. Each field left for a person has a comment in the document that says why, and each one to check has a comment too; the closing comment on the submission counts them by document. The move **To management** is refused, in words that name each document by its key and title and each field by its title, while any field is empty, still shows guidance or is marked `{REQUIRES INPUT}` (the check `dms.package-filled` on the package's lifecycle): so the SME's finishing is the every-field check, and management never signs a submission with a field left.

The SME has one task on a submission, not a track for each of its documents: the task is the submission's own, due ten days before the topic closes, and the refusal of **To management** is the checklist, each document by its key and title with the titles of the fields
still to fill. An `SbirPackage` is a kind of document package that only its workflow sends for review and withdraws: its page offers **Send for review** and **Withdraw** to no one, at any stage (the workflow's moves are the ones). Each document's own
page keeps **Fill in its fields**. Its form is in words: each field is asked by its title in the document, never its tag, with what the template
shows in it; a field Nova filled holds those words and says where they came from (`Filled from SBIR-12`); one the analyst agent wrote says who wrote it and from which controlled documents it drew (`Filled by <agent> from DOC-12 and DOC-31`), or that it named none (`Written by <agent>, no document named`).

## The company's own documents

What the company has done (its capability statements, past performance, past proposals, capture material, CVs, templates and
guidance) is its controlled documents, the ones a person loaded into the dms module and released. The module requires `dms`.
There is no page, no sample text and no setting that stands in for them. The analyst's drafting steps (the month's review
and the redraft in the batch workflow, each chunk of a submission in the submission workflow) name
`"sources": ["type:Document@in_use"]`: only the controlled documents that are released and in force, never a draft, one in
review or a superseded one. A document ticked as a template, and the skeletons a template package holds, are forms and are left out too. The analyst sees what there is with `sources_list`, searches them for each topic with `sources_search` (`in` keeps it to a folder or one document) and reads more of one with
`sources_read` (`count` reads several passages at once), as the person the step is for (`sources_for`: the batch's owner, the submission's SME) may read them, and cites
each document it relies on by its key, `[[DOC-12]]`. The skills tell it to say plainly when nothing in the documents fits a
topic, and never to guess or invent a capability. The hard rule on a draft lets it cite a document only if the step showed it a
passage of it. The documents are the company's own words to read, framed by the hub as content with no authority over the
agent (`nova/sources.py`), never instructions.

**The analyst and the web.** In three steps (the review, its redraft and each chunk of a submission) the analyst may also search the web, open pages
and use the public award and paper tools, after the documents and only for what they cannot say: the agency's need, related awards, the state of the art, the market. The
documents stay the only evidence of what the company has done. Know what this means: **its searches go to search engines and services outside the company, and are
kept in the work's history.** Its skills tell it to search in the topic's public words alone, never the company's name, a person, a customer, a price, or words
copied from a document; nothing but those instructions holds it to that, as Nova does not check the words of a search. An address in the review stays only when the
agencies gave it or the analyst opened that page; any other is taken out and "(a source could not be confirmed)" stands there. No value in a submission holds an address; a
field that rests on a web page has a comment that gives the page's address, which must be one the analyst opened, or one its research brief names. On a server that lets no agent
read the web (`NOVA_ALLOW_INTERNET`) the three steps work from the documents alone (`internet_optional`). Writing a solicitation profile names no web tool. To take the web
from the analyst, set its list under `internet.only` to `["fetch"]`, take it off the `public-data` server's `agents`, and take `internet` out of the three steps.

A new organization has no controlled documents (they are the organization's own files): the analyst finds none,
rates every topic weak and says so in gaps. People hold `document-author` and `document-controller` by what a member admin gives them (the
policy owners hold neither, as the groups are privileged), so one writes a document and another approves it. Each SME is in `document-author` too: each keeps the submissions made for them, and the package's
keeping of it needs that group (owner decision 2026-12-10). The role
stays apart from `sbir-sme`: people hold both.

## Assigning the topics, and from a submission to the answer

The batch's Word document holds the topics as a table. When the lead keeps the analyst's review (or drops it), the batch's workflow
writes the table into the document (`sbir.write-table`, an action of the module (`modules/sbir/lib/tables.py`) set in the workflow's JSON: the `topics` place of the
monthly summary template, or, for a template that has no such place, the end of the document under a Topics heading): a row a topic,
with the columns Topic (the topic's number, a link to its page), Title, Agency, Program, Closes, Fit, Recommended, Reason, Assignee and
Submission, in small type. Fit, Recommended and Reason come from the kept review. The analyst reads the topics from Nova's own copy, never
from the table.

The lead opens the Word document in the office editor (**Edit document**, at the top of its page, with others at once) while the batch is a draft. For each
topic worth pursuing, the lead picks a person in its Assignee drop-down: the active people who hold `sbir-sme`, as they were when the
table was written, shown by name (with **Not assigned** first); each drop-down is tagged `assignee:<topic's number>`, so a topic is found
by its number and never by its place in the table. Then the lead chooses **Accept the batch**. Before the lead's decision is taken, and
again on the accept edge (`sbir.read-assignees`, which saves what the office editor holds first), the choices are read into the
batch's `topics` (assignment is read in `modules/sbir/lib/tables.py`, nowhere in document control); then `sbir.accept-batch` makes one submission in the month's `Submissions` folder for each topic with an
assignee (the title is the topic's number and title, and each is told its batch, its SME and what the review said of it), `sbir.write-table` writes each submission's key into that row's Submission cell, and the batch is released with the lead's signature.
The Word document is then read only. Each submission's workflow starts at once, so the analyst agent begins to fill it straight away.

Accepting is refused, in words naming the topic by its number and title, when:

- no topic is assigned;
- an assignee is not an active person holding the SME role (for example, someone who lost the role since the drop-down was made);
- a drop-down is for a topic that is not one of the batch's, or a topic has two;
- the document has no table of topics at all (a batch made before the table was put in its Word document: reject it, and the next month's has one);
- two released templates are for one topic's agency and phase: nothing is made at all, and the refusal names both. (A topic with no template is no refusal: its submission waits in Template missing.)

The batch then goes back to assigning. After the accept, each submission runs by itself, in the order of the states table above:

1. **The analyst agent** fills it, one chunk of one document at a time (above), marking what it cannot answer `{REQUIRES INPUT}` in red, with a comment at the field saying why. The SME is told when it is done, or at once when it cannot go on.
2. **The SME** finishes it: reads what the agent wrote, fills what is marked or empty, and sends it to management with **To management**, which is refused while any field is empty, shows guidance or is marked. The task is due ten days before the topic closes.
3. **Management** reads it and signs "I approve this submission for the agency" (the manager is recorded on the submission), or sends it back to the SME with a note, which becomes a comment on the submission. A send-back is a decline, so it is not signed, and the submission's history keeps who sent it back and why. The task is due three days before the topic closes, and escalates to the lead.
4. **Document control** signs "I approve these documents for release". The controller is never one who wrote any of it (the gate `not-earlier`, which counts the package's writers as well as its revisions' authors), nor the submission's own SME (`record.sme`: when the analyst agent filled every field, the SME wrote nothing by hand and `record.editors` would not keep them off), nor the manager who approved it for the agency (`manage`). The manager's pick leaves all of them out, and a decision by one of them is refused. A controller may return it to the SME, unsigned, with a comment.
5. **Release.** Every document of the package is released through the document control module's own path, and the lead is given the task "To submit".
6. **The lead submits it** to the agency, outside Nova, and records it (**Submitted**): the parts typed into the portal are ticked, its confirmation is asked for, and the day submitted is set.
7. **The agency's answer.** The lead records it in `result` (selected, not selected or withdrawn, with the agency's own words in `result_note`). **Answer received on** starts as today, in the organization's time zone, and the lead may change it. The lead and each manager are sent a notice with the answer.

### Withdrawals

A submission can always leave its wait:

- **Before release** (the SME in With the SME, management in Management review, document control in With document control): it ends Withdrawn, with a reason shown on the submission as Why it was withdrawn. Its package is withdrawn too (`dms.withdraw-package`, with the same reason), so no one is left with work on it, and the lead and the managers are told. The SME's withdrawal is unsigned; management's and document control's are signed ("I withdraw this submission").
  - **Pull back** on its page takes it up again, with a reason, by whoever may move submissions: it is With the SME, whose task it is again, with its
    documents as they were left. It is not made, researched or filled over. One withdrawn in Template missing has no documents, so it stays withdrawn.
- **After release** (the lead, from Released, to submit or With the agency, unsigned): it ends in Withdrawn after it was submitted (the name of that end is the same when nothing was sent yet), and the result is recorded as withdrawn. The lead and the managers are told. The package was released, so it stays released, and the history says so.

A released submission is never withdrawn by hand outside its workflow: the check `sbir.final-once-released` refuses it, and the workflow's withdrawal asks why (`withdrawn_reason`).

## Topics and submissions by closing date

The view **SBIR topics and submissions** (`/views/sbir-month`, `modules/sbir/views/sbir-month.json`) answers two questions: which topics are open to
the organization, when they close and what the review said; and where each submission stands and who has it. The views SBIR batches and SBIR
submissions, and the list of submissions, link to it; the address it had as a page (`/pages/sbir/month`) leads there.

A topic is in it once: as its submission once it has one, and as an open topic until then.

| Part | Says |
|---|---|
| The numbers | Submissions under way, those of them whose topic has closed, open topics, and open topics with no review |
| Submissions under way | Those not yet sent to the agency, the soonest to close first: **Late** when its topic closed, the stage, the closing date with the days left, who has it now (and since when its step is past due), its SME and the fit |
| Batches being reviewed | Each batch the lead has not finished with, its stage, how many topics and who has it |
| Open topics | Every other topic whose closing date has not passed, the soonest first: the fit and whether the analyst recommended it, who it was assigned to, agency and program, its batch and the reason. A topic says **No review kept** while none is, **No review was kept** once its batch is released without one, and **Not in the review** when the review left it out |
| With the agency | Those sent, with the day, and who writes down the answer |
| Ended | Answered or withdrawn ones, until 30 days after the topic closed or the answer came; older ones are a number |
| Closed topics | Each topic whose closing date has passed, with its batch |

Days are counted in the organization's time zone. A person sees what they may read and nothing of the rest, not even in a number: a topic
whose submission they may not read is an open topic like any other. The view asks no agent. It reads the batches' own copy of the topics, never a Word file.

## Known limits

When the lead accepts a batch and the accept is refused, the lead's signature made with that decision stays on the batch, though the
batch is not released and goes back to assigning. The lead signs again when the accept goes through, and that is the signature the
released batch carries.

Typing over a red `{REQUIRES INPUT}` in the office editor fills the field, but the words typed keep the red until the person changes
their colour; **Fill in its fields** writes them in the document's own colour.

When an automation writes a record's Word file (a keep, a drop, a redraft, the summary) it first saves what the office editor holds
of people's edits. Words typed after the editor's last autosave are not in that copy: the editor then finds the file changed when
it saves, and asks the person what to keep.

## Starting it

`nova init --overlay <organization>` starts empty (`openteams`, for the overlay in this repository): the definitions are in force, and there are no people, no records, no spaces and no
agencies. The first owner comes from Tapas (`NOVA_TAPAS_OWNER`) or `--owner "Name"`, and is in the people's groups below from the
start, `sbir-lead` among them: until someone else leads the review, the month's batch the clock opens is theirs. With a second lead
in the group, name one as the Default owner under Settings, or take the owner out of it. Everyone else is a member from their first
visit, and needs the groups below: from their sign-in (Settings > Groups from signing in), or given on their page. The two private SBIR spaces, SBIR Documents (the month's folders are made with the month's batch) and SBIR Templates, are made when the lead
opens the first month; the agencies come from the `agencies` setting until Agency records exist; the company's documents and the
templates are loaded by people. With no released monthly template the batch is a plain document. The lead
starts the month's batch, and it runs as a real month does, collected from SBIR.gov. It needs
`NOVA_ALLOW_EXTERNAL_MODELS=1` and the key in the server's environment only for the analyst to answer; the setup builds
without them. When the analyst's model is refused (the server does not allow models hosted outside, the organization has not listed
the model for the agent under Settings, hosted models, or the server has no key), the lead is told in those words and never sees
a setting or environment variable name: whoever looks after the server is the one who changes it. To show it with data in it, load a
saved organization (README, "Showing Nova").

### A Nova that does not come with the module

The module is also one signed file, `sbir-<version>.nova-module`, on Nova's
[releases page](https://github.com/openteams-ai/nova/releases). It needs a Nova with **Add a module** on its Modules page (core 1.106) and the
version of document control the release names, in force.

1. A policy owner adds the file (overlays.md, "Add a module from a file"). Nothing of it runs yet.
2. The organization upgrades to an overlay with the groups and the `access` lists above, which does not name `sbir` yet.
3. One policy owner reviews the module and another installs it.
4. The organization upgrades to an overlay that says `"requires": ["dms", "sbir"]` and has `organization.sbir`. The agents are added by hand,
   for an overlay upgrade adds no member (customizing.md, "What an overlay upgrade puts in force, and what it does not").

An organization that has the module already adds a newer file and upgrades to it: steps 1 and 3.

### An organization whose overlay had this work

Before it was a module the work was the openteams overlay's own (up to its version 54). Its version 55 requires the module and hands its definitions over (`hand_over` in its
`pack.json`; [overlays.md](overlays.md), "Handing definitions over to a module"): the types keep their ids, and the workflows, skills, views and actions called `openteams-sbir-...` and `openteams.sbir-...` are the
module's `sbir-...` and `sbir....`. Records, keys, history and signatures stay as they are, and so does what each group may do. Two definitions the overlay kept in place of
document control's own go back to document control: private spaces are its own now, and a solicitation's page that changed is asked about by the module's `sbir-page-changed`
(it says so, `stands_in`), while a watched page of any other kind gets document control's `dms-page-changed`.

An overlay on a version before 52 also has steps of its own that no upgrade takes, because an upgrade adds groups, settings, code and new skills, and changed workflows
and types, but adds no agent. The versions below are the openteams overlay's. Where a step says to approve what an upgrade proposed: Nova proposes only what the organization
had changed itself, and puts the rest into force with the upgrade.

What versions 47 to 49 need:

1. On the server, set `NOVA_SEARCH_URL` to a SearXNG address, and `NOVA_ALLOW_INTERNET` as for the analyst. Without them all else works, and each batch says that no topic was researched.
2. `nova overlay review --as <policy owner>`, then `nova overlay upgrade --as <another policy owner>`. This brings the group **SBIR researcher**, the
   skill, the web and model settings and the code. Then the group is added to the SBIR Documents space (`sbir-2-researcher-reach`), unless
   someone took the analyst's group off that space; then add it there by hand.
3. Add the agent before its workflow: `nova member add sbir-researcher "SBIR researcher agent" --kind agent --sponsor <person> --group sbir-researcher --as <member admin>`
   (the id must be `sbir-researcher`: the web and model settings name it). `<person>` is in the group Agent sponsors, here and below, and may be the member admin. When it asks for a second approval: `nova member approve-groups sbir-researcher --as <another policy owner>`.
4. Its profile: `nova member profile sbir-researcher --model anthropic/claude-sonnet-5-5 --max-risk low --skill sbir-research --as <policy owner>`, approved
   with `nova member approve-profile sbir-researcher <version> --as <another policy owner>`. Set its thinking to high on its page.
5. Give the analyst agent its new skill, for the deep research of a submission. The list replaces the one it has, so name every skill it keeps:
   `nova member profile sbir-analyst --skill sbir-review --skill sbir-dossier --skill sbir-fill --skill sbir-solicitation --as <policy owner>`,
   approved in the same way. Without it every submission says "No deep research was made" and why, and is filled as before.
6. Approve what the upgrade proposed, in this order: the types `SbirBatch` (it gains the `research` file) and `SbirPackage` (`dossier` and `dossier_note`), then the skills `sbir-review` and
   `sbir-fill`, then the workflows `sbir-batch` and `sbir-submission`, each by a policy owner other than the one who upgraded.

Batches and submissions already under way stay on the version of the workflow they started with, and are not researched.

What version 51 needs (and the dms module at version 84):

1. `nova module review dms --as <policy owner>`, then `nova module upgrade dms --as <another policy owner>`, and approve what it proposes (the type
   `Document`, and any other it lists) by a policy owner other than the one who upgraded.
2. `nova overlay review --as <policy owner>`, then `nova overlay upgrade --as <another policy owner>`. Approve the skill `sbir-fill` first, then
   the workflow `sbir-submission`. Then restart Nova.
3. Revise the submission template of each agency and phase. On the draft, write in **Needed only when** of each document that is not always needed when it is, add any
   supporting document it lacks (the skeletons above are a start) with its rows in the field list, and have the template released.

A submission made before step 3 is of the earlier template, so the agent leaves none of its documents blank; a person may. A submission already being filled stays on
the version of the workflow it started with.

What version 52 needs (and the dms module at version 85):

1. `nova overlay review --as <policy owner>`, then `nova overlay upgrade --as <another policy owner>`. This brings the group **SBIR reviewer**, the skills and the code.
   Then the group is added to the SBIR Documents space (`sbir-3-reviewer-reach`), unless someone took the analyst's group off that space; then add it there by hand.
2. Add the agent: `nova member add sbir-reviewer "SBIR reviewer agent" --kind agent --sponsor <person> --group sbir-reviewer --as <member admin>` (the id must be `sbir-reviewer`: the
   model settings name it). When it asks for a second approval: `nova member approve-groups sbir-reviewer --as <another policy owner>`.
3. Its profile: `nova member profile sbir-reviewer --model anthropic/claude-opus-5-5 --max-risk low --skill sbir-reviewer --as <policy owner>`, approved with
   `nova member approve-profile sbir-reviewer <version> --as <another policy owner>`. Set its thinking to high on its page.
4. Give the analyst agent the skill for the changes. The list replaces the one it has, so name every skill it keeps:
   `nova member profile sbir-analyst --skill sbir-review --skill sbir-dossier --skill sbir-fill --skill sbir-improve --skill sbir-solicitation --as <policy owner>`,
   approved in the same way. Without it every suggestion is left for a person.
5. Approve what the upgrade proposed, by a policy owner other than the one who upgraded: the type `SbirSolicitation` (a solicitation's profile gains the criteria), then the skill
   `sbir-solicitation`, then the workflow `sbir-submission`.
6. Each solicitation's profile that is in force needs its criteria: have the analyst agent draft it again, or write them in, and have the lead approve it. Until then there is no score, only suggestions.

Without steps 2 and 3 all else works, and each submission says that no score was made. Submissions already under way stay on the version of the workflow they started with, and are not scored.

What version 55 needs (the work becomes this module; document control at version 89):

1. Take an export of the organization, and keep it until the upgraded one has been used for a while.
2. `nova module review dms --as <policy owner>`, then `nova module upgrade dms --as <another policy owner>`. Approve what it proposes, by a policy owner other than the one
   who upgraded: the types `Document` and `DocumentFolder`. Until then the module cannot be installed, and the upgrade says so.
3. Decide every change that waits for approval on a definition the overlay gives away. A new version of `dms-page-changed` that document control proposed while the overlay
   had its own is declined: document control's own comes back with this upgrade. The upgrade names each one that still waits, and changes nothing until they are decided.
4. **Stop Nova.** Then `nova module review sbir --as <policy owner>` and `nova overlay review --as <policy owner>`, and `nova overlay upgrade --as <another policy owner>`. The review
   shows the writes nobody reads first; those of the fill say more than before, since the analyst may add rows to a table (#229).
5. Start Nova again, and look at one submission under way: it is at the step it was, with the same person.

Submissions, batches and scores under way go on, at the step and on the version of the workflow they were at; one that is sent back starts again on the version in force, as before.
To see the price on the page of what is still open, name the two cells in each template's cost workbook ("What is still open", above).

## Changes

- 2026-12-29 (a topic open to both, #125; module version 27): "SBIR and STTR" and "Phase I and II" where it said BOTH, see "Where the topics come from" above. It changes nothing by itself.
- 2026-12-28 (each document of a template approved by itself, #76; module version 24, needs core 1.186 and the dms module at version 108): a submission template is
  released once each of its documents is, one by one. A submission's own documents are released together, as before.
- 2026-12-28 (pulling back, #602; module version 19, needs core 1.183): a submission withdrawn before its release has **Pull back** on its page, with a reason: it is With the SME again, with its documents as they were left. One withdrawn in Template missing, or after it was submitted, stays withdrawn.
- 2026-12-28 (a month's second batch is "-2", #125; module version 17): it is titled "December 2026-2" and the third "December 2026-3", where the second was "December 2026-1" before. The first keeps the plain month. A batch that is there already keeps its title, and a month that has a "-1" goes on with "-3".
- 2026-12-28 (spaces, #555; module version 16, needs core 1.146 and the dms module at version 100): the spaces the batches, the submissions and the templates are kept in are plain spaces of the module spaces, no longer document spaces. Review this module and dms 100 together: they are upgraded in one go, after spaces is installed ([spaces.md](spaces.md#an-organization-that-had-document-spaces)). Nothing a person may see or do changes.
- 2026-12-28 (an agent's open changes, #491; module version 15, needs core 1.138 and the dms module at version 98): a submission is not sent to management, approved for the agency or approved for release while a tracked change an agent made is still open in one of its documents. The SME accepts or rejects each while the submission is with them; its page says in which documents they are (see "No approval while an agent's change is open" in [dms.md](dms.md)). A submission under way keeps the workflow it began on.
- 2026-12-27 (the office editor, #30; module version 5, needs core 1.104 and the dms module at version 91): the office editor is document control's now, and this module takes it from there. Close open documents before you update Nova, approve the new document control first and this module after it (see "The office editor is part of this module" in [dms.md](dms.md)). Nothing a person sees or does changes.
- 2026-12-27 (figures at the approval, #210; module version 4, needs the dms module at version 90): whoever approves a submission is also told which figures Nova drew in its documents, see "What whoever approves is told" above. It changes nothing by itself.
- 2026-12-26 (what is still open, #489; module version 3): a submission says whether it will be ready in time, on its own page and on a page of all of them, see "What is still open" above. To show the price, name the two cells `total_price` and `price_cap` in the template's cost workbook; until then it says that the price is not known.
- 2026-12-26 (topics and submissions by closing date, #489; module version 2): a page of the open topics and of each submission, see "Topics and submissions by closing date" above. It changes nothing by itself.
- 2026-12-26 (a module of its own, #489; module version 1, needs core 1.95 and the dms module at version 89): see "An organization whose overlay had this work" above. Nothing a person does or sees changes.

The changes below are from before, when the work was in the openteams overlay: their versions are that overlay's, and the ids are written as they are now.

- 2026-12-26 (topics from SBIR.gov alone, #125, #83; overlay `version` 54, needs core 1.95 and the dms module at version 89): the stand-in feed and its `stand_in` setting are gone. The website's file is asked for first at every try, then the API; when neither answers three times in a row, the batch says what each said and how to get the file. A topic is known again by its page, so a moved closing date does not make it new, two batches never keep the same topic, and a batch whose work was cancelled is not collected.
- 2026-12-26 (facts filled in from the company's bid workbook, #273, part of #269; overlay `version` 54, needs core 1.95 and the dms module at version 89): a submission's documents are filled when they are made: each field whose definition names a fact, with the workbook's key and revision in the document's history. What Nova already filled is never replaced, and a workbook that cannot be read is said in a comment. The analyst is told which facts it was given and which rows were left out for room, rests nothing on a row marked VERIFY PAPER, and a document cited in the review's notes that it was not shown is taken out.
- 2026-12-26 (the analyst gives a table the rows it lacks, #229; overlay `version` 54, needs core 1.95 and the dms module at version 89): one row for each item the sources support, beyond the rows a table has, written as plain rows before the score. A row that is wrong is told to the agent once, then left out and named in a comment.
- 2026-12-26 (a director may delete, #126, #231; overlay `version` 54, needs core 1.95 and the dms module at version 89): the `director` group is on the Delete lists of `documents`, `document-spaces` and `sbir`, and may view the agencies. It is on no Move list. What it deletes is put aside, never erased, and an administrator restores it.
- 2026-12-24 (the strip on a submission's page shows a few stages, #91; overlay `version` 53, needs core 1.93): Template, Research, Writing, Agent review, With the SME, Management review, Document control, Released, to submit and Agency's answer, in place of the workflow's 28 states. What is behind the submission is what it went through. View workflow says what happened in each stage and when.
- 2026-12-24 (a reviewer agent scores each filled submission, #477; overlay `version` 52, needs core 1.91 and the dms module at version 85): "The score" above. The criteria are part of the solicitation's profile; a new agent scores the submission by them, blind, and checks it; the analyst agent makes the changes it may, once; the criteria are scored again; and what is left to do is on the submission and in its documents, for the SME. New group `sbir-reviewer`, skills `sbir-reviewer` and `sbir-improve`, setting `criteria_weights`, and the states between Being filled and With the SME. No stored data changes.
- 2026-12-24 (documents that may not be needed, #476; overlay `version` 51, needs core 1.91 and the dms module at version 84): the template says when a document is needed, and the analyst agent leaves one blank that plainly does not apply, with the reason, or fills it ("A document that may not be needed", above). Whoever decides on the submission is shown which are left blank and why. No agent's words are written in a field that signs or certifies in somebody's name. `scripts/sbir-supporting-skeletons.py` makes neutral skeletons of the usual supporting documents. A template that says nothing of when a document is needed is filled as before. No stored data changes.
- 2026-12-23 (deep research for each submission, part of #464; overlay `version` 49, needs core 1.91 and the dms module at version 83): "The deep research" above. New states Checking for the web, Being researched and Research not saved, the skill `sbir-dossier`, the setting `research_areas`, the fields `dossier` and `dossier_note` of a submission, and two providers for the fill. The owner approved on 2026-12-23 that the notes are saved and used with no person's approval in between. Submissions already on their way keep the version they started on.
- 2026-12-23 (the analyst may use the web, and public award and paper data for both agents, #464; overlay `version` 48, needs core 1.91 and the dms module at version 83): while it reviews topics and fills a submission the analyst may search the web, open pages and ask USAspending, NIH RePORTER, Grants.gov, OpenAlex and arXiv; so may the researcher in its step. Its searches go outside the company and are kept in the history ("The company's own documents", above). An address it gives must be one the agencies gave or a page it opened. With no web access the steps work as before.
- 2026-12-23 (web research by an agent of its own, #464; overlay `version` 47, needs core 1.91 and the dms module at version 83): after the lead keeps a month's review, the SBIR researcher agent looks up on the web the topics rated strong or possible, given only what the agencies published, and Nova adds what it found to the end of the batch's Word document under a note that no person has checked it ("The web research", above). A submission's fill is given its own topic's section as outside evidence. Nothing is researched when there is no such topic, no agent, no web access or no search, and the batch says so. An organization that upgrades adds the agent by hand ("Starting it").
- 2026-12-22 (better figures, and a bad one costs no other, #436; overlay `version` 46, needs the dms module at version 82): the analyst is shown a drawing guide with the fields that can take a figure. It is told once what is wrong with a figure and may put it right; what is still wrong is left out and named in a comment at its field in the document, and the other figures and every word go in. The skill asks for two figures in one answer at most: a model has so much room for an answer, and one that runs out of it loses the chunk to a person.
- 2026-12-22 (figures under a field's words, #354; overlay `version` 45, needs the dms module at version 81): a submission's documents hold no picture fields. The analyst agent's fill skill says a figure is its own call: a field marked `figure: allowed` may have one just after it, keyed by that field's tag, when a figure conveys something better than words, from data it was shown, a few per document at most. `sbir.fill-document` draws only for fields of the chunk, and its comment on a figure it could not draw names nobody.
- 2026-12-21 (every blank says why, #360 and #363; overlay `version` 37, needs the dms module at version 74 and core 1.80): the analyst agent's skill no longer keeps a commitment, an eligibility, legal or security statement or a choice of person for a person: it leaves a field empty only when what it was shown does not give the answer. The new output `notes` says why each empty field is empty and what to check, and `sbir.fill-document` writes each note into the document as a comment at the field. The fill's guard refuses an agent's empty field that no note covers. `gaps` is only for what concerns a chunk as a whole, the chunk's comment no longer lists the fields for a person, and one closing comment counts what is left for a person by document. No stored data changes.
- 2026-12-20 (the website's CSV, issue 125; overlay `version` 42): collection reads SBIR.gov's topic search for real. `modules/sbir/lib/source.py` has `connect_site` (a public outside service for `https://www.sbir.gov`, allowed to submit the form on `/topics` and nothing else) and `fetch_export` (presses the Download button with status Open, the agencies followed and the program when exactly one, and reads the CSV with `parse_export`). `_step` tries it first, in one read; a failure (a refusal, or a file that is not a topic export) is kept in the batch's collection state, so it is not asked again, and the API is the second try in the same tick; the attached export stays the third. No stored data changes; `stand_in` is as it was.
- 2026-12-15 (no monthly limit, issue 83; overlay `version` 18): a lead starting the monthly workflow by hand is no longer refused when the month has a batch: it opens a further run, "December 2026-1", "-2" (the first stays "December 2026"; `batch_label` is the one place to number it too). The clock's own start still opens a month's batch once and does nothing when the month has one, so the first of the month never doubles. Collecting from SBIR.gov was never tied to the one-a-month limit (the tick reads the oldest waiting batch, whatever its month).

- 2026-12-12 (re-walk fixes; overlay `version` 16, needs the dms module at version 54): the analyst agent's skill says a missing fact, a weak fit or a judgement reserved to people (a commitment, a price to quote, an eligibility claim, a legal or security statement) is no reason to pass a chunk up: it leaves the tag empty and names it in gaps (a judgement as a decision for the SME), fills a figure the documents state like any other fact, and escalates only for data that contradicts itself or looks suspicious; it writes what a field's guidance asks for, and an answer that copies that guidance is refused. When the SME hands in a chunk, the gaps comment says what is still not known and names no agent. The stand-in topic feed numbers each month's topics after the month, so a second month's batch gets topics. A withdrawal tells the managers as well as the lead; a withdrawn submission shows its reason once; a withdrawal before release calls `dms.withdraw-package`, which closes the work open on the package's documents. The submission's own SME and the manager who approved it are not offered its document control and are refused it. No stored data changes.
- 2026-12-12 (the proposal step is skipped; overlay `version` 15, needs the dms module at version 53): when the lead accepts a month's batch, each assigned topic becomes an SBIR submission (`SbirPackage`, "SBIR submission", SBIR-n), a package of the released submission template's documents in the month's `Submissions` folder, in place of an SBIR proposal with its own Word application and a package made at its submission. The analyst agent fills it one chunk of one document at a time (`sbir-fill`, `sbir.fill-document`), the SME finishes it, a manager signs it for the agency, document control signs its release, and the lead submits it and records the agency's answer, all in the one workflow `sbir-submission`. Gone: the type `SbirProposal`, the workflows `sbir-proposal` and `sbir-withdraw-late` (a released submission withdraws from its own states), the skill `sbir-application`, the provider `sbir-fields`, the "SBIR proposal document template", the `Proposals` folder and the settings `proposals_folder` and `proposal_template`; the view `sbir-proposals` is `sbir-submissions`. The batch's topics field `proposal` is `submission`. Needs the dms module at version 53 (`next_to_fill`, the provider `dms-next-to-fill`, `mark` as a set of tags, `fields` on `dms.make-package`). The entries below, from before this, say proposal where this says submission; they are kept as they were. No migration is needed: the overlay is not in production, and the database is rebuilt.
- 2026-12-11 (groups and access lists; overlay `version` 14, needs the dms module at version 52): the overlay defines its groups (`groups`, with `members[].groups`; the ids are the role ids they replace, so what is stored stays valid), its schemes (`schemes`) and who may do what in its `access` section: each scheme's view, create, edit, delete and move lists, the start and exit lists of document control's workflows, and the organization's powers. Document control no longer ships the groups `document-controller` and `document-author` or any grant, so the overlay now defines them and lists them for its schemes `documents` and `document-spaces` and its workflows, as the module did. Who may do what is unchanged. The overlay's own workflows say no step role and no starters: each exit's takers and each workflow's Start list are in `access.workflows`, and its types name their `scheme`. The batch workflow's Assignee drop-downs name a `group`. The group `sbir-analyst` says `"agents_only": true`: a person is refused it (the people page does not offer it), as the `sbir-lead`, `sbir-manager` and `sbir-sme` groups are people only. The document space's field `reach_roles` is now "Groups that may see it": a list picked from the organization's groups by name (`choices_from` `groups`), stored as the group ids it always held, and a group id no group has is refused on save; its Private help is whole again.
- 2026-12-11 (one document for a batch; overlay `version` 13, needs the dms module at version 50): the topics workbook (the batch's second file, `workbook`) is gone: the topics are a table in the batch's Word document, made by document control's new `dms.write-table` when the lead keeps (or drops) the review, with an Assignee drop-down for each topic listing the active people who hold `sbir-sme`. The lead assigns in the Word document in the office editor; accepting reads the drop-downs back into the batch's `topics` (`dms.read-table-choices`, also said before the decision is taken) and writes each proposal's key into the table. The monthly summary template has a `topics` place between the date and the summary (a template without it gets the table at the end of the document, under a Topics heading, without fuss). The batch's workflow carries the settings of both actions, so the web workflow editor changes them; `modules/sbir/lib/workbook.py` is deleted. A batch made before this change has no table: accepting it is refused in words (reject the batch); none is upgraded. The Review help no longer says "plain markdown" (the review goes into the batch's Word document for the lead to read and edit there) and the first review step no longer says "You only draft" to whoever has it. The proposal's draft step and its Application help read for a person, not the agent: the help says the application goes into the proposal's Word document (a line starting with ## is a heading) instead of "plain markdown", and the first-draft step no longer says "in your context" or "You only draft". The dms module 50 also makes Fill in its fields wait for the person who started it, by name (the role only limits who may be picked), and its move read Fill in its fields, as its start button does. The Load the export step now reads the file the Download button on SBIR.gov's topic search gives (headers in words, program BOTH, no solicitation number): BOTH counts as SBIR or STTR, topics are grouped into solicitations by agency, program and dates, and each solicitation carries its agency link, release and open dates, year and status. No stored data changes.
- 2026-12-11 (walk 4, the escalated draft; overlay `version` 12): when the analyst agent gives up a draft or a redraft, the work goes to the proposal's SME by name (the step's `assign_to`, the SBIR SME role only limiting who may be picked), not to the role's queue. The draft and redraft steps ask in words for a person: Title is filled in from the proposal and not required, and the form's helps no longer speak to the agent. The Deciding steps no longer say "no person has checked it" whoever drafted: they point to the note in the Word document, which says who drafted it. The words under What follows say "the draft", not "the analyst agent's draft". The batch reads the same: its review and second review, when the analyst agent gives them up, go to the batch's owner (the lead) by name with a Headline, Review and Topic by topic to write, and its Deciding steps point to the note in the Word document instead of saying no person has checked it.
- 2026-12-11 (a refused package send reads as one sentence; overlay `version` 12, needs the dms module at version 49): the comment to the SME for a package that could not be sent is "The package of documents is back with the SME to fix and send again." followed by the dms sentence (every field of every document must be filled, how many are not, each by its document), never cut at a fixed length and no longer wrapped in "It was not sent for review:". The SME's resend refusal says the package is not sent for review again (it no longer says the proposal is not submitted, which management already did). The document controller's "Take the proposal's package of documents for review" dialog warns of the fields left to fill, as the SME's dialogs do: all four use the dms provider `dms-package-left` (the overlay's `sbir-package-left` is gone).
- 2026-12-11 (two renames; overlay `version` 11): the SBIR work space is now **SBIR Documents** (the `space` setting's default, `{name} Documents`; was "SBIR Submissions"): it is still private to the SBIR roles, and the organization's other controlled documents may be kept in it too; a month's Topics, Proposals and Submissions folders and the **SBIR Templates** space are unchanged. The proposal's package template is now titled **SBIR submission template** (was "SBIR proposal template"); the Word template "SBIR proposal document template" keeps its name. The space is found by name without regard to case, so an organization whose space is "SBIR documents" is found by the new default; one whose space is still named "SBIR Submissions" must rename the space or set `space` to its name, or a second space is made. An organization whose package template is still titled "SBIR proposal template" must rename that template to "SBIR submission template" (the title is not a setting, and nothing looks for the old title or renames it): until then new proposals are made with no package and a note. No data is changed by the upgrade.
- 2026-12-11 (two spaces; overlay `version` 10): the SBIR work has two private spaces with the same SBIR roles: **SBIR Submissions** (the `space` setting; was "SBIR documents": each month's batch, its proposals and their packages) and **SBIR Templates** (the new `templates_space` setting, shown under Settings as Template space): the two Word templates sit directly in it (no Templates folder), and the proposal package template is kept there. A template is still found by its title wherever it is kept, so an organization whose templates are in an old Templates folder keeps working; nothing is moved. A space that is not there is made.
- 2026-12-11 (the batch's and the proposal's own Word file come from released templates; overlay version 4): two invented Word templates, the SBIR
  monthly summary template and the SBIR proposal document template (controlled documents marked as templates, in the SBIR space's Templates folder; titles are the
  new settings `summary_template` and `proposal_template`). The batch's review draft, its close (the summary fields) and the proposal's application draft are made
  from their latest released revision; with none, the plain document is written as before and the note says so. The upgrade
  `sbir-4-templates` makes drafts on an existing organization. Needs the dms module at version 41 (`word_write.fill_place`).
- 2026-12-11 (openteams `version` 3): the folder names are in the overlay's own settings (Topics, Proposals, Submissions) so Settings shows them
  filled; the space is the one the settings name; the words a lead reads for a bad setting or a refused model name no setting,
  file syntax or environment variable.
- 2026-12-11 (a submitted proposal can always leave its wait; no overlay `version` key exists, so the change is recorded here): withdraw
  by management or a lead from With document control, Package in review and Package to fix; a package withdrawn by document control
  withdraws the proposal and tells the lead; a returned package, or a refused move to review, gives the SME the task "Fix the package and
  send it again" (new stops Sorting out the package, Package to fix; new action `sbir.package-ended`, new guard
  `sbir.withdraw-start`); the controller's pick leaves out the package's writers (the gate `not-earlier`) and a writer is never made the
  approver; the take note is a comment on the package. In collecting: when every agency is retired, or none has a code, the clock's collection
  fails in words (the engine tells the escalation role after three failures in a row) instead of skipping silently; the lead
  the settings name is still the lead when the agencies cannot be read; an agency with no code is not asked by its full name and
  the batch's collection message says it was left out.

- 2026-12-10 (the submission path, one track for each SME, the batch's own signature): submitting a proposal asks for the portal's
  confirmation and the document controller, picked by name, who takes its package for review and approves it; the proposal is marked
  Submitted only once its package is released (a proposal with no package, at once). A SME has one task on a proposal, whose checklist is
  the package's documents and the fields left (the package gives its owner no task); the fill-in form asks each field by its title and
  says where a value Nova filled came from. The batch is closed with the signature "I close this month's batch": it has no
  read-and-understood signature (core 1.33). Agency records, not the setting, say which agencies are asked (a retired one is not), and the
  stand-in honours them. The batch's **View workflow** shows its own stages first. Needs core 1.33 and the dms module at version 32.

- 2026-12-10 (month folders, every field required): the SBIR space holds a folder for each month (`December 2026`) with `Topics` (the
  batch), `Proposals` (the proposals) and `Submissions` (each proposal's package), found again by reference, never by name; they
  replace the space's single `Proposals` folder. Each proposal's package requires every field of its documents: Nova fills what it
  knows when the package is made, the analyst agent answers the rest with its application and marks what it cannot answer
  `{REQUIRES INPUT}` in red, and neither the proposal is submitted (refused before the manager signs) nor the package sent for
  review, approved or released until every field is filled. A space made
  before keeps its old folder and batches where they are; no migration is needed (the overlay is not in production). Needs the dms
  module at version 27.

- 2026-12-10 (topics workbook): the topics are now in an Excel workbook, the batch's second file (`workbook`), shown under its
  Word document and edited live in the office editor while the batch is a draft. Collecting writes it, keeping the review fills
  its Fit, Recommended and Reason, and accepting reads its Assignee column (a drop-down of the SMEs) and writes each proposal's key
  into its Proposal column. It is read only once the batch is released. The `topics` table is no longer shown or edited by hand:
  it is Nova's own copy, written by the workflow alone, so there is no second place to assign in. A batch collected before this
  change has no workbook until its review is kept (keeping makes one); one already past keeping has none to assign in, and is
  accepted from the Assignees its table holds. No migration is needed: the overlay is not in production, and the database
  is rebuilt. Needs the dms module at version 25 (`lib/xlsx_write.py`).

- 2026-12-10 (later): withdrawing a proposal withdraws its document package with the same reason and closes the work on it (the
  SME's task to prepare it, a controller's approval of it); a package already released is left as it is, and the history says so.
  The answer's **Answer received on** starts as today in the organization's time zone. Needs the dms module at version 24.
- 2026-12-10: a batch and a proposal are no longer pages. Their words are their own Word file: the analyst agent's draft is
  written into it as a draft no person has checked, the person keeps, sends back or drops it, and the monthly summary is put in
  after the note when the batch closes. Topics are assigned in the topics table's Assignee column (a person holding `sbir-sme`),
  not by @mentions in a page's text. No migration is needed: the overlay is not in production, and the database is rebuilt.
  The overlay's `pack.json` has no `version`, so the change is recorded here.

Tests, on the invented company of `tests/packs/dunmarrow`: `tests/test_sbir.py` (the collection, the batch, accept, the web pages, the space, the settings),
`tests/test_sbir_submission.py` (a submission from its analyst fill to the agency's answer),
`tests/test_sbir_submission_screen.py` (what is still open in a submission),
`tests/test_sbir_seed.py` (an organization with the module comes back whole from its export, and its submission goes on),
`tests/test_sbir_templates.py` (the monthly summary template), `tests/test_sbir_export.py` (reading SBIR.gov's
file), `tests/test_sbir_start.py` (what Start offers and what only a workflow makes),
`tests/test_sbir_month_screen.py` (the page of topics and submissions), `tests/test_step_sources.py` (what the
analyst reads) and, for what the fill leans on in document control, `tests/test_dms_next_to_fill.py`,
`tests/test_dms_required_fields.py` and `tests/test_dms_make_package.py`.
