# From the monthly review straight to a complete SBIR submission

> Nova has no demo now (#83): what this plan says of `--demo`, a demo's people or its data is how it was then. An organization
> starts empty, and Nova is shown from a saved one (README, "Showing Nova").

Approved by the owner on 2026-12-12: "Yes once accepted build a full submission package."

The SBIR proposal step is skipped. When the lead accepts a month's batch, each assigned topic becomes an **SBIR submission**: a
package of the released submission template's documents, which the analyst agent fills, field by field, before anyone else
touches it. The SME then finishes it, a manager signs it off, document control releases it, and the lead submits it to the agency.

Everything SBIR stays in the openteams overlay. The dms additions are generic: nothing in `modules/` names SBIR.

Integration branch: `sbir-submission` (off main 8996567b). Each lane works in its own worktree and opens a small PR into it. Then
one CI run, and one browser walk on a fresh `init --overlay openteams --demo` with the stand-in analyst.

## 1. One record: SbirPackage, labelled "SBIR submission"

- `overlays/openteams/types/SbirPackage.json` stays `extends: DocumentPackage`, with:
  - label "SBIR submission", plural "SBIR submissions";
  - key `SBIR`, so SBIR-n numbering continues (plain dms packages keep DPKG);
  - order 51 and title `{title}`. The accept step writes the title as "<topic number> <topic title>".
- It takes the proposal's fields, with the same names, types, labels and limits as in `SbirProposal.json` today:
  - `batch` (reference SbirBatch, required, rel "from batch", back "Submissions picked from it");
  - `topic_number` (required), `solicitation_number`, `agency`, `agency_record` (by workflow), `branch`, `program`, `phase`,
    `close_date`, `link`, `fit`, `reason`;
  - `sme` (member of sbir-sme), `manager` (by workflow), `submitted_on`, `confirmation`, `result`, `result_on`, `result_note`,
    `withdrawn_reason`.

  `package` and `package_note` do not move: the record is the package.
- `workflow`: `openteams-sbir-submission`, in place of the package's dms-package.
- `made_by`: workflow `openteams-sbir-batch`, which says "accepting a topic in a month's batch makes its submission".
- Signatures:
  - the package's own "I approve these documents for release" (state review, document-controller, not_by record.editors) is
    restated;
  - "I approve this submission for the agency" is added (state review, the sbir-manager group);
  - the proposal had a withdrawal signature. If so, it becomes "I withdraw this submission".
- Lifecycle:
  - "Send for review" and "Withdraw it" are made `by: workflow`;
  - a submission is sent and withdrawn only by its workflow, whose withdrawal asks why (`withdrawn_reason`).
- Check: `openteams.sbir-final-once-released` (§4) covers SbirBatch and SbirPackage.
- `types/SbirProposal.json` is deleted.
- `views/openteams-sbir-proposals.json` becomes `views/openteams-sbir-submissions.json`. It keeps the same columns, plus status,
  and lists SbirPackage records.
- SbirBatch: the topics row's field `proposal` becomes `submission` (reference SbirPackage, label "Submission", help "the
  submission made for the topic when the batch was accepted"). The words of the batch type change from proposals to submissions.
- pack.json:
  - version `15`, requiring `dms>=53`;
  - `organization.sbir.proposals_folder` and its settings field go;
  - the group descriptions, member remarks and access remarks say submissions where they said proposals.

## 2. Workflow `openteams-sbir-submission`

Record SbirPackage. It starts when the package is made, in state `filling` (Being filled). The State column gives each state as the screen labels it, with its id.

| State | Status | Who | What happens |
| --- | --- | --- | --- |
| Being filled (`filling`) | drafting | the sbir-analyst agent | Step `fill`, skill `openteams-sbir-fill`. Context providers: `dms-next-to-fill`, `openteams-sbir-topic` and `openteams-sbir-kept-review`. Sources: released Documents, as `record.sme` may read them. Edge `filled` runs the unread action `openteams.sbir-fill-document` and goes to `next`. `on_fail` goes to `drafting`: if on_fail may not name a lifecycle state, add a stop `fill-stopped` for people only, which moves only to drafting. |
| Checking what is left (`next`) | drafting | automations only | `dms.package-fields` with `package: {{run.record}}`. Edge `more` (when its result's `next` is true) goes back to `filling`. Edge `done` goes to `drafting` and tells the SME. |
| With the SME (`drafting`) | drafting | task for `record.sme` (people only), due close_date − 10 days | Edge `to-management` goes to `review`. The lifecycle's `dms.package-filled` check refuses it while any field is empty, still shows guidance, or is marked. Edge `withdraw` goes to `withdrawn` (asks why). |
| Management review (`review`) | review (locked) | signed gate for sbir-manager, due close_date − 3 days, escalating to sbir-lead | `approve` (signed "I approve this submission for the agency") records `manager` and goes to `controller`. `send-back` (unsigned, with a comment) goes to `drafting`. `withdraw` goes to `withdrawn`. |
| With document control (`controller`) | review | signed gate for document-controller, not_by record.editors, record.sme and the `manage` step (the submission's SME and the manager who approved it never control it) | `approve` (signed "I approve these documents for release") goes to `approved`. `return` (unsigned, with a comment) goes to `drafting`. `withdraw` goes to `withdrawn`. |
| Approved (`approved`) | approved | automation | `dms.release-package`, then `released`. |
| Released, to submit (`released`) | released | task "To submit" for sbir-lead (people only) | `submitted` (asks `confirmation`, sets `submitted_on`) goes to `with-agency`. `withdraw` goes to `withdrawn-after`. |
| With the agency (`with-agency`) | released | task `answer` for sbir-lead | `accept` sets result `selected` and `result_on`, tells the managers, and goes to `selected`. `reject` sets result `not-selected` and goes to `not-selected`. `withdraw` sets result `withdrawn` and goes to `withdrawn-after`. |
| Selected for award (`selected`), Not selected (`not-selected`), Withdrawn after it was submitted (`withdrawn-after`) | released | (end) | |
| Withdrawn (`withdrawn`) | withdrawn | (end) | `dms.withdraw-package` with the reason (called on the withdraw edge before the move, for a withdrawal before release only), and the lead and the managers are told (`openteams.sbir-tell`, `managers`). A withdrawal after release is told the same way, and leaves the package released. |

Send-back and return are unsigned moves with a comment, as the declining rule requires. Approvals are signed. Groups are what
exits list. "Role" means group throughout.

Deleted workflows:
- `openteams-sbir-proposal`;
- `openteams-sbir-withdraw-late`, since a released submission withdraws from its own `released` and `with-agency` states.

In `openteams-sbir-batch`, the accept edge's titles and its `dms.write-table` columns say "Submission" with field
`submission`, where they said "Proposal" with field `proposal`.

## 3. How the analyst fills about 350 fields

Each call to the analyst fills one chunk of one document: at most 30 fields, or 24,000 characters of form. A topic takes about
15–25 calls. Each call is shown:

- the topic, as outside words (`openteams-sbir-topic`);
- this topic's section of the kept monthly review (`openteams-sbir-kept-review`);
- the company's released documents, through its sources;
- the chunk's form (`dms-next-to-fill`): each field's tag, title and the words around it;
- a digest of what the package already says, capped at 12,000 characters, so that names and numbers agree.

The skill `openteams-sbir-fill` has these outputs:

- `fields` (list): one line for each tag it was shown, `TAG | value`. A line `TAG |`, with nothing after the bar, means it
  cannot answer from what it was shown.
- `gaps` (text): what it could not establish.

Every tag shown must be answered, with a value or left empty. The guard `openteams-sbir-fill` refuses:

- a tag that is missing, a tag it was not shown, or a tag given twice;
- a placeholder value: `{REQUIRES INPUT}`, TBD, TODO, "to be confirmed", "[...]", or the field's own guidance words;
- an address (`http`, `www.`), HTML (`<tag>`), or a value over 4,000 characters (1,000 for a workbook `fill_` name).

The action `openteams.sbir-fill-document` is UNREAD, on edge `filled`. Its params are `fields`, `gaps`, `agent`, `by_kind` and
`outside`. It:

1. works out the same chunk again with `package_fields.next_to_fill(hub, pkg)`;
2. writes each answered value into that document with `fill_document(..., mark=<set of the empty tags>)`:
   - a filled field is never written over;
   - each empty one is marked {REQUIRES INPUT} in red;
   - the history says the analyst agent filled them;
3. comments the gaps on the package, when there are any;
4. returns `{"written": n, "marked": m, "document": "Document/<id>"}`.

When it writes and marks nothing, it raises, and `on_fail` takes the run to the SME, so the run never loops.

`next_to_fill` passes over marked fields, so each pass leaves fewer to fill.

The stand-in `openteams-sbir-fill` is deterministic and model-free. It answers every tag shown:

- with the record's known value where one fits (topic number, agency, solicitation, close date);
- with a number for a workbook `fill_` name that holds a rate, price, cap or duration;
- otherwise with a short plain sentence naming the field.

It leaves nothing empty, so the walk reaches the SME with every field filled. Tests pass their own stand-in to check the empty
case.

Cost: about 0.5M tokens in and 0.1M out per topic.

## 4. Overlay scripts after the change

`sbir_hooks.py`:

- **ACTIONS**
  - Drop: `write-application-draft`, `keep-application`, `make-package`, `release-package`, `package-missing`,
    `package-ended`.
  - Add: `openteams.sbir-fill-document` → `sbir_fill.act_fill_document`.
  - Keep: open-batch, load-export, stop-collecting, write-draft, keep-review, accept-batch, tell, write-summary.
- **PROVIDERS**
  - Drop: `openteams-sbir-fields`.
  - Change: `openteams-sbir-topic` and `openteams-sbir-kept-review` read the run's SbirPackage, where they read an SbirProposal.
- **UNREAD**
  - Drop: `openteams.sbir-write-application-draft`.
  - Add: `openteams.sbir-fill-document`, with params `["fields", "gaps", "agent", "by_kind", "outside"]`.
- **GUARDS**
  - Drop: `openteams-sbir-application` and `openteams.sbir-withdraw-start`.
  - Add: `openteams-sbir-fill` → `sbir_fill.guard_fill`.
  - Keep: review and start.
- **STANDINS**
  - Drop: application.
  - Add: `openteams-sbir-fill` → `sbir_fill.fill_standin` and `research:openteams-sbir-fill` → research_standin.
- **CHECKS**: `openteams.sbir-final-once-released` speaks of a submission, where it spoke of a proposal:
  - a released one stays released;
  - one is never proposed for superseding;
  - one is withdrawn only by its workflow, which asks why.

  The proposal's `check_package_filled` goes, because the lifecycle's `dms.package-filled` does the job.

The new script `sbir_fill.py` holds `act_fill_document`, `guard_fill` and `fill_standin`.

`sbir_assign.py`:

- `known_values` moves here from `sbir_release.py`.
- `act_accept_batch` makes one SbirPackage for each assigned row, through dms's make-package code (the same function
  `dms.make-package` runs):
  - template: the edge's param `template` (the batch workflow's accept step names "SBIR submission template", as the proposal's
    make-package step did, so it stays editable in the browser);
  - into: the month's Submissions folder;
  - `kind: SbirPackage`, `keeper` the SME, `every_field_required`, `no_task`;
  - `values` from `known_values`;
  - `fields`, the package's own fields: batch, topic_number, title, solicitation_number, agency, agency_record, branch, program,
    phase, close_date, link, fit, reason, sme.

  The dms action never fails a workflow on its own: it says what went wrong in a note. Here, a package that is not made raises
  instead, so nothing is made and the refusal says why.

  Each row gets `submission`. The package's workflow starts at once, so the analyst begins straight away.

Deleted:
- in `sbir_pages`, `sbir_guards` and `sbir_drafts`: the application code (`act_write_application_draft`,
  `act_keep_application`, `guard_application`, `application_standin`, `manage_decision`'s package check, `provide_fields`);
- all of `sbir_release.py`;
- in `sbir_templates`, the "SBIR proposal document template" and `proposal_values`;
- in `sbir_config`, `proposal_template` and `proposals_folder`;
- the Proposals folder: `month_folders` returns `{month, topics, submissions}`.

Kept:
- the monthly review: draft, keep, redraft, drop;
- the monthly summary template;
- the submission template.

## 5. Generic dms additions (dms 53)

In `modules/dms/lib/package_fields.py`:

- `next_to_fill(hub, pkg, limit=30, max_chars=24000) -> dict | None` returns the first chunk to fill, or None when no field is
  left to fill:
  ```
  {"document": "Document/<id>", "key": "DOC-n", "title": "...",
   "fields": [{"key": tag, "title": ..., "state": "empty"|"guidance", "context": "<words around it>"}],
   "left": <fields still to fill in the package>, "documents_left": <documents with any>}
  ```
  - The chunk comes from the first draft document of the package, in package order, that has a field which is empty or still
    shows guidance. Marked fields are passed over.
  - The chunk holds that document's first fields, at most `limit` of them, while their titles and context total at most
    `max_chars`.
- `package_digest(hub, pkg, cap=12000) -> str` gives the values filled so far, one `tag: value` line each, grouped by document,
  cut at `cap`.

Also in dms:

- `fill_file` and `fill_document` take `mark` as a bool or as a set of tags, for Word and xlsx. With a set, only those tags are
  marked.
- A provider `dms-next-to-fill`, in dms's PROVIDERS, for a run whose record is a DocumentPackage or a kind of one. It returns
  `{"found": bool, "package": key, "document": ref, "document_key": key, "form": <text>, "tags": [...], "digest": <text>,
  "left": n}`.
- The `dms.package-fields` result gains `next`, true while `next_to_fill` finds a chunk.
- `dms.make-package` takes `fields`: an object of the new package's own field values, which `{{record.<field>}}` may name. The
  kind's type validates them.

dms goes to version 53.

## 6. Lanes

All lanes are Sonnet, run in parallel, and each opens one PR into `sbir-submission`.

| Lane | What | Files it owns |
| --- | --- | --- |
| L1 | the dms generic additions, with tests | `modules/dms/**`, new `tests/test_dms_next_to_fill.py` |
| L2 | types, views, pack.json; workflows and the fill skill | `overlays/openteams/{types,views,workflows,skills}/**`, `overlays/openteams/pack.json` |
| L4 | fill scripts and hooks | `overlays/openteams/scripts/{sbir_fill,sbir_hooks,sbir_providers,sbir_guards,sbir_drafts,sbir_tell}.py` |
| L5 | accept and clean-up | `overlays/openteams/scripts/{sbir_assign,sbir_release,sbir_pages,sbir_templates,sbir_config,sbir_summary,sbir_demo,demo,upgrades}.py` |
| L6 | docs | `docs/openteams-sbir.md`, `AGENTS.md`, `docs/overlays.md`, `.claude/skills/add-overlay/**`, other docs naming proposals |

After the integration:
- L7a and L7b split `tests/test_openteams_sbir.py` between them;
- L7c covers the other tests that name proposals;
- then CI, then one walk: the lead accepts a topic, the analyst passes run, the SME finishes, the manager signs, the controller
  signs, the lead submits, and the outcome is recorded.

## 7. Progress

| Part | State |
| --- | --- |
| 1. One record: SbirPackage | Shipped on main db612165 (PRs #48–#64) |
| 2. Workflow `openteams-sbir-submission` | Shipped on main db612165 (PRs #48–#64) |
| 3. How the analyst fills about 350 fields | Shipped on main db612165 (PRs #48–#64) |
| 4. Overlay scripts after the change | Shipped on main db612165 (PRs #48–#64) |
| 5. Generic dms additions (dms 53) | Shipped on main db612165 (PRs #48–#64) |
| 6. Lanes, tests and docs | Shipped on main db612165 (PRs #48–#64) |
| Fixes from the re-walk: withdrawal (the managers are told, the reason shows once, `dms.withdraw-package` is called before release, the SME and the approving manager do not control their own submission's documents, the docs' rows) | In review |
