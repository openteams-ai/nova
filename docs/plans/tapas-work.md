# Plan: Tapas owns work records and workflows; Nova specializes them and views them as its DMS

Status: planned 2026-12-15, not started. Written for whoever implements it; read `AGENTS.md` first. Tapas code is
cited from nebari-dev/tapas `origin/main` at 78b4ca92 (2026-12-14), and Nova code from `main` on 2026-12-15. If lines
have moved, find the code by name.

## Why

Nova's workflow engine runs inside Nova's own process: `nova/engine.py` is 6.8k lines, about 15k with `workflows.py`,
`states.py`, `moves.py` and `models.py`. That placement causes three problems:

- **Automations can't use PowerShift's connectors.** Tapas lets only people, coding-agent apps and jobs with an
  approved `job-connectors` plan call connectors (D15, `internal/connectors/caller.go`). An ordinary app like Nova
  can't.
- **Automations can't spawn pods.** Work that needs its own container (a download, a long agent run, a checker) has
  nowhere to run.
- **Overlay code runs unsandboxed** in Nova's process (#27).

Goal: Tapas gets a generic **work** type and a workflow engine that accepts it. Apps such as Nova register
specializations of that type through an API. Clicking accept in Nova (or making any other move) is a call to Tapas.
Nova keeps the files and becomes a DMS viewer of Tapas work records. Workflows can then use connectors and spawn pods.

## Decided with the owner (2026-12-15)

| Question | Decision |
|---|---|
| How far the engine moves | Into **Tapas itself**, as a generic feature written in Go, upstream in nebari-dev/tapas. Nova is one app it drives |
| Tapas source changes | **Upstream PRs are allowed.** This reverses "Tapas's source is not changed" from `nova-in-tapas.md`. The upstream issue and spec are filed only once the owner has OKed their text |
| What Tapas owns | **Everything but the file bytes:** fields, state, workflow runs, assignments, comments, history and audit. Nova's DMS keeps files, document revisions and Collabora, and a work item links to them |
| Domain data | Apps **append metadata fields** to the generic type for their own needs. The fields are add-only and namespaced per app |
| How Nova acts for a person | Through a **delegated viewer token** (an upstream change). Signed moves go through a **Tapas signing step** |
| How types are defined | Apps **register types through the API**. Each change is approved by a person other than its proposer |
| Where people work | **In both places:** Tapas's Today page and generic work page, and Nova's document-centred pages |
| Whose connector account | **`nova-service`**, under job-connectors plans that a person approves |
| How steps change records | **They return writes**, which the engine applies through the type's guards in one transaction |
| Apps in workflows | **Everything is in v1.** Apps are a field kind and step arguments. Tapas's plans, WorkType registration and app release all run on the engine |
| Done when | It runs **locally** and re-executes the **whole SBIR workflow** twice in a row |

## What exists to build on

**Tapas** (no workflow engine, event bus or service accounts today):
- **Jobs:** `internal/model/job.go` `JobSpec`; `POST /api/jobs/{name}/run`; `RunView` outcome and outputs; the
  controller `internal/controller/jobs/reconciler.go`, which alone writes run rows.
