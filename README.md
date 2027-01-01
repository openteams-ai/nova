# Nova

A platform for running an organization's work, where **AI agents are members of the team**. Agents belong to groups, take
work from the same inbox as people, have an accountable sponsor and a kill switch, and leave the same signed audit
trail. The **organization** writes down how it works as **workflows** and changes them
through change control.

The core knows nothing about any one line of work. Nova is built in layers, each written on the one before:

- the **core** (`nova/`): record types, workflows, the track and change control;
- **modules** (`modules/`): a domain or a capability, such as document
  control, each installable on its own;
- **connectors** (`connectors/`): what comes from outside Nova, attached by an overlay (none ships today);
- the **base organization** (`base/`): the settings, views and skills every organization starts from;
- an **overlay** on the base: one organization, with its own name, people, agents and settings, that requires the modules it
  runs. `overlays/` holds examples; a real overlay lives in its own repository.

There are no packs: a kind of business is a module, and an organization is an overlay.

New here? Start with **[Getting started](docs/getting-started.md)**, then **[Customizing](docs/customizing.md)**. To build from a chat: **[Set up Nova from the chat](docs/chat-setup.md)**.

How it is built:

| Idea | Here |
|---|---|
| Procedures are configuration | **Workflows**: JSON a manager can read; modules and overlays ship the first versions |
| Agents are in groups like people | **Members**: `person`, `agent` or `service`; access is lists of **groups**, and workflows name no people |
| A space says how its work is done | **Specifications**: a space names one space specification, which names a record, a permission, a workflow and a screen specification, the last three written for that record specification; a record type is its fields only |
| Who may do what is written down | **Groups and permission specifications**: the overlay names its groups and who is in them; a permission specification says, type by type, which groups may view, create, edit, move, delete and limit; each workflow lists who starts it and who takes each way out; `Hub.allowed` is the one checker |
| Checks are deterministic | **Eligibility** (one function, `Engine.eligibility`), field validation, module guards. No model in any guard |
| Decisions are e-signatures | **Gate steps**: every decision is signed with the step's meaning ("I approve this request") |
| The audit trail is hash-chained | **The track**: a hash-chained, HMAC-signed event log; every event names the event that caused it |

## Getting started

You need Python 3.12 or later, and a MongoDB replica set to keep the data in. One node will do, and Docker runs one:

```sh
git clone https://github.com/openteams-ai/nova.git && cd nova
python3 -m venv .venv && . .venv/bin/activate
pip install -e .                                # Nova is the standard library, pymongo, pypdf and mypy

docker run -d --name nova-mongo -p 127.0.0.1:27017:27017 mongo:7.0 --replSet rs0 --bind_ip_all
docker exec nova-mongo mongosh --quiet --eval \
  'rs.initiate({_id: "rs0", members: [{_id: 0, host: "localhost:27017"}]})'

nova init --overlay openteams --owner "Your Name"   # an empty organization, in ./state, with you as its first owner
nova agents run --once    # the agents work their inboxes, on a local model through Ollama
nova serve --dev --agents # http://127.0.0.1:8200/  (dev: sign in as anyone, local only;
                                 # --agents: agents take new work as soon as it appears)
nova verify               # check the track's hash chain and signatures
```

`NOVA_DATABASE` is the MongoDB URI (by default
`mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true`), and `deploy/docker-compose.yml` runs Nova and
its MongoDB together. **[docs/getting-started.md](docs/getting-started.md)** walks through each step, a second
organization, giving an agent a real model, and running it for real.

A new organization starts empty: its overlay's definitions are in force, and it has no people and no records. Sign in
as the owner you named. Where a gateway signs people in (Tapas, or a cluster's with Keycloak), nobody is added by hand:
whoever can open Nova is a member from their first visit, and their groups come with their sign-in, by a list two policy
owners approve (Settings > Groups from signing in; [docs/tapas.md](docs/tapas.md), where `NOVA_TAPAS_OWNER` names the first
owner). Elsewhere a member admin adds them. Then load the documents and templates the work needs. To see Nova with data in it, see "Showing Nova" below.

Run an agent as a separate process, with its own token, through the API:

```sh
nova token <agent> --as <its sponsor> > agent.token      # the sponsor issues it
nova agents run --agent <agent> --url http://127.0.0.1:8200 --token-file agent.token
```

Whatever works an agent's inbox, in the server or apart from it, says so to Nova as it goes, so Nova knows whether each
agent's work moves and, if it does not, why and who can put it right.

Outside dev mode, people sign in with their member id and a passphrase of their own. A member admin gives a
one-time setup code (on the person's page, or `nova member passphrase-link <member> --as <member admin>`), and the
person sets their passphrase at `/setup`. Nobody hands out a finished passphrase. A code for somebody who owns policy or
manages members does nothing until a second policy owner approves it, on that person's page or with
`nova member approve-code <member> --as <policy owner>`. A passphrase set with a code that one person alone gave ends when
its person comes to own policy or manage members: they get another code. The person's next sign-in opens on who gave a code, when,
and who approved it. Someone already signed in sets or changes theirs under **Your passphrase**. Whoever runs the server makes a code for
anybody, themselves in an organization of one included, by naming that person twice: `nova member passphrase-link <member> --as <member>`.
The track says that it came from the command line.

A delivery connector, such as an email or SMS gateway, is a `service` member with a token. A member admin grants it
channels with `nova member channel <service> <channel> --as <member admin>`. It lists queued messages with
`GET /api/outbox`, claims one with `POST /api/outbox/<id>/claim`, and reports it with `.../sent` or with
`.../failed {"reason": ...}`. Run `nova tick`, or `serve`, which ticks on its own. It escalates a message
still undelivered past its channel's deadline (`outbox.<channel>` under `"organization"` in the overlay's `pack.json`).

Tests: `pip install -e '.[dev]' && python -m pytest -q tests/test_web.py` runs the unit tests of a file, which need no server;
`scripts/test-parallel.sh` runs them all. The integration tests also need MongoDB (`scripts/test-mongo.sh` starts it in
Docker) and run with `--integration`. GitHub Actions runs the critical tests and those a change added or
changed (`--critical --integration`) on every pull request and push to main, and every test each night.

## Customizing

The core knows nothing about any one business. What makes a Nova install your organization and not another
is a set of definitions in JSON: record types, workflows, views, skills, groups, schemes and access lists (`pack.json`, `module.json`,
`types/*.json`, `workflows/*.json`...). A skill is a Markdown file with its settings on top (`skills/*.md`,
[docs/overlays.md](docs/overlays.md#a-skill-is-a-markdown-file)). Every definition is in one fixed layout, written by one writer (two-space
indent, keys in the order they were written, a short list on one line), so a diff shows only what changed. Long prose
(`instructions`, `prompt`, `summary`, `help`, `code`, `remark` and a few more) is written as a list of lines, which is read
joined with a newline; no other key is read that way. JSON has no comments, and a `#` comment in a definition's text is
refused. An explanation is a `"remark"` on any object: Nova reads it and drops it, so no check, page or agent ever sees it,
and a change of remarks or layout alone needs no approval and no new review. Definitions written in TOML still load for one
more release, with a notice; `nova overlay convert <dir>` converts an older overlay, module or connector (its comments
become remarks, the meaning is checked unchanged, and the TOML is deleted only when every file is written and checked).
`nova schema export` writes JSON Schemas of the definitions to `docs/schema/`, which a file names with `"$schema"` for an
editor to check it as it is written. There are four ways to change them, from least effort to most:

| You want to | Do this |
|---|---|
| Change how a running organization works | Use the pages of **Setup**: workflows, record types, views, blocks, skills, modules, the people and the agents; and **Organization settings**, under your name, for the rest. Nothing to write |
| Run your own organization | Write an **overlay** on the base organization: a `pack.json` with `"base": "base"`, the modules you run (`requires`), your organization's name and people |
| Add a capability any organization can install | Write a **module** in `modules/<id>/`: types, views, workflows and schemes |
| Set up a different kind of business | Write a **module** for the trade (its types, workflows, skills and schemes, and a small `pack.py`), and an **overlay** that requires it |

An overlay is a few lines:

```json
{
  "remark": "northside/pack.json, in your own repository (overlays/ here holds examples)",
  "base": "base",
  "requires": ["dms>=15"],
  "organization": {
    "id": "northside",
    "name": "Northside",
    "timezone": "America/Toronto"
  }
}
```

`base` is the base organization every overlay starts from. `requires` is the modules it runs (id and least version).

```sh
nova init --overlay northside --owner "Your Name"
```

An agent that reads the web, or text a stranger wrote, writes no record: in a workflow it only drafts a step that a person
decides on. To talk with an agent, use Tapas's chat, which reaches Nova through its MCP servers (see "MCP" below and
[docs/tapas.md](docs/tapas.md)).

Whichever way you choose, a change is a proposal that a second policy owner approves (or the organization's owner,
alone, with a reason that is signed and marked on the track), and the rules below are not configurable: a module or overlay decides what is high risk and who signs, never whether those rules apply.

**[docs/customizing.md](docs/customizing.md)** is the guide: each level with a worked example, how to set up agents
(groups, skills, risk limit, model, sponsor), connecting other systems, and upgrading what is installed.

## The rules

These rules are enforced in code and each one has a test (`tests/test_rules.py`).

- **Every agent has a sponsor**, an active person in the group Agent sponsors who is accountable for it. If the sponsor is switched off, their
  agents are switched off too.
- **Kill switch.** The sponsor or a member admin can switch an agent off. Its tokens stop working at once and its
  runner stops. Only a member admin can switch it back on.
- **No puppets.** An agent's or service's token is issued only by its sponsor. Putting an agent or service into a group
  on the lists of a restricted scheme (every scheme, unless the module or overlay marks it `restricted = false`), or raising an
  agent's `max_risk`, waits for a second policy owner, who is neither the one who asked nor the member (or for the
  organization's owner, who may approve alone what they asked for, with a reason). Lowering
  `max_risk`, taking skills away (nothing added) or taking a group away applies at once, as a version on the track.
- **An agent changes records through its work.** An agent's skills, its `max_risk`, its sponsor's hold and who else
  must check its work are all checked on the work it is given, and the workflow writes what it answers. Its groups'
  Edit and Create lists alone do not let it create, change, move or attach to records by the API or an MCP tool: that takes
  `direct_writes` in its profile, off unless a second policy owner approved it (taking it away applies at once).
- **Two policy owners, or the owner alone.** Changes are approved by a second policy owner, so Nova refuses whatever
  leaves fewer than two active ones: switching one off, or taking them out of the policy owner group. The one exception
  is the organization's owner (the member who holds the `owner` relation, the first Tapas owner of a new organization):
  where the two-person rule would stop them, they may **approve alone**, giving a reason, and that is signed and shown on
  the track as "approved alone by the owner". So a sole owner adds a second director themselves: they ask for the
  director group, then use "Approve alone" on the request. Only a person at a page, never a token, an agent or MCP, and
  never for a change to their own groups. One policy owner is enough while that one is the owner. If the organization is already down to one (someone
  left in a hurry), whoever holds the server and its secret adds one: `nova owners recover --grant <member>`.
  The track records that the server holder did it.
- **Risk tiers.** A step's risk must be within the agent's `max_risk`.
  - Low-risk work goes ahead.
  - Medium-risk work goes ahead, and the sponsor gets a notice.
  - High-risk work is *held*: nothing happens until the sponsor approves the agent's answer. If they reject it, the
    item goes to people with the sponsor's reason.
- **People sign; agents never do.** A gate with `signer = "person"` is never decided by an agent, even an agent
  in the groups that may take the gate's exits. A gate with `signer = "any"` may be decided by an agent only while its
  `agent_criteria` holds. The engine (not the caller) makes an agent's decision one of two things, and neither is a
  signature, whichever way the agent calls (the API, the agent runner or MCP):
  - a *proposal*, when the step is high risk or the agent calls over MCP: it waits for the sponsor, whose approval is
    their own signature on that decision (and on the record it is about);
  - an *attestation*, for a routine decision the workflow allows (a low-risk item within the criteria): the agent's
    own action on the track (`gate.decided` with `data.attested`, no signature), shown as "decided by <agent> (an
    agent)". It never appears among a record's signatures.
