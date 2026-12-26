# Plan: the openteams overlay editable in the web UI, the demo as data, and a real SBIR run

> Nova has no demo now (#83): what this plan says of `--demo`, a demo's people or its data is how it was then. An organization
> starts empty, and Nova is shown from a saved one (README, "Showing Nova").

Read from main 6cad9547 on 2026-12-11. Assumes the topics workbook is gone (the topics table is in the batch's Word document).

**Approved by the owner on 2026-12-11** ("Make all the needed changes"):
- all eight recommendations in section 5;
- the phases in section 4, with seeds moved ahead of removing the demo, so `init --demo` is never left empty;
- collection reads SBIR.gov's website, not its API (section 3, item 5). The API is down for maintenance. The topic search
  page's Download button gives the open topics as a CSV, and the owner said to talk to the website directly. Nova's public
  outside client may submit a search form it declares: it reads the page's form, posts it back on the same host and takes
  the CSV. It sends no key and no Authorization header, and it posts nothing else.

**Scope (owner, 2026-12-11).** The overlay's Python actions, guards, providers, checks and tick are its custom automation,
and they stay. This plan covers four things:
- a web editor for everything else in the overlay;
- moving out what exists only for the demo, the SBIR.gov stand-in or upgrades;
- what stops a real run;
- phases and open questions.

## 1. Web editors

### 1a. Definition kinds: all have an editor today

| Overlay holds | Editor | Change control |
|---|---|---|
| types/ (Agency, DocumentSpace, SbirBatch, SbirProposal, SbirPackage) | /define/types (type builder and JSON) | Propose, second policy owner approves |
| workflows/ (4) | /workflows/<id>/edit | Same |
| views/ (2) | /define/views (canvas designer) | Same |
| skills/ (2) | /define/skills (JSON) | Same |
| blocks/ (none) | /blocks | Same |

Two notes, neither blocking:
- `types/DocumentSpace.json` overrides dms's type by hand, and its help names SBIR. It is editable, but it drifts from dms.
- What a definition names in Python (an action, guard or check id) can be rewired in the editor but not rewritten there.
  That is the accepted line.

### 1b. pack.json keys

| Key | Web page today | Gap and short design | Size |
|---|---|---|---|
| base, requires, version | None | Identity and install: modules change by `nova module install/upgrade`, the overlay by `nova overlay upgrade`. **Design:** a read-only "About this organization" card on /settings (base, modules and versions, overlay version) | S |
| organization: name, code, contacts, timezone, escalation_role, shortcuts, office_format, blank_kinds | /settings/organization | None. `requires_core` stays fixed | — |
| organization: jurisdiction, privacy_law, data_residency | /settings/data-location (law) | None | — |
| organization.sbir: name, lead, space, templates_space, 3 folders, 2 template titles | /settings/declared/sbir | None | — |
| organization.sbir: api, agencies, programs, keywords, max_topics | **None** (not listed in `settings`) | List them in pack.json `settings`. The kinds already exist: words for the lists, number with min 1 and max 200. Add a `url` kind (https only) for the source address, checked when proposed. A `source` setting picks the website's topic search (the default) or the API. `stand_in` is removed (section 2). After P1 the agencies list gives way to Agency records (question 6) | S |
| settings (which keys are editable, and their kinds) | None | Keep it in pack.json: it is the contract between the scripts and their settings, and it changes with the scripts. The web edits the values | — |
| members (people, the agent, its profile) | /team: add, roles, profile (model, skills, thinking) and sponsor, through propose and approve | None | — |
| roles (5) | /settings/roles, but "Change it" only shows on roles made under Settings (`made_by`, policy_pages.page_roles) | Offer "Change it" on overlay roles too. The approved change is kept as the organization's version of the role. An overlay upgrade that changes the role becomes a proposal with a diff, never a silent overwrite | M |
| grants | Same page, same `made_by` limit | Same design as roles (one form) | (with roles) |
| data_classes (`sbir`) | /settings/data-classes, the same `made_by` limit | Same rule: name and description by proposal | S |
| models.hosted | /settings/data-location: the files toggle works for every entry; "Stop using it" and replacing only for entries made under Settings | Let a Settings entry shadow or stop the overlay's entry (hub.py ~4681 already lets an approved entry override the pack's for the same model) | S |
| internet: allow_domains | /settings/data-location | None | — |
| internet: agents, only (tools per agent), comments.agents | **None** ("changes only when the overlay is upgraded") | Per agent on Where data goes: "may read the internet with: fetch, search, <approved MCP tool>" and "may answer mentions". Approving re-runs `web_access.check_pack` and the workflow checks, and a web agent with a write role is still refused | M |
| leave_out (6 dms workflows, TrainingRecord, 1 view) | **None** for module definitions: retiring is refused there (definitions_pages.py ~266) | "Not used here" on a module's workflow, type or view. It is held as the organization's leave-out list by proposal. Checks refuse it while anything in force names it. Bringing one back is the same proposal | M |

## 2. Demo as data: what leaves the overlay

Everything below exists only for the demo, the stand-in, tests or upgrades. Nothing in the real workflow calls it.

| Item | Exists for | Goes to |
|---|---|---|
| scripts/demo.py (`demo`, `DEMO_REPLACES`) | `init --demo` | Removed. Demo state comes from a seed |
| scripts/sbir_demo.py (whole): grants roles, makes Agency records, both spaces, templates | Demo (runs only when `stand_in` is set) | Removed. The seed holds that state |
| scripts/sbir_templates.py: `build`, `monthly_summary`, `proposal_document`, `SUMMARY_*`, `PROPOSAL_*`, `KINDS`, `_field`, `_place`, `_placeholder`, `PLACEHOLDER_STYLE`, `make_drafts`, `_release`, `make_demo` | Invented templates for demo and upgrade | `tests/tools/` (template fixtures). Templates for real runs are released dms Documents in the seed. `compose`, `released`, `fill`, `*_values` and `titles` stay: the workflow calls them |
| scripts/sbir_standin.py (whole) | Invented SBIR.gov | `tests/fixtures/`, served by a local test HTTP server (`internet._TEST_REACHABLE` exists). Tests point `organization.sbir.api` at it |
| `stand_in` key (pack.json); `sbir_config.settings` stand_in; `sbir_collect.collect` stand-in branch | Switches the stand-in on | Removed. Collection always goes through `sbir_source` |
| scripts/sbir_drafts.py (whole) and `STANDINS` in sbir_hooks.py | Model-free analyst answers (tests pin standin) | `tests/fixtures/`, merged into `hub.pack.standins` by a conftest fixture. While they are in the overlay, a profile set to the `standin` model (offered in model lists, models.py ~1350) answers with invented text in the product |
| scripts/upgrades.py (`UPGRADES`: space roles, template drafts) | Upgrades | Removed. Fresh installs run none, and existing databases at overlay v12 have run both. Core drops `UPGRADES` from `overlay_scripts.TABLES`, with a guard test: an overlay's script declaring `UPGRADES` is refused |
| Local tools load-generic-template.py and scripts/laptop-dms-load.py | Loading templates and real documents | Seed-building tools. laptop-dms-load.py refuses any hub not set up as a demo (`is_demo`), so it must accept a hub being built as a seed |

**How a seed is made and loaded (generic, for any overlay).**
- `nova seed save <dir>` builds on `nova backup`: every collection as JSON Lines plus `files/`, written from one snapshot.
  It adds a manifest with the core, module and overlay versions and digests.
- `nova seed load <dir> [--database X]` builds on `nova restore`, into an empty database only. Then:
  - It **re-signs the track under the new hub's secret**. The track is MACed with the hub secret, which a backup never
    copies (track.py), so a restored seed would not verify. The first new event says "seeded from <seed digest>".
  - It makes fresh anchors.
  - It refuses a seed newer than the code and runs core and module upgrades for an older one.
- `nova init --overlay openteams --seed <dir>` = init plus seed load. `--demo` stays for modules' own demos.
- **CI seed (invented data, committed):** `tests/seeds/openteams/build.py` inits the overlay and points api at the fixture
  server. It loads the test templates, walks a month through the real workflows over the API with standin answers, and saves.
  Built in CI, so it never goes stale.
- **Laptop seed (real documents, never committed):** the same steps on the laptop, with the 45 real files and the generic
  template. Saved under the laptop's local Nova data.

## 3. What stops a real run today

1. **The stand-in is on and the web cannot switch it off.** `organization.sbir.stand_in: true` is in pack.json and not in
   `settings`, so `sbir_collect.collect` never calls SBIR.gov.
2. **With the stand-in off, a fresh install is bare.** sbir_demo only runs when `stand_in` is set. That leaves no SBIR
   Templates space, no templates, no role holders and no Agency records. The SBIR Documents space is still made by
   `act_open_batch`, and the setting's `agencies` list stands in for the records.
   - Templates. Without the released "SBIR submission template", `dms.make-package` makes no package and proposals take the
     no-package path. Drafts fall back to a plain Word file.
   - Role holders. All of this can be set up in the web (/team, dms uploads and release), or it comes from a seed.
3. **Real documents.** The review searches `type:Document@in_use`. The loader refuses a non-demo hub (item 9 in section 2).
4. **The analyst.** The hosted Sonnet needs `NOVA_ALLOW_EXTERNAL_MODELS=1` and the key in the server's environment (laptop:
   ~/.config/nova/anthropic.env), and the agent runner must be running. The pack already lists the model, with `files: true`.