- **Job connector calls** (#132, built): `model.JobConnectors`, the `job-connectors` plan, and the agent-helper
  sidecar (`internal/agenthelper`), which holds the token so the job's code never does.
- **Headless agent runs in jobs:** #133, still open.
- **Plans** (`internal/plans`, `internal/actions/proposal.go`): the one durable approval state machine, approved by a
  person in the browser.
- **The connector broker** (`internal/connectors/broker`): identify, authorize, OPA policy, propose, forward, record.
- **Identity:** the `X-Tapas-*` viewer headers (`internal/gateway/proxy/viewer.go`); the agent token broker
  (`internal/gateway/agenttoken`), the nearest thing to delegation.
- **Pages and API:** the Today home page; the `/mcp` server.

**Nova:**
- The job queue split: `Engine.job_start`, `job_call` and `job_finish`, with tokens and `step.late`.
- `nova/backends.py`, which already treats "what executes a block" as swappable.
- The outbox protocol (`nova/outbox.py`).
- `agents/runner.py:HttpClient`, which runs an agent entirely over the API.
- The returned-writes shape `{set, create, comment, output}` from `docs/plans/actions-editor.md`.

## Target shape

### Tapas: Work (new; Go; upstream)

- **The generic work type:** a fixed core that every item has: id, type, title, state, assignee, links, comments,
  history and audit. Tapas's engine, Today page and generic work page understand only this core.
- **App metadata fields:** an app specializes the generic type by appending its own fields, such as an SBIR topic
  number, an agency, a due date or a document class.
  - They are add-only: an app never removes or redefines a core field.
  - Their names are namespaced per app, so two apps never collide.
  - They are typed (a JSON-schema subset mapped from Nova's field kinds) and validated on every write.
  - Guards, conditions, required-on-edge rules, search and the generic page's form can read them.
  - Tapas stores them and never interprets them beyond their type.
- **`WorkType`**, registered by an app and versioned. It holds:
  - the app's metadata fields;
  - its states;
  - its edges, each `{from, to, when, groups, required fields, not_by, signed}`;
  - automations on edges, states and timers.

  Registering a type, or changing one, is itself a workflow (below).
- **`WorkItem`**:
  - its type and version;
  - app metadata (JSON, checked against the type);
  - its state;
  - its assignee: a named person, required on a hand-off;
  - links, including external refs such as `nova:document/<id>` with blob ids;
  - comments, history and an audit trail.

  Per `docs/architecture/patterns.md`, only `internal/store` writes SQL, and every write carries an audit row.
- **Moves API:** `POST /api/work/{id}/moves {edge, fields, assignee, comment}`, with `If-Match`. The engine checks
  guards, groups, `not_by` and required fields.
  - A signed edge returns a signing URL. The person confirms in Tapas (step-up), and the signature binds a hash of what
    they saw, as Nova's `_check_shown` does today.
  - Declining or sending back is unsigned and carries a comment.
- **Engine:** a controller reconciler that runs automations as durable runs, with retries, timeouts, timers and cron.
  Its step kinds are:
  - `write`: set, create, comment or move, through the same guards;
  - `job`: a pod, with its connector calls pinned by #132;
  - `agent`: a headless run (#133);
  - `connector`: one brokered call;
  - `app_call`: a call to the registering app's API with that app's credential, for app-specific checks and file work;
  - app steps (below).

  Writes informed by a connector or the web stay drafts until a person accepts them. This is Nova's current rule, now
  enforced in Tapas.
- **App hooks:**
  - Validation hooks: a synchronous `app_call` that may refuse a move. They replace Nova's Python `GUARDS` and `CHECKS`.
  - Events out: HMAC-signed webhooks to the apps that subscribe, delivered at least once and carrying event ids.
- **Delegated viewer token:** for apps that opt in, the gateway adds a short-lived token to each proxied request. Its
  audience is the work API and it is bound to that viewer. It is documented in `docs/architecture/contracts.md`.
- **UI and MCP:**
  - Today lists each person's assigned work across all apps.
  - The generic work page lays out the workflow strip with moves first, then the content, then details tabs, then
    comments. Its form is built from the type's schema.
  - MCP tools read and list work, and propose moves.

### Apps as arguments, and Tapas on its own engine

- **An `app` field kind:** a work item can name a Tapas app, pinned by image digest. App steps take it as their
  argument:
  - `app.launch`;
  - `app.redeploy` (to a digest);
  - `app.stop`;
  - `app.export`;
  - `app.run`, which runs a pod from app X's image with app Y as its argument, for example a checker or a review agent
    that examines another app.
- **Tapas's plans move onto the engine.** Each plan kind becomes a built-in work type, with workflows that keep the
  same approval rules. The kinds are start, stop, restart, delete, resize, attach-secret, detach-secret, connector-call
  (including the broker's held writes, `X-Javo-Hold`) and job-connectors.
  - `POST /api/plans` and the plan states (Pending, Applying, Applied, Rejected, Failed) remain as a compatibility view
    over work items, so shipped clients and MCP tools keep working.
  - `contracts.md` is updated in the same PRs.
- **WorkType registration is a workflow:** a person proposes, a different person reviews, and then the type is
  registered. The definition of this workflow ships in Tapas's code and changes only with a Tapas release, never
  through itself, so the chain has a fixed root.
- **App release is a workflow.** Nova's release, for example, runs:
  1. A new digest arrives.
  2. It is deployed to staging.
  3. An `app.run` selfcheck runs against it.
  4. A person approves.
  5. `app.export` of production.
  6. `app.redeploy` of production.
  7. A final check.

### Nova after the change

- **DMS:** documents, files, revisions, Collabora, templates, spaces and folders stay in Nova. A controlled document's
  lifecycle (draft, review, release) is a Tapas work type that Nova registers. Nova holds the bytes, and the work item
  links to them.
- **Specializer:** `nova types sync` turns overlay definitions (record types and their states/edges JSON) into
  WorkType registrations. Record fields become Nova-namespaced metadata fields. The add/narrow inheritance chain is
  flattened into one registered type per concrete record type. The registrations are then proposed for approval. What
  is SBIR-specific stays in the openteams overlay.
- **Viewer:** record pages read work items from Tapas with the viewer token, render the strip and fields, and call
  the moves API. Webhook events refresh Nova's search index.
- **Retired:**
  - the runs, items, inbox and automation parts of `engine.py`;
  - the in-process agent loop;
  - overlay `scripts/` ACTIONS. These become Tapas steps or `app_call` hooks, which closes #27.

  Nova's agents become `agent` steps that read their instructions from controlled Nova documents, with learning still
  off.
- **Mode flag:** `NOVA_WORK=tapas` runs the new path beside the old one until cutover.

## Acceptance: the SBIR workflow, re-run locally

The work is done when the owner can bring it up on the laptop with one command, run the whole SBIR workflow, reset,
and run it again.

`scripts/tapas-work-local.sh` (Nova repo) has these commands:
- **`up`:**
  - Builds a second local Tapas twin from the Tapas feature branch: a worktree beside the Tapas checkout, started with
    `JAVO_KEYCLOAK=1 JAVO_HTTP_PORT=8092 JAVO_KEYCLOAK_PORT=8093 make up`. The existing twin of powershift (8090/8091)
    is left as it is.
  - Applies the same settings as `scripts/tapas-twin.sh`: Keycloak sign-in, path mode, connectors, and the test
    accounts.
  - Deploys Nova from the working tree with `NOVA_WORK=tapas` and the openteams overlay, via `scripts/tapas-local.sh up`
    pointed at that twin.
  - Runs `nova types sync` and approves the resulting type registrations as a second person (laptop only).
  - Loads the real documents and the generic submission template into Nova's DMS. They come from the laptop's local
    data only and never enter the repo.
- **`run`:** starts the SBIR monthly sweep now instead of on its schedule.
- **`reset`:** clears the Tapas work items and Nova's database (a new scratch name), keeping the types and documents.
  `run` works again afterwards.
- **`release <digest>`:** takes a new Nova image through the app-release workflow on the twin.
- **`walk`:** a Playwright walk (`scripts/sbir_walk_tapas.py`, modelled on `scripts/tapas_walk.py`) as three test
  people. It covers every SBIR state and checks Tapas's Today page as well as Nova.

The SBIR workflow on Tapas has the same states and edges as `overlays/openteams/workflows/*.json`:

| Nova today | On Tapas |
|---|---|
| `openteams-sbir-monthly` (schedule `monthly 1 09:00`) | Cron automation; a `write: create` of an SbirBatch item |
| SbirBatch, SbirPackage, Agency, DocumentSpace types | WorkTypes: the generic core plus `openteams.*` metadata fields. Word files stay in Nova's DMS, linked |
| The batch's `pending` wait (`snapshot`/`fetch_error`); `sbir_source`'s SBIR.gov CSV download | A `job` step (a pod with web egress) that returns writes. They are marked outside, so they are drafts |
| `sbir-load-export`, `dms.write-table`, `dms.read-table-choices`, `dms.package-fields`, `dms.withdraw-package` | `app_call` steps to Nova's DMS API, which return writes |
| `sbir-write-draft` and the submission's `fill` chunks (the SBIR analyst agent) | An `agent` step: a pod running Nova's agent runner against the Tapas work API and Nova's DMS, with instructions from controlled Nova documents. It moves to #133 once that lands |
| Keep, redraft and drop tasks (`persons_only`); the `assign` gate | Edges taken by a named person, on Nova's page or on Today |
| `sbir-accept-batch` (makes the packages) | `write: create` of SbirPackage items linked to the batch |
| The controller's `not_by`; the signed release; an unsigned send-back with a comment | Edge guards, plus the Tapas signing step |
| `sbir_guards`, `sbir_hooks` CHECKS | Validation `app_call` hooks to Nova |
| `sbir-tell` and notices | Tapas notifications, plus a connector step as nova-service (for example Slack) |
| `sbir-write-summary`, `record.update`, `record.comment` | `write` steps |

The SBIR-specific parts stay in the openteams overlay: its registered types, its hook handlers and its step scripts.
Nothing SBIR-specific goes into Tapas or Nova's core.

## Phases

Implementation sessions build these phases; the planning session only reviews. After phase 0, phases 1 to 3 run as
parallel lanes, with one test run and one walk at the end.

0. **Design and buy-in.**
   - Draft the Tapas spec, `docs/superpowers/specs/2026-12-xx-work-records-design.md`, in that repo's style: options,
     Q-numbered decisions and review rounds. It builds on #132 and #133.
   - Settle these open questions in it:
     - the condition language: OPA, which Tapas already embeds, or CEL;
     - groups: whether Keycloak groups replace Nova's groups and access schemes;
     - the signature standard (Part 11-style);
     - limits on the size of work records.
   - Track this plan in a Nova issue labelled "Planned".
   - The owner reviews both. The upstream issue and the spec PR are filed only after the owner OKs their text.
1. **Tapas work core:**
   - the WorkType registry;
   - the WorkItem store;
   - the moves API with declarative guards;
   - comments and history;
   - the delegated viewer token;
   - the signing step;
   - events out.

   **1b. Tapas on its own engine:**
   - the `app` field kind and app steps;
   - a built-in work type for each plan kind, behind the plans compatibility view;
   - the WorkType-registration workflow, with its fixed root;
   - the app-release workflow;
   - the `contracts.md` updates.
2. **Tapas engine and UI:**
   - automation steps (`write`, `job`, `agent`, `connector`, `app_call`);
   - timers, cron and retries;
   - validation hooks;
   - the Today list and the generic work page;
   - MCP tools.
3. **Nova as specializer and viewer:**
   - `types sync`;
   - record pages over the Tapas API;
   - the document lifecycle as a registered type;
   - event intake;
   - the `NOVA_WORK=tapas` mode flag.

   **3b. Local SBIR run:**
   - `scripts/tapas-work-local.sh`;
   - the SBIR translation in the overlay;
   - the agent-runner pod image.

   This is the gate before any powershift work.
4. **Migration and cutover:**
   - Export Nova's records with their history and import them as work items.
   - Remove the retired engine parts.
   - Deploy to powershift, exporting first.

## Verification

- **Phase 0:** the owner approves the Tapas spec and this plan.
- **Tapas** (Go unit tests and Tapas's e2e suite). Tapas's CI and its maintainers' review are the gate. The tests show
  that:
  - **Metadata:** a registered type's app metadata is validated. A wrong field type is refused, a redefined core field
    is refused, and one app can't write another app's namespace. A guard can read a metadata field.
  - **Plans:** every existing plans test still passes through the compatibility view. Each plan kind runs as a work
    item, through approval and applying, and is refused when the proposer tries to approve it.
  - **App release:** a run on the twin moves a Nova digest from staging to production, with an `app.run` selfcheck.
  - **Fixed root:** the type-registration workflow can't change its own definition.
  - **Moves:** a move by a delegated viewer works; a guard refusal, `not_by` and a signed move all behave as the type
    says.
  - **Automations:** an automation runs a job pod that makes a connector call as nova-service, then writes a comment.
  - **Replays:** a replayed event changes nothing.
- **Nova** (pytest on a real Mongo, `scripts/test-mongo.sh`). Each test must fail when its code is broken. CI on the PR
  and an Opus review are the gate. The tests show that:
  - `types sync` output round-trips;
  - the viewer page moves a record through a stubbed Tapas, then a real local one;
  - DMS links resolve.
- **Local SBIR acceptance (the main gate):**
  1. `tapas-work-local.sh up`, then `run` and `walk`, takes a batch from the monthly sweep through release.
  2. The walk then takes one package through fill, review, a controller approval by a different person, the signed
     release, submit, with-agency and selected.
  3. `reset`, then `run` and `walk` again, also passes.
  4. Agents run on a local Ollama model, or on a hosted model for the walk if the owner allows it.
- **Then powershift staging:**
  - an SBIR document is accepted in Nova, moves in Tapas, and shows on Today;
  - an edge automation spawns a pod and posts a Slack message as nova-service;
  - the writes come back as drafts;
  - `nova selfcheck` passes in the logs.
