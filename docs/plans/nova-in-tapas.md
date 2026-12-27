# Plan: Nova as a Tapas app

> Nova has no demo now (#83): what this plan says of `--demo`, `NOVA_DEMO`, the demo picker (`NOVA_DEMO_PICKER`, `/pick`),
> `--fresh`, a demo's people or its data is how it was then. Everyone signs in as their own Tapas name, and a signature asks for
> no passphrase. An organization starts empty, and Nova is shown from a saved one (README, "Showing Nova").

Status: planned 2026-12-09, as requested. It replaces "Nova on Nebari, beside Tapas" (2026-12-08,
`docs/plans/nova-on-nebari.md` until 033e15e1). Phases 1, 2, 6, 6B and 7 come from that plan almost unchanged; Phases 3,
4, 5, 8 and 9 are written for Tapas. Phase 10 (Nova's agents in Hermes) was added later the same day, and Phase 4 was
rewritten for powershift, deployed through its own guide (`/llms.txt`), then for the owner's answers on the database,
the image and staging, for what a trial on powershift showed, and for powershift's settings as its API gives them. The
test loop (Phase 8, Development and releases) was added next, then Google connections were deferred (Phases 6 and 6B
wait; Phase 7 runs without Drive). Last, Nova goes first onto a local Tapas on the owner's laptop, with its Mongo and
storage on the laptop's disk holding the demo, until the owner builds Nova's database and storage in AWS (Phase 4I).
Phase 3 is under way (branch `tapas`). Check in after each phase. Written for whoever implements it: read `AGENTS.md`
first.

Line numbers are from:
- Nova main `033e15e1` (no code has changed since `4304da01`);
- Tapas main `00de5b8b` (github.com/nebari-dev/tapas, formerly Javo; its Go module is still `javo`): the commit
  powershift runs, as v0.5.13.

If the lines have moved, find the code by name. Tapas docs are under `site/src/content/docs/` in its repo.

## Context

**The goal:** Nova running as a Tapas app, and the SBIR workflow rebuilt there on real data from every source it can
reach: SBIR.gov, the web, GitHub and the wiki, and Google Drive later (Phase 6). This replaces the demo's invented
topics and pages.

**How we got here.**
- 2026-12-08: the first plan made Nova a Tapas app (f0e70fad). It was dropped the same day for a Nebari pack of its own,
  because a shared Tapas app runs as one person.
- 2026-12-09: Nova is requested as a Tapas app. This plan comes back to Tapas, keeping what was decided in between:
  Tapas is the only chat, modules become standard packages installed from the web UI, Drive is live, and the SBIR
  agents are split.
- 2026-12-09, later: the Tapas is powershift (`https://powershift.openteams.app`). Nova is deployed the way its guide
  says (`/llms.txt`): a coding agent acting as the owner account, with secrets and sharing set in the browser.
- 2026-12-09, later still: the owner's answers. Mongo runs in Nova's pod for now; a staging app comes first; Nova's
  image is published on GitHub's registry, built by CI from main. powershift turned out to serve apps by path, and a
  shared app there can keep no files, so production also waits for a database outside the pod and for subdomain mode.
- 2026-12-09, a trial: a copy of Nova ran on powershift from a folder in the owner's home. It showed that Nova must put
  the app's prefix on its own links, and that staging's testers need a way to act as the demo's people (Phase 3A, 3D,
  4).

**What a Tapas app is, and what Nova does about each part**

| Tapas | What it means for Nova | Answer |
|---|---|---|
| An app runs as its owner, with the owner's secrets, home and group folders (`internal/controller/workspace/plan.go:216`) | whoever owns the app holds Nova's keys | a dedicated Tapas account owns Nova, never a person (Phase 4D) |
| A shared app reads its owner's folders read-only; `/tmp`, `/scratch` and `~/.cache` are writable but emptied when it stops (`using/sharing.md:39`, `internal/storage/podstorage/podstorage.go:115,183`) | no disk that keeps anything | Nova keeps nothing on disk. For now Mongo runs in the pod and holds only staging's demo, made again at each start; production's Mongo is outside the app (Phases 3B, 4A) |
| The app learns the viewer from `X-Tapas-*` headers, not a token; the email may be unverified (`using/apps.mdx:85-99`) | sign-in by header | the Tapas name is the key; email never admits anyone alone (Phase 3A) |
| Only Tapas's gateway reaches an app's pod (`internal/controller/namespace/reconciler.go:355`) | the headers can be trusted | checked by a probe app, locally and on powershift (Phase 8) |
| Shared apps get no model proxy and can't call Tapas connectors (`internal/gateway/apps/apiaccess.go:138`, `internal/connectors/caller.go:65`) | Nova brings its own keys | Anthropic and GitHub keys (Google's later) in the owner account's Tapas secrets |
| powershift serves apps by path on an apps host (`https://apps.powershift.openteams.app/u/<owner>/<app>/`), so every app shares one origin (`admin/app-addresses.md`) | a page on another app can act in Nova as whoever opens it | staging is shared only with testers, on demo data; production is shared once powershift is in subdomain mode, asked of its admins (Phase 4G) |
| Apps reach the internet, but inside the cluster only DNS, the gateway and the namespaces in `networkPolicy.egress.allowNamespaces` (`admin/configuration.md:48`) | Mongo needs a way in | for now Mongo and SearXNG run inside Nova's pod; later MongoDB Atlas through a private endpoint in powershift's subnet, its addresses in `allowClusterCIDRs` (Phase 4A) |
| An app is one pod | no second replica | one pod runs the pages, the agents (`nova serve --agents`), SearXNG and, for now, mongod; each agent run is a Hermes process in that pod (Phase 10) |
| A person deploys with a coding agent that follows the Tapas's guide (`/llms.txt`) once they approve its sign-in; secrets and sharing are set in the browser (`using/deploy-from-your-computer.md`) | no admin template, no deploy command of Nova's | the owner account's holders approve its sign-ins and enter the secrets (Phase 4) |
| An app can run any image (the `container` template). The cluster's nodes pull it at every start with their own credentials, never the platform's, and an admin may limit the registries (`admin/configuration.md:37`) | a private image needs powershift's admins | Nova's image is public on `ghcr.io/spectre-ns/nova`, named by digest (Phase 4B) |
| The gateway takes the app's prefix off each request and names it in `X-Forwarded-Prefix` (`admin/app-addresses.md:118`) | a link to an absolute path opens Tapas's web UI, and `/api` is always Tapas's own (`admin/app-addresses.md:95`): in the trial, Nova's `/board` reached Tapas's "No app with that name" page | Nova puts the prefix on its own links (Phase 3D) |
| An app is shared whole: "Anyone with the link" makes all of it public (`using/sharing.md`) | no portal, no webhooks | not in the first cut, as before (Phase 9) |

**Owner decisions**

- **Nova is a Tapas app** (2026-12-09). Its own server and pages run from Nova's image, named by digest, on the Tapas's
  Container image template, owned by a dedicated Tapas account and shared with the organization's group.
  **Tapas's source is not changed.**
- **Nova keeps its own web UI** (2026-12-09). Opening the Nova app in Tapas opens Nova's pages: records, approvals,
  signatures and module review. Nova's pages are generated from module definitions, and a second front end would
  rebuild that renderer.
- **Tapas is the chat** (2026-12-08). There aren't two chat applications. People talk to Nova from Tapas's chat (pi)
  and agents, through Nova's MCP servers added to Tapas as a connector. Nova's own chat is removed once that works.
  Agents doing workflow work stay in Nova: they are members working on records, not a chat.
- **Standard packages.** Modules, connectors and overlays become standard Python packages (wheels) with one manifest
  header, and Nova's image is built from a lock file.
- **Install from the web UI.**
  - The Modules page lists what the catalogs (package indexes) offer.
  - Any person may ask there for a module, or for a new catalog, and an approval puts it into force.
  - Today's two-person rule for code stays: one policy owner reviews, another puts it into force. A policy owner's
    own request counts as the review, so one approval is then enough.
- **MongoDB stays.** For now it runs inside Nova's pod (2026-12-09), holding only staging's demo data. Production's
  runs outside the app, on MongoDB Atlas reached through a private endpoint in powershift's subnet (Phase 4A).
  Backups are our own.
- **Google Drive, later.** No Google connections for now (owner, 2026-12-09): Phases 6 and 6B wait, and Phase 7 runs
  without Drive. When it comes, agents working on a workflow step get files people link, plus a live search, with no
  index, and the Google client is internal to the Workspace. Drive search in chat is dropped: Tapas has its own Drive
  connector.
- **People.** An admin adds people in Nova; nobody else gets in. In Tapas a person's first visit becomes a request the
  admin admits (Phase 3A). *Changed by #516 (2026-12-27): whoever Tapas lets through is a member from their first visit,
  and their groups come with their sign-in; asking first is an option (`docs/tapas.md`).*
- **Web search.** Nova hosts its own SearXNG, inside its pod (Phase 4A). Nova's `web_search` already speaks to it.
- **SBIR agents are split.** A **scout** searches the web with only the public topic text. The **analyst** reads the
  wiki and GitHub, and may only open web addresses; with Drive (later) it also reads Drive and searches only inside the
  Workspace's Drive. Words from private documents never go into a web search.
- **Real OpenTeams values live in the running Nova only** (its database), never in this public repo. The
  `overlays/openteams` example keeps its demo values.
- **Powershift, through its guide** (2026-12-09). The Tapas is powershift, and Nova is deployed the way its `/llms.txt`
  says: a coding agent signs in as the owner account once a holder approves, and secrets and sharing are set in the
  browser. This replaces "local first": a local twin of powershift runs the test loop and what needs admin rights (Phase
  4I).
- **The image on GitHub's registry** (2026-12-09). CI publishes Nova's image publicly at `ghcr.io/spectre-ns/nova`, from
  `main` only, with a build attestation, and the apps name it by digest (Phase 4B). Publishing the first image waits for
  the owner's go-ahead.
- **Staging first** (2026-12-09). A `nova-staging` app on powershift takes each change before production (Development
  and releases).
- **Agents run in Hermes, and learn nothing** (2026-12-09). Nova's workflow agents run in Hermes Agent, for its
  reasoning loop. Learning is off everywhere: no memory, no self-written skills. An agent's instructions are records in
  Nova, reviewed and versioned, and Hermes reads them as its skills. Hermes ships in Nova's image, in an environment of
  its own (Phase 10).
- **A test loop with a person only at the end** (2026-12-09). A coding agent can deploy through Tapas's API but can't
  open an app: Tapas never lets an API token act as a viewer (Tapas `internal/gateway/proxy/tickets.go:102-112`). So the
  agent tests Nova on a local twin of powershift, with the same Tapas, settings and kind of sign-in, signed in as test
  users. On powershift it reads Nova's own self-check in the app's log, and a person runs a short checklist before
  production takes a release (Development and releases).
- **On the laptop first** (owner, 2026-12-09: "run mongo and storage from my laptop with powershift on my laptop").
  - Nova runs on the local twin of powershift (Phase 4I), on the owner's laptop, as the app `nova` beside
    `nova-staging`. The laptop is short of memory, so `nova-staging` stays stopped and changes go straight to `nova`
    (owner, 2026-12-09).
  - Its data is the demo, kept for showing Nova (owner: "Data should live on the laptop to make Demos"). OpenTeams'
    real work waits for AWS.
  - Its Mongo and its backup storage run on the laptop, outside the cluster, on the laptop's own disk. So its data lasts
    across restarts and a rebuild of the twin.
  - The twin's `networkPolicy.egress.allowClusterCIDRs` lets app pods reach exactly those two addresses.
  - State goes in through Nova's CLI on the laptop (`nova init`, `nova restore`) and its web UI.
  - powershift (Phase 4 A to H) and CI's first image wait.
