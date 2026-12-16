# Plan: Nova as two Tapas apps, DMS and flow, that talk through Tapas, with workflow approvals as Tapas plans

Status: planned 2026-12-15, not started. Written for whoever implements it; read `AGENTS.md` first. Tapas code is
cited from nebari-dev/tapas `origin/main` at 78b4ca92 (2026-12-14), and Nova code from `main` on 2026-12-15. If lines
have moved, find the code by name.

## Why

Nova's workflow engine and its document store run in one process. The engine (`nova/engine.py`) is 6.8k lines, about
15k with `workflows.py`, `states.py`, `moves.py` and `models.py`. This causes four problems:

- **Automations can't use PowerShift's connectors.** Only people, coding-agent apps and jobs that have an approved
  `job-connectors` plan may call them (D15, `internal/connectors/caller.go`). An ordinary app like Nova can't.
- **Automations can't spawn pods.** Work that needs its own container, such as a download, a long agent run or a
  checker, has nowhere to run.
- **Overlay code runs unsandboxed** in Nova's process (#27).
- **Approvals happen in two places.** Nova signs gates and approves definitions itself, while Tapas has its own plans
  that people approve.

Goal:
- Apps on Tapas can call each other through Tapas.
- Nova splits into a **DMS app** and a **flow app**.
- Workflows are built in a **workflow builder whose approvals are native Tapas plans**.
- The SBIR workflow keeps running at every stage.

## Decided with the owner (2026-12-15)

| Question | Decision |
|---|---|
| Tapas changes | The owner opens the Tapas PRs. Each is small and stands on its own |
| How apps talk | **Through Tapas's connector broker.** An app offers its API as MCP tools and is registered as an internal connector; Nova already is one on the twin. An app may call another app's tools once its `app-connectors` plan is approved |
| Whose identity a call carries | The **viewer's**, through a delegated viewer token, or the **app's own service identity**. The callee sees which one through the broker |
| Nova's shape | Two apps: **nova-dms** holds documents, files, revisions, Collabora, templates and spaces. **nova-flow** holds records, states and edges, the engine, the inbox and the workflow builder |
| Approvals | **Native Tapas plans.** Workflow gates and definition changes become plans with a named approver or group, separation of duties and a signed decision, approved in Tapas and on Today |
| Prompt first | Every operation is an MCP tool behind the broker, so Tapas chat and agents can do by prompt anything the pages do |
| Whose connector account | **`nova-service`**, through app-connectors and job-connectors plans that a person approves |
| How steps change records | **Steps return writes**, which nova-flow applies through its guards in one transaction |
| Order | **Staged.** Each stage ships on its own, and the SBIR workflow is re-run locally at the end of every stage |

## What exists to build on

**Tapas:**
- **The connector broker** (`internal/connectors/broker`): it identifies the caller, authorizes the call, checks OPA
  policy, proposes, attaches a token, forwards, and records an audit row. A write can be held for approval (`hold.go`,
  `X-Javo-Hold`).
- **Plans** (`internal/plans/plans.go`): `Plan{Owner, RequestedBy, State, Planned}`, with states pending, applying,
  applied, rejected and failed. Today only the owner approves, and the kinds are fixed in
  `internal/actions/proposal.go`.