5. **Network.** The pod or laptop needs egress to www.sbir.gov over https (`hub.outside`, public, keyless).
   - Checked on 2026-12-11: the API host no longer resolves, and SBIR.gov's API page says it is under maintenance.
   - The website's topic search (`/topics`, allowed by its robots.txt) has a Download button: a form post that answers
     with a CSV. Its header row is in words, there is one topic per row, the program may be BOTH, and there is no
     solicitation number. One download held 405 open topics. The loader reads that file (PR #17), and collection submits
     the form itself once the outside client allows a declared form (P1).
   - The back-off and the "load the export" path cover outages; a person can still attach a downloaded file.
6. **Stand-in answers stay loaded** (section 2, `STANDINS`). This is not a stop, but it is stand-in code in the product path.
7. Not blockers:
   - Submission to the agency is by hand, by design: the portal's confirmation goes in the manager's comment.
   - The monthly schedule and the hand start both work.

## 4. Phases

Each phase is its own PR, with CI as the gate, then a fast-forward to main and a check-in with the owner. The SBIR workflow
works after each phase: `tests/test_openteams_sbir.py` (4,390 lines) plus a laptop walk.

| Phase | Scope | Size | Risks |
|---|---|---|---|
| P1 Real collection | Core: the public outside client submits a declared search form; the `url` settings kind. Overlay: collection downloads the website's CSV (the API stays as a `source` option); declare the source address, agencies, programs, keywords and max_topics in `settings`; remove `stand_in` (key, branch, sbir_standin.py moved to the tests fixture server) | M | Test churn: many SBIR tests collect from the stand-in and now go through the fixture server. The website's form changing |
| P2 Seeds | `nova seed save/load` (track re-signed, manifest, upgrade on load); `init --seed`; the CI seed builder; laptop seed steps; laptop-dms-load works on a seed-building hub | M | Files kept in S3 (Tapas mode) must be in the backup (check `_dump`'s file source). Re-signing must say so on the track. Seed size in the repo |
| P3 Stand-ins, demo and upgrades out | sbir_drafts.py and `STANDINS` to test fixtures. demo.py and sbir_demo.py removed; `--demo` for openteams loads the CI seed. The demo-only template builders to tests/tools. upgrades.py removed; core drops overlay `UPGRADES`, with a guard test | M | Tests that rely on demo() |
| P4 Settings editors | Overlay roles, grants and data classes; overlay hosted-model entries; the read-only About card | M | The upgrade rule (the organization's version against the overlay's new text) |
| P5 Internet and leave-out editors | Per-agent internet tools and comments; "Not used here" for module definitions | M | Web-agent isolation must be re-checked on every approval; leaving out something still in use |
| P6 Real month | On the laptop: real SBIR.gov, the Sonnet analyst, the real documents, the full workflow through release. Saved as the laptop seed | S | Model cost (hosted Sonnet); the agency's real deadlines |

P4 and P5 can run in parallel with P1 to P3, since they touch different files. The core parts of P1 and P2 run in parallel with P4 and P5.

## 5. Questions, as decided by the owner

1. Should base, requires and version be changeable in the web? **Rec (accepted):** no. They define the install; show them read-only.
2. Should `settings` (which keys, which kinds) be editable in the web? **Rec (accepted):** no. It is the scripts' contract and changes with them.
3. A web change and an overlay upgrade touch the same role or definition: which wins? **Rec (accepted):** the web change. The upgrade arrives as a proposal with a diff.
4. A seed loaded on a new hub: re-sign the track under the new secret, or ship a demo secret? **Rec (accepted):** re-sign with a "seeded from" event; never ship a secret.
5. Should `--demo` for openteams mean "load the CI seed"? **Rec (accepted):** yes. `init --overlay openteams --demo` loads `tests/seeds/openteams`; the laptop uses `--seed <local dir>`.
6. Agencies: the setting list, Agency records, or both? **Rec (accepted):** Agency records only (editable records); drop the list after P1.
7. May P1 make one live call to SBIR.gov from the laptop to confirm the API's shape? **Rec (accepted):** yes, one-off and read-only, by the owner's go-ahead. **Decided:** talk to the website directly; collection submits its topic search form (see the approval above).
8. Should the CI seed walk a whole month, or stop at the batch? **Rec (accepted):** a whole month, so the demo opens with every state shown.