- **AWS for deployment** (owner, 2026-12-09: "I'll have to build out something in AWS for deployment", then "AWS will
  run a mongo database and some type of persistent storage", "it should be a within subnet connection", then "We can
  use private atlas connections"). The owner builds Nova's database and storage in AWS: MongoDB Atlas, reached through
  a private endpoint in powershift's subnet, and an S3 bucket. Nova itself runs on powershift. The laptop's data
  services stand in for them one for one, so moving is a change of addresses and keys. `docs/tapas-laptop.md` lists
  what the AWS side must provide:
  - the Mongo replica set and its three users;
  - the bucket and its key;
  - the addresses the cluster may reach.

**Still open**
- **The first image:** the go-ahead to publish it to `ghcr.io/spectre-ns/nova` (Phase 4B).
- **Subdomain mode** on powershift, before production is shared (Phase 4G).
- **A separate account for staging** (recommended). With one owner account, the sign-in the test loop holds could also
  move production, so the release gate (Phase 4F) would be an agreement, not a lock. An account of its own for
  `nova-staging` makes it a lock (Phase 4D).
- **The person's checklist, or a test account.** A person runs staging's checklist for now (Phase 8C). A dedicated
  OpenTeams test account, signing in with a password alone, would let the browser suite run it instead, if OpenTeams IT
  allows one.
- **Go-ahead:** Phases 1, 3 and 7, and the Phase 10 spike.

## Target shape

```
browser ── powershift's gateway (OpenTeams sign-in, TLS) ── https://apps.powershift.openteams.app/u/<owner>/nova/
              │  X-Tapas-Id, -User, -Email, -Name, -Groups   (forged ones stripped)
              ▼
  Tapas app namespace (made by Tapas; ingress from Tapas's gateway only)
    Nova app: one pod, Nova's image (ghcr.io/spectre-ns/nova@sha256:…) on the Container image template,
    owned by the account nova-service; keeps nothing on disk
       │  ├─ on 127.0.0.1 inside it: mongod (for now; emptied when the app stops) and SearXNG ──► search engines
       │  ├─► later: MongoDB Atlas, through a private endpoint in powershift's subnet (laptop for now, 4I)
       │  ├─► GitHub's MCP server, Anthropic, catalog indexes, Keycloak's keys (Google Drive later)
       │  └─► backups (nova backup, on a schedule, once Mongo is outside) ──► bucket the owner names
       ▲
  Tapas chat (pi) and agents ── Tapas /mcp ── connector "nova": the person's Keycloak token, internal host ──┘

  developer's computer: coding agent ── powershift's guide (/llms.txt), signed in as nova-service ──► Tapas API
                        local twin of powershift ◄── browser suite, signed in as test users (Phase 4I)
  GitHub: main ──► Actions ──► ghcr.io/spectre-ns/nova (public, by digest) ──► nova-staging, then nova

  Production is shared once powershift is in subdomain mode: https://<owner>-nova.apps.powershift.openteams.app/
```

| Shared service | Used for | How |
|---|---|---|
| Tapas gateway | sign-in, TLS, the address, who is viewing | by path on the apps host now, subdomain mode before production is shared; `X-Tapas-*` headers |
| Tapas app | what runs, its secrets, who may open it | the Container image template, with Nova's image by digest; two apps owned by `nova-service`: `nova-staging` (testers) and `nova` (the organization's group) |
| GitHub (`spectre-ns/nova`) | the code, and the image the apps run | Actions builds the image from `main` and publishes it on `ghcr.io/spectre-ns/nova` with an attestation |
| powershift's guide (`/llms.txt`) | deploys and upgrades | a coding agent signed in as `nova-service`; secrets and sharing in the browser |
| Tapas connectors | Tapas's chat and agents reach Nova | a custom MCP server on an internal host |
| Keycloak (Tapas's realm) | tokens for MCP calls | a client for Tapas's connector, with Nova's audience |
| MongoDB | Nova's data | for now mongod in Nova's pod (staging's demo only); production on MongoDB Atlas, through a private endpoint in powershift's subnet; on the laptop for now (Phase 4I) |
| Anthropic | hosted agents (Opus) | key in a Tapas secret |
| SearXNG (ours, inside Nova's pod) | web search for the scout agent | Nova's `searxng` search provider |

**Order.** These need nothing else first and run at once, each in its own worktree and branch: Phase 1 (packages), Phase
3 (Nova as a Tapas app) and Phase 7 (SBIR on real data, without Drive). The rest wait as follows:
- Phase 2 needs Phase 1.
- Phase 4I (the twin, with the laptop's data services) starts at once beside Phase 3; running Nova on it needs Phase
  3. The rest of Phase 4 waits for AWS (Still open).
- Phase 5 needs Phases 3 and 4.
- Phases 6 and 6B (Google) wait until Google connections are wanted (owner, 2026-12-09). Phase 6B also needs the owner's
  choices listed in it, and Phase 7's Drive parts need Phase 6.
- Phase 10 (agents in Hermes) starts with its spike at once. Its image step needs Phase 3D, and Phase 8's walk
  runs the agents on Hermes.

Check in as each phase finishes.

## Phase 1: standard packages (branch `packages`)

Today there are four formats of Nova's own:
- `module.json`, `connector.json`, the overlay's `pack.json` and `base.json`;
- each with its own fields and its own folder setting (`NOVA_MODULES` `pack.py:67`, `NOVA_OVERLAYS` `pack.py:62-64`,
  `NOVA_CONNECTORS` `connectors.py:40`);
- version styles that differ: a module counts up (wiki `"14"`), the core contract is `"1.19"` (`contract.py:26`), and
  the Python package still says `0.1.0`;
- dependencies that Nova checks itself (`requires`, `requires_core`, `contract.py:90-93`).

**A. One manifest header**
- Every module, connector, overlay and the base describe themselves with the same fields, with the same meaning:
  `id`, `name`, `summary`, `version`, `requires_core`, `requires` and `changes`.
- The overlay gains `id` and `version`, and its `requires` sits with the rest.
- One reader, `packmod.header(path)`, returns these fields for any kind.
- The fields as they are written today are still read.
- No definition's digest changes: the files keep their names and contents apart from the header.

**B. Each one is a wheel**
- `scripts/build-packages.py` builds one wheel per module, connector and overlay. The `pyproject.toml` is generated
  from the manifest header: version, summary and dependencies.
- No `pyproject.toml` is added to a module's folder, so the folder's digest (what a policy owner reviewed) stays as it
  is.
- The files go under `nova_modules/<id>/`, `nova_connectors/<id>/` or `nova_overlays/<id>/`, as package data.
- Entry points `nova.modules`, `nova.connectors` and `nova.overlays` map each id to its folder.
- Names:
  - the core is `nova-platform` (the import name and the `nova` command stay; `nova` on PyPI is OpenStack's);
  - the others are `nova-module-<id>`, `nova-connector-<id>` and `nova-overlay-<id>`.
- Install `nova-*` only from a catalog's index, never with PyPI as a fallback, so a same-named package elsewhere can't
  be picked up (dependency confusion).
- Dependencies:
  - `requires: ["dms", "inventory>=7"]` becomes `nova-module-dms` and `nova-module-inventory>=7`;
  - `requires_core: "1.18"` becomes `nova-platform>=1.18,<2`, the rule `contract.py` already applies.
- The core's package version is the contract version with a patch number: `1.19.0`, read from `nova/contract.py`.

**C. Nova finds installed packages**
- Search order: the entry points first, then the folder settings (kept for development), then the repo's own folders.
- `MODULES_DIR` becomes a list, as `CONNECTORS_DIRS` already is. Every caller of `MODULES_DIR` reads the list,
  including the Modules page (`records_pages.py:4318` reads one folder today).

**D. The image from a lock file**
- `pixi.toml` and `pixi.lock`, at the repository's root (added in Phase 3D if that comes first), pin Python, the
  core's libraries (pymongo, pypdf), and the programs Nova starts beside it (Phase 3D).
- The image (Phase 3D) installs that environment, makes the wheels, and installs them with `--no-deps --no-index` from
  that build, so nothing outside the lock is fetched.
- A Nebi workspace can hold this environment later, once Nebi is past alpha (Tapas `admin/nebi.md`). powershift offers
  no environments yet (`/api/environments`).

**E. Skills and docs**
- `add-module` and `add-overlay` learn the header and the build.
- `docs/overlays.md` says how a client's overlay is built and served from the client's own repo.

## Phase 2: catalogs, and requests in the web UI (branch `catalog`, after Phase 1)

**A. Catalogs**
- A catalog is a standard Python package index:
  - the simple API in its JSON form (PEP 691), with a sha256 for every file;
  - each wheel's metadata served beside it (PEP 658), so listing never downloads a wheel.
- The deployment names the first catalogs in `NOVA_CATALOGS` (the app's environment).
- The modules in Nova's image count as one more catalog, "in the image".
- A catalog that needs a token (a client's private index) is set only in the deployment, with its Tapas secret.
  Requests in the UI add only public catalogs.
- `NOVA_CATALOGS_LOCKED=1` turns off requests for catalogs.
- Nova reads indexes through `outside.Service`, so every call is on the track.
- `scripts/build-catalog.py` writes the wheels and a static index into a folder. A plain web server serves it, so
  tests can use a temporary one.
- Where OpenTeams' own catalog is hosted is decided before anything is published. Publishing is the owner's call.

**B. Requests**
- **Asking for a module.** On the Modules page, any person (never an agent) may ask for a module, connector or
  overlay version that a catalog offers, or for a newer version of one already installed, giving a reason.
- **Download, without running anything.** Nova then:
  1. downloads the wheel;
  2. checks the index's sha256;
  3. unpacks it, refusing absolute paths, `..`, links, and anything over a size limit;
  4. stores the files in GridFS, keyed by their digest.

  Nothing runs. Required packages that aren't installed are fetched with it.
- **Following the request.** It shows on the module's page with who asked and why. Policy owners are told
  (`_tell_approvers`, as `approve_module_code` does at `hub.py:1712`). Only one request for a package can be open at a
  time.
- **Review and approval** use the existing flow, reading the stored files instead of a folder:
  - review: `approve_module_code` (`hub.py:1691`);
  - install: `install_module` (`hub.py:1985`), upgrade: `upgrade_module` (`hub.py:2373`), changes: `module_plan`
    (`hub.py:2253`);
  - connectors: `approve_connector_code` (`hub.py:1770`) and `upgrade_connector` (`hub.py:1842`);
  - the overlay: `upgrade_pack` (`hub.py:588`).
- **Who signs.**
  - A request from a policy owner carries their review, signed as `module.code_approved`.
  - One approval from another policy owner then puts it into force.
  - A request from anyone else needs a policy owner's review and another policy owner's approval, as today.
  - Nobody approves their own request.
- **Asking for a catalog.** Any person may ask for one, giving its address, who publishes it, and why. A policy owner
  who didn't ask approves it, and it is on the track.
- **Declining** a request needs a reason. The stored files of a declined or replaced request are deleted; the track
  keeps its digest.
- A command for operators: `nova module request <catalog> <id> [version]`. The existing commands install and upgrade
  from a stored request.

**C. The app runs the reviewed files**
- Installed packages are read from GridFS, not from the image. The app writes them to a cache folder
  under `/tmp` (which a shared Tapas app may write) and loads them with the existing digest check
  (`load_module(expect_digest=…)`, `pack.py:627`).
- `sync_modules` (`hub.py:1096`) already brings other processes along (the backup job, an operator's CLI) when the
  installed set changes.
- So a restarted app runs exactly the reviewed files, and the image never has to change for a module.

**D. Limits**
- A package from a catalog may use only the standard library and Nova.
- One that declares any other dependency is listed as "needs a newer Nova" and can't be requested. It comes in
  through Phase 1's lock file instead.
- No publisher signatures yet. What protects Nova is the review of the exact files that will run, and a catalog's
  approval names whose index it is. Signatures (Sigstore) are a later step.

## Phase 3: Nova as a Tapas app (branch `tapas`, lanes in worktrees)

**A. Sign-in from Tapas's headers** (`nova/web/server.py`, `nova/hub.py`, `nova/db.py`, new
`nova/integrations/tapas.py`)
- `NOVA_AUTH=tapas` turns it on, in the app's environment (Phase 4C).
- **The headers.** `X-Tapas-Id` is the person's Tapas name (`alice-1a2b3c4d`): unique, never changes, and the key Nova
  stores. `X-Tapas-User`, `-Email`, `-Name` and `-Groups` are for display. Each value is percent-encoded UTF-8 and is
  decoded with `urllib.parse.unquote`. A request without `X-Tapas-Id` (nobody signed in) gets a 401.
- **Why the headers can be trusted, and how far.**
  - Tapas drops every `X-Tapas-*` header the browser or a template sends (`internal/gateway/proxy/viewer.go:22`).
  - Only Tapas's gateway reaches the app's pod. Tapas keeps a NetworkPolicy in every app namespace that admits only
    gateway pods (`internal/controller/namespace/reconciler.go:355`), so neither the owner's other apps nor other pods
    can call Nova with headers of their own. Phase 8 checks it.
  - Inside Nova's pod only Nova's image runs. Only the owner account can change which image, its command or its
    environment (Tapas `using/secrets.md`; Phase 4D). Python blocks are refused without an OS boundary (C).
  - Whoever signs in as the app's owner can change its environment and secrets, so the owner is a dedicated account
    (Phase 4D).
  - A signature in Nova records the Tapas name and that the person signed in through Tapas. Nova can't check a token
    for it, because Tapas gives apps the viewer's name, not their token. Phase 9 asks Tapas for an opt-in.
- **Finding the member.**
  1. By `external_id`, the Tapas name.
  2. If there is none, the person sees "Ask an admin to add you", and Nova records an **access request** with the Tapas
     name, username, email, display name, groups and time. Only one is open per name. It shows on the Members page.
  3. An admin admits it, choosing the roles, or declines it. Either way it is on the track.
  - **Invites.** An admin may invite an email ahead, with roles. A request whose email matches shows to the admin as
    "email matches an invite from <admin> (email not verified)", with the invite's roles suggested in words and none
    ticked. The person asking is told nothing of it. It is never admitted on its own, because Tapas says the email may
    be unverified, so someone can put an invitee's email on their own account. The card also warns when another open
    request, or a member, has the same email. Admitting leaves the invite in place until the admin withdraws it or
    ticks "use this invite", so one request can't use up an invite meant for someone else.
- **Storing the link:**
  - `external_id` in the members shape (`db.py:78`), with a unique partial index (`db.py:165`);
  - written by `_create_member` (`hub.py:3218`);
  - a new `access_requests` collection; admitting goes through `add_member` (`hub.py:3269`).
- **The first owner.**
  - `NOVA_TAPAS_OWNER` is the first owner's Tapas name (shown in their app addresses).
  - On a fresh install, the first visit with that name is created as owner by the installer actor, as
    `recover_policy_owner` does (`hub.py:3701-3731`).
  - The second policy owner is admitted the normal way.
- **The same person over MCP** (used in Phase 5). A Keycloak token names the person by `iss` and `sub`. Tapas names a
  person `<readable part>-<hex>`, where the hex is the start of sha256 of `iss`, a newline, and `sub` (8 characters,
  longer on a clash; Tapas `internal/naming/naming.go:24-42`, `internal/store/people.go:233`).
  - Nova computes that hash and looks for the one member whose Tapas name ends in a hex part that starts the hash.
  - On a match it stores the full hash on the member and finds them by it from then on.
  - No match, or more than one, is refused.
  - This relies on how Tapas forms names, which Tapas doesn't promise. If that changes, MCP calls are refused, never
    given to someone else. `docs/tapas.md` says so, and Phase 9 asks Tapas for a documented way.
- **Nova's own sign-in goes off.** Tapas mode turns off `/login`, `/setup`, dev sign-in and passphrases (routes at
  `server.py:193-197`), and `Unauthenticated` becomes a 401. Tapas groups are not used for roles: the app's sharing
  limits who reaches Nova.
- **Demo hubs: picking a person** (from the trial). Staging's testers aren't the demo's people. On a hub made with
  `--demo`, `NOVA_DEMO_PICKER=1` lets a viewer pick which of the demo's people they act as, from a list on the sign-in
  page.
  - It lists people only, never agents. A hub made without `--demo` refuses the setting.
  - The pick is kept per Tapas name in the database, so it lasts as long as the demo does. Signing out (a POST: opening
    `/logout` only shows the button) clears it.
  - Members with a Tapas name (admitted through Tapas, the first owner) are never listed or pickable. A signature
    records `picked` only when the signer was picked.
  - Signing a decision asks for a passphrase only if the picked person has set one, as in dev mode. The trial did the
    same.
  - Production never sets it (Phase 4C).
- **Expired sessions.** What Tapas's gateway answers a page's fetch after the session ends is checked on powershift.
  Nova's fetches reload the page when they get a 401 or a redirect to sign-in.
- **Public address.** `NOVA_PUBLIC_URL` is the app's address, used in links that leave the page: notices and OAuth
  metadata. Its path is also the prefix Nova expects (D). In Tapas mode Nova doesn't start without it, and logs why.

**B. Nothing kept on disk** (`nova/track.py`, `nova/hub.py`, `nova/cli.py`)
- So the app can be restarted (a sharing change restarts it) or moved, and one job backs up everything.
- **The secret.** `hub_secret` (`track.py:47-62`) doesn't write `.secret` in Tapas mode; `NOVA_SECRET` comes from a
  Tapas secret. `NOVA_STATE` stays set, to a path under `/tmp`, because `Hub(None)` opens a random database
  (`hub.py:275`).
- **The anchors.** An `AnchorStore` (with `append`, `lines`, `set_aside` and `exists`) sits behind `Track`
  (`track.py:109-333`), in two forms:
  - `FileAnchors`, as today;
  - `MongoAnchors`, in a **separate database** written by an **insert+find-only** Mongo user, so a cut track is still
    detected. There, `set_aside` inserts a marker instead of renaming.
- **The CLI** (`cli.py:148-165`, 197, 247, 506, 517-525, 633-670) goes through the store.
  - `nova backup` (`cli.py:621`) copies the anchors from it.
  - `init --force` never drops the anchors database.

**C. Python blocks without the OS sandbox** (`nova/sandbox.py`, `nova/backends.py`)
- Tapas runs apps under Pod Security `restricted`, so `unshare --user --net` may fail. Python blocks would then run
  unisolated, as the server's user, able to read its secrets through `/proc`.
- In Tapas mode, refuse python blocks with a clear message when `os_boundary()` (`sandbox.py:241-252`) finds no
  boundary.
- List which shipped modules use python blocks, and check in if any do.

**D. The image** (`Dockerfile`, `scripts/tapas-start.sh`, `pixi.toml`, `nova/web/`)
- **Under the app's prefix.** The Container image template takes the app's prefix off each request (`basePath: Strip`)
  and names it in `X-Forwarded-Prefix` (Tapas `admin/app-addresses.md:118`). In path mode the gateway passes a request
  for an absolute path to the app only when it is not a top-level navigation and not `/api`, `/u` or another path of
  Tapas's own (`:95`), and the app's cookies don't come with it (`:101`). So a link to `/board` opens Tapas's web UI (in
  the trial, its "No app with that name" page), and Nova's `/api/...` fetches reach Tapas, not Nova. In Tapas mode:
  - Nova puts the prefix in front of every link, form action, script and stylesheet it writes;
  - a small script in each page puts it in front of addresses the page builds later: fetches, live updates, and the
    page's own address changes;
  - redirects need nothing: the gateway puts the prefix on a stripped app's redirects to its own paths (`:88`);
  - the prefix is taken from the gateway's `X-Forwarded-Prefix` whatever the peer's address, as a plain path only, and
    is escaped where it is written. Only the gateway reaches the pod (A), and the gateway drops a prefix the browser
    sends (Tapas `internal/gateway/proxy/proxy.go:325`). Not through `_near` (`nova/web/server.py:43`), which Nova's
    other forwarded headers use: it knows only loopback and private ranges, and a cluster on AWS can give pods addresses
    in `100.64.0.0/10`, which Python doesn't count as private. On powershift every link could then have lost its prefix;
  - the prefix is checked against the path of `NOVA_PUBLIC_URL`. Tapas sends `/u/<owner>/<app>` with no slash at the end
    in path mode, and no header in subdomain mode (`internal/features/exposurepath/path.go:28`, `proxy.go:224`). Nova
    follows the gateway's prefix, since that is the address the browser is on, and writes the first one it gets to its
    log: `nova prefix: /u/<owner>/<app> from the gateway, matches NOVA_PUBLIC_URL`, or `differs` with both values. Each
    new value is logged once, and a difference fails the self-check;
  - Nova's pages keep the browser's default referrer policy: while apps share an origin, Tapas refuses an app's fetches
    whose `Referer` isn't one of the app's own pages (`:62`). Only the office page and its embed set a policy, and it is
    `same-origin` (`office_pages.py`, `_office_response`), because the gateway lets a frame of the app through only on
    such a Referer. Collabora is in the pod now (viewing; see "Not in the first cut" and `docs/tapas.md`);
  - nothing depends on a cookie of Nova's: sign-in is the header (A);
  - links that leave the page are built from `NOVA_PUBLIC_URL`.

  The trial did this by rewriting each HTML page on its way out (`href`, `src` and `action` values that start with one
  `/`) and adding such a script, which is a fair start. In subdomain mode, and outside Tapas, there is no prefix and
  nothing changes.
- **Readiness.** Tapas counts an image app ready once its port takes connections (Tapas
  `internal/controller/workspace/build.go:315-321`), so the start script starts Nova's server last, once Mongo is up
  and `nova init` is done.
- **Any user id, files read-only.** Tapas runs apps as uids from 100000 to 199999, with gid 100, and a shared app's home
  is read-only (Tapas `using/sharing.md:39`):
  - app files world-readable;
  - bytecode compiled at build time, with `PYTHONDONTWRITEBYTECODE=1`, and `PYTHONUNBUFFERED=1` so Nova's log reaches
    the app's log at once;
  - no `VOLUME`s and no `/state` or `/anchors` folders;
  - Nova writes only to `/tmp` and `/scratch`.
- **What it holds,** from `pixi.toml` and `pixi.lock` (Phase 1D; added here if Phase 1 hasn't yet):
  - Python, pymongo and pypdf: Nova's runtime;
  - beside it, each pinned: `mongodb` 7.0 from conda-forge (mongod; Phase 4A), the version Nova's tests and chart run,
    where the trial took 8.3; rclone (Phase 4E); and SearXNG in an environment of its own (`/opt/searxng`; Phase 4A);
  - Hermes, in an environment of its own (`/opt/hermes`; Phase 10A).

  None of these is part of Nova's runtime, and `AGENTS.md` says so.
- **The start script,** `scripts/tapas-start.sh`, is the image's command. It:
  1. starts mongod on `127.0.0.1` while no `NOVA_DATABASE` is set (Phase 4A), and SearXNG on `127.0.0.1:8888`;
  2. runs `nova init --if-new`, with the overlay from `NOVA_OVERLAY` (the overlay decides the modules), and `--demo`
     where `NOVA_DEMO=1`;
  3. runs `nova serve --agents` on 8200, the port the app names (Phase 4C). Nova's guard against 8080
     (`FORBIDDEN_PORTS`, `server.py:94`) stays: the trial ran on a template fixed on 8080 and had to lift it;
  4. runs `nova selfcheck` once Nova answers (below);
  5. stops them in order when the app stops.
- Nova's log names each secret it expects and lacks (Phase 4C).
- **The self-check,** `nova selfcheck`, is how an agent that can't open the app learns that it works: it writes its
  result to the app's log, which the agent reads through Tapas's API (Phase 4F).
  - **Everywhere, reading only:**
    - Nova's server answers on its port, and refuses a request with no viewer;
    - Mongo is a replica set and completes a transaction, and the anchors store answers;
    - each secret Nova expects is set, named and never shown;
    - SearXNG answers a query in JSON;
    - the outside hosts Nova uses (Anthropic and GitHub; Google once Phase 6 is in) answer a TLS connection, with no
      key sent;
    - the installed modules match their reviewed digests, and Hermes starts (once Phase 10 is in).
  - **The prefix, everywhere:** the line says whether a request through the gateway has come yet, and whether its prefix
    matched `NOVA_PUBLIC_URL`. Outside a demo hub, the pages aren't fetched (below).
  - **On a demo hub (staging), also:** the demo is made; pages fetched as a demo person through the picker, under the
    prefix `NOVA_PUBLIC_URL` names, have every link, form action, script and stylesheet start with it; and one demo item
    is walked by its agent on the model its profile names (in Hermes, once Phase 10 is in).
  - **These two write** (a stored demo pick, a work item done), so they run only when this start made the demo: its own
    mongod in the pod and a new `nova init`. The start script knows, and passes `--fresh` to `nova selfcheck`. A demo kept
    across restarts in an outside Mongo (the laptop's `nova` app) is written nothing: the pages are not fetched as a demo
    person and no item is walked, and the line says so.
  - **Outside a demo hub** it writes nothing: no record, no access request. It sends no `X-Tapas-*` headers, and renders
    no page as anyone.
  - **Its result** is one line: `nova selfcheck: passed` with the commit the image was built from, or `nova selfcheck:
    failed` with each failed check, one line each. It never writes a secret's value or a record's content.
  - It runs at each start, and the read-only checks run again every hour as a tick of `nova serve --agents`.
- **Built by CI only** (Phase 4B). The same image runs on plain Kubernetes.

## Phase 4: Nova on powershift (branch `tapas-deploy`, after Phase 3)

**The Tapas is powershift** (`https://powershift.openteams.app`; sign-in through OpenTeams; on AWS, `us-east-2`).
Nova goes there the way powershift's own guide says (`https://powershift.openteams.app/llms.txt`; Tapas
`using/deploy-from-your-computer.md`). It runs Nova's published image (B). There is no admin template and no deploy
command of Nova's own. The guide's steps:
1. **Sign-in.** A coding agent on a developer's computer starts a sign-in. Someone signed in to powershift as the owner
   account (D) checks the code and approves it.
   - The agent then gets a token that acts as the owner account for up to 8 hours.
   - The token is kept on that computer under `~/.config/javo/powershift.openteams.app/`, and is never printed.
   - It shows under **Settings, API tokens** as "Agent login", where it can be revoked at once.
2. **Look around.** The agent reads `/api/me`, `/api/info`, `/api/templates`, `/api/sizes`, `/api/idle-stop`,
   `/api/storage`, and the apps if they exist.
3. **Create or change the apps** (B, C, F). The agent:
   - checks the app's address: `status.url` from `GET /api/workspaces/<name>` must equal `NOVA_PUBLIC_URL` (C);
   - waits for `Running`;
   - reads the self-check's line in the app's log (Phase 3D);
   - when a start or the self-check fails, reads the steps, the logs and Tapas's diagnosis;
   - gives the app's link.
4. **Secrets and sharing stay in the browser** (D). The agent never sees a secret's value and never sets sharing.

**What powershift is known to do** (read 2026-12-09, through its API signed in as a person, and from its public pages):
- **Version:** Tapas v0.5.13 at commit `00de5b8b` (`/api/info`), the commit this plan's Tapas lines come from. Its API
  docs page is off; `/api/openapi.json` is public.
- **Sign-in** is only through Keycloak, labelled "OpenTeams" (realm `nebari` at `keycloak.powershift.openteams.app`;
  `/api/auth/options`). There are no local accounts.
- **Apps are served by path, on an apps host:** `https://apps.powershift.openteams.app/u/<owner>/<app>/`.
  - Every app shares that one origin.
  - The name `*.apps.powershift.openteams.app` already reaches the same gateway, but its certificate doesn't cover
    it, so subdomain mode isn't on (G).
- **The Container image template** (`container`) runs any image the app names, on the port the app names (8080 when it
  names none). It takes the prefix off (`basePath: Strip`), runs the image's own command unless the app gives one, and
  has no sign-in of its own (`appLogin: Disabled`). Unless the app says otherwise, idle stop is Off and API access None;
  it may be shared up to Public.
- **Sizes:** small (1 CPU, 2 GB; the default), medium (2 CPU, 4 GB) and large (4 CPU, 16 GB). Custom amounts aren't
  allowed.
- **Idle stop** may be Off; otherwise from 10 minutes to 7 days.
- **People's files** are on shared storage (10 GB each, not enforced): the network drive the trial found.
- **No pixi environments** (Nebi) are offered.
- **A shared app can keep no files.**
  - Its home is read-only.
  - `~/.cache`, `/tmp` and `/scratch` are emptied when it stops (Tapas
    `internal/storage/podstorage/podstorage.go:115,183`).
- **Not shown by the API:** whether images are limited to some registries (G). Making staging settles it.

**A trial** (2026-12-09) ran a copy of Nova there, as a private app from a folder in the owner's home, on a template
fixed on port 8080, with Mongo in the home folder and agents on Anthropic. Size medium (4 GB) held Nova and mongod. It
showed:
- Nova's links have to carry the app's prefix (Phase 3D);
- testers on a demo need to pick a demo person (Phase 3A);
- the home folder is a network drive, no place for Mongo (A);
- a coding agent running inside Tapas can't change an app once it holds a secret (F).

**The first step of this phase** follows the guide's step 2 as the owner account, checks that the above still holds, and
writes it down in `docs/tapas.md`. Anything that differs from this plan is a check-in.

**A. Where the data lives**
- **For now, MongoDB runs in Nova's pod** (owner, 2026-12-09; a database outside the pod is deferred).
  - **How it runs.** mongod comes from the image (Phase 3D). It runs as a one-member replica set, since Nova needs
    transactions, and listens on `127.0.0.1` only.
  - **Its keyfile and users** are made at each start, with passwords the start script makes and hands to Nova:
    - `readWrite` on Nova's database;
    - insert and find only on the anchors database;
    - `backup`.
  - **It loses its data whenever the app stops.** The data is in `/scratch`, because a shared app has nowhere else to
    write (above). Not the home folder even while an app is private: it is a network drive (the trial). Stops include a
    restart, a change to sharing or a secret, a new image, and a move to another node.
    - So it holds only what can be made again: staging's demo data, made at each start by `nova init --if-new`
      with `--demo`.
  - **The anchors prove less here.** In the same pod, they (Phase 3B) prove nothing against someone who controls the
    app, because Nova's own process can reach the keyfile and the users' passwords. That's acceptable for demo data,
    and it is one more reason production waits.
  - **Memory.** The app's size counts mongod, with a small cache (`--wiredTigerCacheSizeGB 0.25`).
- **Production's database is MongoDB Atlas, reached privately** (owner, 2026-12-09: "AWS will run a mongo database and
  some type of persistent storage", "it should be a within subnet connection", then "We can use private atlas
  connections"). The laptop's Mongo stands in for it now (I):
  - **Atlas on AWS,** a dedicated cluster (M10 or larger, which private endpoints need) in powershift's region,
    `us-east-2`: three members across zones, with continuous backups. It is real MongoDB, so transactions and GridFS
    work.
  - **A private endpoint (AWS PrivateLink) in powershift's subnet.** An interface endpoint in powershift's VPC reaches
    Atlas's endpoint service; its addresses are in that subnet, one per zone where powershift has a subnet in each.
    Nothing goes over the internet, and Atlas's access list admits no public address.
    - The endpoint's addresses, each as a /32, go in powershift's `networkPolicy.egress.allowClusterCIDRs`.
    - The endpoint's security group admits Atlas's ports from the cluster's subnet only.
    - Making the endpoint needs powershift's AWS account, and the list needs its admins (G).
  - **The address Nova uses** is Atlas's private-endpoint connection string. Its names resolve, through ordinary DNS,
    to the endpoint's private addresses. `mongodb+srv://` works: pymongo brings its DNS support (dnspython).
  - Every app on powershift can reach the endpoint, so the users' passwords keep other apps out. TLS is always on.
  - The same three users as in the pod, as Atlas database users, with the anchors in a database of their own (Phase
    3B). The anchors user's role (`find` and `insert` on the anchors collection only) is a custom role in Atlas.
  - `nova-data` on powershift's own cluster is dropped: the owner builds the database in AWS.
  - **Starting on it.** A person sets `NOVA_DATABASE` and the others as secrets (D). With them set, the start script
    starts no mongod, and `nova init --if-new` makes the install once. The laptop's demo data never moves there.
- **SearXNG also runs inside Nova's pod.**
  - It is in the image, pinned (Phase 3D).
  - It listens on `127.0.0.1:8888` only, with the `json` format on (`nova/internet.py` needs it), its limiter off,
    and a secret key made at start.
  - Only processes in the pod reach it, so it needs no network rules. `NOVA_SEARCH_URL=http://127.0.0.1:8888`.

**B. What runs: Nova's image on the Container image template** (owner, 2026-12-09)
- **The template** is `container` (Container image), as the guide says for a published image. The app names its image
  and port; the template takes the prefix off (`basePath: Strip`, Phase 3D) and checks readiness by a TCP connect.
- **The image** is `ghcr.io/spectre-ns/nova`, public, always named by digest (`ghcr.io/spectre-ns/nova@sha256:…`),
  never by a tag. Port 8200, with the image's own command (Phase 3D). It runs as the owner account's user, never root.
- **Why public, on GitHub's registry:**
  - Tapas never offers registry credentials for an app's image: the cluster's nodes pull it with their own (Tapas
    `admin/configuration.md:37`). A public image needs nothing from powershift's admins.
  - The repository is already public, and the image holds no secret and no OpenTeams value. Those come from Tapas
    secrets and from Nova's database.
  - GitHub Actions publishes there with its built-in token, so no new secret is made.
  - The alternative, a private repository in Amazon's registry in powershift's AWS account, needs its admins to make
    it and to let CI push to it.
  - Not Docker Hub: Tapas pulls at every start (below), and Docker Hub limits anonymous pulls.
- **Built and published by CI.**
  - A GitHub Actions workflow builds the image from `main` only and publishes it with the built-in `GITHUB_TOKEN`
    (`packages: write`).
  - It adds a build provenance attestation that ties the digest to its commit and workflow; `gh attestation verify`
    checks it.
  - Images are never built for powershift on a laptop.
  - **The first publish waits for the owner's go-ahead.**
- **Pulled at every start.** Tapas pulls an app's image each time (`imagePullPolicy: Always`), so a start needs GitHub's
  registry to answer.
- **The addresses** are `https://apps.powershift.openteams.app/u/<owner account's Tapas name>/nova/`, and
  `…/nova-staging/` beside it.

**C. Creating the apps** (`POST /api/workspaces`, the guide's step 5)
- `displayName` ("Nova", "Nova staging"), `template: container`, `image` (`ghcr.io/spectre-ns/nova@sha256:…`),
  `port: 8200` and `apiAccess: None`. No command: the image's own runs (Phase 3D).
- `size`: medium (2 CPU, 4 GB) to start, which held Nova and mongod in the trial. Large (4 CPU, 16 GB) once SearXNG and
  the agents in Hermes need more; the Phase 10 spike measures a run.
- `idleStopMinutes: 0` (Off) for production, because the agents work while nobody watches; powershift allows it. Staging
  may stop when idle (after 10 minutes at the least), since its demo is made again at start.
- `env`, plain values only:
  - `NOVA_AUTH=tapas`;
  - `NOVA_PUBLIC_URL`, the app's address: `https://apps.powershift.openteams.app/u/<owner>/<app>/`, from the owner
    account's Tapas name (`/api/me`) and the app's name. Once the app is made, the agent compares it with the address
    Tapas gives the app (`status.url`). If they differ, it sets the value Tapas gives and the app restarts. It checks
    again after every move (F), and when powershift moves to subdomain mode (G);
  - `NOVA_OVERLAY` and `NOVA_CATALOGS`;
  - `NOVA_SEARCH_URL` and `NOVA_ALLOW_INTERNET=1`;
  - `NOVA_ALLOW_EXTERNAL_MODELS=1`, so agents may use Anthropic where the organization approved it for them;
  - for staging only, `NOVA_DEMO=1` and `NOVA_DEMO_PICKER=1` (Phase 3A);
  - for production only, `NOVA_TAPAS_OWNER`.
- The app starts without its secrets and waits for them (D). Nova's log says which are missing.

**D. The owner account, its secrets and sharing**
- **A dedicated OpenTeams account,** `nova-service`, that is no person.
  - It owns only Nova's two apps and their secrets.
  - Two people hold its credentials, with MFA. It isn't used day to day.
  - If the owner agrees (Still open), `nova-staging` instead gets an account of its own, `nova-staging-service`, held by
    the same two people, so a sign-in that moves staging can't move production.
- **What the account can do:** change the apps' image, command, environment and secrets, which decide what runs;
  restart, stop or delete them; and start other apps that read its secrets. That is why two people hold it.
- **What it can't do:** publish an image (only CI does, from `main`; B), or cut the track unseen once production's
  database is outside the pod (Phase 3B).
- **Tapas's platform admins** can stop, start and delete the apps and read their logs, as for any app. They can't change
  what an app runs, or which secrets it gets.
- **Secrets, in the browser.** A person holding the account enters them under Settings, Secrets, then picks each one by
  name for an app's environment variables.

  | Secret | What |
  |---|---|
  | `NOVA_SECRET`, `NOVA_STAGING_SECRET` | each a long random value from that person's password manager; each app gets its own as `NOVA_SECRET` |
  | `NOVA_DATABASE`, `NOVA_ANCHORS`, `NOVA_BACKUP_DATABASE` | production's three Mongo users, once its database is outside the pod (A); `NOVA_ANCHORS` is a `mongodb://` URL |
  | `ANTHROPIC_API_KEY` | the hosted agents |
  | `NOVA_GOOGLE_KEY` | the Drive service account, only once Phase 6 is in (deferred) |
  | `NOVA_GITHUB_TOKEN` | GitHub's MCP server, read-only (Phase 7) |
  | `NOVA_BACKUP_S3_KEY_ID`, `NOVA_BACKUP_S3_SECRET` | the backup bucket (E) |

  - `docs/tapas.md` lists the secrets with their notes.
  - The agent checks the names with `GET /api/secret-names`, and asks for any that are missing.
  - Changing a secret restarts the app.
- **Staging's secrets, while apps share one origin,** are only its `NOVA_SECRET` and `ANTHROPIC_API_KEY`. The GitHub key
  (and Google's, once Phase 6 is in) waits for subdomain mode, since a page on another app could use it as a tester.
- **Sharing, in the browser:**
  - **Staging:** "Only people added": the people testing. It holds demo data only, and each tester knows that apps on
    powershift share one origin (G).
  - **Production:** the organization's group, and only once powershift is in subdomain mode (G). In path mode, any app
    a viewer opens on the apps host could act in Nova as them. Tapas's own advice is to keep apps that hold secrets
    private (Tapas `admin/app-addresses.md`).
  - The agent reads the sharing (`GET /api/workspaces/<name>/sharing`), and says when it differs.
  - Moving an app off Private restarts it, and staging makes its demo again.

**E. Backups of our own** (production only, once its database is outside the pod; staging's demo needs none)
- `nova backup` runs inside the app on a schedule (`NOVA_BACKUP_SCHEDULE`, a tick of `nova serve --agents`), as the
  backup user. It copies the database, its files and the anchors (Phase 3B).
- It writes to `/scratch`, and rclone from the image sends the result to the owner's S3 bucket in AWS (for now the
  laptop's S3-compatible server, I). A set number of backups is kept, and each one is on the track.
- Restoring is `nova restore`, run from a developer's computer against a scratch database first (`docs/tapas.md`).
- Atlas's continuous backups run beside ours. Ours stay the backup we can restore anywhere.

**F. Upgrades: a new digest**
- **Staging first.** CI publishes a new image from `main`. Staging takes it by `PUT /api/workspaces/nova-staging/launch`
  with the new digest. The app restarts on it and makes its demo again.
- **Checked by the self-check.** After each move, the agent waits for `Running` and for the self-check's line in the
  app's log (`GET /api/workspaces/<name>/logs`), for up to 15 minutes. If it fails or never comes, the agent reads the
  events and Tapas's diagnosis, moves the app back to the last digest that passed, and reports what failed.
- **Then production,** the same way, with a digest staging passed. **Choosing that digest is the release gate:** only
  the owner account's holders can approve the sign-in that moves an app.
- **From a developer's computer.** These calls go through the guide's sign-in, which acts as the owner account. A coding
  agent running inside Tapas can't change an app that holds a secret: the person approves each change (Tapas
  `admin/ai.md:78`), as the trial found.
- An upgrade doesn't change what's in force. Newer module versions in the image show on the Modules page as "Upgrade to
  version N", and go through Phase 2's review.

**G. What powershift's admins are asked for** (listed in `docs/tapas.md`; none of it blocks staging)
- **Subdomain mode, before production is shared.**
  - `*.apps.powershift.openteams.app` already reaches the gateway. What's missing is a wildcard certificate for it,
    and `config.urls.mode: subdomain` with `appsDomain: apps.powershift.openteams.app` (Tapas
    `admin/app-addresses.md`).
  - Nova then moves to `https://<owner>-nova.apps.powershift.openteams.app/`, and `NOVA_PUBLIC_URL` with it.
- **A size above large,** only if Nova needs more than 4 CPUs and 16 GB (Phase 10's spike).
- **Images from `ghcr.io`,** if powershift limits the registries (`containerImages.allowedRegistries`).
- **Atlas's private endpoint in powershift's subnet** (A): the interface endpoint made in powershift's VPC, and its
  addresses, each as a /32, in `networkPolicy.egress.allowClusterCIDRs`.
- **Nova as a connector** (Phase 5A): a custom MCP server on Nova's internal host, with that host in
  `connectors.internalHosts`, its tools marked read or write, and the OAuth client in Keycloak.
- **Memory (mem0) off.** If powershift's memory is on, what people type to pi about Nova, and the start of pi's
  answers, may be kept as facts about them (Tapas `admin/memory.md`). Nova's agents learn nothing (Phase 10), but
  whether people's chats are remembered is powershift's setting, and the plan asks for it to be off.
- **Its Helm values, with the secrets taken out,** so the local twin runs with the same settings (I). They are kept on
  the developer's computer, never in this repo, and asked for again when powershift changes them.

**H. Docs.**
- `docs/tapas.md` covers:
  - following the guide for Nova, and the values for each call;
  - the secrets, sharing and the images;
  - the database, now and later;
  - backups and restore;
  - the asks in G.
- `AGENTS.md` says that deploying goes through the guide, and that an agent never handles secret values.

**I. A local twin of powershift: the test loop's first stage** (`make up` in a separate worktree of the Tapas repo)
- **The same Tapas.** The worktree is checked out at the commit powershift runs (`/api/info`; `00de5b8b` today), and
  moved when powershift upgrades. Tapas's source isn't changed, and nothing is pushed to nebari-dev.
- **The same settings.** After `make up`, `scripts/tapas-twin.sh` applies powershift's Helm values (G) over the local
  release with Helm, changing only what must differ (below). Until the values come, it sets what powershift shows a
  signed-in person: path mode on an apps host, the templates, sizes, idle stop and storage.
- **The same kind of sign-in.** Keycloak is the only sign-in, labelled "OpenTeams", as on powershift. Local sign-in is
  turned off (`config.auth.local.enabled: false`).
- **Settings for `make up`:** `JAVO_KEYCLOAK=1` (the test Keycloak) and `JAVO_HTTP_PORT=8090`. Never ports 8080, 9980 or
  11434 (`AGENTS.md`).
- **Accounts,** all in the test Keycloak, each with a password generated into a file (mode 0600) and never printed.
  Tapas's scripts make `alice` and `bob`; ours adds the others through Keycloak's admin API:
  - `nova-service` owns the apps, as on powershift;
  - `alice` and `bob` are the testers, and their MCP tokens match their Tapas names as on powershift (Phase 3A);
  - `carol` is someone the apps aren't shared with.
- **A parity check,** `scripts/tapas-parity.py`, runs before each use. It reads what any signed-in person can read on
  both: `/api/info`, `/api/auth/options`, `/api/templates`, `/api/sizes`, `/api/idle-stop`, `/api/storage`,
  `/api/storage/placement`, `/api/environments`, `/api/connectors`, `/api/engines`, `/api/plans`, `/api/ai/status` and
  `/api/chat/status`. With the hosts taken out, any difference stops the loop until the twin is fixed. powershift's side
  is read during the agent's approved sign-in, and kept on the developer's computer with its date. It is read again when
  powershift's commit changes.
- **What can't be the same,** listed in `docs/tapas.md` and checked by stages B and C of Phase 8:
  - hosts and TLS: `http://javo.localhost:8090` and `http://apps.localhost:8090` instead of HTTPS, so cookies aren't
    marked Secure;
  - the cluster: k3s in a container instead of powershift's on AWS, with another network plugin, storage and nodes.
    Tapas checks at start that NetworkPolicy is enforced, on both. Pods get other addresses too (k3s uses
    `10.42.0.0/16`), so nothing of Nova's may depend on the gateway's address: the prefix doesn't (Phase 3D);
  - who stands behind sign-in: the test Keycloak has plain passwords, where powershift's may send people on to
    OpenTeams' own accounts and ask for MFA;
  - the outside network, and later the real Google Workspace (Phase 6).
- **A twin in the cloud,** with powershift's chart and values on a cluster like its own, is the next step only if one of
  these differences hides a failure that staging finds. It needs the owner's go-ahead.
- **The image** is built from the working tree by `scripts/tapas-local.sh` and pushed only to the local registry every
  Tapas checkout shares (`localhost:5001`). It is never published.
- **The apps** are made and moved by digest with the same API calls as on powershift (C, F), by the script, as
  `nova-service`:
  - `nova-staging`, with the demo and the picker;
  - `nova-signin`, without the demo, for the sign-in checks;
  - `nova`, the demo kept for showing Nova (owner, 2026-12-09): `--demo` and the picker, on the laptop's data
    services (below), made once and kept across restarts.

  Here the script also sets the secrets and the sharing through the API, because every value is made up: a random
  `NOVA_SECRET`, and sharing with `alice` and `bob`. For an agent walk on Anthropic, the script copies the key from the
  developer's key file into the app's secret, never printing it. On powershift both stay in the browser (D).
- **The browser suite,** `tests/tapas/`, signs in as each test user through Keycloak, the way Tapas's own end-to-end
  tests do (`test/e2e/oidc_test.go:68`), and runs Phase 8A. It uses Playwright, in a venv of its own like the videos'
  (`marketing/videos/README.md`), outside Nova's runtime. It is skipped unless `NOVA_TAPAS_LOCAL` names the twin.
- **What needs admin rights** is set here too, as powershift's admins would: the connector (Phase 5A), subdomain mode on
  `apps.localhost`, and `allowClusterCIDRs` for the laptop's data services.
- **The laptop's data services** (`scripts/laptop-data.sh`; owner, 2026-12-09), standing in for what the owner builds
  in AWS:
  - **Mongo:** a one-member replica set with a keyfile and auth, in a container outside the cluster. Its data is in a
    folder on the laptop's disk, never tmpfs. It has the three users of Phase 4A plus root.
  - **Storage:** an S3-compatible server for the backup bucket, its data in a folder on the laptop's disk.
  - The laptop's CLI reaches both on `127.0.0.1`. The twin's pods reach both on private addresses that survive restarts,
    listed one by one in `networkPolicy.egress.allowClusterCIDRs`. That opens them to every app on the twin, so the
    users' passwords are what keep other apps out, as on powershift.
  - The keys are in files of mode 0600 on the laptop, never printed. The data outlives `make down`.
- **Otherwise a test bed:** a privileged k3s container, and test accounts.

## Phase 5: Tapas as Nova's chat, through MCP; Nova's chat removed (branch `mcp-chat`, after Phases 3 and 4)

**A. Nova as an OAuth-protected MCP server** (done, issue #103: `nova/web/mcp_pages.py`, `nova/mcp.py`,
`nova/integrations/oidc.py`, `nova/integrations/rsa.py`; set up as in `docs/tapas.md`, "Nova over MCP from Tapas")
- **Metadata.** `/.well-known/oauth-protected-resource` (RFC 9728) names Nova's MCP address as the resource and the
  realm's issuer as its authorization server. The core may serve `/.well-known/`; only definitions are kept off it
  (`pack.py:482`).
- **Keycloak tokens on `/mcp/<server>`.** Before this phase only `Bearer nova_…` was accepted. Nova now also accepts
  Keycloak access tokens:
  - the RS256 signature, against the realm's keys (JWKS, cached and fetched again when an unknown key id arrives),
    verified with Python's `pow()` and no new dependency (`AGENTS.md`);
  - `iss` (`NOVA_OIDC_ISSUER`), `exp`, and an `aud` that names Nova (`NOVA_MCP_AUDIENCE`);
  - the member found by Phase 3A's hash; a token with no `sub` is refused (the client needs Keycloak's `basic` scope).

  The RSA parts (a DER key reader, `pow()`) live in `nova/integrations/rsa.py`. The keys are read from
  `NOVA_OIDC_JWKS_URL` when the pod cannot reach the issuer's own address.
- **`/mcp` takes only the token.** Tapas's connector calls Nova's Service directly, with no `X-Tapas-*` headers; Nova
  ignores those headers on `/mcp`.
- **Tapas's OAuth client.**
  - Tapas finds the authorization server from this metadata, or, where the issuer's address means something else
    inside the cluster (the laptop twin's `keycloak.localhost`), is given the sign-in address and the token address
    (the Keycloak Service) by hand.
  - A Keycloak admin makes a confidential client for Tapas's connector. Its redirect address is
    `https://<tapas host>/settings/connections/callback/<short name>`, an audience mapper adds Nova's audience, and the
    realm's `basic` client scope is among its defaults (it puts `sub` in the token). The admin pastes its id and secret
    into Tapas (Tapas `admin/connectors.md:32-33`).
  - `docs/tapas.md` gives the steps.
- **`/mcp/all`.** One server with every server's tools, each named with its server, because a Tapas connector is one
  address.
- **Registering in Tapas.**
  - A Tapas admin adds Nova as a custom MCP server at `http://<service>.<namespace>.svc:8200/mcp/all`, with that host
    in `connectors.internalHosts` (Tapas `admin/connectors.md:41-51`). On powershift this
    is an ask (Phase 4G).
  - Tapas's gateway makes the call, and the app namespace's policy admits it.
  - Each tool is set to read, write or off (read where Nova marks it `readOnlyHint`). Tapas asks the person before each
    write, and sends the person's token with each call.
  - Each person connects their account once, in **Settings, Connected accounts**.

**B. A model reading for the person** (done, issue #103; the plan's "people_only data classes" restated in today's
access terms, since groups and access schemes replaced data classes)
- **Every Keycloak token on `/mcp` is a model acting for a person.** `NOVA_MODEL_CLIENTS` lists the client ids (`azp`)
  accepted (Tapas's connector client); a token from any other is refused. The client must also be one a policy owner
  attested for the server (its `clients` list, with where it runs), so the two-person control on letting a client reach
  the organization's data holds. Nova builds an in-memory credential and puts it through `admit` unchanged.
- **Reads.** A model reads with the person's groups minus every group marked `"people_only": true`, the rule that already
  keeps such groups from agents. The organization's `owner` relation gives it nothing: only groups do.
  - The consequence: in openteams the SBIR records (the private SBIR document space, reached only through the three
    people-only SBIR groups) are never read from the Tapas chat, because their text comes from strangers and may carry
    instructions, and Tapas's model may hold Gmail or Slack write tools. Documents (`documents`, held by `everyone`) are
    read.
  - Not built: the plan's `mcp.model_classes`, an organization-wide limit on what models may read. Nobody needs it yet;
    it can come later as a list of schemes.
- **Writes are marked.** Records a model client writes are marked as an agent's words (`keep.mark_kept`, with
  `outside: true`). Agents that read them later get them framed as content to read, not instructions.
- **No move into force.** A move that puts a record into force isn't offered, and is refused, as for agents
  (`acts_as_agent(member)`).
- **The track** shows `via: "model"` with the client, on `mcp.called` and on every change the call causes.

**C. Chat features that become tools** (done, issue #103)
- **Keeping a draft.** No new tool: the create and edit tools on the module servers (dms's documents) make a draft in
  the type's start state, marked as an agent's words; the person moves it on in Nova.
- **Setup changes** (done, issue #82). The propose tools are on a server of their own, `setup`, not on the organization's
  server: see "Changing configuration from the chat" in `docs/tapas.md`.
- **Reading sources.** `sources_search` and `sources_read` are core tools over the documents the person may read (B's
  rule), through the existing index.

**D. Remove Nova's chat** (the last step, once Tapas works against Nova in staging)
- **Removed:**
  - `nova/chat.py`, `nova/chat_attach.py`, `nova/config_chat.py`, `nova/web/chat_pages.py` and
    `nova/web/config_chat_pages.py`;
  - chat's parts of `server.py`, `assets.py` (`NovaChat`), `live_pages.py` and `record_work.py`;
  - the chat path of `nova/keep.py` (`mark_kept` and `framed_for` stay);
  - document agents and custom agents (`is_document_agent` `hub.py:3017`, `propose_custom_agent` `:4407`,
    `approve_custom_agent` `:4465`, the chat extension in `sources.py`);
  - the per-chat thinking choice (`max_thinking`). A profile's `thinking` still drives automation.
- **The record stays.** Chats were never deleted, so the `chats`, `chat_messages` and `config_drafts` collections
  (`db.py:131-136`) stay in the database with what they hold, and `nova backup` keeps them. Nothing shows them.
- **What stays:**
  - workflow agents, including the research loop's `settle` (`engine.py` uses it);
  - the project-management research-page workflow.
- The demo's chat planner (a custom agent in the demo database) goes. Planning stays in that workflow.
- `AGENTS.md`, the docs and the skills lose their chat sections.

## Phase 6: Google Drive, linked files and live search for agents (branch `drive`; deferred)

**Deferred** (owner, 2026-12-09): no Google connections for now. This phase and 6B wait, kept as written for when they
are wanted. Meanwhile Phase 7 runs without Drive.

**Shared parts**
- **Credential.** A Google service account with domain-wide delegation, scope `drive.readonly` only. Its key is in a
  Tapas secret of the owner account. A Workspace super admin grants the delegation once. Every call impersonates a
  member, so Google applies that person's own access.
- **Signing.** The service-account assertion (RS256) is signed with no new dependency: a PKCS#1 v1.5 signer on
  Python's `pow()`, with the DER key reader in `nova/integrations/rsa.py` (shared with Phase 5's verifier), in
  `nova/integrations/google.py`. It is tested against `openssl dgst -sign`. Access tokens are cached in memory per
  person until they expire. Nothing is stored.
- **`outside.Service`** (`nova/outside.py:115`) gains a bearer token per call, form-encoded POST, and a bytes mode with
  a size cap. Calls are still recorded through `hub.outside` (`hub.py:1160`).
- **Reading a file** (`google.drive_text`):
  - **Google files are exported:**
    - Docs as Markdown (`text/markdown`), which keeps the headings `passages` splits on;
    - Sheets as `.ods` and Slides as `.odp`, read with `filetext`'s OpenDocument reader, which reads every tab and
      slide. Not CSV: Google's CSV export gives only a sheet's first tab.
  - **PDFs** are read through pypdf.
  - **Excel and PowerPoint files** uploaded to Drive aren't Google files, so they can't be exported. They are
    downloaded and read by two new readers in `nova/filetext.py`, for `.xlsx` and `.pptx`. They are built like the
    `.docx` one: zip and XML, standard library.
  - Agents see cell values and slide text, not formulas or charts;
  - other binaries refused in words;
  - a size cap per file;
  - exported text cached in process memory by file id and modified time (a few minutes, with a size cap), never
    written to Mongo.

**Linked Drive files** (what the SBIR analyst uses)
- **The field.** A core field type, `drive_file` (one or many), usable on any record type and in a pack's editable
  settings.
- **Linking.** A person pastes Drive links (`docs.google.com/<kind>/d/<id>`, `drive.google.com/file/d/<id>`,
  `open?id=<id>`). Nova reads the file's metadata **as that person** and refuses a file they can't open.
- **What is kept:** per file, the id, name, type, Drive link, who linked it and when. No file content is kept.
- **Whose access.** A linked file is read **as the person who linked it**: linking a file vouches for its words
  reaching the agent and the people who read its drafts. The link and who made it are on the track.
- **Losing access.** If the linker can no longer open the file (they left, or access was removed), the agent is told
  the file couldn't be read, and the page shows "link it again".
- **Read fresh each run.** Files are read live each time an agent's material is gathered, so an edit in Drive shows at
  the next run. What the agent read is recorded with each file's modified time.
- **The person's Workspace email.** Impersonation needs the member's Workspace email. In Tapas mode it comes from the
  member's record (set when they're admitted), not from the header, which may be unverified.

**Live search** (agents working on a workflow step)
- **A `drive:` source.** A live source kind in `nova/sources.py` (`KINDS` :41, `parse_source` :183, `describe` :566),
  written `drive:all` or `drive:<shared drive id>`.
  1. **Retrieve.** `files.list` as the person, with `fullText contains` clauses built from the query's terms (`tokens`
     :92): all terms first, any term if there are too few hits. `corpora=allDrives`, trashed files left out. The top 8
     files are read with `drive_text`, within a time budget per search.
  2. **Rank.** Split them with `passages` (:130) and score those passages with the same BM25 as `_rank` (:484), in
     memory. Merge with the indexed record hits in `search` (:522), and return the best, each citing the file's name
     and Drive link.
  3. **Read.** `sources_read` on a Drive hit reads that part of the file live, again as the person.
- **Sources on a workflow step** (generic core; **built without Drive**). A step may name sources
  (`"sources": ["type:Document@in_use"]`; `drive:all` joins the same list when Drive comes). An agent doing that step, a
  web agent or not, gets `sources_search` and `sources_read` over them (`Engine.sources`, `AgentRunner._research`; the hub's
  `_step_view` lists the tools under `sources`, not `web_access.step_tools`), and an agent with no internet access gets
  only these two. `@in_use` limits a source to the records in the state their type's lifecycle calls `in_use` (a released
  controlled document, never a draft, one in review or a superseded one). `sources_for` (a template, as `assign_to`) names
  the person it is searched for, else whoever started the run.
- **Whose access.** The person the item is for (`sources_for`), as `readable` does for records (:307), and the agent too. A member with no Workspace email
  gets no Drive results.
- **Errors.** A Drive error reaches the agent as a plain note, not a failure.

## Phase 6B: drafts in Drive, approved in Nova (proposed; deferred with Phase 6, then once the owner has chosen below)

People write in Google Docs, Sheets and Slides. The review, the signature and the released copy are in Nova. Nova
still only reads Drive: `drive.readonly` is enough, because an export counts as a read.

**A. Controlled documents (dms)**
- **The link.** A Document gains a `drive_file` link: its working draft. For drafts, Google's editor takes Collabora's
  place (Collabora's live viewer is in, viewing only; editing a draft in it is not).
- **Send for review** (`dms-document`'s `send` edge) exports the file as the person sending it:
  - a PDF, which is what the reviewer reads and signs;
  - the file itself, kept with the revision so a spreadsheet's formulas are under control too: `.odt`, `.ods` or
    `.odp` for a Google file, an uploaded Office file as it is.

  Drive's `version` number and the modified time are recorded.
- **What was reviewed is what gets released** (the Document type's `locked`). An edit in Drive after sending doesn't
  reach that revision.
- **Returned with a reason:** the keeper edits in Drive and sends it again. The next revision uses the same link.
- **No other change.** Read-and-sign, periodic review and superseding use the files in Nova, as now.
- **No lock in Drive.** Nova can't lock or stamp the Google file: that needs write access to Drive, which is left out.
  The document's page says the Drive file is only the working draft.
- **Wide sheets** split across PDF pages. `docs/` tells people to set print areas in Sheets.

**B. Review for wiki pages**
- **Today** a draft is published by its keeper or a wiki owner, with no review (the `WikiPage.json` lifecycle).
- **A space may require review.** It's a space setting, off by default. A draft in such a space goes draft → in review
  → published:
  - Send for review;
  - then Approve, signed by a wiki owner who didn't write it, or Return with the reason.

  It's written as states and edges, like every workflow.
- **From a Google Doc.** A wiki draft may link one. Send for review imports it as Markdown into the page's body and
  locks it. The published page is its own text, so links, search and agents work on it; it isn't a PDF.
- **Sheets and decks** don't become wiki pages. A page links them, and controlled ones go from Drive straight to dms
  (A).
- **To check on a real Doc:** how images, comments and complex tables come through the Markdown export.

**C. Templates (in dms; wiki-sop uses them)**
- **A document template** is a dms record, one per kind (SOP, policy, form). It is itself reviewed and approved like a
  controlled document. It names:
  - the header block: number, title, revision, effective date, keeper, approver;
  - the required sections (Purpose, Scope, Responsibilities, Procedure, References, …);
  - the footer's words, and a logo (PNG or JPEG).
- **A controlled document from a wiki page** (`wiki-sop-file`; today a plain `pdf.render` with a title and footer,
  `modules/wiki-sop/pack.py:34`):
  1. The person picks a template.
  2. Nova names any required section the page lacks.
  3. The PDF is laid out by the template and marked "Draft, not in force".
- **At approval** (`dms-document`'s `publish`), the PDF is made again with the revision, effective date, approver and a
  revision history filled in. Nova first checks that the text's digest matches what was reviewed.
- **A new wiki page from a template** starts with the template's required sections. A Google Doc sent for review goes
  through the same template.
- **Sheets and decks.** Nova's PDF writer can't lay them out. The template gives them a cover page (header block,
  approvals, revision history) and a line on every page ("SOP-014 rev 3, controlled copy, page n of m"), over Google's
  own PDF.
  - Merging and stamping need pypdf to write. `AGENTS.md` keeps pypdf to reading, in `filetext.py`, and that rule
    changes only on the owner's word.
  - Without the change, the cover page is filed as a second PDF beside Google's.
- **Limits of `nova/pdf.py`:**
  - only the base PDF fonts, in WinAnsi: no brand fonts, and characters outside Western European languages become `?`;
  - matching a Word or Google template exactly needs an office engine (LibreOffice or Collabora) in Nova's image.

**Open choices** (recommendation first)
1. Wiki review set per space and off by default, or required on every page.
2. Wiki pages approved by a wiki owner other than the writer, or by a separate reviewer role.
3. A template sets both the layout and the required sections, or only one of them.
4. The built-in layout with a logo, or exact Word or Google templates (LibreOffice in Nova's image).
5. Templates reviewed and approved like controlled documents, or kept as plain settings.
6. pypdf allowed to write (merge and stamp) in `nova/pdf.py`, or cover pages filed beside.
7. Which spreadsheets and decks need control: forms, checklists, training decks.

## Phase 7: the SBIR workflow on real data (`overlays/openteams`, generic core where needed; without Drive for now)

**Today.** The SBIR work runs on the demo's `stand_in` topics and invented company pages:
- where it lives: `overlays/openteams`, with batch, proposal and monthly workflows, and `scripts/sbir_*.py`;
- one `sbir-analyst`, limited to `fetch`;
- the batch walks `pending` → (`read`, or `loaded` from `to-load`) → `drafting` (the analyst drafts the month's
  review) → `to-keep` → `under-review` → `closed`.

In Tapas it runs on real data. Google connections are deferred (Phase 6), so for now the analyst works from the wiki and
GitHub. The parts marked *with Phase 6* come when Drive does.

| Source | What it gives | Read by | How |
|---|---|---|---|
| SBIR.gov public API | the month's real topics | the collect tick | existing `sbir_source.connect` / `sbir_collect`, `stand_in: false` |
| SBIR.gov awards API | past awards on like topics (who won, how much) | scout | the same public client, a new read |
| Agency exports | topics the API lacks | the lead attaches | existing `from_export` path |
| The web (SearXNG) | agency pages, dates, public context | **scout** | `web_search` + `web_fetch` |
| Google Drive (*with Phase 6*) | capability statement, past proposals, CVs, past performance | **analyst** | files people link, read whole by the provider; and a Drive search during its step (Phase 6) |
| GitHub | the company's repositories as evidence of past work | **analyst** | GitHub's MCP server, read tools only |
| Nova controlled documents (dms) | the company's released documents: capability statements, past performance, past proposals, CVs | **analyst** | the steps' `sources` (`type:Document@in_use`, `sources_search` and `sources_read`); no wiki page stands in for them |

**A. The scout** (a new agent member, `sbir-scout`; a web agent with `[internet.only]` search and fetch)
- **New state `scouting`.** The `read` and `loaded` edges go to it instead of `drafting`. The scout works there, and a
  `scouted` edge goes on to `drafting`. It is built as states and edges, like the rest of the batch workflow.
- **What it sees.** A new provider (`provider:openteams-sbir-scout`, in `sbir_providers.py`) shows it only the kept
  topics' public text, framed as untrusted outside words. It never sees the company's controlled documents, Drive, GitHub or the month's
  review (its steps name no `sources`).
- **What it writes.** One draft note per kept topic: agency links, dates, past awards and related public work.
  - The analyst's provider shows the notes, framed as outside words.
  - The lead sees them beside the review at `to-keep`.
- **Roles and grants** mirror the analyst's: no grant on batch or proposal records.

**B. The analyst** (`sbir-analyst`: keeps `fetch`, never searches the web)
- **Drive files people link** (*with Phase 6*), in two places:
  - `sbir.drive_files` in the editable settings: the organization's standing material (capability statement, CVs, past
    performance), set by a policy owner and given to every review and application;
  - a new `drive_files` field on `SbirProposal`: files for that one application (a past proposal to build on, a letter
    of support), added by the proposal's lead, SME or manager.
- **How it reads them.**
  - The batch provider shows the settings' files; the topic provider shows the settings' files and the proposal's own.
  - Each file is read whole through `drive_text`, as the person who linked it, framed as the company's own material
    with its name and Drive link, beside the wiki's company pages (`sbir_providers.py`; `PAGE_CAP` :12 covers pages).
  - Drive files get their own caps: about 40,000 characters a file and 150,000 in all.
  - A file that was cut short or couldn't be read is named in words, so the agent knows what it didn't see.
- **Drive search as well** (*with Phase 6*).
  - The analyst's drafting steps (the batch review and the application) name `"sources": ["drive:all"]`, so it can
    search Drive for what nobody linked.
  - It searches as the person the item is for: the lead for the month's review, the proposal's assignee for an
    application.
  - The search goes to Google inside the Workspace, never to a web search engine.
  - Its instructions: start from the linked files, then search for the gaps.
  - Every Drive file a draft draws on is cited with its link.
- **GitHub through MCP.**
  - Why not the github connector: it follows pull requests and builds on project management, which this organization
    doesn't run.
  - Instead, an `[internet.mcp]` entry for GitHub's MCP server (HTTP transport), listing only `sbir-analyst` and only
    read tools (repository details, file contents, commits; no search tools).
  - Its `auth_env` names a read-only token held in a Tapas secret.
  - `[internet.only]` gives the analyst `fetch` and `mcp:github`, and its drafting steps list both in `internet`
    (`step_tools` gives a step only what it names).
  - The repositories that count as evidence are named in the `sbir` settings (`repos`).
- Its review and application drafts cite repositories and wiki pages, and Drive files once Phase 6 is in.

**C. Real values in the running Nova only**
- **Editable pack settings** (generic core).
  - A pack may mark parts of its organization table as editable by policy owners. Each part is checked by a script the
    pack names, and tracked with its old value, as `set_organization` is (`hub.py:2760`, `ORGANIZATION_EDITABLE`).
  - `openteams` marks `sbir`, checked by `sbir_config`.
  - On the settings page, the owner sets `stand_in: false` and the real agencies, programs, keywords, lead, space,
    company pages and repos (and Drive files, with Phase 6).
- **Demo-only people** (generic core).
  - Installing a pack makes all its members today (`hub.py:1596`), so the overlay's seven invented people would join a
    real install, Sophie as owner.
  - Members gain `"demo": true`, and those are made only with `--demo`. `openteams` marks its people that way and
    keeps its two agents (three, with the scout).
  - On a real install, an agent whose sponsor is a demo person is sponsored by the first owner (`NOVA_TAPAS_OWNER`).
    The admin admits the real people and gives them the `sbir-*` roles.
- **Install.** In Tapas the overlay is installed without `--demo`. The demo install is unchanged.
- **Real company material.**
  - Until Drive comes, the company's standing material (capability statement, CVs, past performance) is loaded as
    controlled documents in the running Nova, and released; the analyst's steps search the ones in force. There is no
    `company_pages` setting and no company wiki page.
  - With Phase 6, the files themselves are linked in `sbir.drive_files`, and the controlled documents stay for what a person
    wants kept and released.
  - SBIR applications stay private in Nova.
- **Models.** Agents run on Anthropic Opus, with the key in a Tapas secret.

## Phase 8: verify locally, then on staging, merge, then production

Three stages, in order. The agent runs the first two, and a person runs the third (Development and releases).

**A. On the local twin of powershift, by the browser suite** (Phase 4I)
- Install: `nova-staging` made from the local image by digest, `Running`, its self-check passed, and it opens under its
  prefix with the demo made.
- The picker: a tester picks a demo person, no agent is offered, and signing out clears the pick.
- Sign-in, on `nova-signin`:
  - the first owner's visit makes them owner;
  - another person's visit becomes an access request, and an admin admits them;
  - an invited email is shown to the admin as a match, with roles suggested and none ticked, and doesn't admit it;
  - `carol`, whom the app isn't shared with, never reaches Nova (Tapas refuses);
  - an `X-Tapas-Id` sent by the browser is dropped, and the real one is used.
- Network:
  - a probe app of `carol`'s, and one of `nova-service`'s own, can't reach Nova's pod, its mongod or its SearXNG; each
    logs what it tried;
  - mongod refuses a connection without its users' passwords.
- The app restarted (a sharing change, a new image): it comes back with the demo made again.
- Under the prefix: links, forms, scripts, fetches, live updates, redirects and the browser's back button, none reaching
  Tapas's "No app with that name" page or refused as another app's; and an open page after the tester signs out of Tapas
  in another tab.
  - Nova's log says the gateway's prefix matched `NOVA_PUBLIC_URL`, for both apps. The same app given a wrong
    `NOVA_PUBLIC_URL` on purpose logs `differs`, and its self-check fails.
  - Again in subdomain mode (`apps.localhost`), where there is no prefix and the links still work.
- Catalogs and requests:
  - a module requested from a local catalog, reviewed and approved, then running from its stored files;
  - a request for a catalog approved;
  - a wheel with a bad hash refused.
- A backup taken, then restored into a scratch database.
- Tapas's chat against Nova's MCP (the connector added as the twin's admin):
  - a person's MCP calls land on the same member as their visits;
  - `alice` and `bob` each see their own records;
  - a `people_only` class is withheld;
  - a write is asked about in Tapas, then marked in Nova;
  - a page is kept as a draft.
- A workflow walked with agents on Anthropic, and the Phase 7 SBIR month on the stand-in topics.
- Agents on Hermes:
  - an agent finds and follows an instruction, and the completed item names it;
  - a retired instruction is gone at the next run;
  - no run writes memory or skills;
  - a run by an agent without web access makes no outside call, watched through a proxy.

The suite runs whenever a change touches sign-in, the prefix, the image, the start script, sharing or MCP, and in full
before staging takes a release. A failure is fixed and the suite run again, with no person involved.

**B. On powershift's `nova-staging`, through its API** (by the agent, for each image CI publishes from `main`)
- Install: the guide followed as the owner account, the app made by digest; the secrets entered and the sharing set in
  the browser by a holder.
- Each new image: the image's attestation checked (`gh attestation verify`), the app moved to it, its address
  (`status.url`) equal to `NOVA_PUBLIC_URL`, `Running`, and the self-check passed (Phase 4F). That covers powershift's
  own network and outside hosts, the demo, pages under a prefix, and one agent walk on Anthropic.
- Restarted (`POST …/restart`): it comes back, and the self-check passes again with the demo made again.
- A probe app, made once and again after a powershift upgrade: Nova's image, with a command that tries Nova's pod, its
  mongod and its SearXNG and logs each refusal. It is deleted after.

**C. On powershift, by a person** (the checklist in `docs/tapas.md`; a few minutes, before production takes a digest)
1. Open staging's link, signed in through OpenTeams: Nova's sign-in page offers the demo's people. This is the first
   request through powershift's gateway, so the agent then reads Nova's prefix line in the log (Phase 3D), and reports
   `matches` or what differs.
2. Pick one. Open the board, a record, a page reached by a link and one by a form, and go back: none opens Tapas's own
   pages.
3. Move one item, signing if asked. A second tab shows the change without a reload.
4. Sign out: the pick is cleared.
5. After a powershift upgrade only: someone the app isn't shared with opens the link, and Tapas refuses them.
6. Once Phase 6 is in and Google's key is on staging (subdomain mode, Phase 4D): two people link Drive files and search,
   and each sees only what they may open.

The person tells the agent which commit passed. If OpenTeams allows a test account (Still open), the browser suite runs
this checklist instead.

**Then** merge each branch to main and push, and staging takes the image CI makes from it.

**Production** starts once its database and storage are in AWS and powershift is in subdomain mode (Phase 4A, 4G). The
`nova` app is made through the guide with the image staging passed. Its self-check (reading only, since it isn't a demo)
and the person's checklist run there with real data, plus:
- the app restarted, and nothing lost;
- a scheduled backup lands in the bucket, and is restored into a scratch database;
- Atlas's failover test, with the data kept and Nova reconnected through the endpoint;
- the first real SBIR month (Phase 7).

## Phase 9: notes for the Tapas maintainers (drafted, not filed)

- **An app owned by a service or a group**, not a person. Today an app runs as its owner, with their secrets and home,
  so a shared service like Nova needs an account that is no person.
- **The viewer's token.** Could an app opt in to receiving the viewer's access token, so it can prove who signed and
  call other services as the viewer? Today it gets the viewer's name in `X-Tapas-` headers.
- **A documented match between a token and `X-Tapas-Id`.** Nova matches an MCP token's `iss` and `sub` to the Tapas
  name by the naming hash, which Tapas doesn't promise.
- **In-cluster egress per app.** `allowNamespaces` opens a namespace to every app; Nova needs it only for its own pod.
- **Public paths in a signed-in app.** "Anyone with the link" makes a whole app public; a client portal or inbound
  webhooks need a few paths public and the rest signed in.
- **Token exchange for MCP servers in the same realm**, instead of a separate OAuth client per connector (Tapas's
  agent tokens do this for coding agents, `admin/agent-tokens.md`).
- **Web search**: apps and agents have none.
- **Somewhere a shared app can keep files.** A shared app's home is read-only, and `/scratch`, `/tmp` and `~/.cache`
  are emptied when it stops (`podstorage.go:115,183`), so it can't keep a database or anything else of its own. A
  persistent writable folder per app, or a database the platform runs, would let an app like Nova stand alone.

## Phase 10: Nova's agents run in Hermes, with their instructions from Nova (branch `hermes`; a spike first)

**The decisions** (owner, 2026-12-09):
- **Hermes runs the agents.** Nova's workflow agents run in Hermes Agent (Nous Research, MIT licence), for its reasoning
  loop.
- **No learning anywhere.** Agents learn nothing: no memory, no self-written skills, no user profiles. An agent's
  behaviour still changes only through reviewed, versioned records in Nova.
- **Instructions live in Nova.** An agent's instructions are records in Nova, and Hermes reads them as its skills.
- **Hermes ships in Nova's image,** in an environment of its own.

History: Hermes was rejected on 2026-11-21 because agents must not change outside controlled records. Learning was
briefly allowed earlier on 2026-12-09, then turned off everywhere.

**Hermes as of v1.0.0** (released 2026-12-08; read at main 2944df72)
- **Running one task:** `AIAgent.run_conversation()` (`run_agent.py`) runs one task from another program and returns
  the final answer and every tool call. Use one instance per task.
- **Where it reads from:** its config and skills come from `$HERMES_HOME`. A skill is a folder with a `SKILL.md`. Hermes
  lists every skill's name and description to the model, and the model opens the ones it needs (`skills_list`,
  `skill_view`).
- **Limiting tools:** every built-in toolset can be left out per run (`enabled_toolsets`). Settings can be pinned where
  the agent can't change them (`HERMES_MANAGED_DIR`).
- **MCP:** it uses MCP servers over streamable HTTP, with a bearer header and tool filters.
- **Packaging:** Python 3.14 only, installed from its git tag with uv (about 330 locked packages); there is no wheel.
- **Security:** its own notes call it a single-tenant personal agent whose only real boundary is the OS.

**Today in Nova**
- An ordinary step is one structured model call (`{answer, escalate, reason}`, `nova/models.py:353-430`), with at most
  two attempts (`nova/agents/runner.py:463`).
- Only web agents get a tool loop, for web search and fetch (`runner.py:384-433`).
- A step's instructions come from its skill (`nova/pack.py:316-348`) and from the step or prompt block
  (`build_prompt`, `models.py:462-510`).
- Agents remember nothing between runs. Neither the prompt nor the raw output is recorded.

**A. Where Hermes runs**
- **In Nova's image, in an environment of its own** (`/opt/hermes`): Python 3.14, with Hermes pinned to its release
  commit and its `uv.lock`, and without Node or Chromium. The image builds it with uv from that lock.
  - Nova never imports Hermes, so Nova's runtime stays the standard library, pymongo and pypdf. `AGENTS.md` gains a line
    saying Hermes is a separate program in its own environment, not part of Nova's runtime.
  - A small adapter, `harness/hermes/` in this repo (outside `nova/`), runs inside that environment. It is the only code
    that imports Hermes.
- **One process per run,** started by Nova's agent runner (`nova/agents/runner.py`, `handle` :435). It runs in Nova's
  pod because in Tapas only the gateway reaches that pod, and Hermes has to call Nova's tools.
- **A fresh home per run,** `/tmp/nova-hermes/<run>`, deleted when the run ends.
- **A clean environment per run:** the home, the managed-settings folder, the run token (B) and the one model key the
  run needs. Never `NOVA_SECRET`, and never the Mongo addresses.
- **Managed settings, shipped in the image:**
  - **Model:** the provider and model are set per run, with no fallback. `fallback_providers`, credential pools,
    `provider: auto` and the auxiliary providers are all pinned.
  - **Learning off:**
    - memory: `memory.memory_enabled: false`, `memory.user_profile_enabled: false`, `memory.nudge_interval: 0`;
    - skills: `skills.creation_nudge_interval: 0`;
    - background review and curator: `auxiliary.background_review.enabled: false`, `curator.enabled: false`;
    - each run also starts with `skip_memory` and `skip_background_review`.
  - **No outside calls:** `updates.check: false`, `model_catalog.enabled: false`, `plugins.auto_update_check_hours: 0`,
    telemetry off, `security.allow_lazy_installs: false`.
  - **Tools:** `tools.tool_search.enabled: off`, so Nova's tools are listed directly. MCP sampling and elicitation off.
  - **Files:** trajectories and logs stay inside the run's home.
- **models.dev.** Hermes fetches it at start and every four hours. Its mirror setting points at a copy in the image, if
  Hermes accepts one. Otherwise this is its one outside call. The spike settles it (F).
- **Capacity:** a limit on runs at once (`NOVA_AGENT_SLOTS`), and the app's size chosen to fit (Phase 4C).

**B. Nova's tools for one run** (`nova/mcp.py`, `nova/web/mcp_pages.py`)
- **A run token.** The runner issues it when it claims an item, naming the agent, the item and the step.
  - It is hashed like other tokens (`hub.py:4539-4578`).
  - It is refused anywhere but `/mcp/run`.
  - It expires when the run ends.
- **`/mcp/run`** is one MCP server whose tools are exactly what the step allows:
  - **Read tools over records.** They are generated as for Nova's MCP servers today (`mcp.py:514-627`), and limited by
    the agent's grants and by the reach of the person the item is for.
    - Outside words are framed (`keep.framed_for`).
    - `persons_only` items and `people_only` classes (Phase 5B) are never returned.
  - **The step's internet tools,** for web agents only (`search`, `fetch`, `mcp:<id>`). They go through
    `Engine.internet` (`engine.py:4544-4589`), so `[internet.only]` and the `agent.internet` events apply as now.
  - **The step's sources tools,** when it names sources (Phase 6).
  - **`submit_answer`** (the envelope's answer) and **`escalate`** (with a reason).
    - `submit_answer` runs Nova's own checks (coerce, the pack guard) and returns any problems, so the agent fixes them
      in its loop. After a set number of refused answers, the run escalates.
    - The runner then finishes the item exactly as today (`_complete` and `_finish`, `engine.py:4760-5039`).
- **Hermes gets only two sets of tools:** this server (`mcp-nova`), and the tools for reading skills (C).
  - Terminal, file, code, browser, web, memory, delegation, cron and session search are never on.
  - So an agent without web access has no way out except Nova's tools.
- **The task** is the step's material, assembled by Nova as today (`Engine._step_view`, `engine.py:4392-4492`;
  `build_prompt`, `models.py:462-510`).
- **Model and thinking** come from the profile, as today.
  - `thinking` becomes Hermes's reasoning effort.
  - Ollama is reached through Hermes's OpenAI-compatible path, with Nova's context size.
  - Unapproved off-premises models are refused before Hermes starts (`models.py:1392-1412`).

**C. Instructions in Nova, read by Hermes as skills** (new `nova/instructions.py`; the agent's page)
- **What an instruction is.** A record in Nova with:
  - a name;
  - a one-line description, which Hermes shows the agent so it can choose;
  - Markdown text: a procedure, a checklist, a style guide or domain knowledge;
  - who it is for: every agent in the organization, the agents doing one skill, or named agents.

  A step's own skill still sets the task, its answer's shape and its instructions, in the task as today. Instructions
  are the further know-how an agent may consult.
- **Where they come from, and who approves:**
  - **Shipped in a module or overlay** (`instructions/<name>.md` beside its definitions): reviewed with the module's
    code digest, and installed and upgraded with it. For example, the openteams overlay's SBIR review checklist.
  - **Written in Nova** by a policy owner: proposed and approved by another policy owner, like an agent profile
    (`propose_agent_profile`, `hub.py:4200-4304`).
  - Each version is kept, with its digest on the track. Retiring an instruction takes effect at once.
  - Agents never write them.
- **Each run:**
  1. Nova writes the instructions that apply to the agent and step into the run's skills folder, one `SKILL.md` each,
     and makes the folder read-only.
  2. Hermes's bundled skills are left out (`.no-bundled-skills` in the home, `HERMES_BUNDLED_SKILLS` pointing at an
     empty folder). The agent sees only Nova's instructions.
  3. The agent lists them and opens the ones it needs (`skills_list`, `skill_view`).
  4. `skill_manage` is never usable. Hermes's `skills` toolset includes it, so the adapter's plugin refuses it in a
     `pre_tool_call` hook. The spike checks whether it can be left out of the list altogether.
  5. After the run, Nova checks that the folder is unchanged. A change is written on the track, and the run's answer is
     still checked as usual.
- **What a run knew.** The item's `item.completed` event names the digests of the instructions given and the ones the
  agent opened. A draft someone signs can then be traced to exactly what the agent was told.
- **The agent's page** lists the instructions that apply to it, with their history and the runs that opened them.

**D. What a run leaves on record**
- **The transcript.** The run's transcript is kept with the item in `agent_runs`: the task, the tool calls and results,
  and the final answer (from `run_conversation`'s `messages`). Whoever may read the item may read it. Today neither the
  prompt nor the raw output is kept.
- **Session history.** Hermes's session history (SQLite) is deleted with the run's home. Nova's records and track are
  the history.

**E. Nova's own loop**
- **In the image,** `NOVA_AGENT_HARNESS=hermes` makes Hermes run the agents.
- **Nova's single-call loop stays** for tests (the standin model) and for development without the Hermes environment.
  It can be retired later.
- **On a development machine,** `scripts/hermes-env.sh` builds the Hermes environment from the same pin.

**F. A spike first** (about a day, before A to E)
- **The trial run.** Install the pinned Hermes into its own environment. Run one `AIAgent` task headless against a local
  MCP server with a bearer token, all built-in toolsets off and two skills in a read-only folder. Run it on local
  Ollama (`qwen3.5:4b`) and on Anthropic.
- **Confirm:**
  - no network call beyond the model and the MCP server, watched through a proxy;
  - no memory or skill file is written during the run;
  - only the given skills are listed, and the agent opens them;
  - whether `skill_manage` can be left out of the tool list;
  - whether models.dev can be mirrored from a copy in the image;
  - the memory and start-up time per process.
- **Check in** with the results before building.

**Upstream asks for Hermes** (drafted, not filed):
- a switch that turns off the models.dev fetch;
- per-tool filtering, so `skills_list` and `skill_view` can be given without `skill_manage`.

## Development and releases

**Day to day, without Tapas** (most of the work)
- **Branches.** A worktree and branch per change.
- **Running Nova.** `nova serve` on 8200 against the local test Mongo, with Nova's dev sign-in. Module definitions are
  read from the repo's folders, so an edit shows when the page reloads.
- **Tests.** Targeted tests only. Tests that send `X-Tapas-*` headers themselves cover Tapas sign-in (Phase 3), so this
  stage never needs Tapas.
- **Merge.** Once the targeted tests pass, the branch goes to main and is pushed, as now.

**Images.** GitHub Actions builds Nova's image from `main` and publishes it on `ghcr.io/spectre-ns/nova`, named by
digest, with an attestation (Phase 4B). Images are never built for powershift on a laptop. The first publish waits for
the owner's go-ahead.

**The test loop** (2026-12-09). From a change to a release, the agent works alone until the last step:
1. **Nova's tests,** targeted, as now.
2. **The local twin of powershift** (Phase 4I), once its parity check passes. When a change touches sign-in, the prefix,
   the image, the start script, sharing or MCP, the browser suite runs before the merge (Phase 8A).
3. **Merge,** and CI publishes the image from `main`.
4. **Staging, through powershift's API.** The agent moves `nova-staging` to the new digest and reads the self-check
   (Phase 4F, 8B). On a failure, staging goes back to the last digest that passed, and the fix starts again at step 1.
5. **A person's checklist** on staging (Phase 8C), before production takes the digest.

A holder of staging's owner account approves the agent's sign-in once per session (up to 8 hours). Within it the agent
runs step 4 without asking. The agent reports each digest with the steps it passed.

**On the laptop, for now** (owner, 2026-12-09). Until AWS is built, steps 4 and 5 run on the twin (Phase 4I) with the
image `scripts/tapas-local.sh` builds in place of CI's: it goes to the twin's `nova-staging`, then to its `nova`, whose
data is on the laptop.

**Staging on powershift** (owner, 2026-12-09)
- A second app, `nova-staging`, owned by the owner account and made the same way as production (Phase 4C), with:
  - MongoDB in its pod, holding the demo, which is made again at each start (Phase 4A);
  - its own `NOVA_SECRET`;
  - the openteams overlay, with `--demo`, and the demo picker for testers (Phase 3A);
  - sharing limited to the people testing (Phase 4D).
- **Each change worth trying goes there first:** merged to main, built by CI, then taken by its digest (Phase 4F).
  Staging is where the real sign-in and connectors meet before production.
- **What only powershift shows** is checked there before a release: its OpenTeams sign-in, certificates, network and
  outside hosts, by the self-check and the person's checklist. Tapas's own behaviour (sign-in headers, sharing, the
  prefix, restarts, the chat calling Nova) is the same code locally, so the browser suite has checked it already.
- **Module changes** go through a catalog, then a request and an approval on staging's Modules page: the same path as
  production.

**Production**
- It waits for the database and storage in AWS, and for subdomain mode (Phase 4A, 4G).
- **Upgrades.** The `nova` app takes the digest staging passed (Phase 4F).
  Nothing in force changes until module upgrades are approved in Nova's UI (Phase 2).
- **Modules and the overlay** are published to the catalog, then requested and approved in staging, then in
  production.
- **Real settings and data** live only in production. Production data never comes to a laptop: local work and staging
  use demo data. The laptop's `nova` is the demo, kept for showing Nova (owner, 2026-12-09).

## Not in the first cut

- The client portal and inbound webhooks. Each needs a few public paths, and Tapas makes only a whole app public
  (Phase 9). Collabora is no longer here: CODE runs inside the app's pod and the document page views office files live
  (viewing only), with no public path of its own: Nova passes the browser through at `<prefix>/cool/`
  (`nova/web/coolpass.py`; `docs/tapas.md`, "Collabora in the app"). Editing together, a Collabora subscription build and
  Collabora's trademark permission come before production.
- A second replica: a Tapas app is one pod.
- Publisher signatures on catalogs.
- Nebi environments (Nebi is alpha).
- A public OpenTeams catalog: hosting it, and publishing to it, needs the owner's approval.
- Agent learning of any kind: memory, self-written skills or instructions, user profiles. It is off everywhere
  (owner, 2026-12-09).
- Google connections: Drive files and search for agents (Phase 6) and drafts in Drive (Phase 6B), deferred by the owner
  (2026-12-09).

## Verification (targeted tests per phase)

- **Phase 1:**
  - new `tests/test_packages.py`: a module built into a wheel and installed into a venv is found by its entry point,
    with the digest unchanged from the folder; `requires` becomes dependencies; the old manifest fields are still read;
  - `tests/test_module_workflows.py`, `tests/test_connectors.py`, `tests/test_cli_overlay.py`,
    `tests/test_overlays_dir.py`, `tests/test_pack_upgrade_code.py`.
- **Phase 2:** new `tests/test_catalog.py`, with an index served from a temporary folder on port 0:
  - the list made from metadata alone;
  - request, then review, then approval, for a requester who is and one who isn't a policy owner;
  - two `Hub`s on one database running the same files;
  - refused: an unknown catalog, a hash that doesn't match, a wheel with `..` or a link, an extra dependency, approving
    one's own request, and a catalog request while catalogs are locked.
- **Phase 3:**
  - new `tests/test_tapas_auth.py`: percent-encoded headers decoded; no `X-Tapas-Id` is a 401; an unknown name becomes
    one access request, admitted and declined; an invite fills in and doesn't admit; the first owner by name; the MCP
    match by hash, with none and two matches refused;
  - `tests/test_csrf.py`, `tests/test_web.py`, `tests/test_rules.py` (owner recovery, anchors, backup);
  - new Mongo-anchor tests;
  - sandbox tests with the boundary forced off;
  - new `tests/test_tapas_prefix.py`: in Tapas mode, with `X-Forwarded-Prefix`, every link, form action, script and
    stylesheet carries the prefix, and the page script prefixes fetches and address changes; no page drops the
    `Referer`; the prefix is used from a peer in `100.64.0.0/10` as well as from a private range; one that isn't a
    plain path is ignored; one that differs from `NOVA_PUBLIC_URL`'s path is logged once and fails the self-check;
    Tapas mode refuses to start without `NOVA_PUBLIC_URL`; outside Tapas mode the header is ignored;
  - the demo picker: refused on a hub made without `--demo`; lists people and no agents; keeps the pick per Tapas name;
    sign-out clears it; signing asks for no passphrase the picked person never set;
  - the image run locally as an arbitrary uid (`--user 150000:100`), with its root read-only and only `/tmp` and
    `/scratch` writable, on a free host port: mongod, SearXNG and Nova come up on `127.0.0.1` inside it, SearXNG
    answers JSON, the demo is made, and a stop shuts them down in order.
  - new `tests/test_selfcheck.py`: passes on a sound install and prints the commit; names each failed check (Mongo down,
    a secret missing, SearXNG not answering, a module's digest changed); on a demo hub checks the prefix and walks one
    item on the standin model; outside a demo hub writes nothing; never prints a secret's value.
- **Phase 4:**
  - new tests for the backup tick: it runs as the backup user, keeps the set number, and calls rclone (a fake one on
    `PATH`) without a key on its command line; its archive restored;
  - `scripts/tapas-parity.py`: a changed template, size or sign-in option stops the run; the hosts are ignored;
  - `scripts/tapas-local.sh` on the local twin: the image pushed to the local registry only,
    both apps made by digest, the browser suite green (Phase 8A), and the app moved back after a self-check that fails
    on purpose (an image with a module's file changed);
  - the guide followed on powershift for `nova-staging`: made with an image from CI by digest, `Running`, its self-check
    read from the log, and moved to a newer digest by `PUT …/launch`;
  - the image's attestation checked (`gh attestation verify`);
- **Phase 5:**
  - `tests/test_mcp.py`: Keycloak tokens (a test key made by `openssl genrsa`, a JWKS served on port 0): bad signature,
    wrong `iss` or `aud`, expired, an unknown key id fetched again; the metadata; `/mcp/all`; `X-Tapas-*` ignored on
    `/mcp`; a model client denied a `people_only` class, its writes marked; the propose tools;
  - `tests/test_keep.py` reworked for the tool;
  - the chat tests removed (`tests/test_chat_*.py`, `test_config_chat.py`, `test_fullchat_join.py`,
    `test_wiki_research.py` where it uses chat);
  - `tests/test_source_agents.py` moved to the core tools.
- **Phase 6** (deferred): `tests/test_outside.py`, `tests/test_source_agents.py`, and new `tests/test_drive.py` with a
  fake Google server (like `tests/fake_github.py`) that answers per impersonated person:
  - a link to a file the person can't open is refused;
  - a linked file is read as its linker;
  - a linker who lost access gives a named gap, not an error;
  - a step that names `drive:all` gives its agent the sources tools, searching as the item's person; a step that names
    none gives none;
  - the signer checked against openssl;
  - a Google Sheet read through its `.ods` export, with every tab; an uploaded `.xlsx` and `.pptx` read by the new
    readers (new tests beside the `.docx` ones in `tests/test_office_mentions.py`).
- **Phase 6B** (deferred): `tests/test_dms_page.py`, `tests/test_dms_training.py`, `tests/test_module_workflows.py` and
  `tests/test_rules.py` (wiki-sop), with the fake Google server:
  - Send for review files the PDF and the file with Drive's version. An edit in Drive after that doesn't change the
    revision. Return, then send again, makes a new copy.
  - In a space with review on, a draft can't be published without review, and its writer can't approve it. Return
    writes the reason. A space with review off is unchanged.
  - A missing required section is named. A draft copy is marked as a draft. The released copy is filled in, and a
    changed digest is refused. A template needs its own approval.
- **Phase 7:** the overlay's SBIR tests on the stand-in topics:
  - the scout's provider shows no company words;
  - the analyst has no `web_search` and only GitHub's read tools;
  - with Phase 6 only: a review shows the settings' Drive files, and an application its proposal's own as well (fake
    Google server), within the caps; and the analyst's Drive search runs as the lead for a review, and as the assignee
    for an application;
  - editable `sbir` settings are checked and tracked;
  - an install without `--demo` makes no invented people.

  Then the first real month, in production (Phase 8).
- **Phase 10:**
  - new `tests/test_run_mcp.py`:
    - a run token works only on `/mcp/run`, only for its item, and dies with the run;
    - the tools match the step: no internet tools for an agent without web access, and sources tools only when named;
    - a `persons_only` item and a `people_only` class are withheld;
    - `submit_answer` returns problems, then accepts a fixed answer.
  - new `tests/test_instructions.py`:
    - one written in Nova needs another policy owner's approval;
    - one shipped in a module is reviewed with the module's digest;
    - who it is for decides which runs get it;
    - a retired one is gone at the next run;
    - `item.completed` names the digests given and opened.
  - new `tests/test_hermes_harness.py` (runs where the Hermes environment is installed, skipped elsewhere):
    - a scripted OpenAI-compatible model on port 0 drives Hermes through a step;
    - its skills are Nova's instructions only, read-only and unchanged after the run;
    - no memory file is written, and `skill_manage` is refused;
    - Hermes has no tool but Nova's and the skill readers.
  - Real engines: a workflow walked on Hermes with local Ollama, then with Anthropic Opus.
- **How tests run.** On `scripts/test-mongo.sh` Mongo with the standin model, and only the tests each change needs.
- **End to end:** Phase 8's three stages.
