---
name: add-module
description: Add a new Nova module (modules/<id>/): a domain (a law firm's matters, a design studio's briefs) or a capability (documents, quality, stock) any organization can install; or give an existing module new types, workflows, views or skills. Use when asked to "add a module", "write a module for X", "make X installable", "add a kind of business", or to extend a module another one owns (extends/). Not for one organization's own choices (an overlay: add-overlay) or something that comes from outside Nova (a connector).
---

# Add a Nova module

A module adds record types, workflows, views, skills, blocks and schemes to whatever organization installs it. It knows
nothing about any one organization: a module carries a domain (a law firm's matters) or a capability
(document control, quality), and an organization is an overlay that requires the modules it runs. There are no packs. Read these
before writing anything:

- `docs/customizing.md` §5 (modules), §4 (types, workflows, views), §8 (upgrades)
- `docs/overlays.md`: the layers, and the type language (keys, `number`, final, pins, periods, decimals,
  tables, checks, stamps, types under types, owners, permitted links), views, skills, a module's `pack.py`
- `docs/workflows.md`: states and edges, work, automations, "A module adding to another module's workflow"
- `nova/schema.py` docstring: the whole type language
- The closest shipped module: `modules/dms` (types in a tree, workflows, actions, skills, views; `docs/dms.md`), or `modules/sbir` (kinds of another module's types,
  agents' steps, unread writes, clock work, a settings group, the groups it needs; `docs/sbir.md`)

## 1. Is it a module?

| The capability | Write |
|---|---|
| A capability any kind of organization could use (documents, quality, stock) | a module |
| A kind of business (a law firm's matters, a studio's briefs) | a module of its own (`modules/<trade>`) that carries the trade; the organization that runs it is an overlay |
| A programme or line of work several organizations could run (SBIR proposals) | a module that names it (`modules/sbir`), on the modules it builds on. It names the programme freely and no client; no other module and nothing in `nova/` names it (`tests/test_core_is_generic.py`) |
| One client's choices of modules, people, agents and words | an overlay (the `add-overlay` skill; `"base": "base"`, e.g. `overlays/openteams`) |
| mail, chat, a code host, an outside MCP server: it comes from outside Nova | a connector (`connectors/<id>/connector.json`, `nova/connectors.py`), not a module: it `needs` modules, an overlay attaches it |
| Something the core cannot do yet | add it to the core as something any organization could use, then the module |

If the core needs a change, it must stay neutral: `tests/test_other_organization.py` fails if the core starts assuming one trade (or any module's type),
`tests/test_core_is_neutral.py` if it uses one trade's words (a module with words of its own adds them to that test's list), and `test_the_mcp_core_names_no_module_or_organization` in `tests/test_mcp.py`
if it names a module.

Settle with the user before writing: the module's id, what it builds on (`requires`), its record types and their
states, which schemes its types name (a scheme is a set of lists of groups, and the organization names the groups), and what is signed. Ask only what the request and the shipped modules don't answer.

## 2. Layout

```
modules/<id>/
  module.json         "module" and the schemes its types name (no groups, no lists; the groups its files name are said under "needs_groups")
  types/*.json        record types
  screens/*.json      screens several of its types share, ids "<id>-..."
  workflows/*.json    workflows, ids "<id>-..."
  views/*.json        views, ids "<id>-..."
  skills/*.md         skills, ids "<id>-..." (by convention): Markdown with the settings on top (docs/overlays.md, "A skill is a Markdown file")
  lessons/*.json      lessons a new person presses through (nova/learn.py); their pages are made by scripts/lessons/record.py
  blocks/*.json       blocks, ids "<id>-..."
  prompts/*.json      ready-made prompts for a person's chat over MCP, ids "<id>-..."
  records/<Type>/*.json   records it brings, ids "<id>-...": the fields only (docs/customizing.md, section 5)
  extends/{types,views,workflows}/<target>.json   additions to what another unit owns (additions only)
  pack.py             optional: ACTIONS, PROVIDERS, GUARDS, CHECKS, WRITES, STANDINS, TICKS, OUTSIDE, UNREAD, UPGRADES, summarize
  lib/*.py            optional, with pack.py: more of its code, one module a file
```

Every definition file but a skill's is JSON, in the one layout `nova/remarks.py` writes (`remarks.dumps`: two-space indent, keys in
the order written, a list of plain values on one line when it fits). A definition in TOML is still read for one release,
with a deprecation notice; `nova overlay convert modules/<id>` converts it. A skill is a Markdown file in the layout `nova/text_files.py` writes
(`"requires_core": "1.271"` or later); only one with a `reading` stays JSON. The module's code file is still called `pack.py`. The names it may hold, and `lib/`, are listed in `docs/overlays.md` under "A module's code (pack.py)".

Hard rules the loader enforces (`load`, `add_module` in `nova/pack.py`):

- The directory's name is the module's id (`"id"` in `"module"`).
- Workflow, block, view, prompt and screen ids start with `<id>-`.
- Scheme ids, and the names in `ACTIONS`, `PROVIDERS`, `GUARDS`, `CHECKS`, `WRITES`, `STANDINS`, `TICKS`, `OUTSIDE` and
  `UNREAD`, that clash with the organization or another module are refused. A `TICKS` id starts with the module's id and a
  dot (`<module>.sync`), and `every` is 30 seconds or more.
- `"requires"` in `"module"` names the modules this one builds on (id, and `"dms>=15"` for the least version);
  they are installed first and never removed under it. A module's types extend only the core's (`Record`, `Page`,
  `Subject`...), its own and those of the modules it requires, and its links point only at those too. A module a
  organization wants without it knowing the trade (document control under quality) is required, never copied.
- `requires_core` is the least core contract the module needs, at most `CORE_CONTRACT` in `nova/contract.py`
  and of its major version (1.0 base, 1.1 decimals and tables, 1.2 types under types and abstract types, 1.3 a key from
  a scope record and a workflow it chooses, 1.4 a move that names code to write (`WRITES`), a trigger's `where` and `ends_when_not`, 1.5 access scoped
  to a record's members, 1.6 a type's `keep`, counts over a type's own tree (`via` its parent field covers every level),
  clock work (`TICKS`), `Hub.outside`, the action `record.advance`, and work for an agent that reads outside words: a step's
  `internet`, an automation's `unread`, and the literal `OUTSIDE` and `UNREAD` tables). Write the least version that has what
  the module uses.
- A module defines no groups and gives no lists: the organization's overlay defines its groups and lists them in `access`. If the module's
  code or a skill must name a group, list it in `needs_groups` of `"module"` (id, name, description, and `people_only` or
  `agents_only`; core 1.94): the module is refused, in words, until the organization has a group of that id. `everyone` is every person (never an agent) and is named in an overlay's lists, not defined.
- `extends/` only adds lists of objects. It never changes or removes anything; a workflow extension adds states, edges,
  work on an existing state (`"state": "<id>"`), or automations on an existing edge (`"edge": "<id>"`); a type extension
  adds fields, checks, links and widgets (`extends/types/<Type>.json`), a view extension widgets. The hub marks what a
  module added to another's definition with `"added_by"`, which is dropped where the file is read: write none. To give a type of another module keys it leaves unset (`standard`, `active`,
  `date`, `workflow`, `lifecycle`, `flag`, `flag_tones`, `number`, `unique`, `abstract`), put them in an `"also"` object
  there: never one the type already says, and two modules never open the same one (one module may do it for one type, another for another).
- A kind under another module's type (`"extends": "WatchedPage"`) starts that module's workflows for its records too. When it
  brings a workflow of its own for the same event, its type says `"instead_of": {"<that module's>": "<its own>"}` (core 1.94),
  or both start.
- A scheme or code id that already exists refuses the module, and the organization stays unchanged.
- `"replaces_types": {"NewId": "OldId"}` in `"module"` renames a type of the module in a later version and keeps the
  records, in place (`nova/retype.py`): each new id is a type of the module and each old id one it no longer ships.
  Write it in the version that renames, and say so in `changes`.
- `"hand_over": [{"to": "<module>", "types": {"OldId": "ItsId"}, "schemes": {"old": "its"}}]` in `"module"` gives a type to a
  module this one requires, with its records and access lists (`nova/type_handover.py`, core 1.145, `docs/overlays.md`). Keep it
  in every later version. The receiving type has every field of the old one and says the same about who sees its records
  (`members`, `access`); a module whose code names the old id needs a new version in the same release.

## 3. module.json

Follow the shipped headers: a `remark` at the top saying what the module is, that it knows nothing about any one
organization, and what it must never hold (for example "NO PERSONAL DATA"), and in it one line per version saying
what changed. **JSON has no comments, and a TOML `#` comment is refused** (with the file and line): to explain a
definition, give any object `"remark": "..."` (a type, a field, a state, an edge, a widget). For more than one line a
remark may be a list of lines. A remark is read and dropped where the file is parsed, so no check, page, compiled
definition or agent ever sees it. Never write `note`, `comment` or `description` for this: they mean something to the
definitions that have them. A change to remarks or layout alone says the same thing, so an upgrade
puts it in force with no approval, and it needs no new review. Long prose (`remark`, `changes`, `instructions`,
`prompt`, `code`, `summary`, `body`, `help`, `notes`, `description`) may be a list of lines, read joined with a newline;
the writer emits any of them that has more than one line that way.

```json
{
  "remark": ["<Name>: what it keeps and does, that it knows nothing about any one organization, and what it never holds."],
  "module": {
    "requires_core": "1.0",
    "id": "<id>",
    "name": "<Name>",
    "version": "1",
    "changes": "What this version changed, for the policy owner who reviews it.",
    "summary": "One sentence: what it keeps and does.",
    "requires": [],
    "shortcuts": ["<Type>"]
  },
  "schemes": [
    {
      "id": "<scheme>",
      "name": "<Scheme name>",
      "description": "What it holds, and what it never holds."
    }
  ]
}
```

`requires_core` is the least it needs (1.1 decimals and tables, 1.2 types under types, ... 1.5 access by members, 1.6
`keep`, `TICKS`, outside words). `requires` names the modules built on, installed first and never removed under it
(`["dms", "dms>=15"]`). `shortcuts` are sidebar entries, and a scheme may say `"restricted": false` for data anyone may see.

Design the schemes first: permissions are per scheme, never per type. A scheme is five lists of groups (View, Create,
Edit, Delete, Move) that the organization writes in its overlay (`"access": {"schemes": {"<scheme>": {...}}}`); a workflow's
Start list and each exit's list are the overlay's too (`"access": {"workflows": {...}}`). Say in the scheme's description who
should be able to do what, so the overlay's author lists the right groups, and keep the scheme narrow. A group an agent is in
should view what its work needs and usually edit nothing (a drafting agent views what it drafts from and is on no Edit list).
Nova warns, in plain words, when an overlay leaves a list empty that nobody could then use. What a new organization starts with is said as
suggested lines, by type: `"starts_with": {"lines": [{"types": [...], "view": [...], ...}]}` in the module (docs/overlays.md).

## 4. Types

- `key`: one to eight capitals and digits, starting with a letter, not taken by any other type in any module or connector
  (`grep -rh '^  "key"' modules connectors tests/packs`). Once records carry it, it never changes. Keep keys and words neutral
  where an overlay may want its own (`CP`, "Contract proposal"): the overlay says `key`, `label`, `plural`,
  `summary` and `number` under `"types"` for that type, without replacing it.
- `scheme`: one of the module's own, or one of a required module's. A kind (a type under another) uses its parent's scheme unless it names its own; a field may name one too.
- Every type extends `Record`, directly or through another type. `extends` names a core base (`Record`, `Page`, `Subject`,
  `Booking`...), the module's own types, or those of modules it `requires`; at most eight deep, never in a loop. A type
  under another inherits everything and only adds or narrows. What is fixed by the parent (lifecycle, number
  series, period, members, access) a child may not say otherwise; fields, checks, signatures, links and unique keys are
  added to; a field may be narrowed (required, fewer choices, tighter limits); workflow, key, title, layout and screens
  are its own, else the parent's. `"abstract": true` types cannot be made. A type that belongs in the page tree extends
  `Page` (the core's abstract tree of pages) and keeps its own scheme, states and workflow, as dms's `Document`
  and `ContractProposal` do.
- A record belonging to another says so with `"owner": "<Type>"` (a type or a list): each owned record has exactly one
  owner of a type its type names, the core refuses an orphan, and the key can come from the owner (`"key": {"from": "owner"}`)
  and the workflow from the owner too (`"workflow": {"id": "...", "from": "owner"}`). The base organization then shows the owner's
  records on its page with no screen written.
- A type lists the links it permits and their targets (`"links": {"blocks": ["Story", "Bug"]}`); the core refuses an
  unpermitted link and shows each on both records. Point only at the core's types, the module's own and its requirements'.
- Money and quantities are `decimal` with a `scale`, never `number`.
- A document number is `number`, never a field people type.
- A type whose records may hold an agent's kept words says `keep` (`text`, `title`, optionally `by`: the field the words
  go in, the one a first heading names, and the member field that is the person keeping them; docs/overlays.md, `keep`).
  Nova has no chat of its own, so a workflow that keeps an agent's draft is what writes them.
- What must never change once done is a `final` state.
- Rules every write keeps are `check` entries; rules on a move are `check` entries on a transition in `lifecycle`; who moved it and when
  is `stamp`.
- Which workflow a type's records follow is said by the workflow specification a space uses, not by the type. A
  module's type may carry its usual one (`"workflow": {"id": "<id>-...", "when": "..."}`), which holds only where a
  specification names none; a portal takes in only types that carry one. Every state of that workflow is a value of
  the type's state field, and every value the state field lists is reachable (the suite checks this for every shipped
  type).

