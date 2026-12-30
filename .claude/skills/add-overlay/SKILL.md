---
name: add-overlay
description: Add a Nova overlay (<name>/pack.json with "base": "base" and "requires": [...]), one client's organization on the base organization and the modules it requires, normally in the client's own repository, or change an existing one such as overlays/openteams. Use it whenever someone wants a new office, studio, firm, company or client org set up on Nova; wants to choose which modules one organization runs; wants to give one organization its own name, time zone, groups, agents, portal or record keys; wants a kind of a module's type for one client (a Farmer under Client); wants to attach a connector (GitHub); or wants one organization's own version of a workflow, skill, view or block. This applies even when they don't say "overlay" ("set up Northside with document control", "a design firm with dms"). Not for changing a module for every organization, a new module (add-module), or a new connector.
---

# Add a Nova overlay

Nova is built in layers: the core (`nova/`), modules (`modules/<id>/`), connectors (`connectors/<id>/`), the base
organization (`base/`) and an overlay. There are no packs. An overlay is one organization: `"base": "base"`, the modules it
`requires`, and its own members, agents, settings, subjects, portal and scripts. A kind of business is a module (document
control); an organization is the overlay that requires it.

`overlays/openteams` (a software company that runs SBIR proposals: its groups, access lists, agents and settings, on `dms` and `sbir`) is the shipped example. A client's overlay normally lives in its own repository; `overlays/` in this
repository holds examples only. Read these before writing anything:

- `docs/customizing.md` §2 (overlays), "A kind of another type", §8 (upgrades)
- Definitions are JSON, in the one layout `nova/remarks.py` writes (two-space indent, keys in the order written, a list of
  plain values on one line when it fits). JSON has no comments, and a TOML `#` comment is refused (naming the file and
  line): explain an object with `"remark": "..."` on it, or a list of lines for more than one (`docs/overlays.md`, "No
  comments: `remark`"). A remark is read and dropped where the file is parsed, so no check, page or agent sees it.
  Long prose (`remark`, `instructions`, `prompt`, `code`, `summary`, `changes`, `body`, `help`, `notes`, `description`)
  may be a list of lines, read joined with a newline. TOML is still read for one release, with a deprecation notice;
  `nova overlay convert <dir>` (`--dry-run`, `--report`) converts an overlay written in TOML, comments becoming remarks.
- `docs/overlays.md`: the `pack.json` reference (`requires`, `organization`, `subjects`, groups, schemes, members, the `access` lists,
  `types`, `leave_out`, `connectors`, `scripts/`, `replaces_types`)
- `nova/pack.py`: the module docstring, `_layers` (what is refused) and `_overlaid` (how the files merge);
  `nova/overlay_scripts.py` (what `scripts/` may declare); `nova/connectors.py`; `nova/defaults.py` (what the base
  organization generates)
- `base/base.json`: what the base organization is (it brings no types, code or subjects; it requires `spaces`, so every organization has
  spaces and says who may make one, under `access`, `docs/spaces.md`)
- the closest example overlay's `pack.json` and its `scripts/`, top to bottom

## 1. Is it an overlay?

| They want | Do this |
|---|---|
| A running organization to work differently (a step's work, a field, a view, who may take an exit) | the Settings pages, under change control; no file |
| One organization with its own name, people, modules or definitions | **an overlay** |
| Every organization to get a change to a module's types, workflows or skills | change the module itself (`modules/<id>`), raising its `version` |
| A capability or a trade no module has | a module (`docs/customizing.md` §5, §6, or the `add-module` skill), then require it in the overlay |
| mail, chat, a code host or an outside MCP server | a connector the overlay attaches (`"connectors"`); not a module |
| Code: a guard, an action, a stand-in | an overlay's `scripts/`, or a module's `pack.py` when every organization would want it |

Settle these with the user before writing, and ask only what the request and the examples don't answer: the directory
name (it becomes the organization's id), the organization's name and time zone, its modules, its people and agents, its
connectors, and which definitions differ. A client's modules always go in its overlay's `requires`, never into a module
that does not need them.

## 2. How an overlay merges

The loader reads the required modules (each after the ones it requires), then the base organization, then the
overlay last (`_layers`, `_overlaid` in `nova/pack.py`):

- **`"organization"` is merged key by key**, one level deep. Name only what differs. A nested object is one key:
  an `"outbox"` with a `"fax"` in it replaces the whole `outbox` another layer set, not just its fax.
- **Every other top-level key replaces the base's whole**, with one exception: `types` is said
  a type at a time. Today the base organization sets almost nothing (`base/base.json` holds `requires_core`, and requires the module `spaces`), so
  there is little to replace, but the rule is the trap if the base grows: copy the base's whole key into the overlay and
  edit the copy. What the overlay writes adds to what the modules bring: `groups` are the overlay's own (a module names none; a group id
  that is already taken is refused), `schemes` it may declare as a module does, `access` lists the groups for each scheme
  a module's types name, and `members` is the organization's people, each with their `groups`. `internet`
  (with its `only` and `mcp`), `models.hosted` and `portal` are the overlay's, written whole.
- **A definition replaces a module's or the base's by its id, as a whole file.** `workflows/<id>.json`, `skills/`,
  `blocks/`, `types/`, `screens/` and `views/` files whose id matches one a required module (or the base) has are used in their
  place, not merged with it; a new id is added. A skill is a Markdown file, `skills/<id>.md` (docs/overlays.md, "A skill is a Markdown file"). Copy the module's file and change it rather than writing only the lines
  that differ. The module's later upgrades then leave it alone, and `nova overlay status` says it is overridden.
- **The overlay's code is `scripts/`.** An overlay has no `pack.py` or `lib/`; set neither. Do not set `version` unless the
  overlay ships versions.

The loader refuses, with a message that says why: a `pack.py` or `lib/` in the overlay; an overlay that names itself as its
base; a module whose requirement is not installed first ("module <id> builds on dms: install it first"); a group, scheme or code id
that is already taken; a `portal` `member` that is not one of the members; a `types` entry for a type no required module
brings. Leaving the base's `timezone` alone is fine; blanking it is refused.

## 3. pack.json

Follow the examples' headers: a top `remark` saying what the organization is, that it is an overlay on the base
organization and what it runs. If its people and clients are made up, say so in it. The notes after the lines below
(`id and least version`...) belong in remarks, here as text for you.

```json
{
  "remark": [
    "Northside Design Studio: a design studio with controlled documents. An overlay on",
    "the base organization. Fictional."
  ],
  "base": "base",
  "requires": ["dms>=15"],
  "organization": {
    "id": "northside",
    "name": "Northside Design Studio",
    "timezone": "America/Toronto"
  }
}
```

`requires` is each module's id and least version, installed first. `id` is the directory's name when left out. The
`timezone` is whose clock "today" follows (the base organization does not say). A subject's `type` (a `subjects` entry) is what its work is
about: a type of the overlay's own or a module's.

The base organization brings no types, members or subjects, so the overlay writes its settings, people, agents and
portal in full: copy what the closest example says and change it.

Other keys an overlay often sets in `"organization"`: `jurisdiction`, `data_residency`, `escalation_role` (a group id), `shortcuts`,
`agent_rules` (sentences said to every agent), `outbox` (an object per channel), and the objects a module reads under its own
id (`"dms"`; `docs/customizing.md` §2).

### The organization's words for a module's types

An overlay says its own words without replacing a module's type:

```json
{
  "types": {
    "DocumentPackage": {
      "key": "BID",
      "label": "Bid",
      "plural": "Bids"
    },
    "Document": {
      "key": "DOC"
    }
  }
}
```

Each type takes `key`, `label`, `plural`, `summary` and `number`, nothing else. A `key` gives records BID-1, BID-2...:
one to eight capitals and digits, the first a letter. A `number` is the pattern of the module's number series (for example `DOC-{seq:04}`). The words of a group are the group's own `name` and `description` in the overlay's `groups`.

### Groups, schemes and access

Access is lists of groups, and the overlay writes them (`docs/overlays.md`, "Groups, schemes and access"). Ask the user who
does what, then write:

- `groups`: each group's `id`, `name` and `description` (`"people_only": true` keeps agents and services out of it; `"agents_only": true` keeps people out of it; not both), and each
  member's `groups`. `everyone` (every person, never an agent) is named in lists, never defined.
- `access.schemes.<scheme>`: the five lists View, Create, Edit, Delete and Move, for every scheme a required module's types
  name (read the module's `schemes` and the type's `scheme`; the module's description says what each is for). A sixth, `limit`, only
  if some people should be able to limit one record to named people and groups; they have to be on Edit too.
- `access.workflows.<workflow id>`: `start` (who may start it by hand) and `exits.<edge id>` (who may take that way out). An
  exit with no list uses the Move list of the workflow's type. The work in a state is done by, and picked from, the members
  of the groups that may take the exits out of it.
- `access.organization`: `policy_owner`, `member_admin` and `break_glass` (no `everyone`). Keep two people in the policy
  owner groups, since every change is approved by a second one.
- Record rules stay as extra limits (the keeper and authors, `not_by`, signatures, privacy, restrictions, agents drafting only);
  they never give more than the lists.

Nova warns in plain words about an action nobody may take (`warning: access: ...` when it starts). Fix each warning or
know why it is there. Write nothing in the older keys (`roles`, `data_classes`, `grants`, `members[].roles`, a type's
`data_class`, `starters`, a step's `role`): they are refused, with the key to say instead.

**Leaving out part of a module.** To not run some of what a module ships (a workflow, and the type and view that exist only
for it), say it in the overlay's `pack.json`, not by editing the module:
`"leave_out": {"workflows": ["dms-training"], "types": ["TrainingRecord"], "views": ["dms-training"]}`, with
`requires_core` 1.21. It is never installed, offered or started. The overlay is refused in words if something that stays still
needs what is left out (a type walked by a left-out workflow, a `workflow.start` step without `"optional": true`, a view that
shows one); the id must be one a module brings and not one the overlay defines. On an organization already running it, the
reviewed overlay upgrade retires it and keeps runs, records and history (`nova overlay status` says what it would retire).
`docs/overlays.md`, "Leaving out what a module brings".

**Moving the overlay's own definitions into a module.** Say what the module brings now in `hand_over` (`requires_core` 1.94), so an
organization already running them keeps its records and its work under way; stop Nova before that upgrade.
`docs/overlays.md`, "Handing definitions over to a module".

Say keys and number patterns before the first record: a type keeps the key its records were given. `docs/overlays.md`, "An organization's
words for a module's type", has the refusals. Words in a module's workflows and letters are the module's:
tell the user about them rather than changing the module as part of the overlay, because that reaches every organization and
takes a version of its own.

## 4. Modules and connectors

`"requires"` lists every module the organization runs (id and least version, `"dms>=11"`). List each module's own
requirements too. See what each needs with:

```sh
grep -H '"requires"' modules/*/module.json   # dms: nothing but the core
```

A module that is only recommended (one the overlay does not need) is left out and named in the header. On a Nova install already
running from the overlay, adding a module to `requires` does not install it: Nova reports it as required but not installed
until one policy owner runs `module review` and another runs `module install`. An overlay upgrade installs no module and
adds no member (`docs/customizing.md` §8 has the steps for a running install). A module's own settings sit under
`"organization"` in an object named for the module, and an upgrade replaces the whole `"organization"` object, so taking one out stops it being read.

A **connector** comes from outside Nova and is not in `requires`. Attach it by name, with its settings under `connectors`, beside `organization`:

```json
{
  "connectors": {
    "<id>": {
      "read_env": "<ID>_READ_TOKEN"
    }
  }
}
```

The connector's code reads these settings. `read_env` and the other `*_env` keys are NAMES of environment variables,
never a token. A connector with no settings of its own may be
named in a list instead, `"connectors": ["<id>"]`. No connector ships today; `docs/customizing.md` and `nova/connectors.py` say how one is written.

The overlay must require the modules the connector `needs` (`connectors/<id>/connector.json`). Its token variables, and `NOVA_ALLOW_INTERNET`, must be set for every process that ticks or runs
agents (`deploy/env.example`). A connector the overlay names that a running hub lacks is installed by `nova overlay review`
then `nova overlay upgrade`.

## 5. Its own people

Writing `members` writes every member the organization has, so the overlay writes all of them:

- **Give every agent a sponsor** from your people: an active person who reaches whatever the agent's
  groups reach, with `agent-sponsor` (Nova's own group) among their `groups`.
- **Keep two policy owners**: people in a group on `access.organization.policy_owner`. Every change is
  proposed by one and approved by another.
- **Keep the `portal`'s `member`** if the overlay has a `portal` (a portal's service member, such as `client-portal`); the loader refuses a portal
  without one.
- **Leave no list empty that the modules need.** Work an agent hands back, or a person's step, goes to the people in the
  groups that may take the exits out of its state. If a workflow's Start or an exit has no group with anyone in it, put the
  right people in a group and list it, or tell the user that work will wait with nobody to take it. Find the workflows and
  edges with `grep -h '"id"' modules/<each required module>/workflows/*.json`, and read the warnings Nova prints.
- **Name the agents the modules expect.** A module's skills name what an agent knows; an overlay's agents
  (`documents-agent`) are in the groups that take that work, with the skills and a low `max_risk`.
- **Name no people.** An overlay makes no members except the agents and services it sponsors by `"first-owner"`: a new
  organization starts empty, the first owner comes from Tapas (`NOVA_TAPAS_OWNER`) or `nova init --owner "Name"`, and
  everyone else is admitted by a member admin into the groups the overlay names. Give no record a person's id.

Agents and profiles change afterwards only through reviewed records, never by editing files on a running Nova install.
An agent that names no `model` is given Nova's default; to run on a hosted model the overlay lists it in
`models.hosted` (the list names exactly the agents that use it).

**An agent that reads the web or text strangers wrote** is named in the overlay's `internet` `agents` (member ids), and the
server must allow it too (`NOVA_ALLOW_INTERNET=1`). `internet.only` gives one agent only the tools it names; an
`internet.mcp` server always lists its `tools` by name. Such an agent is only in groups that view and edits nothing in
Nova: read `overlays/openteams/pack.json` (the SBIR analyst) and docs/customizing.md, "Internet access".

## 6. Its own definitions

**A kind of a module's type** (`types/<Type>.json` with `extends`) is usually better than replacing the type. It inherits
everything, and only adds fields, checks and links or narrows an inherited field. It shares its parent's key and counter
unless it sets its own `key`, and counts wherever the parent is named: references, lists, search, views, schemes and
workflow triggers. An overlay may take types only from modules it requires.

```json
{
  "remark": "types/Farmer.json, in an overlay with its own Client type (or one a required module brings)",
  "id": "Farmer",
  "extends": "Client",
  "label": "Farmer",
  "plural": "Farmers",
  "field": [
    {"name": "farm_name", "label": "Farm", "type": "string"}
  ]
}
```

A module's code sees the kind as its parent only where it asks by family (`is_a`); a module may compare exact types. Before adding a kind under a type another module's code reads, grep that module's `pack.py` for the parent's
id to see whether it compares exact types.

**Replacing a workflow, skill, view or block** for this organization only: copy the module's file (or the base's) to the same
path in the overlay, keep its `id`, and change it. Workflows are states and edges (`docs/workflows.md`); the old
`steps` form is abandoned. The groups on the exits only limit who may be picked; agents never sign (`"signer": "person"`). A
view or screen of the base organization is replaced the same way, by id, one or all; the base generates a list, tree and
record screen for every type, so a view is written only where the generated one is not what the organization wants.

**Types may extend only the core's, a required module's, or the overlay's own.** An overlay may permit more links between
modules it uses (a proposal's `budget` to a `Document`) in `link` on its own type or on a replaced one.

## 7. scripts/

An overlay's code is `scripts/<name>.py` (a Python name, not starting with `_`), reviewed by digest as a module's code is:
a changed script is not run until a policy owner reviews it (`nova overlay review`) and another upgrades to it
(`nova overlay upgrade`).

- **No demo script.** An overlay makes no records at install. To show an organization with data, save one that was
  prepared and load it (README, "Showing Nova"); its data is invented, with common Canadian names, and invented clients are marked "(invented)".
- **`scripts/upgrades.py`**: `UPGRADES = {"<overlay>-<id>": fn(hub, actor)}`, run once each when the overlay is upgraded;
  ids start with the overlay's name; idempotent. A newly installed overlay has nothing an older version left, so none run.
- **Hooks**: `ACTIONS`, `PROVIDERS`, `STANDINS`, `GUARDS`, `CHECKS`, `WRITES`, `TICKS`, `PANELS`, `PAGES`, with ids that start
  with the overlay's name. `OUTSIDE` and `UNREAD` are not for a script: they change what an agent may read unread and stay
  with modules.

## 8. Where it lives

- Normally in a repository of its own (a client's), set up with `nova init --overlay <path>`, or found by name when the
  directory holding it is in `NOVA_OVERLAYS` (a path list; set, it replaces `overlays/` here). Its modules are found in
  `modules/` (or `NOVA_MODULES`), its connectors in `connectors/` (or `NOVA_CONNECTORS`), the base in `base/`.
- In this repository, `overlays/<name>/`, only when it is an example that ships. Give a client's overlay a name no
  shipped example has: a name found in two places is refused.
- A Nova install records the overlay's absolute directory when it is set up and reads it from there on every start; if
  that directory has gone it looks the overlay up again by name, and runs it only if its files are the ones put into force.
  Set it up from the path where the overlay will stay, not from a worktree or scratch copy you will delete.
- An overlay's digest covers the base organization's files and its own; a change to any of them shows in
  `nova overlay status` on a running Nova install, and takes `nova overlay review` by one policy owner and
  `nova overlay upgrade` by another.

## 9. Shipping it here, as an example (`overlays/`)

- Docs: add a row to the overlay table in `docs/customizing.md` §2, and name it on the `overlays/` line under "## Layout" in
  `README.md`. If people should set it up to try, add its line to "Set up another organization" in `docs/getting-started.md`.
- Tests: every file under `overlays/*` is picked up by `tests/test_bpmn.py`, `tests/test_view_editor.py`,
  `tests/test_type_language.py` and the lifecycle test in `tests/test_rules.py`. If a test fails with "no key of its own",
  "extends: ... is neither one of the core's base types", or refuses a module the overlay names, it is reading the overlay
  without its modules: fix the test, not the overlay.
- If the overlay replaces a module's or the base's whole table or definition to change part of it, add a test that loads both
  and checks that the copy differs only where it means to. A later change to the module then fails the test instead of
  passing unnoticed.
- If the overlay brings types or replaced workflows, add a test like
  an overlay test (`tests/test_openteams_settings.py` is one) that walks its own definitions.

## 10. Verify before calling it done

Use a branch of its own (a worktree under `.claude/worktrees/<name>-overlay` with `.venv` symlinked to the main
checkout's). Never bind ports 8080, 9980 or 11434; Nova serves on 8200.

```sh
scripts/test-mongo.sh                                              # the test replica set on 127.0.0.1:27118
.claude/skills/add-overlay/scripts/check-overlay.sh <name or path>
```

The script reads the overlay as Nova will and says what it requires, attaches, adds and replaces. Check that list against
what you meant: an unexpected "replaces the base's whole 'x'" or "replaces by id" is the §2 trap. It then sets up a Nova install from the
overlay in a fresh database of its own (never `--force`, which drops whatever database `NOVA_DATABASE` names), runs the
agents once, verifies the track and drops the database. Run it from the checkout whose code you mean to test. The agents run
on Nova's default model, the local Ollama one, so read what they answered in its output; with `NOVA_DEFAULT_MODEL=standin`
it is a quicker check of the files alone.

If the overlay ships in `overlays/`, run the tests that read it (the files named in §9); a full run is for the owner to ask.

If the overlay changes agent work (agents, skills, workflows with agent steps), make sure that work ran on the local
Ollama default (client use of 11434 only) and read what it answered: stand-ins alone do not verify an agent path. Report
what passed and what did not, with the output.

Commit, merge and push as `AGENTS.md` and the user's standing instructions say.