- **Jobs and job connector calls** (#132): `JobSpec`, `POST /api/jobs/{name}/run`, the agent-helper sidecar and
  `model.JobConnectors`. Headless agent runs (#133) are still open.
- **Viewer identity:** the `X-Tapas-*` headers (`internal/gateway/proxy/viewer.go`). The agent token broker
  (`internal/gateway/agenttoken`) is the nearest thing to delegation.
- **The Today home page and `/mcp`.**

**Nova:**
- **Nova as a connector on the twin:** `scripts/tapas-local.sh connect`, `nova/mcp.py`.
- **Block engines:** `nova/backends.py` (`local`, `webhook`, `kestra`). Here "what executes a block" is already
  swappable.
- **The job queue split:** `Engine.job_start`, `job_call` and `job_finish`, with job tokens and `step.late` for answers
  that arrive too late.
- **The DMS module:** `modules/dms/`. It is the natural boundary for nova-dms.
- **The returned-writes shape:** `{set, create, comment, output}` (`docs/plans/actions-editor.md`).

## Target shape

### Tapas (the owner's PRs)

- **T1. Apps as callers.**
  - An `app-connectors` plan pins which tools an app may call (connector tools or another app's tools), and under which
    write rules. This follows the `job-connectors` model.
  - Each call passes through the broker and leaves an audit row.
  - This eases D15 for apps that have an approved plan.
- **T2. Delegated viewer token.** An app that opts in gets a short-lived token on each proxied request. The token is
  scoped to the broker and bound to that viewer. With it, an app can call another app as the person who clicked.
  It is written up in `docs/architecture/contracts.md`.
- **T3. Service-owned apps and jobs.**
  - An app or job may be owned by a service account rather than a person.
  - Its calls carry that service identity.
  - It holds connector connections of its own, so nova-service is no longer a person-shaped account.
- **T4. Approvals for workflows.** Tapas **loads the workflow spec from the app**: the app's states, edges and gates
  in one JSON document, read through a `workflow.spec` tool on the broker. Tapas keeps no workflow engine and no
  copy of the rules to maintain.
  - **The spec is pinned.** Publishing a spec is itself a plan. Tapas stores the hash of each approved spec version
    and refuses a spec it never approved.
  - **The rules come from the spec, not the request.** A gate plan names `{spec hash, gate, record}`. Tapas reads the
    approver, `not_by` and signing rule from that approved spec, so an app can't loosen a gate by asking differently.
  - **Today shows where the work stands.** The spec also lets Today draw the record's workflow strip next to the
    approval.

  Plans gain:
  - **app-defined kinds**: a title, a rendered summary, and the payload the approver sees;
  - **a named approver or group**, not just the owner (from the spec for gate plans);
  - **separation of duties**: `not_by` the requester, and other named people;
  - **a signed decision**: the approver re-confirms, and the decision binds a hash of what was shown;
  - **asynchronous holds**: a held call returns the plan id at once, and the decision reaches the caller as a webhook
    or through a poll;
  - **an unsigned decline**, which carries a comment.

  Pending approvals appear on Today.
- **T6. Tapas's own objects through the same approvals.** Tapas's own plan kinds are governed by specs too. These
  are start, stop, restart, delete, resize, attach-secret, detach-secret, connector-call, held writes and
  job-connectors, plus app-connectors and spec publishing.
  - **Built-in specs are the floor.** Each kind has a built-in spec in Tapas's code that matches today's rule (the
    owner approves).
  - **Admins may tighten.** An admin may attach a stricter approved spec to a kind, per app, team or install: for
    example, a security reviewer for attach-secret, or two people for a production app's redeploy. That spec can add
    gates and approvers, but never remove the floor. Tapas checks this when the spec is approved.
  - **Tapas runs these without nova-flow.** Tapas stores the content of every approved spec as well as its hash, so
    its own approvals keep working when nova-flow is down. A spec for Tapas's objects is approved by a Tapas admin,
    and the chain is rooted in Tapas's code.
  - **No engine is needed.** A Tapas plan walks the spec's gates in order (pending, then each gate, then applying).
    It needs no states with work in them.
  - **Apps themselves can require approval.** New plan kinds cover changes an owner makes directly today:
    - `app-create`;
    - `app-update`: a new image digest, a source upload, or a template change;
    - `app-share`: sharing with others, or exposing publicly.

    Their built-in floor is today's behaviour, applied at once by the owner, so personal sandboxes stay
    prompt-fast. An admin can attach an approval spec by scope: a team, apps shared beyond their owner, public apps,
    or apps asking for connectors or secrets.
  - **The approver sees what will run.** That is the digest, the source diff, the template, the connectors and
    secrets requested, and the exposure. An optional **check** before the first gate runs a Tapas job from a checker
    app's image, with the candidate app as its argument (a scan or a review agent), and attaches its report to the
    plan.
  - **The approval binds the digest.** Tapas refuses to run any digest the spec required approval for and nobody
    approved. A rebuild that changes the digest needs a new plan.
- **T5. Job results.** A run-finished webhook, and structured JSON outputs read back through `RunView` instead of output
  files only.

### Nova split into two apps

- **nova-dms** (from `modules/dms`):
  - It keeps documents, files, revisions, Collabora, templates, spaces and folders.
  - Its MCP tools: read file, fill from template, write table, read table choices, package fields, withdraw package,
    release.
  - A document's own lifecycle moves call nova-flow.
- **nova-flow** (from the engine):
  - It keeps records, states and edges, runs, items and inbox, guards and the track.
  - It reaches documents only through nova-dms's tools via the broker, as the viewer or as nova-service.
  - Automation steps:
    - run in process for plain writes;
    - run as **Tapas jobs** for pods, with connector calls under job-connectors;
    - call other apps' tools through the broker.
- **Workflow builder** (in nova-flow): a states-and-edges editor, plus MCP tools (list, check, try, propose) so Tapas
  chat can draft workflows by prompt.
  - The spec is the one source. nova-flow serves it as `workflow.spec` (JSON, versioned, hashed), and Tapas loads it
    from there.
  - Proposing a definition creates a **Tapas plan** that carries the new spec and its diff, and a different person
    approves it. Only then does nova-flow run that version, and Tapas records its hash.
  - A **gate** in a workflow raises a T4 plan naming the spec hash and the gate, and Tapas applies that gate's
    approver, `not_by` and signing. nova-flow records the plan id and the decision hash on its track.
  - Nova's own gate signatures and definition approvals are retired once T4 lands.

### Stages

1. **Stage A: pods and connectors now.** No Tapas change is needed to start; T5 makes it cleaner.
   - A `tapas` block engine in `nova/backends.py` runs a step as a Tapas job owned by nova-service. The job's
     connector calls are approved through job-connectors.
   - The job reads inputs from Nova with a run-scoped token, and sends its writes back to Nova's API.
   - SBIR's SBIR.gov CSV download and the analyst agent move into pods.
2. **Stage B: apps talk** (T1, T2, T3).
   - nova-dms and nova-flow become two Tapas apps, built from one image with two entry points.
   - flow calls dms through the broker.
   - Tapas chat drives both.
3. **Stage C: native approvals** (T4).
   - Tapas loads each workflow spec from nova-flow. Publishing a spec, and passing each gate, become Tapas plans,
     approved in Tapas and on Today.
   - The workflow builder proposes definitions as plans.
   - T6: Tapas's own plan kinds walk their built-in or attached spec. The builder can draft a stricter spec for a
     Tapas kind, and a Tapas admin approves it.
4. **Stage D: clean-up.**
   - Remove Nova's in-process gate signing and definition approval.
   - Turn the overlay's `scripts/` ACTIONS into Tapas job steps or app tools, which closes #27.
   - Deploy both apps to powershift, exporting first.

## Acceptance: the SBIR workflow, re-run locally after every stage

`scripts/tapas-work-local.sh` (Nova repo) offers these commands:
- **`up`:**
  - Builds a local Tapas twin from the Tapas branch under test, beside the existing twin of powershift:
    `JAVO_KEYCLOAK=1 JAVO_HTTP_PORT=8092 JAVO_KEYCLOAK_PORT=8093 make up`.
  - Applies the `scripts/tapas-twin.sh` settings: Keycloak sign-in, path mode, connectors and test accounts.
  - Deploys Nova from the working tree: one app before Stage B, nova-dms and nova-flow after it.
  - Registers the apps as connectors and approves their plans as a second person (laptop only).
  - Loads the real documents and the generic submission template from the laptop's local data. They never enter the
    repo.
- **`run`:** starts the SBIR monthly sweep now.
- **`reset`:** clears records, runs and plans, and keeps documents and definitions.
- **`walk`:** a Playwright walk (`scripts/sbir_walk_tapas.py`, modelled on `scripts/tapas_walk.py`) as three test
  people. It covers every SBIR state and, from Stage C, approves gates on Tapas's Today page.

Where each SBIR part ends up:

| SBIR today | After the stages |
|---|---|
| `sbir_source` CSV download; the batch's `pending` wait | A Tapas job (a pod with web egress). Its writes are marked outside, so they are drafts (Stage A) |
| `sbir-write-draft`; the submission's `fill` chunks (SBIR analyst agent) | A Tapas job running Nova's agent runner. It moves to a #133 headless run when that lands (Stage A) |
| `sbir-load-export`, `dms.write-table`, `dms.read-table-choices`, `dms.package-fields`, `dms.withdraw-package` | nova-dms tools, called by nova-flow through the broker (Stage B) |
| `sbir-tell` and notices | A connector call as nova-service, for example Slack (Stage A/B) |
| The `assign` and `load` gates; the controller's `not_by`; the signed release | T4 plans with that approver, `not_by` and signing (Stage C) |
| Keep, redraft and drop; unsigned send-backs | Edges in nova-flow; a decline is an unsigned plan rejection with a comment (Stage C) |
| `sbir_guards`, `sbir_hooks` CHECKS | Guards in nova-flow; checks that need documents call nova-dms (Stage B) |

SBIR-specific parts stay in the openteams overlay. Nothing SBIR-specific goes into Tapas or into Nova's core and
modules.

## Later, not in this plan

- A generic work-record type inside Tapas.
- Tapas plans with states that hold work (beyond T6's chain of gates).
- Apps as workflow arguments: run app X with app Y, an app-release workflow.

Once nova-flow can call Tapas's app API as a service, an app-release workflow can be written in nova-flow itself.

## Verification

- **Tapas PRs:** Go unit tests and Tapas's e2e suite, with Tapas CI and review as the gate. They show that:
  - **T1:** an app without a plan can't call; an approved plan allows exactly its pinned tools; each call leaves an
    audit row.
  - **T2:** a delegated token is refused outside the broker and after it expires, and the callee sees the viewer.
  - **T3:** a service-owned app's calls carry the service identity.
  - **T4:**
    - a spec whose hash was never approved is refused, and a gate plan can't override its spec's rules;
    - the named approver can approve, and nobody else can;
    - the requester is refused;
    - the signed decision binds the shown hash;
    - an async hold returns at once, and its decision arrives by webhook;
    - a decline carries a comment and no signature.
  - **T5:** a run-finished webhook carries the structured outputs.
  - **T6:**
    - every existing plans test passes on the built-in specs;
    - an attached spec that drops the owner's approval is refused;
    - a two-person redeploy waits for both people;
    - a Tapas plan still decides while nova-flow is stopped;
    - with an app spec attached to a team, an `app-update` to a new digest waits for approval, and an unapproved
      digest is refused at deploy;
    - a personal app with no spec attached deploys at once, as today;
    - the checker job's report is attached to the plan before the gate opens.
- **Nova:** pytest on a real Mongo (`scripts/test-mongo.sh`). Each test must fail when its code is broken. CI on the PR
  and an Opus review are the gate.
  - Stage A: the `tapas` engine queues a step; a late answer changes nothing; outside writes become drafts.
  - Stage B: flow-to-dms calls go through a stubbed broker, then the real one.
  - Stage C: a gate becomes a plan, and the run continues on approval and on decline.
- **Local SBIR acceptance**, after each stage:
  1. `up`, `run` and `walk` take a batch from the monthly sweep to release, then one package through fill, review,
     controller approval by a different person, signed release, submit, with-agency and selected.
  2. `reset`, then `run` and `walk` again, passes too.
  3. Agents run on a local Ollama model, or on a hosted model for the walk if the owner allows it.
- **Then powershift staging:**
  - the same walk;
  - an approval shows on Today and is decided there;
  - `nova selfcheck` passes in each app's log.