- **A person signs with their passphrase.** Each signature, on a decision, an approval or a record, asks again for
  the signer's passphrase. A passphrase is stored only as a salted scrypt hash and is never in the track. After five
  failed attempts in 15 minutes (signing in, signing, or a setup code) from one address, that address is locked out
  for 15 minutes; the member is locked only after 20 failures on them from several places (or five when signing,
  where there is no address), and is then sent a notice. Each failure is on the track. Tokens are for agents, services and API calls. A member admin gives setup codes,
  but never one to themselves, and one for whoever owns policy or manages members waits for a second policy owner.
- **The outbox is delivered, or someone is told.** A connector delivers only on the channels it has been granted,
  and claims only messages whose every scheme it may view. Each claim, send, failure and hand delivery is on the
  track. A message about a file that a subject's directive keeps from someone is kept from them too, on the Outbox
  page and everywhere else it is listed: neither its words nor its subject line are shown. Whoever it is addressed
  to by name reads it, and the connector granted its channel still carries it. A message to anybody outside the organization about a
  record that is limited to some people is held: it is there only for whoever may open that record, to send once the limit is off or to drop. A message still queued past its channel's deadline goes to the escalation group. On an urgent channel (a
  page), and after any failure, a person is also given the work of delivering it. A person who reads
  the message marks it delivered by hand, saying how.
- **Separation of duties.** `not_by` stops whoever did an earlier step from also doing this one. An agent that
  prepares something is not the one who submits it.
- **Data minimisation.** A permission specification says, for each type of record, the groups that may view, create, edit, move and
  delete it where it is followed; a type it does not name is closed there. An agent reads what its groups' lines let it view and
  nothing else, and its work-item context holds no other record's data.
- **Workflows carry the data they read.**
  - Data copied into a run keeps its scheme, so a member whose groups may not view that scheme sees the run's audit
    trail but not its content.
  - A step that takes an earlier step's whole output needs access to what that step read.
- **Audit causality.**
  - Every event names the event that caused it, so `/track/<seq>` shows the chain back to its root: a message
    from another system, a portal request, a schedule. Policy owners read the whole track; anybody else opens the
    events that their own page, work or a record they may open shows them.
  - Decisions are signed, and the chain is tamper-evident.
- **Change control.** Anyone with standing may propose a workflow change, agents included. A *different* person who
  is a policy owner approves it, never an agent. Before approving, the approver sees the diff and what agents may now
  do.
  - A definition runs only as the track sealed it: its text must hash to what a sealed approval recorded, and the
    version marked active must be the one the track put in force. An approval written into the database without
    Nova's secret is ignored.
  - Retiring a workflow, block, skill or record type is a proposal too: a second policy owner approves it, or the
    organization's owner alone, with a reason.
  - An event that no workflow takes is not dropped: the track records it (`event.unhandled`) and the escalation group
    gets an urgent notice. The same holds when the workflow that listens refuses to start on what the event carried
    (a payload its start form does not accept): the sender gets the refusal and the escalation group is told.
- **Verifying the track.** `nova verify` checks every event. The Track page (policy owners only, like
  `GET /api/track/verify`) checks the events since the last verify and builds on that kept, sealed result; the
  rows are read in chunks so a long track does not hold up Nova.
- **Model output is data.**
  - An agent's answer is validated against the step's fields and the guards of the modules, exactly like a person's form.
  - A guard lives in its module's (or overlay's) code, which runs only as reviewed. While that code waits for review
    and no reviewed copy of it runs (or the module was left out), the steps it guards take no answer: a guard fails closed, as
    an action does.
  - Nothing a model returns is executed by Nova, and conditions use a small safe expression language, not `eval`. The one exception is
    the code of a drawing: it runs in the reader's own browser, in a sealed frame that can reach nothing, and for anyone but its writer
    only once a policy owner has read and signed it.
  - An unsure agent escalates to people instead of guessing.
- **Blocks are approved code, prompts and engine calls.**
  - Only a person may write a Python or engine block; agents may propose prompt blocks.
  - A different policy owner approves and signs every block version, and the code's SHA-256 is in the track.
  - Python runs in a locked-down child process; a run keeps the block versions it started with.
  - Run data filled into a prompt stays data in the agent's context, never part of the instructions.