## 5. Workflows: states and edges only

The old `steps` form is abandoned. Write every workflow as the record's states and the edges between them, with
`modules/dms/workflows/dms-periodic-review.json` as the pattern:

- `start` is the edge in. Each object of `state` holds the work done while the record waits there (its `work` list: a
  person's `task` or `gate`, or an `automation` or `wait`, never both on one state). Each object of `edge` is a way out,
  carrying its automations (its `do` list). People choose the edge, never the state.
- One item walks the run, reassigned at each state. Parallel people's work is child items (`for_each`).
- The groups the overlay lists on the exits out of a state limit who may be picked for the work there; the person is chosen when the record is moved. The workflow itself names no group.
- Follow-up work becomes its own record and the source closes; do not keep a record open waiting on it.
- A state that holds a gate needs at least two edges out. Every state of a type's own workflow is a value of the
  type's state field.
- The levers on work: `skill`, `risk`, `"signer": "person"` (agents never sign), `review_of`, `context` (all an agent reads), `due`, and
  `gates`: `{"gate": "a-person"}` (never an agent), `{"gate": "not-earlier", "wrote": true}` (separation of duties). Every other gate
  (named in a field, in a group, a field filled, everything under it finished) goes on the edge. `persons_only` and `not_by` are older words
  for the first two: don't write them.
- `trigger` says what event starts it and `one_open_per`; who may start it by hand (Start) and take each exit are lists in the overlay's `access`.
- Work an agent does that reads the web or text a stranger wrote is outside work (docs/customizing.md, "Internet access"):
  a step names what it may read with `"internet": ["search", "fetch", "mcp:<id>"]` (the overlay must also name the agent in
  `"internet"` `agents`, and the server allows it with `NOVA_ALLOW_INTERNET=1`), its answer is only a draft a person decides
  on, and no edge saves, sends or starts from it before then. The one exception is an automation that says `"unread": true`
  on an action the module lists in `UNREAD`: it sends the agent's words as they are, at most one for each outside step (on its one edge), and its
  `on_fail` goes to a state for a person only.

## 6. Skills, agents and pack.py

- A skill's output fields are asked in order: put the field the model writes from first.
- A skill whose work is in no trade's words says `"organization_rules": false`, so the organization's own rules for its
  agents (`agent_rules` in `"organization"`, about its trade) are not put in front of it.
- Every skill an agent may do needs a `STANDINS` entry: the suite runs on stand-ins
  (`NOVA_DEFAULT_MODEL=standin`, no model server), and without one the agent's work goes to a person. (Document control ships
  none: its two are the tests', `tests/builders/dms_standins.py`.)
- A module ships no members (an overlay brings its agents, and its people come from Tapas). A test's agent is made by its builder: a sponsor (an active person), the
  narrowest group (one a test overlay names, never the module), `"max_risk": "low"`, its skills, and no `model` (it is given the hub's default, a local Ollama model,
  `NOVA_DEFAULT_MODEL`).
  Agents change afterwards only through reviewed profile changes, never by code that edits them.
- Clock work is a `TICKS = {"<id>.<verb>": {"every": seconds, "run": fn(hub, now)}}` entry, run outside any
  transaction; a call to an outside service goes through `hub.outside(...)` and nothing else, with the NAMES of the
  environment variables that hold its tokens (never a token). `OUTSIDE = {"<provider id>": "whose text it gives"}` names
  the providers whose text strangers wrote, and `UNREAD = {"<action id>": {"params": [...], "words": "..."}}` the
  actions that may send an agent's words unread. Write both as literal dicts in pack.py (a table built in code is
  refused), and say in `words` plainly what goes out: owners are shown them before they sign (`module plan`, `module
  review`, the module's page) and at install and upgrade.
- Name actions `"<id>.<verb>"` (`dms.release-package`). An action raises `ValueError` with a sentence a person can act
  on; it writes through `hub.create_record` / `hub.update_record` as its actor, with `run_id`.
- A guard holds a hard rule on an answer, whoever gives it, and reads only. A move's rule that is code is a `CHECKS`
  entry (`"code": "<id>"` on a transition's `check`), and what a move writes as code a `WRITES` entry.
- Keep `pack.py` small. Most of a module is JSON a manager can read and change under change control. A changed
  `pack.py` runs only after review, and every step its guards cover waits until then.

## 7. Changing a module that is already installed

Raise `version`, add its line to the `remark`, rewrite `changes`. A type that still has records, or a workflow with work
under way, cannot be removed by an upgrade. What the new version does to records the old one left is an `UPGRADES`
entry in `pack.py`. Workflow versions already running keep running as they were. The changed definitions come into
force with the upgrade, but for what the organization changed itself: that is proposed, and a module that builds on this one cannot be
installed until a policy owner has approved or declined it.

## 8. Wire it in

- To show it in an example overlay: add it to `"requires"` in the example overlay that suits (`overlays/openteams/pack.json`: id and
  least version, a module's requirements before it), and to the list `test_a_custom_overlay_is_the_base_organization_with_its_own_modules_and_changes` in
  `tests/test_rules.py` asserts for it. An overlay names every module it runs in `requires` (`openteams` requires `dms` and `sbir`).
- `README.md`: a bullet under "## Modules" (what it keeps, who does what, what is signed, what it needs) and its id
  on the `modules/` line under "## Layout". A module with much to say gets a page of its own, `docs/<id>.md`,
  linked from that bullet (`docs/dms.md`). `docs/customizing.md` §5 names the shipped
  modules only in passing, so it needs nothing.
- If the core changed: the rule's row in `AGENTS.md` "Where the rules live", and a test in `tests/test_rules.py`
  that states it.

## 9. Tests

Write `tests/test_<id>.py`, using one of the `tests/test_dms_*.py` files as the pattern: a fixture that builds a snapshot hub
(`snapshot_hub(key, PACK, build, modules=[...])`, or `snapshot_onto(hub, key, build, modules=[...])` as in
`tests/test_module_workflows.py`; both are in `tests/conftest.py`), installing required modules first. Install it in an organization of no particular trade
(a neutral test organization in `tests/packs`, as `tests/test_projects.py` does) when it does not need one: that proves it assumes no
one trade. Cover:

- each workflow walked from start to every end, and a returned or rejected pass walked again;
- who may and may not view, create, edit, delete, move, start and sign, with a test overlay that names groups and lists them (the lists, `not_by`, agents never signing; `Hub.allowed` is the checker; see `tests/test_groups_access.py`);
- each check, guard and action's refusal, with its message;
- the module installing cleanly on an empty organization;
- a test that it names no organization (that its files name no organization).

Every shipped workflow, view and type is also checked by `tests/test_bpmn.py`, `tests/test_view_editor.py`, `tests/test_type_language.py` and the shipped-type tests in `tests/test_rules.py` (a
key of its own, and a workflow that fits its type: `test_every_shipped_type_fits_its_workflow_and_lists_only_values_a_record_can_be_in`),
with nothing to add.

## 10. Verify before calling it done

Use a branch of its own, in a worktree under `.claude/worktrees/<id>-module` with `.venv` symlinked to the main
checkout's. Never bind ports 8080, 9980 or 11434; Nova serves on 8200.

```sh
.venv/bin/python -m pytest -q tests/test_<id>.py               # while working: the unit tests, no server
NOVA_TEST_SLOTS=2 scripts/test-parallel.sh auto tests/test_<id>.py -k <words>   # a few tests in shards, sharing the machine
NOVA_TEST_SLOTS=1 scripts/test-parallel.sh                     # every unit test, every core
scripts/test-mongo.sh                                          # the test replica set on 127.0.0.1:27118, for what follows
.venv/bin/python -m pytest -q --integration tests/test_<id>.py # its integration tests too, if it has any
```

Then install it for real, with two policy owners, on a scratch database: `init --force` drops whatever
database `NOVA_DATABASE` and `NOVA_DATABASE_NAME` name, whatever `--state` says, so never run it
against a dev hub's database.

```sh
export NOVA_DATABASE='mongodb://127.0.0.1:27118/?replicaSet=rs0&directConnection=true'
export NOVA_DATABASE_NAME=<id>_check
S=$(mktemp -d)
.venv/bin/python -m nova.cli --state $S init --overlay openteams --owner "Check Owner" --force
# a module it requires that openteams lacks (openteams runs dms and sbir): plan,
# review and install that one first, the same way. A module openteams already names was installed by `init`:
# for a change to one of those, use `module plan`, `module review` and `module upgrade` (docs/customizing.md §8)
.venv/bin/python -m nova.cli --state $S module plan <id>
.venv/bin/python -m nova.cli --state $S module review --as check-owner <id>
.venv/bin/python -m nova.cli --state $S module install --as <a second policy owner, or check-owner alone with a reason> <id>
.venv/bin/python -m nova.cli --state $S agents run --once
.venv/bin/python -m nova.cli --state $S verify
# afterwards: drop the <id>_check database and remove $S
```

If the module has agent work, run it once against the local Ollama default (client use of 11434 only) and read what
it answered: stand-ins alone do not verify an agent path. Report what passed and what did not, with the output.

Commit, merge and push as `AGENTS.md` and the user's standing instructions say.
