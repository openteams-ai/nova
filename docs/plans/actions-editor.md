# Plan: drafting actions in an editor in Nova, and over MCP from Tapas

> Nova has no demo now (#83), and the `harbourview` example overlay is gone: what this plan says of either is how it was then. An
> organization starts empty, and Nova is shown from a saved one (README, "Showing Nova").

Status: **built 2026-12-14 to 2026-12-18 as issue #28's amended plan, which supersedes this document where they differ.** Read "What was built" first; the sections after it are the original plan of 2026-12-09, kept for the reasons behind the design. Written for whoever implements it; read `AGENTS.md` first.

## What was built

Issue #28 split the work into small PRs, and the owner narrowed the editor on 2026-12-15 ("a basic editor with auto complete and text editing providing a basic skeleton on new script creation. no debugging, no tapas integration"). All of it is on main:

| Phase | What | PR |
|---|---|---|
| A1 | Declared parameters for every action: `CORE_ACTION_PARAMS` and `CORE_ACTION_WORDS`, `ACTION_PARAMS` in module and connector packs (read with `ast`), `fields.check_param_spec`, `Pack._param_problems`, the reserved word `own` | #135 |
| A2 | A typed form for an action's settings in the workflow editor (catalog, "Insert from the run", "Edit as JSON" that keeps unknown keys) | #137 |
| B1 | The `action` kind (`own.<id>`) under change control: a person proposes, a different policy owner approves, what is signed names the version, `code_sha256` and the declared writes; `nova/actions.py` `check_definition` and the access-scheme flow check | #136 |
| B2 | Running own actions in a workflow step: `actions.run_sandboxed` (the seam, runner `local`), `actions.check_writes`, writes applied as the automation inside the step's savepoint, the version pinned in `ctx.run.actions`, `on_fail` on a refusal | #146 |
| C1 | CodeMirror 6 vendored as one bundle in `nova/web/vendor/` (built by `scripts/codemirror/`, sha256 in its README), loaded only by the action pages | #134 |
| C2 | The action pages under the admin area: list, create form with a skeleton, the editor (autocomplete from `/api/actions/words`, "Check" through `/api/actions/check`, with a textarea when there is no script), and the review page | #143 |
| D | The JSON Schema of an action, `docs/schema/action.json`, made by `_action()` in `nova/schema_export.py` and held to the code by `tests/test_definitions_json.py`; this note | this PR |

### Where the build differs from the plan below

- **No "Try it", no debugging tools, no MCP or Tapas tools, no `config_chat` rule.** The owner removed them on 2026-12-15 (and the chat was removed before). The `action_*` and `workflow_*` MCP tools, `Hub.try_action`, `action.tried` and the Phase C "Try it" panel below were not built. "Check" runs nothing: it shows syntax errors and undeclared reads or writes as line marks.
- **Sandboxing is deferred** (owner, 2026-12-15). Code runs in a fresh child process with time, CPU, memory and size limits and the audit hook, with no environment from Nova, and with the OS boundary (`unshare`) wherever the host gives it. Under Tapas with no boundary it runs without it instead of being refused, and the self-check reports `sandbox: boundary no` (`sandbox.boundary_fact()`). The limits catch runaway code, not hostile code. A runner pod and brokered reads belong to #27.
- **The seam is `actions.run_sandboxed`.** The only runner is `local`. The returned writes are a closed set of keys, `set`, `create`, `comment` and `output`, which `check_writes` enforces, so a later runner or key (#27) adds to the set and widens nothing by accident.
- **Ids and shape.** The definition's `id` is the bare slug (`flag-overdue`); a workflow step names it `own.flag-overdue`. A definition is JSON with `remark`, and `code` may be a list of lines. The harbourview overlay of the examples is gone, `CORE_ACTION_PARAMS` covers `notice.send` and `record.child`, and `booking.book` is gone.
- **Data classes** are access schemes. A value read in one scheme and written outside it is refused; the one flow allowed (into a field the type keeps in a scheme of its own) is listed on the approval and signed.
- **Phase E's docs** are partly done: the schema is `docs/schema/action.json`, and `AGENTS.md` has the rows for own actions and for declared parameters. The "Own actions" section of `docs/workflows.md` the plan lists below is not written yet.

### Deferred

- **Sandboxing** and moving overlay `scripts/` onto the same path: #27 (owner, until tenancy and production hosting).
- **Running a Tapas job (a notebook or script) as an action:** #132, with no plan yet.
- **MCP tools for actions, Try it and debugging:** not wanted for now (owner, 2026-12-15).
- **`for_each` and `on_cancel` steps that use an own action:** refused by `check_workflow`.
- **Modules shipping own actions, retiring an action that active workflows use, and outside calls from an action.**


## Why

Each automation on a workflow's edge (`do`) names an **action**. Today:

- **The workflow editor** at `/workflows/<id>/edit` drafts automations. It picks the action from a bare list of ids, and takes its parameters as a raw JSON textarea (`assets.py` ~3010-3019).
- **The nine core actions** are `act_*` functions in `nova/engine.py` (`CORE_ACTIONS` ~572, `booking.book` ~683). Their parameters are described only in prose in `docs/workflows.md`.
- **Module and overlay actions** are Python in `pack.py` `ACTIONS` or an overlay's `scripts/`. They live on disk only, run in Nova's process, and change only through a CLI review.
- **Python blocks** are the only code written in the GUI today, through a JSON textarea. They run sandboxed and compute only: they write no record.
- **MCP:** Nova's MCP server has no tool that drafts or proposes a definition.

Goal: people draft actions in an editor in Nova's GUI, and Tapas can do the same over MCP.

## Decided with the owner (2026-12-09)

| Question | Decision |
|---|---|
| What is drafted | Both, phased. Every action gets declared parameters, so the workflow editor shows a typed form instead of raw JSON. People also write **new actions as code** in the GUI, and these join the Action list once a second policy owner approves them |
| What a drafted action's code may do | Sandboxed, and it returns writes. It runs in `nova/sandbox.py`: a separate process, no network, time and memory limits. It gets its parameters and declared record fields as data, and **returns** the writes it wants. Nova applies them as the step's actor, through the existing core actions and their checks. It makes no outside calls and gets no hub |
| Code editor | CodeMirror 6 (MIT), vendored as one prebuilt bundle. Only the action editor page loads it, and a plain textarea is the fallback |
| MCP from Tapas | List, read, check, try and propose. Approval happens only on Nova's page, by a different policy owner |

## Design

### A new definition kind `action`, with ids `own.<slug>`

- `Hub.KINDS` (`hub.py` ~8349) gets `"action": ("action_versions", "action_id")`. That brings everything a kind already has, with no new machinery:
  - versions and seals;
  - fail-closed `_require_sealed`;
  - `nova verify`;
  - propose, approve and withdraw (`_propose`, `_approvable`, `_activate`, `_withdraw`).
- A workflow uses it as it uses any action: `"action": "own.flag-overdue"`. The keys in `nova/states.py` do not change.
- It is not an extension of python blocks:
  - A block is a pure function on the job queue, with backends of its own and a place of its own in the editor ("Use a block").
  - An action declares what it may change, and that declaration is what the approver signs.
- **Reused as they are:** `sandbox.check_code` and `run_code`; the field specs in `nova/fields.py` (`check_spec`, `normalize`, `coerce`); the block pages' patterns (`server.py` ~4428-4607).
- **Ids:** a slug matches `[a-z][a-z0-9-]{0,47}`.
  - `own` is reserved, so no module, overlay or connector may take it (`_load_module`, `add_module` in `nova/pack.py`).
  - An `own.` key is refused in `ACTIONS` and `ACTION_PARAMS`.
  - A test checks that no `CORE_ACTIONS` key starts with `own.`.
  - The word names no organization, so `tests/test_core_is_neutral.py` stays green.

### An action's definition

This example is on harbourview's `Story`:

```json
{
  "remark": "Flags a story once it is overdue by more than the given days.",
  "id": "own.flag-overdue",
  "title": "Flag an overdue story",
  "record": "Story",
  "params": [{"name": "days", "type": "number", "required": true, "help": "days past due"},
             {"name": "by", "type": "member", "required": true}],
  "reads": ["due", "status", "priority"],
  "writes": {"set": ["priority", "triage_note"], "create": ["Subtask"], "comment": true},
  "output": [{"name": "days_overdue", "type": "number"}],
  "code": ["def run(input):", "    ...", "    return {\"set\": {...}, \"comment\": \"...\", \"output\": {...}}"]
}
```

What is checked when it is proposed:

- `record` is a type.
- Every `reads` and `writes.set` entry is a field of that type. These are refused there: the lifecycle (state) field, stamps, the number, the key and attachments.
- Every `writes.create` entry is a type that is not abstract.
- `writes.comment` needs a `member` parameter named `by`, because `act_record_comment` needs an author.
- The code passes `check_code(code, what="action")`.
- **Data classes:**
  - Reading a classed field (`rt.field_class`) and writing outside its class is refused.
  - Any other flow from one class to another is listed on the review page under "Before you approve".

### What the code is given, and what it returns

- **It is given only this, as data** (decimals travel as `{"$decimal": ...}`):

  ```json
  {"params": {"...": "coerced"},
   "record": {"ref": "Story/s-41", "type": "Story", "state": "...", "fields": {"...": "declared reads only"}},
   "today": "...", "now": "..."}
  ```

  It gets no other record, no hub and no network.

- **It returns a dict,** every key optional: `{"set": {...}, "create": [{"type", "data"}], "comment": "...", "output": {...}}`.
  - At most 20 creates.
  - A comment of at most 4,000 characters.
  - The whole answer within the sandbox's `MAX_IO`.
- **`actions.check_writes` refuses** any undeclared key, set field, create type or comment. It coerces `set` and `output` against their specs, as `_block_result` does (`engine.py` ~3031).
- **Applying:** inside the step's existing savepoint, as `automation_actor(run)`, in this order:
  1. `act_record_update` on the run's own record;
  2. `act_record_create` for each item, with `origin=_origin(step)`;
  3. `act_record_comment` with `by`.
- **Refusal or sandbox error:** a `ValueError` with a plain sentence, and the savepoint keeps nothing. `_step_failed` then `_fail_over` take the step to its `on_fail`. `step.failed` and `action.ran` carry the version, `code_sha256` and the log.
- **Reach:**
  - A real run reads as the automation.
  - A try-out reads as the person, who needs `hub.may_read` on the record and on every `reads` field. A hidden field refuses the try-out; it is not blanked, since a result on partial data would mislead.

### Declared parameters for every action

- **Core:** `CORE_ACTION_PARAMS`, and titles in `CORE_ACTION_WORDS`, beside `CORE_ACTIONS` in `engine.py`:
  - `message.send`: to, purpose, channel, files, body, subject
  - `record.create`: type, data, attest
  - `record.update`: ref, set, increment, decrement, append, by_signature
  - `record.comment`: by, body
  - `record.advance`: ref, to, answer, assign, say
  - `workflow.start`: workflow, record, input, optional
  - `booking.book` and `record.child`, read from their code
  - `context.set`: `"open": true` (any name)
- **Modules, overlays and connectors:** an optional literal table, `ACTION_PARAMS = {"crm.won": [...]}`.
  - It is read with `ast`, like `web_access.read_tables` and `overlay_scripts.declared`, so it is known even when the code is not running.
  - It names only the part's own `ACTIONS`.
  - It is merged in `add_module`.
- **Shape:** field specs from `nova/fields.py`, plus parameter-only types `object`, `ref` and `json`. A new `fields.check_param_spec` checks them.
- **Check:** a new `_param_problems` in `Pack.check_workflow` (`pack.py` ~253-310).
  - It refuses an unknown parameter (unless the action is `open`), a missing required one, and a literal of the wrong type.
  - A value containing `{{` passes.
  - An action with no declaration stays unchecked and keeps the JSON box.
- **The workflow editor:**
  - **Catalog:** `_catalog` (`server.py` ~3319) sends `actions` as `[{id, title, source: core|module|own, params, open}]`, plus `record_fields`.
  - **Typed form:** the automation panel generalises `paramsEditor` and `paramValue` (`assets.py` ~2755-2781) into a typed form. An `object` parameter gets a key/value table; for `set`, its keys are picked from the record's fields.
  - **"Insert from the run":** a picker that offers `run.record`, `run.today`, `input.*`, earlier steps' fields, `.by`, `.outcome` and `record.*`.
  - **"Edit as JSON":** keeps today's textarea. Unknown keys are kept.

### Try it: a dry run that writes nothing

- **`Hub.try_action(member, *, source|aid+version, record, params)`:**
  - It takes a person, and literal parameters only.
  - It runs `sandbox.run_code`, and honours `sandbox.refusal()` under Tapas.
  - It runs `check_writes`.
  - It previews the record's own field rules on the would-be record (`schema.exact`, `_check_record`). Checks made only when a real run writes (numbers, uniqueness, locks) are said to be checked on a real run.
- **It returns** `{ok, writes: {set: [{field, from, to}], create, comment}, output, log, ms, problems}`.
- **The track** gets one event, `action.tried`.
- **One try-out at a time per person.**

### CodeMirror 6, vendored

- **Building it:**
  - `scripts/codemirror/` holds `package.json` and its lockfile, both with exact pins: `codemirror`, `@codemirror/{state,view,commands,language,lang-python,lint}` and `esbuild`. It also holds `entry.js` and `build.sh`.
  - `entry.js` exposes `window.NovaCode.mount(textarea, {readOnly, onChange}) -> {value, set, problems, destroy}`. Its theme comes from app.css's variables, so it follows light and dark.
  - `build.sh` runs `npm ci --ignore-scripts` and then esbuild (IIFE, minified) in a `mktemp -d`.
  - The build writes `nova/web/vendor/codemirror.js` and `codemirror.LICENSE`, with the versions and the sha256 in `nova/web/vendor/README`.
  - Node is a build-time tool, never part of Nova's runtime.
- **Serving it:**
  - In `STATIC` at `/static/vendor/codemirror.js?v=<sha8>`, with the fonts' cache header.
  - `pyproject.toml` package-data becomes `["fonts/*", "mark/*", "vendor/*"]`.
  - A `scripts=` keyword on `layout()` loads it on the action editor only.
  - The prefix rewriter already prefixes `src`, and fetches go through `NovaPfx`.
- **Without JavaScript:** the form is a plain `<textarea name="code" class="code" data-check="/api/actions/check">` that posts as it is, with the existing live check (`assets.py` ~1359).
- **Problems on their lines:** `/api/actions/check` returns `marks: [{line, text}]`, parsed from the sandbox's problems (`code: line N: ...`). The editor shows them through `@codemirror/lint`.

### MCP tools on the organization's server

- **Who sees them:** they are listed only on `organization`, and only to a person who is a policy owner (in `_tools`, `nova/mcp.py` ~514). Agents, answer-only agents, the core server and module servers never get them.
- **Names:** `action_*`, so none clashes with a generated `read_<type>` for a type called Action.

| Tool | Kind | Does |
|---|---|---|
| `action_list` | read | Core, module and own actions, with parameters, status and version |
| `action_read` | read | An action's source and versions, its reads and writes with their data classes, and a short "how to write one" |
| `action_check` | read | The same as `/api/actions/check`: `{ok, problems, marks}` |
| `action_try` | read | The dry run above. It writes nothing but `action.tried` |
| `action_propose` | write | Files `{source, note}` in the caller's own name, and returns the review page's link |
| `action_withdraw` | write | Withdraws the caller's own proposal |
| `workflow_check` | read | Wraps `Hub.check_workflow` (Phase 5C of `docs/plans/nova-in-tapas.md`) |
| `workflow_propose` | write | Wraps `Hub.propose_workflow`, so Tapas can put a new action into a workflow |

- **There is no approve tool.**
- **Filed over MCP:**
  - `_run` sets `PROPOSED_VIA` (`hub.py` ~70) to `{via: "mcp", server, client}`.
  - The review page then says: "Filed over MCP from <client>: a model may have written this code; read all of it."
  - `run_tool` already writes `mcp.called`, `mcp.refused` and `mcp.failed`.
- **Tokens:**
  - The tools work today with `nova_` bearer tokens.
  - Tapas's per-person Keycloak tokens and `/mcp/all` come with Phase 5A of `docs/plans/nova-in-tapas.md`. This plan does not wait for them, and the tool names stay as they are.
  - Once Phase 5B lands, `action_try` and `action_read` withhold `people_only` classes from model clients.

### Rules that stay

- **Nova's own agents never draft code:**
  - `config_chat._no_code` refuses `what == "action"`.
  - "action" is never offered as something the chat drafts.
  - `_drafting_agent_barred` still applies.
- **Who proposes:** `propose_action` takes active persons only (`Denied("code is written by a person")`), as python blocks do.
- **Who approves:** `_approvable` requires a different person who is a policy owner. That person may not be the author, the author's sponsor, or someone who issued the author a token.
  - The signed meaning is: "I approve version N of the <title> action, including its Python code and the writes it declares".
  - It is stored with `code_sha256` and the writes.
- **A run keeps the action version it started with.** It is pinned in `Engine.start` beside the block pins (`ctx.run.actions`).
- **`AGENTS.md`** says: "Code that a model writes in Tapas is filed by the calling person in their own name and reviewed by a second owner, like pack.py code a coding agent writes."

## Phases

Check in with the owner after each phase. Each one ships alone. Work on a branch of its own and run the tests each phase names.

### Phase A: declared parameters and typed forms

- **`nova/engine.py`:** add `CORE_ACTION_PARAMS` and `CORE_ACTION_WORDS`.
- **`nova/fields.py`:** add `check_param_spec` and `normalize_param`.
- **`nova/web_access.py`:** add `read_action_params(code)`. Give the same to overlay scripts in `nova/overlay_scripts.py` (`declared`).
- **`nova/pack.py`:**
  - add `Pack.action_params`, merged in `add_module`;
  - reserve `own`;
  - add `_param_problems` in `check_workflow`;
  - add an `actions_fn` hook beside `skills_fn`, left unset until Phase B.
- **`nova/web/server.py`:** reshape `_catalog` and add `record_fields`.
- **`nova/web/assets.py`:** the typed form, the run picker and the JSON toggle.
- **`ACTION_PARAMS`:** declare them for the actions in `modules/*/pack.py`, `overlays/*/scripts` and `connectors/github/pack.py`.
- **Tests:**
  - New `tests/test_action_params.py`:
    - every core action is declared;
    - every shipped workflow still checks;
    - an unknown, missing or wrongly typed parameter is refused, and a placeholder passes;
    - the `ast` read works without running a module's code;
    - naming another part's action is refused, and so are the `own` id and `own.` keys.
  - `-k catalog` in `tests/test_workflow_editor.py`.
  - New `tests/test_action_form_in_browser.py`, modelled on `served()` in `tests/test_flow_view_in_browser.py`: the `record.update` form writes the right JSON, and the toggle round-trips it.

### Phase B: the action kind, the engine and change control

- **New `nova/actions.py`:** `Action`, `parse`, `settable`, `sandbox_input`, `check_writes`, `apply`, `marks` and `class_flows`.
- **`nova/db.py`:** the `action_versions` collection.
- **`nova/sandbox.py`:** `check_code(..., what=)`, so its words name an action.
- **`nova/hub.py`:**
  - the `KINDS` entry;
  - `actions`, `action`, `propose_action`, `approve_action`, `withdraw_action`, `action_users`, `action_impact` (which compares declared writes with the active version's), `check_action` and `try_action`;
  - `_own_action_problems` in `check_workflow`, modelled on `_block_problems`. It refuses:
    - an unknown action;
    - approving a workflow while its action is only proposed;
    - a record type that does not match;
    - in version 1, `for_each` or `on_cancel` with an own action;
  - set `pack.actions_fn`.
- **`nova/engine.py`:**
  - pin in `Engine.start`, and add `action_of(run, aid)` with `_require_sealed`;
  - add a `_run_own` branch before the generic lookup in `_advance` (~2304), and record the extras in `_step_done`;
  - follow the blocks' background lane (`_in_background`, `job_start`, `job_call`, `job_finish`) when `jobs_async` is on. The job reads the record again before applying; if it changed, the job runs once more, then the step fails.
- **`nova/config_chat.py`:** the `_no_code` refusal.
- **Tests:**
  - New `tests/test_own_actions.py`:
    - parsing;
    - only persons may propose;
    - a second owner approves, and the author, their sponsor and their token's issuer are refused;
    - a tampered row fails closed in `verify`;
    - a run pinned to v1 is unaffected by v2's approval;
    - writes are applied as the automation, with `code_sha256` on the track;
    - an undeclared write goes to `on_fail` and writes nothing;
    - a timeout fails over;
    - decimals stay exact;
    - a comment needs `by`;
    - the background lane's re-run.
  - `-k` cases in `tests/test_sandbox.py` and `tests/test_config_chat.py`.
  - In Tapas mode, `sandbox.refusal()` holds for runs and for try-outs.

### Phase C: the editor, Try it and the review page

- **New `nova/web/action_pages.py`,** a mixin on `App`, with these routes:
  - `GET /actions`: own actions, with the core and module actions and their parameters for reference;
  - `GET /actions/new` and `GET /actions/own.<slug>/edit`;
  - `POST /actions/propose`;
  - `GET /actions/<aid>`, the review page, modelled on `page_block`. It shows:
    - the versions and their diff;
    - reads and writes with their data classes;
    - "Before you approve", the impact and the MCP note;
    - a Try it panel;
    - Approve, only to a person who may approve;
  - `POST /actions/<aid>/<ver>/(approve|withdraw)`;
  - `POST /api/actions/check` and `POST /api/actions/try`.
- **`server.py`:**
  - add `/actions` to `ADMIN_PREFIXES`;
  - add a settings link beside Blocks;
  - add `layout(scripts=...)`;
  - add the vendor route.
- **`assets.py`:**
  - `actionEditor(root, boot)`, booted from `#ac-boot`;
  - the declaration form: title, id, summary, the record type, parameters, `reads` checkboxes, writes checkboxes, a comment toggle and output fields;
  - the CodeMirror pane with a starter template;
  - Try it, by record key through `hub.find_key`, plus parameters;
  - Propose with a note;
  - "Open the action" in the workflow editor.
- **`nova/web/flow_details.py`:** `action_words` also covers own actions.
- **Vendored files:** `scripts/codemirror/`, `nova/web/vendor/`, and the package-data.
- **Tests:**
  - New `tests/test_action_pages.py`:
    - the pages are in the admin shell;
    - proposing works without JavaScript;
    - Approve shows only to a person who may approve;
    - check returns marks;
    - try writes nothing (records and versions are counted before and after);
    - try refuses a record the person cannot read, and a hidden field;
    - the vendor file, its LICENSE and its sha agree;
    - only the editor page loads the bundle;
    - the script's `src` is prefixed (the `tests/test_tapas_prefix.py` pattern).
  - New `tests/test_action_editor_in_browser.py`:
    - CodeMirror mounts;
    - a bad import is marked on its line;
    - without `NovaCode`, the textarea and its check still work;
    - Try it shows the planned writes.

### Phase D: MCP

- **`nova/mcp.py`:**
  - the eight tools in `_tools` and `_run`;
  - `PROPOSED_VIA`;
  - the gate: a person who is a policy owner.
- **Tests:** `-k` cases in `tests/test_mcp.py`, using its `enable`, `token`, `call` and `names` helpers:
  - only a person who is a policy owner sees the tools;
  - check and try give what the web gives;
  - try writes nothing;
  - propose files in the caller's name and is marked as coming over MCP;
  - there is no approve tool;
  - a second owner approves on the page;
  - the workflow wrappers work;
  - nothing clashes with a type called Action.

### Phase E: docs and schema

- **`docs/workflows.md`:**
  - a section "Own actions" after `record.advance`. It covers the contract, reads and writes, Try it, pinning, refusal and `on_fail`, and `input.today` in place of `datetime.now()`;
  - declared parameters in the automation section.
- **Other docs:**
  - `docs/customizing.md`: the settings row.
  - `docs/tapas.md`: the MCP tools and the Phase 5A note.
  - `docs/plans/nova-in-tapas.md`: Phase 5C's setup tools partly delivered.
- **`docs/schema/action.json`:** from `_action()` in `nova/schema_export.py`, covered by `tests/test_definitions_json.py`.
- **`AGENTS.md`:**
  - rows for drafted actions, what their code reads and returns, action parameters, the MCP action tools, and vendored CodeMirror ("the only third-party JS; rebuild with the script, never edit it by hand");
  - the sentence on code a model writes in Tapas.

## Risks and open points

- **Tapas pods.** A pod with no OS boundary refuses sandboxed runs and try-outs (`sandbox.refusal()`), as it does python blocks. The editor and `action_try` say so in words.
- **Stricter checks on parameters.** They could refuse a workflow that passes today. Phase A's "every shipped workflow still checks" catches it.
- **Data classes.** Only classed fields are refused outright. Other flows between classes rest on the reviewer reading "Before you approve".
- **Left for later:**
  - `for_each` and `on_cancel` with own actions;
  - modules shipping own actions;
  - retiring an action that active workflows use;
  - outside calls from an action.
- **The bundle** is about 150-200 KB and a supply-chain item. Exact pins, the lockfile, the sha in the README and a test answer that.

## Verification, end to end

1. **Tests:** each phase's tests, on the test replica set (`scripts/test-mongo.sh`).
2. **A scratch database only.** Never run this against a dev or demo database:

   ```sh
   export NOVA_DATABASE='mongodb://127.0.0.1:27118/?replicaSet=rs0&directConnection=true'
   export NOVA_DATABASE_NAME=actions_check
   S=$(mktemp -d)
   .venv/bin/python -m nova.cli --state $S init --overlay harbourview --demo --force
   ```

3. **Serve on 8200** (never bind 8080, 9980 or 11434).
   1. Owner A writes `own.flag-overdue` in `/actions/new` and sees a bad import marked on its line.
   2. A tries it on a demo Story. Nothing changes, and `action.tried` is on the track. A proposes it.
   3. Owner B reviews the reads and writes and approves. The track shows a signed `action.approved` with `code_sha256`.
   4. Someone picks the action in the workflow editor's typed form, then proposes and approves the workflow.
   5. A run is started. Check the Story's fields, its Subtask and its comment.
4. **MCP.**
   1. Two owners switch on `/mcp/organization`, and A issues their own `nova_` token (never printed).
   2. A calls `tools/list`, `action_check`, `action_try`, `action_propose` and `workflow_propose`, as `tests/test_mcp.py` calls tools.
   3. B approves in the GUI.
5. **Sealing.** `nova verify` passes. Tamper with an `action_versions` row in the scratch database, and the action fails closed.
6. **Clean up.** Drop `actions_check` and remove `$S`.