- **Data residency.**
  - Models run on the premises: Ollama, or vLLM behind LiteLLM. An agent added without a model is given a local
    Ollama model, written into its profile; any other model is a reviewed profile change.
  - A model off the premises (Claude, a hosted Ollama model, a LiteLLM route elsewhere) is refused unless the
    server sets `NOVA_ALLOW_EXTERNAL_MODELS=1` and the organization approved it for that agent: its overlay lists it
    (`models.hosted`, changed only by a reviewed overlay upgrade), or, for Claude, a second policy owner approved
    the agent's profile change. What each call sent, and to whom, is on the
    track (`item.model_used`). A file never goes: an agent off the premises is given a
    record's values, read here from the file by an agent whose models are on the premises.
  - An overlay says what its agents must never do (`agent_rules` in `"organization"`), and every agent of the organization is
    told so in its system prompt.

## The stack

Nova keeps everything in **MongoDB**: records, the track, runs, work, definitions, members, and files in GridFS. It
runs as a replica set, even of one node, because Nova writes in transactions (`NOVA_DATABASE`, a MongoDB
URI; `scripts/test-mongo.sh` starts one in docker for the tests). The MongoDB server is under the SSPL, the one
exception to the permissive-licence rule, chosen for its transactions.

A record type's `attachment` field holds a file: it is added from the record's page (or `POST /api/files/<Type>`), kept
in GridFS by its SHA-256 (25 MB at most), and read only through a record that names it, by someone who may read that
record. Each read is a view of the record on the track, and the file is served sandboxed, with no scripts. A record
names a file only for a writer who could already get at it: they added those bytes themselves, the record named it
before, or they may read it in a record that names it (a workflow's step carries files as the workflow says). So
knowing a file's hash is never a way to read it, and the hash is shown on the track only to those who read what
the file was added for.

Each part of the target stack is an adapter you switch on with
environment variables. The OpenFGA and Keycloak adapters are written against those projects' APIs but have
not yet been run against live servers:

| Concern | Built in | In production |
|---|---|---|
| Back office | The organization's own records | **ERPNext/Frappe** through an engine block (a webhook); no flow on the ERPNext side ships yet. Nova stays the system of record for work, not for accounts |
| Permissions | Local tuples, OpenFGA-shaped | **OpenFGA** (`nova openfga init`). The model has `agent → sponsor`, groups as usersets, schemes, workflows and exits with lists of groups |
| Identity | Passphrases for people (scrypt; sessions and setup codes kept as hashes); API tokens (hashed) for agents, services and API clients | **Keycloak**: `nova keycloak realm` exports every member. Each agent is a confidential client with a service account, and tokens are exchanged (RFC 8693) for Nova's audience. Or, on a cluster whose gateway signs people in with Keycloak, **that sign-in** (`NOVA_AUTH=gateway`): people sign in once, their first visit makes them a member, and their Keycloak groups give them groups here. As a Tapas app the same comes from Tapas's sign-in (`NOVA_AUTH=tapas`) |
| Orchestration | The run engine; Python blocks in a sandbox | **Engine blocks** run on Kestra (`KESTRA_URL`) or any JSON webhook (`NOVA_ENGINE_WEBHOOK_URL`: Activepieces, an in-house service); the Kestra adapter is not yet run against a live server. Engines can also call `POST /api/events` and `POST /api/runs` as a `service` member. Either way Nova keeps the gates, eligibility and the track. Where Nova is served, a block runs as a job outside the request that made it ready (queued, running, done), and the record's History shows it as it happens |
| Agent plumbing | `GET /api/inbox`, `/context`, `/complete` | **agentgateway** in front of the API. A2A Agent Cards per agent are *not built yet* (each agent's profile has what a card needs) |
| Models | Ollama (a new agent's default, `NOVA_DEFAULT_MODEL`, else `ollama/qwen3.5:4b`); stand-in answers for tests | **LiteLLM** (`litellm/<model>`) in front of Ollama or vLLM, traced in **Langfuse** with the agent, run and item |

Everything else is Apache-2.0 or similarly permissive. Windmill and n8n are deliberately not used.

`deploy/docker-compose.yml` runs Nova with its MongoDB and, by profile, Keycloak, OpenFGA and LiteLLM. Copy `deploy/env.example`
to `deploy/.env` first. Ports 8080, 9980 and 11434 are never bound. The track's anchors live on their own volume
(`hub-anchors`), away from the database's, so that replacing the database shows. Only `init --force` replaces it on
purpose: it sets the dropped track's anchors aside, kept beside them, and the new install's start afresh.

Nova's clock is the organization's, not the server's: "now" and "today" (a record's date, a booking's period, the
calendar's today and free slots, `run.today`, due times) are in the organization's time zone (`timezone` in `"organization"`, changeable on
the organization settings page), whatever zone the container runs in. Record and calendar times are stored as the
organization's wall time without an offset; the track and work items keep instants in UTC (`...Z`) and pages show them in
the organization's zone (`nova/clock.py`). The image installs `tzdata`; a Nova install with an unknown zone, or on a machine
without tz data, refuses to open.

### Kubernetes and Nebari

`deploy/helm/nova` is a Helm chart: Nova (one replica: one Nova process per database), MongoDB as a one-node
replica set on a persistent volume, and the state and the track's anchors on volumes of their own. The secret comes
from an existing Kubernetes Secret. On first start the chart sets the organization up from its overlay (`init --if-new`).
Web search for agents (SearXNG in Nova's pod, or one you run) is an option, off by default, and so is a Frames registry: `deploy/helm/nova/README.md`.
On a cluster whose gateway signs people in with Keycloak, Nova can take that sign-in, so people sign in once and hold no passphrase
(`gatewaySignIn`, off by default: the chart's README, "One sign-in on a cluster").
On Nebari, add it as a `helm_extensions` entry: `deploy/nebari/nova.nebari-config.yaml` has the entry and the
steps before it, and `deploy/nebari/nova.nebariapp.yaml` the `NebariApp` for that sign-in. Put the cluster in the region the organization's data must stay in.

### Backup and restore

```sh
nova backup /backups/2026-11-21          # every collection (one snapshot) and file, and the anchors; never the secret
nova restore /backups/2026-11-21 --force # stop Nova first; the current database is backed up beside the state
nova track restored --as rana --note "disk failed"
nova verify
```

Keep the secret (`NOVA_SECRET`, or `state/.secret`) in your secret store, not with the backups. After a
restore, `verify` reports the anchored events the backup does not have. A policy owner, on the server that holds the
secret, records that loss with `track restored`: the track gets a signed `track.restored` event and the anchors a
sealed marker, and from then on verify holds the track to the anchors again. Nothing is dropped silently.

#### Seeds

A seed is a hub's whole state saved as data, to start a new hub from (to show Nova, a test, a first install with its
templates and people in place). It is the backup's collections and files (the overlay's and the modules' files among them),
without the anchors, and a `manifest.json`:
the core's data contract, the id, version and digest of each module, connector and the overlay as put into force, when
it was saved, and a digest of the seed's contents.

```sh
nova seed save /seeds/prepared                       # a new directory; no secret, no anchors
nova seed save --hdf5 /seeds/prepared.h5             # the same as one HDF5 file (pip install 'nova[hdf5]')
nova seed check /seeds/prepared.h5                   # digest, files, counts, the track's chain, and which modules would run
nova seed convert /seeds/prepared.h5 /seeds/prepared2    # HDF5 to a directory, or back, with the same digest
nova seed load /seeds/prepared --database showing       # into a new, empty database only (--sha256 pins it)
nova init --seed /seeds/prepared --sha256 <it>       # init and load in one command (--force replaces a hub)
```

A seed never carries the hub's secret, and the track is sealed with it, so a load **re-signs the track** under the new
hub's secret: each event keeps its content and hash and gets a new seal and, for a signature, a new signature over the
same words. One more event, `seed.loaded`, says which seed (its digest and sha256) and which versions the track was
loaded from and that its signatures were carried and re-keyed, and the track is anchored afresh.

**What the checks do not show.** The chain, the content hashes and the digest are not keyed: they show a seed is whole
and agrees with itself, which catches damage and careless edits. Whoever can write a seed can change anything in it, a
signer's name included, make them agree again, and the load seals the result under your secret. Pin a seed to be sure it
is the one that was saved: `seed save` and `seed check` print its sha256, and `seed load --sha256 <it>` (on Tapas,
`NOVA_SEED_SHA256`) refuses any other before reading it. A seed from a newer core, or a newer version of an overlay named in
its place, is refused. For one from older code, the upgrades
Nova runs as it opens run at load; a module's or the overlay's new version still waits for `nova module upgrade` or
`nova overlay upgrade`, which a policy owner signs after another reviews it. Files are in the database (GridFS), so a
seed holds them all; an S3 bucket is only where a finished backup is sent, never where Nova keeps a file.

**The overlay a load runs** is the one `--overlay` names; else the seed's own, which travels in it, so no overlay folder
need be there; else (a seed that carries none) the one `NOVA_OVERLAY` names, or Nova's own of the same name. **A seed
whose own overlay holds code (`scripts/`) is loaded only when pinned** (`--sha256`, `NOVA_SEED_SHA256`): that code is
whatever whoever wrote the seed put there. A load never takes a path from the seed; connectors are Nova's own, by name; and
a seed holding a file its manifest does not name is refused.

**The modules a load runs** are the seed's own too: the copy of each that was in force, so an organization moves to a Nova
that comes with another version of a module, or without it, and goes on as it was. A copy is let in when the seed is pinned,
when a publisher this Nova trusts signed exactly these files, or when they are the files that come with this Nova; any other
is dropped, and never runs. Then Nova's own files run if they are what was put into force, else the module does not run until
it is reviewed and upgraded. A seed with a module that this Nova does not come with, or comes with at an older version, is
refused if its copy is not let in. `nova seed check` says for each module which of these it is.

**Export everything.** A policy owner downloads the whole organization as one HDF5 seed from its settings page
(*Export everything*), at any moment, from one snapshot: runs in flight and drafts included, so work carries on where the
file is loaded. It needs the `hdf5` extra, is for a person signed in (never an agent, a service or a token), and is on the
track: who, when and the file's digest. Unlike `seed save`, which copies every collection, the download **leaves out
credentials**: API tokens, passphrases, setup codes, sessions, sign-in failure counts, the portal's codes, sessions and
counts, the hash of each member's Tapas identity, and the code in any sign-in message. Load it as any seed, then issue
them anew: `nova member passphrase-link <id> --as <id>` for the first person, and new tokens for agents and services.

#### Showing Nova

Nova ships no demo and has no demo command. To show it with data in it, prepare an organization the way you would run
one, then move it to the machine that shows it:

1. On the prepared organization, a policy owner chooses *Export everything* on the settings page, or on its server run
   `nova seed save --hdf5 /seeds/showing.h5`. (The download leaves out credentials; `seed save` copies everything, so keep
   its file as you would a backup.)
2. Check the file with `nova seed check /seeds/showing.h5`; it prints the sha256.
3. On the machine that shows it, load it into a new, empty database:
   `nova seed load /seeds/showing.h5 --database showing --sha256 <sha256> --owner <member> --tapas-name <Tapas name>`
   (`--owner` links the person who will sign in; `--new-owner` in its place makes them a member of their own and switches
   the seed's people off; with neither, every member stays as saved). Then `nova serve --agents`
   on that database (`NOVA_DATABASE_NAME=showing`).

On powershift the start does the same from the app's seed (`NOVA_SEED`, [docs/tapas.md](docs/tapas.md)). Loading from a
web page is not built: it is this command or the Tapas start. Keep what you show out of the repository: a seed holds the
organization's real records and files.

A load that was stopped half way leaves a mark on the database: Nova does not serve it, and `seed save` and `backup`
refuse it, so that half a seed is never saved as a whole one. Empty the database and load again.

Searches ignore accents and case: "cote" and "helene" find "Hélène Côté". Records are stored as written, with a folded copy for searching.

### Office documents

Nova can open office documents (ODF: .odt, .ods, .odp, .odg; and .docx, .xlsx, .pptx, plus .csv and .txt
where Collabora offers them) in **Collabora Online**, so several people edit one document at the same time. The document
control module (**dms**) brings it: without that module an office file is there to download. It is
optional and off until you point Nova at a Collabora server; nothing about it is bundled.

- Set `NOVA_COLLABORA_URL` (Collabora as browsers reach it), `NOVA_WOPI_BASE` (Nova as Collabora
  reaches it) and, if Nova must use another address, `NOVA_COLLABORA_DISCOVERY_URL`. Collabora's
  `aliasgroup1` names the WOPI base, so it opens files from this Nova install only. `docker compose --profile office`
  runs one; for local work, `nova serve --route-host 172.17.0.1` also listens on the docker bridge, for
  `/wopi/` calls only.
- **Reading office files for agents.** Collabora also converts files (`POST /cool/convert-to/<format>`): when it is
  configured, agents can search and read spreadsheets, slide decks and the formats Nova has no reader of (`.xls`,
  `.ppt`, `.doc`, `.rtf`, `.potx`, Visio). `NOVA_COLLABORA_CONVERT_URL` is Collabora as Nova reaches it, for this
  alone: it turns on no Open or Edit buttons and needs no WOPI, so it is the setting for Nova as a Tapas app (Collabora
  cannot reach Nova's WOPI through Tapas's gateway). If only `NOVA_COLLABORA_URL` is set, conversion uses the discovery
  URL. An address given on the Collabora connector's page is used the same way where the server sets none (the server's
  always wins). With none of the three, Nova reads `.xlsx` and `.pptx` itself (standard library only; the cached values of the cells, the
  text and notes of the slides) and has no text for the older formats. `.docx`, OpenDocument, PDF and plain text are
  always read by Nova. A file over 25 MB is not sent, a conversion that takes over 60 seconds or fails is logged (the
  extension only) and the file is read by Nova when it can be, and a file that had no words is tried again after five
  minutes, or after an hour when it was the time that ran out (a stuck conversion holds up the files behind it). A file
  whose words could not be read says so on its record, with **Try again**. A Word file that ends in a table is sent with
  an empty paragraph after it, as Word writes one (Collabora's conversion to text never ends without it); the file Nova
  keeps is not touched.
- **Filling Word templates.** The same connection lists and fills the fill-in fields (content controls) of a `.docx`
  (`/cool/extract-document-structure`, `/cool/transform-document-structure`): document control's templates use it
  (`docs/dms.md`). Without Collabora set up, filling a template is refused in words.
- An office attachment gets **Open** and **Edit together**; a record with a free attachment field gets **New
  document** (a blank text document, spreadsheet or presentation). The editor is a full page with the record's
  title, a way back, and who has it open.
- Nova is the WOPI host: files stay in its database, and Collabora holds a copy only while it is open. Every call
  carries a 10-hour access token bound to the member, record, field and file, and is checked against Nova's own
  rules; WOPI proof keys are verified (RSA-SHA256, standard library) whenever Collabora's discovery publishes them.
  The `collabora/code` image publishes none until it is given a key, and its calls are then checked by their token
  alone. To have them signed, make a key (`ssh-keygen -t rsa -N "" -m PEM -f deploy/collabora/proof_key`), let the
  container read it (`chmod 644`) and mount it at `/etc/coolwsd/proof_key` (the line is in the compose file). Nova
  reads discovery once an hour: restart it to have it check proofs at once.
- Autosaves are a working copy, not a version. Closing the document, or saving it, makes a new version of the
  record. A working copy left an hour (Collabora gone without a final save) becomes a version as its last editor.
- Collabora does not tell Nova who typed: a save comes with one person's token and carries everyone's changes. So
  the authors of a version are **everyone who had the document open to edit** in that sitting, until the last of
  them leaves. The history names them, and a review that is "not by the record's editors" excludes each of them:
  someone whose words were saved by another person still does not approve the document. **Open** shows a document
  without making its reader an author; **Edit together** makes one.
- A released document (a locked lifecycle state) opens read-only; Revise it first. A signed file saved again is a new
  version, which is not signed, and the page says so.
- Licensing: Collabora Online is MPL-2.0. The `collabora/code` image is CODE, the development edition, with a welcome
  banner and limits on connections; for production, use a supported Collabora build or subscription. The organization
  decides.

## Crafting workflows for your organization

Open **Workflows → Create workflow**, or **Edit workflow** on an existing one. The editor draws the workflow as a
graph of its stages and ways out:

- **Add** a stage, work, a way out or an automation; or drag from a stage's port onto a stage to draw a way out;
- **Delete** removes what is selected, **Undo** and **Redo** (Ctrl or ⌘ Z, with Shift to redo) take changes back and
  again, and all of it works by keyboard;
- drop in a **block** (Python, an agent prompt or an engine step) and fill its parameters;
- select a step to set its risk, agent skill, signer, fields and what it reads;
- or switch to the Text tab and edit the workflow's JSON directly.

Nova checks the workflow as you edit it and lists every problem, in words. Saving is a proposal: another policy
owner approves it, after seeing the diff and what agents may now do. Runs that have already started finish on the
version they started with.

Time is the organization's (its time zone), and the clock's tick (`nova tick`, or every minute while serving)
acts on it:

- a **wait** step waits until a condition holds (`until`), for a while (`for = "3d"`), or until a moment
  (`at = "{{input.appointment}} - 1d"`: one placeholder giving a date or a time, optionally moved by `+`/`-` a
  duration; a date alone means its midnight). A wait on `until` may give up: `timeout = "2d"` ends it as timed out,
  and later steps branch on it with `when = "chase.timed_out"` (or `not chase.timed_out`);
- a **deadline** for the whole run: `[deadline]` with `within = "5d"` and `escalate_to = "<group>"`. A run still open
  after it is flagged once (`run.deadline_missed` on the track, a notice to that group, else the organization's
  escalation group) and keeps `deadline_at` and `deadline_missed_at`, so late runs can be counted;
- a **schedule** (`trigger.schedule`): `hourly`, `every 15m` / `every 2h` (15 minutes to 24 hours), `daily 07:00`,
  `weekdays 07:00`, `weekly mon 08:00` / `weekly mon,wed,fri 08:00`, `monthly 1 09:00` (day 1 to 28) or
  `monthly last 17:00`. Each fires once per slot.

Each run is **one work item** that walks the workflow: one key and one step history from start to finish. It is
reassigned to the groups that may take the exits out of each state as the run goes on, says what it waits on while an automation runs or a wait waits
(and is then in nobody's to-do), and gets child items for steps side by side or a task done once per person, each
closing back into it. The board can show one workflow with a column per step (**Group by: one workflow, by
step**).

Every record has a **key**, numbered in its type as a Jira issue is in its project: the 12th record of a type keyed
`REQ` is `REQ-12`, and each type counts on its own. The key is given when the record is made and never changes; the
record page shows it beside the title, and the records list in a column of its own. Work on a record shows the
record's key, so the record's work, its reviews and its reopening all read `REQ-12`. Work on no record (a notice
about your account, an approval) shows the organization's code and the item's number, such as `AC-40`.

A key finds what it names: `/REQ-12` opens the record (any case), the search box takes a key as it takes a name,
a reference box in a form (a table's cell too) takes the record it names, never one whose words merely hold it,
`GET /api/keys/REQ-12` says what the key names, and MCP's `find_by_key` does the same for agents. A record
converted into another type is still found by its old key. A key names nothing to a member who may not read what
has it: they are told no more than for a key nothing has.

A record type sets its key with `key = "REQ"`: one to eight capital letters and digits, starting with a letter. A
type that sets none takes one from its label (Request: `REQ`, Change order: `CO`). Once its records carry a key, a
type keeps it: a new label does not change it, no other type may take it, even after the type is retired, and no
type's key is ever the organization's code.

In the diagram editor a wait's popup sets its condition, duration, moment and timeout, the start's popup the schedule
and the record the start makes, and **Workflow settings** the deadline. The workflow's page says them in words.
A workflow's page also draws its graph read only, and a click or a key on a state, a way out or where a record
enters opens what it does in words beside it: who works there (an agent by name, with its model, thinking and risk),
each automation in order, how an automatic way out is taken. The proposed version under it works the same
(`docs/workflows.md`, "Reading a workflow's page").

To see where a workflow loses time, a policy owner opens **Setup → Process analytics** (`/settings/analytics`;
`/api/analytics?days=30` as JSON; `nova analytics --as <policy owner> --days 30` on the command line). For
the last 7, 30 or 90 days it shows, per workflow: runs started, finished, cancelled and still open; how long
finished runs took (median and 90th percentile); per step, the median time waiting to be taken and from taken to
done, how often it was overdue and escalated; the step where most time goes, in a sentence; the work open now by
age; and missed deadlines. It is counts and times only: no records, no names, no inputs, no item ids. It reads at
most 20,000 runs of the period and says so when there were more.

- **BPMN 2.0.** **Download as BPMN** on a workflow's page (or `nova workflow export-bpmn <id>`) gives a file
  Camunda Modeler, bpmn.io and other BPMN tools open. It draws the workflow as the steps it runs as: a lane per group,
  user tasks for tasks and decisions, service tasks for automations, catch events for waits, conditions on the flows,
  gateways where branches split or join, due times as timers, and a diagram. The workflow itself (its states and
  edges, and everything else it says) travels in a `ph:` extension, so a file exported and read back gives the same
  workflow. **Import BPMN** on the Workflows page (or `nova workflow import-bpmn <file>`, which prints the
  JSON, or proposes it with `--propose --as <member>`) reads such a file back and opens it in the editor. The title,
  the summary and how the workflow starts (a timer start is its schedule, a message start its event) come back as
  the BPMN tool left them. The steps do not: they come from the states and edges, so the import says when tasks were
  added or removed in the diagram, and names what else was drawn there that a workflow has no place for
  (sub-processes, message flows, more pools...). A diagram drawn in another tool carries no states and edges, so it
  is refused rather than guessed at: the refusal lists its tasks by lane, to help you write the workflow by hand
  ("States and edges" in `docs/workflows.md`). An import is never installed: you review it and propose it, and a
  policy owner who did not write it approves it. Files with a DOCTYPE or entities, or over 2 MB, are refused.
- **Blocks**, in Setup, lists the blocks and the engines under Nova; create or change one there.
- `docs/workflows.md` is the reference.
- `docs/overlays.md` explains how to set up an organization and a module: the overlay's groups, schemes, access lists, subject (whoever or
  whatever its work is about), skills and workflows, and the language of record types, links and views.

## Modules

A module adds record types, views, workflows and schemes to any organization, without the core knowing what it is for. One
policy owner reviews a module's code and another installs it (`nova module review --as rana dms`, then
`nova module install --as <another policy owner> dms`, or from the Modules page). Nova runs the copy of it the organization
keeps, so an update of Nova that brings a newer version leaves the one in force running until the newer one is reviewed and
upgraded to. A module can also be added to a running Nova as one signed file (`nova module add`, or **Add a module** on the Modules
page; `docs/overlays.md`). These ship in `modules/`:

- **spaces**, which every organization has (the base organization requires it): a **space** is what an organization keeps its work in, a project,
  a department, a manual. It may be private to the people and groups it lists. What a space holds, the other modules say ([docs/spaces.md](docs/spaces.md)).
- **tasks**: what has to be done, in a space or under another task, to any depth, each numbered by its space (`WEB-12`). A task goes from
  To do to Done in two presses, or through a review by someone other than whoever did it, as the space says. Whoever has one that is past
  its date is told once. It needs spaces, and not document control ([docs/tasks.md](docs/tasks.md)).
- **dms**, document control: every controlled document (policies, SOPs, forms).
  - **A page in the page tree:** a `Document` extends the core's `Page` (title, body, parent, keeper), so it sits in the
    one tree with every other kind of page and is linked by `[[Title]]`. dms needs the core and spaces.
  - **Its text is its file:** an OpenDocument file (.odt, .ods, .odp) in its `file` field (`office = true`) is written
    together in Collabora Online while the document is a draft, each save a new version, and opens read-only once it is
    sent for review (see Office documents). A PDF is kept as filed.
  - **Its status is its workflow's:** each revision is walked from draft to review to released by `dms-document`. A
    document controller who did not write it signs the release, or returns it with the reason. Revising a released
    document numbers the next revision; superseding it is a controller's signed decision.
  - **Templates:** a document's author may mark a Word file (.docx) with fill-in fields (content controls) as a
    `template`. Once it is released, a document author starts **Fill a document template** (`dms-template-fill`) on it
    (`docs/dms.md`): a person, or an agent in the groups that may take the step, gives the words for each field, Collabora fills the file,
    and the result is filed as a new draft document that names the template, which `dms-document` then reviews and
    releases. A draft made from a template (marked to be filled) has its own fields filled in place by **Fill in its fields**
    (`dms-document-fill`, or `dms.fill-document` from any workflow's edge). It needs Collabora (`NOVA_COLLABORA_URL` or
    `NOVA_COLLABORA_CONVERT_URL`).
  - **Periodic review:** a year after release, `dms-periodic-review` asks its keeper to sign that it is still right
    or to ask for a revision, which the document's own workflow opens. Staff sign that they have read it.
  - **Training:** a document may name who must read it (`trainees`: groups, or people). When a revision comes into
    force, each active person it names who has not signed that revision gets a training record (TRN) of their own,
    walked by `dms-training` and done only by their own signature, on the record or on the document. Agents and
    services are never asked. It is due in 30 days unless the document says (`training_days`). Not read by then, it
    is overdue and the document's owner is told. A revision replaced, or a document made obsolete, before someone
    read it withdraws their record, and they are asked to read the new revision. Someone put in a group later is asked
    the next morning. The Training view shows what is still to read, by person, by document and by group.
    clause, and says what the software does not satisfy alone.
- **sbir**, SBIR proposals: from the US government's open solicitations to a submission sent to the agency. It needs dms.
  - **A month's batch** (`SbirBatch`) holds the new topics of SBIR.gov, each measured by an analyst agent against the company's
    own released documents. The lead keeps the review or asks again, and gives each topic worth pursuing to a person.
  - **A submission** (`SbirPackage`, a document package) is made for each of those from the released template of its agency
    and phase. The analyst agent fills it field by field and a reviewer agent scores it by the agency's criteria; the SME
    finishes it, a manager and a document controller sign it, and the lead writes down what the agency answers.
  - **It brings no agents:** the organization adds them. The groups it needs come from the organization's overlay, or with
    the module when it is installed by itself ([docs/sbir.md](docs/sbir.md)).

Each module, and the overlay, names its **shortcuts** (`"shortcuts": ["Document", "Space"]` in
`"module"`, or in `"organization"`). These are the record types people work in most, first in
Start work, which offers after them the other types a person may make and has a list of (not a drawing, say, which is made for
its picture). An entry `"start:<workflow>"` puts that workflow on the top bar as a button.

These core rules are there for any module to use:

- **Workflow-only fields:** a field with `by = "workflow"` is changed only by a workflow, never by a person, and forms
  leave it out.
- **Amounts:** `increment` and `decrement` in `record.update` take amounts, such as `revision = 1` or
  `count = "{{record.quantity}}"`.
- **One reference:** `for_each` also takes a single reference.
- **Unique keys** (`unique = ["code", ["part", "serial"]]` on a record type): no two records share a key. A key is one
  field, or several that are unique together, such as a serial within its part.
  - **When checked:** when a record is written with every field of the key filled in, whoever writes it: a person,
    a workflow or an import. A record that leaves one empty, such as an untracked part with no serial, shares
    nothing.
  - **Comparison:** text is compared the way a search compares it, so "GL-M" and " gl-m" are the same code.
  - **Older records:** on a change, the key is checked only if it changed. Two records that already shared a key
    before the type said unique can still be edited.

Any module can build assemblies. A bill of materials, a build's lots and a lot's contents are tables
(`"type": "table"` with a `column` list on the field, as invoice lines are; see `nova/schema.py`):

- **Times in a table's grid:** a date-and-time cell shows the minute; one sent back as it was keeps its seconds and
  time zone.
- **Graphs** (`graph = { down = "Bill of materials", up = "Used in" }` on a reference to the field's own type: a field
  of its own, a list of them, or a table's column):
  - **Loops:** a write that would make a record reach itself through what it adds is refused, naming the path. So is
    one that would lead more than 50 levels down.
  - **The record's page** shows two panels, every level down and every level up, with each table row's other
    columns (how many, which positions). Records the reader may not see are counted once each, not shown. Past 500
    rows the page says how many it shows, and links to the whole trace as CSV (up to 20,000 rows; the export is on
    the track like any other).
  - **Fields that share words** (`down` and `up`) are one graph: a lot's parts and the lot it was split from are
    walked together. Two graph fields of a type may not use the same word for different graphs.
  - **No scheme of its own:** a graph is traced for whoever views its records, so `scheme` on a graph field is
    refused.
- **More than** (`above = 0` on a number or decimal field, or a table's column): the value must be more than that,
  as a bill of materials quantity must. `min` is that number or more; a field takes one of the two.
- **Addresses typed by hand** (a reference to any record, `target = ["*"]`): a person or an agent adds only a record
  they may read. A record they may not read is refused in the same words whether or not it exists. An integration
  (a lab feed filing results) files the records it was given. A reference to a member must name a member Nova
  has, or one of Nova's own actors (a workflow that asked for a follow-up).

Document control and the other trees of pages rest on three core features that any module can use:

- **Formatted text** (`type = "markdown"`): a safe subset of Markdown. Raw HTML is shown as text, and only http(s),
  mailto and links within Nova are followed.
  - **Editor:** it is edited as formatted text, what you see is what you get, with a toolbar, a page-link picker and
    Markdown shortcuts as you type. A Markdown view is one click away, and each member chooses which opens first.
  - **Lists:** items nest to any depth, bullets and numbers mixed, indented by spaces or a tab; an item can hold
    more paragraphs and a block of code. The editor writes the list back as it was read, and keeps the text of a
    field you did not change character for character.
  - **Paste:** a paste keeps only what Markdown can say.
  - **Without the script:** the field is a plain Markdown text box.
  - **Documents:** the dms module's Documents use it.
- **Trees** (`parent = "<field>"` on a record type): breadcrumbs, the records under one, and the `tree` widget for
  views. A record never sits under itself. With `[navigator]` (`tops`, and lifecycle states to `hide`), a tree type
  gets a second navigation column: document control's spaces use it.
- **Parts and links**: a record either is part of another or links to it.
  - **Owner** (`owner = "Order"` or `owner = ["Space", "DocumentFolder"]`, its own kind allowed for a tree): each record
    has exactly one owner, of a type the type names. The core adds the required reference field `owned_by`, refuses a
    record with no owner or with one of another type, and keeps the owner's records in the lists and the search as any
    others. The owner is the default source of `key = { from = "owner" }` (the code of the root of the chain: NOVA-42
    for a subtask under a story under an epic of project NOVA) and of `workflow = { id = "...", from = "owner" }` (the
    workflow the nearest owner that lists some chooses; a type that names its own keeps it). Giving a record to another
    owner is one change on the track (`record.owner_changed`), with its key and workflow following. A type under it
    inherits `owner` and may name some of its owners. `hidden = true` makes the records reachable only through their
    owner, as `part_of` does.
  - **Part of** (`part_of = "<field>"`, the older way: `owner` and `hidden = true` over a field of your own): the record exists only inside its owner. An order line is part of its
    order; a meeting's notes are part of the meeting. It is reached and added through its owner, has no list or
    create of its own, and never moves to another owner. The field must be a required reference to one record of another type.
  - **Link** (`rel` on a reference field): both records stand on their own. A meeting links to its client the way it
    links to its host, and the client's page shows its meetings from the other side.
- **Links written in the text**: they become links like a reference field's, including links to a page created after
  the text that named it.
- **Trees of several types:** a parent field may point at more than one type (`target = ["Folder", "Page"]`).
  The types are then one tree, with one navigator, and the page of each says what kind of record its children are.
- **A reference to any record** (`target = ["*"]`, as a part's specifications): a form cannot list every record, so
  it gives a box for the record's address (`Type/id`, as its page's address ends), several separated by commas.

### Writing together

A markdown field with `live = true` is edited by several people at once, on the page itself.

- **Who:** whoever may write the record edits it. The check runs on every change, so a grant taken away stops the next
  keystroke. Whoever may only read it sees "Jo is editing" and the text as it is typed. A locked state refuses edits.
- **Saving:** the record changes only at a checkpoint: when the last editor leaves, after two quiet minutes, or on
  Done. Each checkpoint is one version whose comment names its editors ("Edited by Jo and Noor"). All of them count
  as its authors, so a review that is "not by the record's editors" excludes each of them.
- **Changes made elsewhere:** a change saved some other way while people are editing is merged in, not lost. This
  covers a form, an import or a workflow.
- **Comments:** anyone who may read the page may comment on it. There is no separate grant, because a comment changes
  nothing the record says. A comment is made on words selected on the page, or on the whole page. It stays with its
  words while they are there; once they are gone, it shows as "on text that was removed". A comment is
  open or resolved: the person who started it, or someone who may change the page, resolves it and reopens it, and a
  person's reply reopens it. It keeps who made each move, when, and whether a reply did. An `@id` in a comment records
  a mention. Every other
  record's page has comments too, below what it says: a plain record's, a part's under its owner, and a subject's own
  page. A comment there is on the record as a whole, and the form comes back to the page it was made on.
- **History:** any two versions can be compared word by word. "Restore" makes an old version's text the page's text
  again, as a new version.
- **Editor:**
  - A `/` menu offers headings, lists, checklists, tables, code, callouts and links to pages.
  - Markdown shortcuts work as you type: `[] ` starts a checklist item, a code fence closes itself, and Enter continues
    a list.
  - A paste keeps only what Markdown can say.
- **Markdown:** the text may have checklists (`- [ ] to do`, `- [x] done`) and callouts (`> [!note]`, `tip`,
  `warning`, `important`).

The merging is operational transformation (`nova/ot.py`, mirrored in the page script) around one ordered log per
field. The server keeps the order and transforms each change past those made since its sender last heard.

### Mentions: people and agents

Write `@` in a page or a comment and pick a member: people first, then agents (marked *agent*). The mention is kept as
that member's reference with the record, the passage and the thread (`nova/mentions.py`; it knows nothing of
documents, so any record with text can use it). The member gets a notice in their inbox; an agent finds it in
`/api/inbox`, reads what it was asked with `GET /api/items/<item>/context` (the record, the passage and the thread,
asked again as that agent: only what its groups' lists let it view), and answers with its own token:
`POST /api/mentions/<id>/reply {"body"}`, or `POST /api/mentions/<id>/suggest {"field", "find", "text", "body"}` to
propose a change. Its words show in the thread marked as an agent's; a suggestion changes nothing until a person who
may change the record accepts it (saved as their change, "Accepted a suggestion from …") or rejects it. An agent that
may not read the record is not offered in the list as one to pick, and a comment naming it is refused with why. A
comment box says an agent answers there only where an active one may read the record, and names them
(`Mentions.answerers`); elsewhere it offers people alone. Give an agent a group that views the record's scheme to let it answer
there. The track has `mention.created`, `mention.refused`,
`mention.answered` and `suggestion.proposed`/`accepted`/`rejected`. An agent never releases a SOP (the release is a
person's signature) and never signs.

Nova's own agents (`serve --agents`, `nova agent`) answer a mention the same way: from what they were given
there, with the profile's model, in the thread (`AgentRunner.answer_mention`). An agent that cannot answer (its model
escalates, fails, or its reply is refused twice) says so in the thread, and why, so a person takes it up there. Only a
person brings an agent into a thread: an `@` an agent writes tells the people it names but never another agent, so two
agents never answer each other forever. A member whom the subject's directive keeps the file from is not mentioned on
it, as one whose groups do not reach it is not; a directive made after the mention is respected when it is read.

**Frames.** An organization that writes context for its agents in a Frames registry (its words, what it holds to) can have Nova give it
to them: for every agent, or for one. A Frame is given at one version, whose text a second policy owner has read and approved, from a copy
Nova keeps, so the registry can be away or change its mind. It gives an agent words, never a tool, a record or a permission, and the track names
the Frames each step was given (`docs/customizing.md`, "Frames").

**Agents that read outside words.** An agent with internet access, or one given text a stranger wrote, writes no record, sends
nothing and starts nothing. In a workflow it may be given a step whose answer is only a draft, and
the workflow must lead the draft to a person's own decision before anything is saved, sent or started (checked when a workflow
is proposed, an overlay loaded, a group joined and the work taken). A step reads the web only through the tools it names, at most 100
calls, and only at addresses it has already seen. The one exception is an automation a module lists as sending an agent's
words unread, which the approving owners are told of (on the module's page and in `nova module review` before they
sign, and again at install and upgrade).

The `sbir` module is the example: once a month a batch of the new topics of SBIR.gov's open solicitations, an analyst agent that only drafts a review against the company's own
controlled documents, and a complete submission for each topic the lead picks: the analyst agent fills it field by field, then the SME, management and document control finish and sign it, and the
lead submits it and records the agency's answer. The shipped `openteams` overlay runs it, with groups, agents and settings of its own. See [docs/sbir.md](docs/sbir.md).

### Released documents

A lifecycle with `in_use = "<state>"` keeps a record's approved revision in use while a new one is written.

- **Readers:** someone who may only read the record reads the version in use, under a banner saying a new revision is
  being written.
- **Writers:** someone who may write it switches between the version in use and the draft.
- **Read and sign:** a `signature` with `"readers": true` asks every reader to read and sign the version they read.
  Its page says whether you signed it, and tells writers who has.
- **Workflow dates:** a workflow template can count days, months and years (`{{run.today + 1y}}`,
  `{{record.effective + 30d}}`). A scheduled workflow's `where` can use `run.today`.
- **Controlled documents:** the dms module's Documents keep their approved revision in use while the next is written.

## MCP

Every installed module, the overlay's own definitions, and each member's work are Model Context Protocol
servers (JSON-RPC 2.0, revision 2025-06-18 and later, negotiated at `initialize`), over Streamable HTTP at
`POST /mcp/<server>`:

| server     | tools |
|------------|-------|
| `core`     | `list_inbox`, `read_item`, `claim_item`, `complete_item`, `release_item`, `find_by_key`, `query_records`, `sources_search`, `sources_read`, and for people `ask_agent_again`, `assign_record`, `add_to_space`, `take_out_of_space`, `add_comment`, `read_comments`, `what_can_be_drawn`, `draw_picture`, `change_picture`, `read_page`, `attach_file`, `import_records`, `what_can_be_done`, `do_it`, `remove_it` |
| `organization` | the overlay's own record types, workflows and views |
| `<module>` | each installed module's (`/mcp/dms`) |
| `all`      | every server the member may connect to, at one address, each tool named `<server>__<tool>` (each call is admitted against its own server) |

Tools are never written by hand. They are generated on every call from the approved, versioned definitions in force:
`search_<type>`, `read_<type>`, `create_<type>`, `update_<type>`, `delete_<type>`, `move_<type>` (the lifecycle's moves, by hand or
by finishing the open task, with the fields each needs), `start_<workflow>` and `view_<view>`. Their input schemas come from the type's fields
(required, choices as enums). The list is filtered to what the calling member may do. A
definition change, proposed and then approved by a second person, is the only thing that changes it. Clients learn of
the change through `notifications/tools/list_changed`. `resources/list` gives the record types as JSON Schema and the
controlled documents in force that the member may read.

**A person's chat is listed four tools for all types.** In place of `search_<type>`, `read_<type>`, `delete_<type>` and
`move_<type>`, its list has one `search_records` (the type named in the call), `read_record`, `delete_record` and
`move_record` on each server that has record types, and one of each on `all`. Each runs the tool of the record's type for
that person, with its checks. `read_record` also gives the moves from where the record stands, what each asks, and which
are a person's on the page; `move_record` takes the record's own fields in `fields`. The names by type are still answered,
only not listed, and an agent's tools are by type as before.

**Plain names work.** Wherever a tool asks for a record, its key (`ENG-12`) or its name will do as well as its id or
`Type/id`, and a person goes by name, or `me`: "give ENG-12 to Sarah" is one call. A person is looked for among those the
page's picker offers for the same field, a record among those the caller may read; case and accents do not matter, and a
word of the name is enough, but never a part of a word. When two fit, nothing is written: the answer (`isError`,
`error: "which"`) lists both under `matches`, each with the id to call again with. One the caller may not see is answered
exactly as a name nobody has. A service's calls take ids only, as before.

**Who has it.** `assign_record` (on `core`) gives a record of any type to a person, as Change beside its assignee does on its
page: to someone who can open it, with the page's refusals, and the work under way on it goes with it. Who has what, and what
is late, is `query_records`: `due < today AND NOT finished`, with the columns `assignee` and `due`.

**In another space too.** `add_to_space` (on `core`) lists a record in a space it is not kept in, under one of that space's
sections and with the day it is needed there; `take_out_of_space` takes it off that list. Both are for whoever may edit the space.
The record is not changed or moved, and being listed lets nobody open it.

**Several changes, one confirmation.** `change_several` makes up to 25 changes in one call: each is one of the
server's own create, update and move tools with its arguments (on `all`, any server's), all are saved or none, and every
one that is refused says why. `$1` stands for the record change 1 made, wherever a record is asked for, so a call can make
a record and the ones under it. A deletion or a change of kind is never one of several. A person and a model acting for one
have the tool; an agent does not.

**A move says what it still needs.** `move_record` (`move_<type>`) is the record page's own move, with its checks. When it needs a
person for the work it sets going, a field, or the open task's answer, nothing changes and the answer
(`error: "missing"`) lists each under `missing`: the argument to give it in, its choices, and who may be chosen. Two
moves that lead to one state are both given back. The result carries the `link` to the record's page, so a chat sends
something for review and hands the reviewer the link. `destructiveHint` is set only on what cannot be put right: a deletion,
a change of kind, and a move from which no way leads back.

**Comments.** `add_comment` (on `core`) writes a comment on a record as its page does, answers one that is there
(`thread`), and notifies the people named in `tell`; `read_comments` gives the threads. Only people who may read the record
can be told, and nobody else is named. The page shows that a chat wrote it. A chat never sets an agent to work: a person
asks an agent, on the page. `change_several` takes a comment, `assign_record` or `add_to_space` beside the change it goes with.

**Files and lists.** `attach_file` (on `core`, for a person's chat) attaches or replaces a file of a record from the text of a
small `txt`, `md`, `csv` or `tsv` file; for any other file it gives the record's page, to attach it there. `import_records`
takes a list as CSV text, checks it as the import page does, says what it would do, and imports only once that is answered
with the mark the question gave. No file is fetched from an address a chat names.

A module may let a chat read and fill the fields of a record's file (document control does, for Word, Excel and
PowerPoint): `read_page` `fields` lists each field with what it asks and what it holds, and `do_it` `record.fill_fields`
writes the values given into a draft, after showing each with what stood there.

**What waits for one yes.** What decides who may see or do something (a limit on a record, somebody's groups, a new member, a
switch, a sponsor, a limit nobody can open) and a setting that its page changes at once are not changed by a chat. `do_it` keeps
the request and gives the page it is about; a box there says who gains and who loses, and it holds only once the person whose chat
asked, signed in on that page, says yes. Nobody else sees the box: whoever says yes is the author. Another space specification for a
space, and a new space specification with the new specifications it names (`propose_change`, ids like `new:records`), wait the same way;
a yes makes the proposal or sends the set, and another policy owner approves it. A request dies when what it was worked out from
changes, when the person may no longer do it, or after 14 days. What is another proposal on its page is proposed from the chat;
keys, codes, invitations and exports are a link to the page.

**Reading what a page shows.** `read_page` (on `core`, for a person's chat) gives what a page gives, as this person and as a
model may see it. `what` says which: `version` (a record's fields, now or an earlier one), `changes` (between two versions),
`history`, `links` (both ways), `work` (a record's, one piece of work, or all that runs, with why a step failed), `waiting`
(open work and who has it), `notices` (when, what kind and about which record, never their words), `space` (its
specifications, with who may do what, and its views), `view` (a view's rows), `settings` (never a password, a key or a token),
`access` (the access report, for a policy owner) and `lessons`. A long answer comes in parts, and says how to ask for the next.

**What else a page can change.** One list (`nova/doable.py`) has every change a page can make, with how a chat has it:
a tool of its own, through `do_it` or `remove_it` (`core`, people only), a later step, or never (approving and signing,
signing in and keys, saying one has read something, the first set-up). `what_can_be_done` lists, for a record or a piece
of work, what the person may do now and what each needs: restore a deleted record or an earlier version, follow and stop
following, copy a view to another space, try a failed step again, cancel work, dismiss notices; reply to, resolve and delete
comments and take or turn down a suggested edit; link and unlink records, change who asked, move a pin on, read a file's words
again; take work over, note a message as delivered or drop a held one; keep one's own filters, settings and pins. Where a
person presses it themselves (asking an agent, taking work back, discarding a revision, a module's own page), the answer is
the page's address. Each calls what the page calls, and asks first where the page does. A notice is told as its kind and the record it is about, never its words; a chat that may not open what a notice
is about is told only that some are on the page.

**Ready-made prompts.** A module or an overlay may ship prompts (`prompts/*.json`): sentences an MCP client that shows
prompts offers a person to start from. A prompt gives no access and runs nothing by itself, and plain sentences work
without it.

Authority stays in Nova. A call uses the same methods as the pages and the API: schemes and their lists, lifecycle
`by`, required fields and eligibility. It is recorded on the track as `mcp.called` (how `mcp`, the server and the
tool), and it is the cause of whatever it changed. A refusal is a tool result with `isError` and Nova's reason.
Nothing signs: there is no signature tool, and a decision is never offered to an agent (the engine also refuses a
signature from any agent, on any path). A decision, a signed move and a move that puts a record into force are not
offered by `move_<type>` and are refused if called, whoever's credential it is, with the link to the record's page: a
person makes them there. Arguments are data,
checked against the schema and never evaluated.

The `Origin` header is checked: another site gets a 403 (allow more with `NOVA_MCP_ORIGINS`). A token is required as
`Authorization: Bearer`, and cookies are not accepted (401): a member's own (`nova_...`), or, when the four
`NOVA_OIDC_ISSUER`, `NOVA_MCP_AUDIENCE`, `NOVA_MODEL_CLIENTS`, `NOVA_MCP_RESOURCE` settings are set, a Keycloak access
token from Tapas's connector, which is a model acting for the person: it reads without the person's `people_only`
groups (but those opened to chats), what it writes is marked as an agent's words, and the track says `via: "model"` with the client (see
[docs/tapas.md](docs/tapas.md), "Nova over MCP from Tapas"). A server that is switched off is a
404. **Settings → Connections (MCP)** lists each server's URL and tool count, shows how to connect, and lets a policy
owner switch servers on and off, which is tracked. For clients that start a command:

    NOVA_TOKEN=nova_... nova mcp dms --url https://hub.example.ca

Tapas, the platform Nova runs on as an app, reaches Nova's agents and records through these servers: its chat is the
way to talk with an agent (see [docs/tapas.md](docs/tapas.md)). Nova has no chat of its own.

## Layout

```
nova/          the core: hub, engine, workflows, blocks, sandbox, backends, track, authz, records, models, web, cli
  agents/runner.py    an agent's loop: inbox → context → model → answer (or escalate)
  integrations/       Keycloak; Collabora (discovery, proof keys, blank documents) and its WOPI host
base/                 the base organization: settings, views and skills every overlay starts from
modules/              spaces (what work is kept in), dms (document control), sbir (SBIR proposals)
overlays/             examples of overlays on the base (openteams);
                      a client's own overlay normally lives in its own repository
connectors/           what comes from outside Nova and an overlay attaches (none ships today)
tests/                rules, web (real HTTP), an organization of another kind (tests/packs holds the test organizations)
deploy/               docker compose, Helm chart, LiteLLM config, env example
docs/                 getting started, customizing, workflows, overlays, spaces, document control, SBIR proposals, the portal, Tapas
```
