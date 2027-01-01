# Overlays and modules: setting up an organization

Nova is built in layers. Each one is written on the ones before it:

```
core         nova/               record types Record and Page, workflows, the track, change control; knows no trade
modules      modules/<id>/       a domain or a capability, such as dms (documents)
connectors   connectors/<id>/    what comes from outside Nova (a mail server, a chat), attached by an overlay
base         base/               the base organization: settings, views and skills every organization starts from
overlay      <your repository>/  one client's organization: its name, people, agents, settings and its choice of modules
```

There are no packs. A kind of business is a **module** (the dms module, say), and an organization is an
**overlay** that requires the modules it runs. One hub runs one organization: one overlay on the base organization with the
modules it requires, and every lookup spans all of them. Load order is the required modules (each after the ones it
requires), then the base organization, then the overlay last.

[Customizing Nova](customizing.md) says which to write: an overlay for your own organization, a module for a capability
any organization could install. `overlays/openteams` is the example: a
software company, one file of JSON on document control and the `sbir` module. The overlays shipped
here are examples. A real overlay lives in its client's own repository.

## An overlay

```
pack.json          the organization: base, requires, settings, subjects, groups, schemes, members, access, calendar
types/*.json       its own record types (a kind of a module's type), or a module's type replaced by id
screens/*.json     what its forms show, for several record types to share, or a module's screen replaced by id
workflows/*.json   its own workflows, or a module's replaced by id (the organization changes them through change control)
skills/*.md        what its agents know how to do, or a module's skill replaced by id (Markdown, below; or .json)
blocks/*.json      its own blocks, or a module's replaced by id
views/*.json       its own lists, boards and dashboards, or a module's or the base's replaced by id
prompts/*.json     its own ready-made prompts, or a module's replaced by id (docs/customizing.md, section 5; or .md)
gates/*.json       its own gates: what has to hold before a record takes a way out of a state (workflows.md)
records/<Type>/*.json  records it starts with, or a module's replaced by id (docs/customizing.md, section 5)
scripts/*.py       its own code: actions, guards and checks, stored-data upgrades (below)
```

Only `pack.json` is needed. (The file keeps the name it always had; an overlay is the only thing it describes.) An overlay
has no `pack.py` and no `lib/`: its code is `scripts/`, and everything else it runs is a module's, reviewed with that
module. Set one up with `nova init --overlay <path or example name>`; an example is looked up in `overlays/`, or in the
directories of `$NOVA_OVERLAYS` (a path list), and a name found in more than one place is refused. A new organization starts empty: the overlay's definitions in force, no people and no records. The first owner is named
with `--owner "Name"`, or by `NOVA_TAPAS_OWNER` under Tapas (its first visit makes them the owner); everyone else comes
from Tapas and is admitted by a member admin. To show an organization with data in it, save it and load the seed
(README, "Showing Nova").

An overlay comes to Nova from outside: neither Nova nor its image is changed or rebuilt for one. On Kubernetes, put its folder,
or a seed that carries it, on a volume of your own (`hub.extraVolumes` and `hub.extraVolumeMounts` in `deploy/helm/nova`).

## Where an installed overlay lives

Installing keeps the overlay's files in the organization's database, and Nova runs that copy from then on. The folder is
only where the overlay came from: it may change, move or be deleted, and nothing of a change is used until it is reviewed
and upgraded to. `nova overlay status` says when the folder differs from what is in force, and so does `nova serve`
as it starts.

```sh
nova overlay review [<folder or name>] --as rana   # sign that you reviewed these files; they are kept, waiting
nova overlay upgrade --as dr-amara                  # another policy owner puts exactly those into force (the organization's
                                                    # owner may on their own review, with --alone "<reason>")
nova overlay export /somewhere/<folder name>        # the copy in force, written out; `nova init --overlay` installs it
nova upgrade                                        # everything that waits: the modules, the overlay and its connectors
nova upgrade --as dr-amara                          # all of it into force together, or none of it
```

A Nova that runs beside the command line takes up what this put into force at its next request, with no restart: the
definitions, the overlay's scripts and settings, and its connectors, as it does an approval or a module from there. What is being
answered at that moment goes on to its end with the version it began with. Scripts that do not run here (a library that is not
installed, say) are refused before anything is put into force.

An upgrade is one step: the overlay with its groups, and the connectors it attaches that are new or changed, come into force
together, or, when any of it is refused or fails, none of it does and everything is as it was. A connector that needs a module
which is not installed is no part of it: the command says so, and the next `nova overlay upgrade` puts it in once the module is
there. Installing, upgrading or removing a module is one step in the same way.

### When an upgrade changes many records

What an upgrade does to the records there is part of that step. Up to about 300 of them are changed while people work: what
anyone sends or opens meanwhile waits for it, 14 seconds on a busy test server for an organization of 85 records whose modules and
overlay were all upgraded together. More than that, or what is not done after 45 seconds, is done with **everyone locked out**.
Such an upgrade is refused at first, with nothing changed, and says about how many records it changes. It is started again, when that
suits, with `--lock-out` (the refusal gives the whole command, as it is to be typed), or with "Lock everyone out and start" on the
module's page:

```sh
nova module upgrade pumps --as kai               # It changes about 2,300 records (Pumps), more than are changed while people work ...
nova module upgrade pumps --as kai --lock-out
```

- **Meanwhile** nobody can use Nova, whoever started it included. A page says "Nova is being upgraded, since 14:02" and opens again
  by itself; the API and the MCP servers answer 503 with the same words; the clock, jobs and agents wait; other commands on the same
  database say so and end, and `nova serve` waits before it starts. What a person sends from a form left open is not saved, and the
  page says that too.
- **It is whole or not at all.** It is made on a copy of the database, which then takes the database's place, all at once as far as
  anyone can see. When it fails, the copy is thrown away: everything is as it was, and the reason is on the track
  (`organization.upgrade_failed`) and on the modules page.
- **When Nova is stopped in the middle**, or the machine is, the next start (or any other Nova on that database, at its next request)
  finds what was under way and ends it before anyone is served: thrown away, or, where the copy was already taking the database's
  place, finished. A Nova on another machine looks three minutes after the last sign of life. There is nothing to clean up by hand.
- **Room:** the database's disk needs twice the size of the database free, without its files, which are not copied. With less, the
  upgrade is refused before anyone is locked out.

Without a folder, `review` reads the folder the overlay came from when it differs from the copy in force, else the copy in
force itself (Nova's base organization, which the signed digest also covers, may have changed under it). An export holds
the files **as they were reviewed**: what the organization changed in the web since (types, workflows, views) is not in
them. The export folder has the overlay's folder name, which is its id and the prefix of its scripts' ids.

Every file in the folder is kept (but `__pycache__` and compiled Python), at most 8 MB, and it travels in backups, seeds
and the Settings export: put nothing in an overlay's folder that must not travel. So **a hidden file or folder** (a name
starting with a dot, at any depth: `.env`, `.git`, `.secrets/`) **is refused**, as a link is; only `.gitignore`,
`.gitattributes`, `.gitkeep` and the `.nova-converted.json` that `nova overlay convert` leaves at the top are kept. An
overlay in a repository of its own therefore lives in a folder of that repository, not at its root (where `.git` is). A
database set up before this whose folder holds one keeps no copy and goes on reading the folder, and says why; taking the
file out is a change to the overlay, reviewed and upgraded to as any other.

A seed carries the copy, and loading one runs it (`--overlay` names another to run in its place). A seed whose overlay
has any `.py` in it is loaded only when pinned: `--sha256` or `NOVA_SEED_SHA256`, with the value `nova seed check` prints
(the README, "Seeds").

A database set up before this keeps its copy the next time Nova opens it, when the folder is there and is what was put into
force; until then it reads the folder, so keep it in place for that one start.

A workflow in force may name an action, a data provider or a start guard that nothing gives any more: a module's new version
dropped it, or an overlay's code did, after the workflow was approved. Nova starts, everything else runs, and it says which
workflow, step and name, wherever a command opens the hub (`nova serve`), in `nova overlay status` and to policy owners on
the Modules page. That step or start fails when it is reached until a version of the workflow without the name is approved.
(What belongs to a module, connector or overlay code already said not to be running is left to that warning.) A record
type's `check` or `writes` code is not looked at here: a move that names code that is not there refuses.

## Definitions are JSON, with remarks and no comments

A definition's text (every definition file of a module, an overlay, the base organization and a connector: `pack.json`,
`module.json`, `connector.json`, `base/base.json`, types, screens, workflows, views, skills, blocks, and a module's `extends/`
additions) is JSON, in one fixed layout written by one writer (`remarks.dumps`, in `nova/remarks.py`): two-space indent,
keys in the order they were authored, a list of plain values on one line when it fits, and a trailing newline. JSON has no
comments, and a TOML `#` comment is still refused when it is loaded, proposed or edited (the message names the file and
line). A comment could change what Nova does (an upgrade compared the raw text, so a comment alone looked like a change to
approve; an agent read the text and was steered by it). To explain a definition, give it a `remark`:

```json
{
  "field": [
    {
      "remark": "Set by the intake workflow; people never type it.",
      "name": "channel",
      "type": "string"
    }
  ]
}
```

File names are the id and `.json`: `pack.json` (an overlay), `module.json`, `connector.json`, `base/base.json`,
`types/<Id>.json`, `screens/<id>.json`, `workflows/<id>.json`, `skills/<id>.json`, `blocks/<id>.json`, `views/<id>.json`, `prompts/<id>.json`, `gates/<id>.json` and
`extends/{types,views,workflows}/<id>.json`. A skill and a ready-made prompt, which are mostly a text, may be Markdown instead:
`skills/<id>.md` and `prompts/<id>.md` ([A skill is a Markdown file](#a-skill-is-a-markdown-file)). A record one brings is `records/<Type>/<id>.json`, and rows added to one
`extends/records/<Type>/<id>.json`. The core's base types are `nova/base/*.json`, its own gates `nova/base/gates/*.json`.

**What TOML's tables become.** The data is exactly what the TOML said; only the notation changes.

| TOML | JSON |
|---|---|
| `[organization]` | the key `"organization": {...}` |
| `[[subjects]]`, `[[field]]`, `[[state]]`, `[[edge]]` | a key holding a list of objects: `"subjects": [{...}, {...}]` |
| `[[state.work]]`, `[[edge.do]]` | a `"work"` list in the state object, a `"do"` list in the edge object |
| `[lifecycle]` with `[[lifecycle.transition]]` | `"lifecycle": {"transition": [...]}` |
| `[access.workflows.dms-package]` | `"access": {"workflows": {"dms-package": {...}}}` |
| an inline table `{ x = 1 }`, a dotted key `a.b = 1` | an object, a nested object |

The examples in this page are JSON, and a fragment (a `"state"` list without the rest of its workflow) is shown as the
keys it would add. Where an explanation belongs to the definition, the example carries it as a `remark`; where it is
only for the reader, it is in the prose below the example.

**`remark`.** A string on any object: a type, a field, a state, an edge, a widget, a manifest, `"organization"`. It is read
and dropped where the text is parsed, so no check, page, agent or compiled definition ever sees it, and the keys `note`,
`comment` and `description`, which mean something to the definition that has them, are not `remark`. A remark of more
than one line is written as a list of lines (see the next paragraph).

**Prose as lines.** Long text may be written as a list of lines, which is read joined with a newline. Only these keys are
read that way: `remark`, `instructions`, `prompt`, `code`, `summary`, `changes`, `body`, `help`, `notes` and `description`.
The writer emits any of them that has more than one line as a list of lines, so a diff of a skill's instructions is a diff
of lines. No other key is read that way, so a real list of text (a field's `choices`) is never taken for prose.

**Two more keys mean nothing where a text is read.** `"added_by"` (below) and a top-level `"$schema"`, an editor's pointer
to the JSON Schema in `docs/schema/`.

**A change of remarks, layout or format alone needs no approval.** It says the same thing, so an upgrade that brings one
puts it in force (a `<kind>.remarked` event on the track, `type.remarked` for a type). The same holds for an edit by a
policy owner through the web editor, the type builder or the workflow editor: it is recorded at once as a
`.remarked` version, with no second owner, unless a proposal is already waiting on that definition. Any real change is a
proposal as ever. The editors, the type builder, the view canvas, BPMN import work on the
parsed data and keep every remark.

**What a module adds to another's definition is marked.** A module's `extends/<kind>/<id>.json` adds to a type, view or
workflow another part owns. The hub puts the addition into that definition's data with each added table marked
`"added_by": "<module id>"`, a key dropped where text is read, like a remark. The organization's own text is what has no
mark, so the owner of a definition can see what is theirs and what a module put in. A type's `links` addition is added as
`link` items, and its `also` is filed under the module's id (`also.<module>`). (Before this release the hub marked
additions with two `#` lines in the stored text; definitions stored before still read.)

**Reviews are over the meaning.** The review digest of a module, an overlay or a connector ("I have reviewed it", the gate
before a second policy owner installs or upgrades) is taken over what the definitions say (the parsed data without
remarks, in canonical JSON, so a `types/Note.toml` and a `types/Note.json` are the same, and so are a `skills/brief.json` and a
`skills/brief.md`) and over the bytes of any other
file (code, scripts). A change of remarks, layout or format alone needs no new review, and a real change still needs a
review by another policy owner (the organization's owner may put into force what they reviewed themselves, alone, with a
reason). Sign-offs and installs recorded before, under a hash of all file bytes, are still
honoured: for files unchanged since, and for files converted with the same meaning (the hub notes the older digest and
what it covered, as `module.meaning_noted` and the like; Nova ships those for its own modules).

**Converting offline keeps the reviews.** An overlay or module a client converts with `nova overlay convert` before a hub
running this release has seen its old files needs no new review, as long as `.nova-converted.json` stays beside it. The
command writes that file into each unit it converts: the TOML the definitions were, byte for byte, and the digest the unit
had. It is left out of every digest. When the hub next starts it rebuilds the old digest from those bytes and the files that
were never converted (so a file cannot name a digest it does not hash to), checks that each JSON file says what its TOML
said, and, only then, notes in the track that the old digest covered what the files say now (`<kind>.meaning_noted`). A
review or install recorded under the old digest then counts. The file is safe to delete once the hub has noted it, and
it is not read for a unit whose files changed in meaning since: that is a change, and is reviewed as one. The command
prints the digest each unit had and has.

**Converting TOML.** `nova overlay convert <dir>` turns an overlay, a module, a connector, or a directory of them
(`modules/`) from TOML to JSON. Comments become remarks (`nova/convert.py` has the rules), and each TOML file becomes the
same-named `.json`. The meaning is checked unchanged and re-read from the written file, and the TOML is deleted only when
every file is written and checked. It needs no organization. `--dry-run` checks and reports and writes nothing,
`--report` lists the commented-out keys and what could not be placed, and `--flat` is for a directory that itself holds
definitions (the core's base types). TOML is still read for one more release: a `.toml` definition loads with a
deprecation notice (its comments are still refused) and is shown to editors as JSON. If a definition exists in two formats
(`x.json` and `x.toml`, or `x.md` and `x.json`), the load is refused with a message. `[practice]` written in an old overlay still reads as `organization`, in
both formats.

**The JSON Schemas.** `nova schema export [--out docs/schema]` writes a JSON Schema of each kind of definition (type,
workflow, view, skill, block, prompt, gate, action (one written in Nova), pack for an overlay, module, connector, base) into `docs/schema/*.json`, with `remark`
allowed everywhere. Point an editor at one from the top of a definition: `"$schema": "../../docs/schema/type.json"`, with the
path relative to the file.

What an overlay says:

- **`"base": "base"`**: the base organization it stands on. The base brings no types; it adapts to whatever the modules
  bring, with a list view, a tree, a record screen and an "owned records" tab for every type, written against `Record`
  and `Page`, so a new type works before anyone writes a screen for it.
- **`"requires": [...]`**: the modules it runs, each by id and least version (`"dms>=24"`). They install
  first, in dependency order, and are not removed while the organization runs. An overlay does not carry a module's content
  itself; it requires the module.
- **Settings and people**: `organization`, `subjects` (one or more, or none), groups, schemes, members and agents, the lists of groups in `access`, the calendar.
- **Settings of its own** (core 1.31; a policy owner can also [make a page of them in the browser](customizing.md#settings-pages-made-in-the-browser)): `settings` is a list of groups, each a table the overlay keeps in `organization`
  (`organization.sbir`) with a `key`, a `label`, a `description` and its `fields`: each a `name`, a `label`, a `kind` (`text`,
  `long` (several lines), `number` with `min` and `max`, `amount`, `date`, `group`, `yes_no`, `words` (typed, or ticked from its `choices`), `person`, `url` (an https address, checked when it is proposed) or
  `choice` with its `choices`), a `help` and `required`; `"secret": true` marks a field that holds a key, a password or a token, which
  [no action is given](customizing.md#the-organizations-settings) (the page still shows it). Settings
  shows the group on a page of its own and proposes a change to its fields, which a second policy owner approves
  (`Hub.propose_setting`); a key of the table that no field names stays as the overlay writes it, and what was approved stays on
  top of the overlay's table (`organization_local`). A group may say `"people_only": true`: an agent or a service is refused it; or `"agents_only": true`: a person is refused it (the people page does not offer it to one). Late work of such a group is still taken over by a person of the group its step passes it up to (`escalate_to`). Both together is a problem in the pack.
- **Words for a module**: `types.<TypeId>` (below).
- **Handing over to a module**: `hand_over` names definitions of the overlay's own that a module brings now
  ("Handing definitions over to a module" below).
- **Leaving out of a module**: `leave_out` names workflows (and the types and views that exist only for them) of the modules it
  uses that this organization never installs (below).
- **Connectors**: `"connectors": ["mailbox"]`, or `"connectors": {"mailbox": {...}}` with the connector's settings (below).
- **Replacements by id**: a type, workflow, skill, block or view the overlay defines with the id of one a module or the
  base has, replaces it for this organization. The module's later upgrades then leave it alone and `nova overlay status`
  says it is overridden.

## pack.json

```json
{
  "base": "base",
  "requires": ["dms>=15"],
  "organization": {
    "id": "lighthouse",
    "kind": "design",
    "name": "Lighthouse Design",
    "jurisdiction": "Nova Scotia, Canada",
    "data_residency": "Canada",
    "escalation_role": "director"
  },
  "subjects": [
    {
      "remark": "Who or what the work is about; one object each, the first is the main one. The register form is the type's own create form (types/Client.json).",
      "type": "Client",
      "label": "Client",
      "plural": "Clients",
      "path": "clients",
      "icon": "people",
      "registered_event": "client.signed-up",
      "register_label": "Start onboarding",
      "search_hint": "name or client number"
    }
  ],
  "groups": [
    {
      "id": "director",
      "name": "Directors",
      "description": "Own the firm's procedures and approve changes to them."
    },
    {
      "id": "analyst",
      "name": "Brief analysts"
    },
    {
      "id": "author",
      "name": "Document authors"
    },
    {
      "id": "controller",
      "name": "Document controllers",
      "people_only": true
    }
  ],
  "schemes": [
    {
      "remark": "A scheme is a name for one set of lists. A type names its scheme (types/Brief.json: \"scheme\": \"briefs\"); dms declares documents.",
      "id": "briefs",
      "name": "Client briefs",
      "restricted": true
    }
  ],
  "members": [
    {
      "id": "lee",
      "name": "Lee Marsh",
      "groups": ["director", "controller", "agent-sponsor"],
      "owner": true
    },
    {
      "id": "brief-agent",
      "kind": "agent",
      "name": "Brief agent",
      "sponsor": "lee",
      "groups": ["analyst"],
      "profile": {
        "model": "litellm/firm-local",
        "max_risk": "medium",
        "skills": ["client-brief"]
      }
    },
    {
      "id": "sam",
      "name": "Sam Okafor",
      "groups": ["analyst", "author"]
    }
  ],
  "access": {
    "schemes": {
      "briefs": {
        "view": ["analyst", "director"],
        "create": ["analyst"],
        "edit": ["analyst"],
        "delete": ["director"],
        "move": ["analyst", "director"],
        "limit": ["analyst"]
      },
      "documents": {
        "view": ["everyone"],
        "create": ["author", "controller"],
        "edit": ["author", "controller"],
        "delete": ["controller"],
        "move": ["author", "controller"]
      }
    },
    "workflows": {
      "dms-package": {
        "start": ["author"],
        "exits": {
          "approve": ["controller"],
          "return": ["controller"]
        }
      }
    },
    "organization": {
      "policy_owner": ["director"],
      "member_admin": ["director"],
      "break_glass": []
    }
  }
}
```

What the lines say:

- `requires` gives least versions; `"dms"` alone means any.
- `"connectors": ["mailbox"]` (not in this one) attaches a connector.
- `escalation_role` is the group that gets items no one else can take. It is not the people who already hold the work: escalating to them would reach no one new.
- A subject's `type` is the record type, the overlay's own (`types/Client.json` here) or a module's; a run's `record` points at one. `path` is its web
  pages: `/clients`, `/clients/<id>`, and its parts under it. `icon` is its mark: `people`, `records`,
  `list`, `board`, `team` or `module`. `registered_event` is emitted when someone registers one (a workflow can listen
  for it), `""` for none; `register_label` is the box on the register form that emits it; `search_hint` is what its
  list says it can be found by.
- An organization whose work is about more than one kind of thing adds an object to `subjects` for each (`{"type":
  "Matter", "path": "matters"}`). Each has its own list, register form and file page, and is under **Records** in Setup, in the left panel.
  The top bar searches the first. A path may not be an address the hub serves itself (records, team, settings and so on).
- `subjects` is one or more, or none: an organization whose work is not about one kind of person or thing (a document library, a company
  that tracks its proposals) leaves it out. It then has no subject pages, no `/<path>` and no "Register" form; its record types
  are reached through the left panel (in the space that holds them, or under **Records** in Setup), `shortcuts` (what **Start work** offers first: `"shortcuts": ["Agency"]`), `/records` and the
  top bar's search, which goes to `/records` and opens a key or lists the records that match. A portal signs in the people the
  work is about, so an organization with no subjects cannot have one yet. A hub that pinned a subject and is upgraded to files
  that name none is shown the change like any other: until it is reviewed and upgraded to, the subject it was put into force
  with stays.
- A scheme's `"restricted": false` is only for data anyone may see (opening hours). Putting an agent or a service in a
  group that may view a restricted scheme waits for a second policy owner.
- A member that is an agent needs a `sponsor`: an active person in Agent sponsors (`agent-sponsor`), the group Nova makes itself in every organization. A person the overlay names as one has it among their `groups`; whoever is the `owner` is in it from the start. An overlay that names no people says `"sponsor": "first-owner"`: the agent is made when the organization's first owner is (the first visit by `NOVA_TAPAS_OWNER` under Tapas, or `nova init --owner "Name"` without it), with that person as its sponsor. The first owner also holds the organization's `owner` relation and its key (`docs/tapas.md`, "The organization's key"), and is in every group a person may be in: nobody changes their own groups, and nobody else is there yet to put them in one. An overlay names no people of its own: they come from Tapas, each admitted into groups by a member admin.
- Who may do what is in `groups`, `schemes`, `members[].groups` and `access`, and nowhere else. The next section says how.

A key the overlay says replaces the base's whole (`groups`, `members`...), except `organization`, which is said a key at a
time, and `types.X`, which is said a type at a time. `leave_out` is said a list at a time, and what
the organization changes of it in the browser is kept apart from it ("Not used here", below).

A module or overlay names an event it declares (an `events` list of objects with an `id`, a `label` and the `fields` it carries). The
track names the event by that label, so a module's or a connector's own events (`mailbox.fetched`: "Mail fetched") read
in plain words and not as their key; an event with no label is named from its key.

An agent that names no `model` is given Nova's default when it is installed: `NOVA_DEFAULT_MODEL`, else
`ollama/qwen3.5:4b`, a local model through Ollama (`OLLAMA_URL`). It is written into the agent's profile, so a
later change of the default moves no agent. `"model": "standin"` answers from the `STANDINS` of the module or overlay
that brings the skill, with no model. `vision_model` names the model a picture is shown to, and `reading_model` the one
a picture is read with first ([workflows.md](workflows.md#context-what-work-reads)).

### Groups, schemes and access

Who may do what is written as **lists of groups**, and nowhere else. The example above holds all of it.

- **Groups.** The overlay names its groups (`groups`: an `id`, a `name`, a `description`) and says who is in each
  (`members[].groups`). A group may say `"people_only": true`: an agent or a service is refused it; or `"agents_only": true`: a person is refused it (never both: nobody could hold it). `everyone` is every person
  in the organization (never an agent); it is named in a list, never defined, and it may not be given any of the
  organization's own powers. A module names no groups, because groups are the organization's own choice. Nova's group
  record (`Group`) shows a group's members and its history, and people join a group on the people page. A reader finds the
  groups' records, and those of the people, in [Setup](spaces.md#setup-the-space-that-holds-how-the-organization-works).
  A group can also be made in the browser (core 1.148): **New group**, in Setup, on Groups and on Who may do what, By group, and on the Team
  page, asks for its name, what it is for, its people, and who can be in it: people and agents, only people, or only agents (and services). One policy owner proposes it and another approves it (or the
  organization's owner alone, with a reason, marked on the track). It may do nothing until a list names it. No upgrade of the
  overlay changes it or takes it away, and an export of the organization carries it. Someone who approves changes is put in it on
  their own page, once it is made: nobody proposes or approves a group they are put in themselves.
- **People.** Nova also keeps one record for each person, agent and service, with the member's id: a `Person`, an `Agent` or a `Service` (core
  1.247). All three are under the type `Member`, which no record is made of itself. A field, a path, a gate, a view, a query or a workflow
  that names `Member` means every one of them, and one that names `Agent` the agents alone; a field that refers to a `Member` offers the people, and
  the agents where it names `Agent` too. A person's has a manager, an agent's and a service's an owner, and an agent's the model and the highest risk its
  profile in force says. A reference may be written `Member/<id>` and is kept by the record's own type. The
  overlay never lists them and never writes one: Nova makes each with its account and changes it in the same step. The account
  stays the truth for signing in, groups, access and switching off, so the record's name, email, kind, whether it is switched on,
  and an agent's owner, model and highest risk are changed there and nowhere else. The job title, phone and manager are changed on the record by whoever
  manages members; a field that says `"self_change": true` (the phone) also by the person it is about, who never changes who their
  own manager is. No page, import, tool, workflow or own action makes, converts or deletes one, and none but a person changes one.
  Everyone views them; Nova's agents do not, unless a group of theirs is on the View list of the scheme `access-members`. An
  organization, or a module, that has a type called `Member` for something else keeps it, and no such records are kept. One that has a type
  called `Person`, `Agent` or `Service` (in force, retired, proposed, or by its label) when Nova makes its own keeps that too, and Nova's goes by `MemberPerson`,
  `MemberAgent` or `MemberService`, called "Person here" and so on. After that the ids Nova uses are taken: a new type by one is refused, and told so.
  An organization from before, whose records were all of the type `Member`, has each made one of its kind at its next start, with its id, key, history,
  comments and place in every list; the old address and `Member/<id>` still lead to it.
- **An organization's own fields of a person** (an office, a start date) are added in the form of the type `Member`, under Nova's
  own, which it cannot change; those of the people alone, or of the agents, in that of `Person` or `Agent`. None is `required` (Nova makes the record as someone signs in, knowing a name and an email) and none
  is a file. Whoever manages members changes them; with `"self_change": true` the person changes theirs too, but never a field that
  names a member. Who else sees one is said in a permission specification, on the type's line ([spaces.md](spaces.md)): for the others it is
  on no page, in no list, search or export, and in no tool. A field that had a `scheme` of its own before is read as said under
  *Schemes* below; no type is proposed or module installed with a new one. Each reader is asked only for the fields they may change, on the page, in a
  list and in the chat (the tool `update_member`). People, agents and services each have a list.
- **Schemes.** A scheme is a name for one set of lists, each a list of group ids: **View, Create, Edit, Delete, Move** and **Limit**.
  Move is moving a record between its states. Delete is moving it into a state that is gone (no record is ever erased). View
  is also allowed to anyone who may create, edit, delete or move. Limit is saying of one record which people and groups may see or change
  it (see *Who may see or change one record* in `docs/customizing.md`): it lets nobody read or change anything, and only a person who may also
  edit the record can use it. It is left out unless somebody is to limit records (core 1.233). A space has no such list: whoever may edit one may limit it. Create alone says who makes a record, by a form, an import, the
  API or a tool, with everything given as it is made (its files, links, rows and owner): Edit lets nobody make one, and Create lets nobody
  change one (core 1.225). A scheme is declared as `{"id", "name", "description",
  "restricted"?}`, by a module or by the overlay, and its lists are in the overlay's `access.schemes.<id>`. A record type's `scheme`
  (`"scheme": "documents"` in its file) is the class its records go by in a step's reading and in restrictions, and a kind of it has
  its parent's unless it names its own; who may do what with them is said in a permission specification (a type that is new gets its
  line in Standard from what is suggested for that class). Who reads
  or changes one field apart from its record is said in a permission specification, on its type's line. A value a record still holds under a field
  its type no longer has (an edit took it out, or it left with a connector or a module) is read by nobody who couldn't read it
  while the field was there: the line on the field still counts in the record's space, as does a scheme the field's newest
  version named. Whoever approves the edit is told, and so is whoever writes or approves a specification that takes that line
  out while records hold values under it. A field whose text
  still names a scheme of its own is read by that scheme's View and Edit lists until Nova moves it there: when it opens, each
  specification with a line for the type is given the same groups, where nobody may then see or change more or less, some
  specification has such a line, the scheme holds no records of a type, and only groups are on its lists; the fields of one
  scheme move together, and go on being of its class. A specification that
  is still being written is given the groups too. Whoever writes or approves a specification is told where it leaves to more
  groups a field that Standard, or its version in force, limits. Standard's page says which fields stay, and why. A step's
  `context` of `record:<scheme>` and a restriction's classes name schemes the same way. No type is proposed, and no module installed,
  that gives a field a list of its own it does not have already. A module declares the schemes its types need and
  leaves their lists to the overlay.
- **Standard holds what the lists say of record types** (core 1.286). When the organization begins, Nova writes the permission specification
  Standard ([spaces.md](spaces.md)) with a line for each scheme's lists and the types that name it, and from then on the lines have lists of
  their own, which policy owners change on its page. `access.schemes` still counts: a type that is new gets a line with its scheme's groups;
  an upgrade that changes a scheme's lists changes the lines made from it that the organization has not changed, and says which it left; and
  a field with a scheme of its own goes by the scheme's lists. Changing a type's `scheme` changes no access to its records.
- **Workflows.** A workflow's **Start** list says who may start it by hand, and each **exit** (an edge out of a state) may have
  a list of its own: `access.workflows.<workflow id>.start` and `.exits.<edge id>`. An exit with no list of its own uses the
  Move list of the type the workflow is about. The lists are kept in the overlay's `access`, not on the edge, so an overlay can
  set them for a module's workflow it cannot change.
- **The organization.** `access.organization` holds three lists: `policy_owner` (who approves a change to how the
  organization works, a second one for each), `member_admin` (who changes who is in which group) and `break_glass` (who
  may open what a restriction keeps from them, giving a reason, on the track). The owner member always holds the first two. `everyone` may
  not be named here.
- **Who can be picked for a task.** The people (and, where the work allows, agents) in the groups that may take the exits
  out of the task's state. The pick list, the inbox and the refusal ("it needs the Document controllers") all read
  those lists, so they never disagree.
- **Extra limits stay.** A record's own rules still apply on top of the groups: its keeper and earlier authors (`edit_by`),
  `not_by` (whoever wrote a revision cannot approve it), `only_by`, `change_by`, the groups a signature names, the privacy of a
  space, restrictions and break glass, and the rules for agents (an agent that reads words from outside writes
  drafts only; a `people_only` group is never an agent's, and an `agents_only` group is never a person's). A list can give an action to a group; these can take it away from
  one person. Wherever one of them says `roles` (`only_by`, `change_by`, `edit_by`, `change_kind_by`, a signature, a view,
  a scope's `override` and `roles`), it names groups, by the group's id.
- **Changing it.** A change to Standard, to the lists of a scheme that fields are kept in, to a workflow's lists or the organization's lists is proposed and approved
  by a second policy owner (or the organization's owner alone, with a reason, marked on the track), as every change to how the organization works is. A change to who is in a group is made by a
  member admin; putting someone into a group on the policy owner or member admin list still waits for a second
  policy owner, and so does putting an agent or a service into a group on a restricted scheme's lists. Standard's page, workflows' Access tabs and the groups propose these; they do not
  change them on the spot.
- **Reading it.** Each type's page lists, under Where it is used, the permission specifications that name it, each workflow's page has an Access tab (Start and each
  exit), the people page shows each person's groups, and `/settings/access` shows who may do what, by person and by group.
- **Warnings.** An action nobody may take (a Delete list that names no group, a workflow nobody may start, an exit nobody
  may take) is warned about in plain words (`warning: access: ...` when Nova starts, and with a workflow's change when it is proposed), and so is a Limit
  list for spaces, which says nothing. An empty Limit list is not: that is how it starts. The organization still runs.
  An organization that was in use before core 1.225 is told once, at its first start on it, which types have a group on Edit and not on Create:
  the track says it, and so does a notice to each policy owner. No list is changed.
  A group or a scheme that `access` names and nothing defines is refused, with the nearest id offered.

(`Hub.allowed(member, action, target)` in `nova/hub.py` is the one checker: `("type", rtype)` for view, create, edit, delete and
move, `("workflow", id)` for start, `("exit", workflow, edge)` and `("org",)` for the organization's powers. `may_read`,
`may_write`, `may_create` and `require_writer` ask it. About a record that is there, ask `Hub.may(member, action, record)`
instead: the record's own lists, and whether it is in their reach; asked of a type, these say only that there is somewhere they may.)

**An older overlay.** One that still says `roles`, `data_classes`, `grants`, `role_words`, `members[].roles`, a type's or a
field's `data_class`, a workflow's `trigger.starters` or a work's `role` is refused where it is read, with a message that names
the key to say instead: `groups`, `schemes` (and the lists in `access.schemes`), `access`, `members[].groups`, `scheme`, the
Start list (`access.workflows.<id>.start`) and the exit lists (`access.workflows.<id>.exits.<edge>`; an exit with no list uses
the Move list of the workflow's type). A role is a group of the same id and a data class a scheme of the same id, so what
people hold and what records say stays valid; write the lists again from the old grants (a role that read a class goes in
its View list, one that wrote it in its Create, Edit, Move and Delete lists, and a role that was a policy owner, member admin
or break glass in the organization's lists).

### Modules an overlay requires

Each module comes as it would from `nova module install`, including what it adds to types, views and workflows another
unit owns (its `extends/types`, `extends/views` and `extends/workflows`, additions only: a field, a widget, a state, an
edge, each marked `"added_by"` with the module's id): they are put in once every unit's own definitions are in, each module after the ones it `requires`.
`nova module plan <module>` on a new organization therefore shows nothing to change. Because the additions come after every
definition, a module's own types, workflows and views cannot use a field or widget that another module installed with it
adds; install such a module afterwards with `nova module install`.

A module may itself `requires` other modules (`"requires": ["dms>=15"]`), and its types may extend only the core's, its
own, and those of the modules it requires. A group, scheme or code id a module brings that already exists refuses the module, and
the organization stays unchanged.

**Where an installed module lives.** Installing or upgrading a module keeps its files in the organization's database, as the
overlay's are, and Nova runs that copy from then on: exactly the files that were reviewed. An update of Nova that comes with
another version of the module, or without it, changes nothing by itself. **The version in force goes on running; the newer
one waits** until a policy owner reviews it and another upgrades to it. The Modules page, `nova module list`,
`nova module plan <id>`, `nova overlay status`, the log as Nova starts and `nova selfcheck` say which version runs and which
waits. Other files under the same version number wait the same way. An older version than the one in force is not offered
(the page says which one came with Nova), unless the one in force does not run.

The copy in force and the one before it are kept, and travel in backups and exports; those of a module that was removed are
dropped, for its records are read without them. A module file that was added and waits (below) is kept too, until it is put in
force or dropped. What holds for an overlay's folder holds for a module's: a hidden file or a
link refuses it, and 8 MB is the most. Nova compares the copy with what the signed track says was put into force each time it
starts, and never runs any other. A database set up before this keeps its copies the next time Nova opens it, when the files
that come with that Nova are the ones in force; **so open it once with the Nova it runs on before you update that Nova's
modules**. A module whose files changed before then does not run until it is reviewed and upgraded.

A **seed** carries the copies too, and an organization loaded from one goes on running them, whichever version that Nova
comes with, or none. A copy is let in when the seed is pinned by its sha256 (`nova seed load --sha256`,
`NOVA_SEED_SHA256`), when a publisher that Nova trusts signed exactly these files ("Ship a module on its own" in
[customizing.md](customizing.md)), or when they are the files that come with that Nova. Of an unpinned seed any other copy
is dropped, the version before the one in force and a package that waits among them. `nova seed check` says for each
module what would run and why; [tapas.md](tapas.md), "Starting from a seed", has what happens without the copy. A copy
that a seed carries runs only if it is what the seed's own track says was put into force, pinned or not.

**Add a module from a file.** A module can also come as one signed file, `<id>-<version>.nova-module`, from a publisher this Nova
trusts (customizing.md, "Ship a module on its own", says how one is made, and whom Nova trusts). It takes no new Nova and no
restart:

1. A policy owner adds the file: **Add a module** at the foot of the Modules page, or
   `nova module add sbir-13.nova-module --as <policy owner>`. Nova checks it and keeps it. Nothing of it runs yet.
2. One policy owner reads the module's page and reviews it ("I have reviewed it", or `nova module review sbir --as <them>`). The
   page says who signed the file, who added it and when, its sha256, what the version changes, and warns when another publisher
   made it than the version in force.
3. Another policy owner puts it in force ("Install" or "Upgrade", or `nova module install sbir --as <them>`, `nova module upgrade sbir
   --as <them>`), as any version. The organization's owner may do both alone, with a reason.

Until step 3 the file can be taken back: **Drop it** on the module's page, or `nova module drop sbir --as <policy owner>`. While a file
waits it comes before the version that came with Nova, which is offered again once the file is dropped or in force. Adding
another file of the same module replaces the one that waits, and it needs its own review. Files are added and dropped by a person
signed in, never by an agent or with a token.

**To go back** to the version you had, add its file and put it in force the same way: the page says that it is older than the one
in force. What an upgrade already changed in your records is not undone by that, so take a backup before an upgrade you may want
to leave.

Nova refuses, and changes nothing for: a file that is not signed by a trusted publisher, or was damaged or changed; one over 10 MB;
one for a newer Nova, or whose libraries this Nova does not have; the very files that are in force or wait already; other files under
the version number that is in force; and a module that goes by the id of a connector or of the overlay. If the copy kept of the
version in force was lost, adding its own file puts it back, and the module runs again at once. A file that waits is checked
again until it is put in force: when whoever runs Nova stops trusting its publisher's key, it is no longer offered, and the page
says so.

**Before you install it, say who does its work.** A module's workflows are refused while no group may take their steps, and those
lists are the organization's (`access` in its overlay). So for a module that needs groups of yours:

1. Add the module's file.
2. Review and upgrade to an overlay that has the groups the module names and the `access` lists for its schemes and workflows, and does
   not name the module yet. While the file waits, Nova takes lists for its schemes; without it they are refused as unknown.
3. Review and install the module.
4. If the overlay is to name the module (`requires`, its table of settings), upgrade to a version of it that does. An overlay that
   names a module you do not have is refused until that module is installed.

An organization whose overlay already has those lists goes straight from step 1 to step 3.

The Nova project's own module files are on Nova's [releases page](https://github.com/openteams-ai/nova/releases), one release for each
version of a module, with the file's sha256.

**A module that stops running.** An installed module's definitions stay in force when the server cannot run its code: no copy
of it is left that is what was reviewed (the one kept is gone or damaged, and the files that come with Nova are others), the copy
does not load on this Nova, it needs a library this Nova does not have, or it was written for a core older than this one still
runs. Its records still open, but its work and actions have stopped. Nova says so where people look: the home page, the module's page
(with what to do: review and upgrade to the version that waits, add its file again, restart Nova after fixing the files, or ask
whoever runs Nova for an image with the library), the list of modules
("installed, not running"), and the record pages of that module's kinds, with a link to put it right for a policy owner.

**Removing a module** takes two policy owners (or the organization's owner alone, with a reason), as every retirement does: one asks (`nova module remove`, or "Ask to remove
the module" on its page, with a reason), another approves it. It is refused while another module or the organization
requires it, or work of its is under way (the refusal names the work). Removing it retires its workflows, views and
types, takes out what it added to other definitions and takes back the access its schemes gave; its records stay readable, with
their history and signatures, and cannot be changed. **People keep their groups:** a removed module's schemes are hidden and
list nothing, and installing the module again shows them again (customizing.md, "Change what is already installed").

A module may add to a type another module it requires brings: fields in `extends/types/<Type>.json`, and what a type
says about itself as a whole when the type leaves it unset: under `also` a module may add `active`, `date`, `workflow`, `lifecycle`, `flag`, `flag_tones`, `number`, `unique`,
`abstract` or `adds` (never one the type already has; two modules never open the same table, but for `adds`, a list of kinds that each module puts its own in: the hub files each module's
`also` as `also.<module id>`). So one module may give another's type a status, a handling lifecycle and a workflow of its own,
and nothing replaces the module's type (it keeps its shared shape and fields).

### Connectors (`connectors`)

Mail, chat, a code host and outside MCP servers come from outside Nova, so they are not in the module stack. A connector is a
directory (`connectors/<id>/connector.json`, or in a path of `$NOVA_CONNECTORS`) laid out as a module is, and the overlay
attaches it by name. Its settings are the overlay's, read by the connector's code (`connectors.settings(hub.pack, "<id>")`;
`"connectors": ["mailbox"]` is the short form, for a connector with no settings). Name a secret, never give it: `read_env`
here is the NAME of the environment variable that holds the password (as `hub.outside` names its credentials, below):

```json
{
  "connectors": {
    "mailbox": {
      "folders": ["INBOX"],
      "read_env": "MAILBOX_PASSWORD"
    }
  }
}
```

A connector `needs` modules the overlay requires (a `mailbox` connector that files mail as documents would need `dms`), may
add to those modules' definitions only, its type ids start with its name (`MailboxMessage`), and it is refused when the
overlay lacks a module it needs. A connector may rename a type of its own the way a module does (below).

### Code of its own: `scripts/`

An overlay's `scripts/<name>.py` files are code, held to the same review as a module's: their bytes are in the overlay's
code hash and digest, a script that differs from the one reviewed is not run, and a policy owner reviews it
(`nova overlay review`) before another upgrades to it (`nova overlay upgrade`). Each runs in name order as a module of its
own. They may declare the same tables as a module's code file ([A module's code](#a-modules-code-packpy)), under ids that
start with the overlay's name (`acme.sync`, `acme-guard`; a `STANDINS` key that scripts a skill's reading, `research:<skill id>`, as `research:acme-review`). `OUTSIDE` and `UNREAD` (what an agent may read unread)
may be declared too, but only as literal tables written out in the file, as a module's pack.py does: they are read from the
bytes that are hashed, without running them, so a review says what they are before any script runs, and an `UNREAD` may name
only an action the scripts give themselves.
`ACTION_PARAMS = {"<overlay>.<verb>": [field specs]}` is read the same way (a literal, never run) and declares the parameters of the
scripts' own actions (`[]` for one that takes none), so the workflow editor draws a typed form for each and a step is checked against it.
A `boolean` with `"tick": true` is drawn as a tick box; a parameter with `states_of` (the name of a `record` sibling) is picked from
that record's type's states; a `member` is picked by name (core 1.317).

Besides a field's types, a parameter may be `object` (a table of name = value), `ref`, `json`, and (core 1.313):

- **`record`**: one record, which the editor finds by its key or title and never asks to have typed. `of` is its type or a list
  of them (`"*"`: any); those under each are offered too. `where` (a condition over `record` and `me`, as elsewhere) and `offer`
  (a name in the module's `OFFERS`) say which are offered; `"by_name": true` where the action also takes words for one (its key,
  its title); `"exact": true` where a value written out must be `Type/id`. It is stored as `Type/id` or `{{...}}`, and what the
  run does is unchanged. A person is offered, and told the name of, only what they may open.
- **`rows`**: a table drawn as rows. `columns` are each `{name, label, type (choice, string or text), required, choices, labels}`;
  `key` names the column whose value is the row's name in the stored object; `value`, where there is one other column, stores
  that column alone as the entry. `one` is what the button adds ("a figure"). `fields_of` names a sibling `record` parameter: where it holds a fixed record, the key column
  offers that record's fields by their labels (from its `offer`'s `fields`), and a column with `"takes": "figure"` only those
  that take one. `made_from` names the parameter of the action that makes the run's record (the start's `makes`) which holds the
  template it is made from: its fields are offered where the sibling names the run's own record. An object the rows cannot show is kept as it is, and changed under "Edit as JSON".

- **`scripts/upgrades.py`** defines `UPGRADES = {"<overlay>-<id>": fn(hub, actor)}`: what a new version of the overlay does
  to the records an older one left (below).
- Any other script holds actions, guards, checks, stand-ins and helpers the overlay's workflows name.

### An organization's words for a module's type (`types.<TypeId>`)

A module's record types are general: their keys are neutral and their words are the module's own. An organization that
builds on the module chooses its own, in its overlay's `pack.json`, without replacing the type:

```json
{
  "types": {
    "Document": {
      "remark": "key is the \"ID\": the prefix of its records' keys (POL-1, POL-2...)",
      "key": "POL",
      "label": "Policy",
      "plural": "Policies",
      "summary": "A policy or procedure the company must follow."
    }
  }
}
```

Only `key`, `label`, `plural`, `summary` and `number` may be said. The first four are the module's text with those
lines set, nothing else changes; `number` is different (below): the type's text is not replaced. The four are installed as the overlay's replacement of the module's type (the same machinery as a type of the
same id in the overlay's own `types/`): the type gets a version of the organization's own, the module's later upgrades
leave it alone and `nova overlay status` flags it as overridden ("the module has a newer version" when the module's
text moved on; the overlay's own upgrade then brings the module's new text in, with the words kept, because the
overlay's text is always the module's current one with its words). Refused in words: a type no module the organization
builds on brings (a near name is offered), a type the organization defines itself in `types/` (change it there), a word
other than those four, a key that is not one to eight capital letters and digits starting with a letter, and the same
key given to two types. The core refuses the rest when the type goes in, as for any type: a key another type family
has (or ever gave its records), the organization's own code, and a **change of key once records exist** (a type keeps the
key its records were given; it says which one to write). So an organization sets its key before its first record, and an
existing organization that adopts a module's renamed type writes the key its records already have.

A module that joins an organization later cannot ask it to change a key its records have. Where the key a type of the module says is
taken, the type goes in with the next free one (`PIC2` for `PIC`), and every later version of the module keeps it.

Document control is the usual example: a company that calls its controlled documents policies names the key it wants
`"types": {"Document": {"key": "POL"}}`, and its policies are POL-1, POL-2 and so on where the module's own would be DOC-1, DOC-2.

#### The pattern of a number series (`number`)

A type's number series (`number`, e.g. a client number or an invoice number) is the module's; its **pattern** is the
organization's to say:

```json
{
  "types": {
    "Client": {
      "remark": "The module's own is CL-0001: this firm's clients are TW-0001, TW-0002...",
      "number": "TW-{seq:04}"
    },
    "Invoice": {
      "remark": "The module's own is INV-2026-0001.",
      "number": "TW-{year}-{seq:04}"
    }
  }
}
```

The pattern is a `number` pattern (`{seq}` once, `{year}` and `{month}` of the record's date if the series has one,
letters, digits and `- / . _` between, 40 characters at most). It is set whether the module declares the series in the
type itself (`number`) or adds it to another module's type (`also.number` in an extension, as a module may for a
type another module brings), and it is **not** a replacement of the type: nothing is flagged as overridden, and it holds through every
module upgrade, because it is applied each time the type is read (`schema._parse`). It is pinned with the organization's other
settings (`Hub.PACK_CONFIG`, `type_numbers`), so a change goes through `nova overlay review` and `nova overlay upgrade`
like the rest of the overlay. Refused in words: a type no module gives a number series (nothing to set the pattern of),
and a pattern that is not one. The core refuses the rest when the type goes in (a pattern naming `{year}` for a series
with no date field). Say it before the first record: records keep the number they were given, and a new pattern starts a
series of its own, from 1.

### Leaving out what a module brings (`leave_out`)

A module installs everything it ships in every organization that uses it. An organization that does not run part of it says so
in its overlay's `pack.json`, and the module itself is unchanged for everyone else:

```json
{
  "requires": ["dms>=14"],
  "leave_out": {
    "remark": "This organization releases documents but does not run reading as training, the yearly review or templates.",
    "workflows": ["dms-training", "dms-training-ask", "dms-training-due", "dms-read-signed", "dms-periodic-review",
                  "dms-template-fill"],
    "types": ["TrainingRecord"],
    "views": ["dms-training"]
  }
}
```

`workflows`, `types` and `views` are lists of ids. What is left out is never installed: not active, not offered on any
page, not started by a record, a listener or the clock. A type or a view left out takes its generated list out of the
navigation with it, which is why a workflow's own type and view are named beside it. `requires_core` is 1.21 or later, so
a core that does not read the key refuses the overlay rather than installing everything.

What still names something left out is checked when the overlay is read, and refused in words naming it:

- a record type that is walked by a workflow left out (leave the type out too, or keep the workflow);
- a workflow step with `action = workflow.start` of one left out. A step that says `"optional": true` in its params is
  skipped quietly when the workflow is not in force (its output says it was not started), so a module can start a workflow
  that some organizations leave out;
- a view that lists a workflow left out, or a type, workflow or view that names a type left out;
- an id no module or connector the organization uses brings (a near id is offered), one the overlay defines itself, and a
  key other than `workflows`, `types` and `views`.

A module's own code is not read here. Its actions ask the hub whether a workflow is in force and do nothing, saying so, when it
is not (document control's `dms.ask-trainees` and `dms.withdraw-training` do).

`leave_out` is pinned with the rest of the overlay (`Hub.PACK_CONFIG`). On an organization that already runs what an upgrade now
leaves out, `nova overlay status` lists what the upgrade would retire (`would retire workflow dms-training (3 runs under
way and 12 records following it: kept as they are)`), and `nova overlay review` and `upgrade`, by two policy owners, retire the
active version of each (`workflow.retired` on the track, signed, with the reason): workflows first, then views, then types.
Nothing is deleted: the retired versions, the runs under way (which finish on the version they started on), the
records and every event stay, and a retired type's records stay readable (their page opens, read-only, and says the kind was taken out). A later module upgrade does not propose what is
left out again.

#### Not used here, in the browser

The list is not only the overlay's file. On the page of a module's workflow, record type or view, a policy owner proposes
**Not used here**, with a reason (and, in *Together with*, the ids of others the same change is about: a type and the workflow
it is walked by go together, as they do in the file); a second policy owner approves it, signing it (or the organization's
owner alone, with a reason). It is refused, in words, while anything in force names it (the same checks the file is held to, and those of retiring). On approval the active versions
are retired as the upgrade above retires them (work under way finishes, records and history stay) and the ids join the
organization's list. **Use it here again** is the same proposal reversed: the module's text comes back in force as a new
version, with what other modules add to it.

What is changed here is kept apart from the overlay's own list (the setting `left_out_local`: `add` and `back`), and the list in
force is the overlay's with it applied (`pack.left_out_merged`). So a change made here wins over the file: an entry of the
overlay's list that was brought back here stays in use, and an overlay upgrade never overwrites a change (an upgrade that now
says the same simply makes the change redundant, and it is dropped). The overlay's own entries show, under **Workflows**, **Record
types** and **Views** (Define), as *Not used here*, *from the organization's pack*, with a button to use one again; what was
said here shows as *set here*. A module upgrade does not propose what is not used here, however it was said.

### Handing definitions over to a module (`hand_over`)

Sometimes what one organization wrote for itself turns out to be worth sharing: its types, workflows, skills and views move
into a module, and its overlay requires that module instead of holding the files. `hand_over` in the overlay's `pack.json`
(core contract 1.94) says which definitions the module brings now, so that the organization keeps its records and the work
under way. A list, one table for each module:

```json
"requires": ["dms", "matters"],
"hand_over": [
  {"to": "matters",
   "types": ["Matter", "MatterNote"],
   "schemes": ["matters"],
   "names": {"acme-matter-": "matters-", "acme.matter-": "matters."}},
  {"to": "dms", "types": ["DocumentFolder"], "workflows": ["dms-page-changed"]}
]
```

- `names` says how ids begin now: `acme-matter-review` becomes `matters-review` when the module has it under that name.
  Every workflow, skill, block, view, screen and gate it renames is handed over without being listed. A record type keeps its id, so
  records, keys, signatures and links are not touched.
- `types`, `screens`, `workflows`, `skills`, `blocks`, `views` and `gates` name what is handed over **without** a new name. `schemes` are the access
  schemes the module defines now; the organization's lists on them stay.
- A module the organization already runs can be named too: that gives back a definition the overlay had replaced (the second
  table above), and the module's own text is in force again.

**What the upgrade does.** `nova overlay review` and `upgrade`, by two policy owners, as for any overlay upgrade, all of it in one
transaction: it installs the module, renames every version of what is renamed (version numbers stay, each version's seal is
checked before and written anew after, and the text as it was approved is kept beside it), and says the new names in runs and
their work, access lists, agents' skills and settings. Runs under way go on at the step and the version they were at. Then the
module's text is put in force. Where the organization had changed a definition itself, its own text stays in force and the
module's is proposed; what it had retired stays retired. A workflow the module had once and does another way now (`replaces`
in its `module.json`) is taken over too and retired at once, as the module's own upgrade would: its runs are stopped, with the
reason, and the module's `UPGRADES` carry over who might start it. History is not rewritten: the track says the old names, and a
link to a workflow, view or skill under its old id still opens it.

**It is refused, before anything is written**, while a change to one of these definitions, to an agent's skills or to an
access list waits for approval (decide it first), when the module already uses an id for something else, when a workflow
under way names something the module does not have, when the organization itself changed a replaced definition that is
to be given back, and when the module's text of a type says something else about who sees its records (its `scheme`,
`members` or `access`, or a field's `scheme`): the hand-over never opens a record to somebody who could not see it. A module's text that has no
`members`, where yours has some, is no reason: each record stays limited to the people and groups its fields named.

**Order of work.** The module's code is reviewed by a policy owner like any module's (`nova module review matters`). A server
that is running takes the new names and code up at its next request. Keep an
export from before the upgrade. `hand_over` can stay in the overlay afterwards: what was handed over once is not handed over
again, and an organization that starts with the new overlay has nothing to hand over.

#### Groups a module names (`needs_groups`)

A module's code, types or skills may have to name some groups. It lists them in `module.json`. An organization whose overlay requires the
module defines a group under each of these ids, with a name, people and lists of its own:

```json
"module": {"id": "matters", "needs_groups": [
  {"id": "reviewers", "name": "Reviewers", "description": "Review a matter before it is closed.", "people_only": true}]}
```

`people_only` and `agents_only` are optional. Reading an overlay that requires the module is refused in words that name the group, what
it is for and which module needs it, until the overlay has it. Installing the module by itself (**Setup, Modules**, or `nova module
install`) makes the groups that are not there. They are the organization's own from then on.

#### Who may do what at the start (`starts_with`)

A module may also say who may do what with what it brings, in the form of an overlay's `access`, for an organization that has not said so
itself (core 1.243):

```json
"module": {"id": "matters", "starts_with": {
  "lines": [{"types": ["Matter"], "view": ["everyone"], "create": ["everyone"], "edit": ["everyone"], "move": ["reviewers"]}],
  "workflows": {"matters-close": {"start": ["reviewers"]}}}}
```

- **`lines` are suggestions** (core 1.335), in the words of a permission specification's line: `types`, and groups for `view`, `create`,
  `edit`, `move`, `delete` and `limit` (who comments is whoever may view). The install page shows each new type with its line, and whoever
  installs takes it, changes it or leaves it out, with the one signature of the install: a type left out is closed until Standard gives it a
  line. An upgrade that brings new types does the same. Types that name one scheme share their lists, so two lines that say otherwise of them
  are refused. An organization's `access` says `lines` too, and Nova takes them as they are. `schemes`, the older way, is still read.
- It counts only when the module is installed by itself. The module's page lists the groups and the lists before the install, and what is
  installed is the organization's own: record types' access changes in Standard and workflows' on their Access tabs, and no later version of
  the module changes it.
- A scheme or a workflow the organization has lists for keeps them. A group that is made with the module is added to those of them that
  name somebody already.
- A module that is installed to take a record type over from another one ([below](#a-module-gives-one-of-its-types-to-another-module-hand_over-in-modulejson))
  gives no lists. They come with the type, so everyone may do what they could before.
- The groups it names are the module's `needs_groups`, those of the modules it requires, and `everyone`.
- Whoever installs it is put in the new groups for people when they are the organization's owner and nobody else manages its members.
  Otherwise the groups start empty.
- An overlay that requires a module says all of this itself, in `access`. The module's word isn't read then.

#### What a module asks to reach (`internet`)

The steps of a module may name outside servers and the web search (`internet` of a step). A module can't approve either. It may ask for them
(core 1.252):

```json
"module": {"id": "matters", "internet": {
  "search": "what the courts have published of a matter",
  "mcp": [{"id": "court-lists", "title": "Court lists", "about": "The public lists of the courts, by the name of a party",
           "transport": "http", "url": "https://lists.example.org/mcp", "tools": ["find_hearing"]}]}}
```

- An entry of `mcp` is written as in the overlay's own `internet.mcp` ([docs/customizing.md](customizing.md)), with `about`, what is
  reached there in words, and without `agents`. `search` says what is searched for.
- Installing the module approves none of it. The review and the module's page say what it asks for. Then each stands on **Settings > Where
  data goes**, under **What modules ask to reach**, with the module that asks and the whole address. A policy owner proposes to approve it and
  another one approves it. It can also be approved together with the first agent that is given it: the proposal says so.
- Until then no agent reaches it. A step that names it is done without it.
- What is approved is that address with those tools. When a later version of the module asks for another, the approval ends and the new one is
  asked for. The agents that had it have it again once it is approved.
- Which agent uses it is the organization's to say, agent by agent, on the same page.
- What an overlay says of the same server, or of the search, in its own `internet` stands.
- Two modules may ask for the same server. Two that have different servers under one `id` are not installed together.

#### Dropping a workflow the overlay itself defines

`leave_out` is for what a module or connector brings; it refuses an id the overlay defines itself. A workflow of the module is
never retired in the browser either: its page offers **Not used here** (above) in place of Retire, and `retire` refuses it. A workflow in
the overlay's own `workflows/` folder is the organization's own, so it is retired like any other definition, by two people (or
the organization's owner alone, with a reason):
**Workflows → (the workflow) → Retire** (a policy owner proposes it, another approves it; the approver finds it in Your work
and on the workflow's page). It is refused while it is in use, in words with a link to what to change first: a record type
that names it (change the type to name another workflow or none), records that follow it, and runs open on it (let them
finish; they finish on the version they began on). The same goes for a block (refused while a workflow uses it). After it is
retired, take its file out of the overlay so that the next overlay upgrade does not carry it. The retired versions, the runs
that finished, the records and the track all stay; a record page says its workflow was retired.

### A module renames one of its types (`replaces_types`)

A module (or a connector, in `connector`) may rename a record type in an upgrade, and keep the records:

```json
{
  "module": {
    "version": "8",
    "replaces_types": {
      "Document": "PolicyDocument",
      "Release": "ProjectRelease"
    }
  }
}
```

Each pair is the new id and the id it had. Each new id is a type of the module's own and each old id one it no longer ships (refused otherwise, in words). On upgrade
(`nova module upgrade`), every record of the old type becomes one of the new **in place**, whatever its state: the same
record id, key (and counter, and number), links, versions and track; a sealed record too (a retype is not an edit: nothing
it says changes, so nothing is signed again, and what a person signed on it still covers it). One `record.retyped` event
is written for each record, on its new ref, naming the one it had (`data.from`). The old type is retired at once (the module
change was reviewed by two people); what names it is rewritten where it stands now: the records that point at one, their links,
titles, mentions, follows and live editing sessions, runs (done ones too), work under way, a member's saved filters, a
numbering series, and every view (its types, conditions, searches and links; its words stay). What is history stays as it was
(the track's events, the earlier versions of the records that pointed at them) and keeps resolving: a record read by the ref it
had is found, `Hub.refs_of` lists the refs a record has had, the track queries of a record's history ask for all of them, and a
type id that no longer exists answers as the type it became (a workflow or skill the organization changed itself, which names the
old type, works for the records it names until its new version is approved). The pairs are kept (the
setting `type_renames`), so a second rename of the same type finds its way.

The upgrade is refused while the old type belongs to another module, or there are records of the new type already. The
keys stay with the records: one that was `POL-1` stays `POL-1`, and a new record takes the new type's key. An organization that
wants to go on counting says `"types": {"Document": {"key": "POL"}}` in its overlay (above).
Reached through `nova overlay upgrade`: the retype happens when the module is upgraded, the overlay's words come with the
overlay's own upgrade, which a second policy owner approves. No type can be defined under the old id again: that name means the new
type.

### A module gives one of its types to another module (`hand_over` in `module.json`)

A type that began in one module may be of use to every module. A new version of the module that has it can give it to a module it
builds on (core contract 1.145):

```json
{
  "module": {
    "id": "files",
    "version": "2",
    "requires": ["rooms"],
    "hand_over": [{"to": "rooms", "types": {"Den": "Room"}, "schemes": {"dens": "rooms"}}]
  }
}
```

`types` and `schemes` say the id each had here and the id it has there. The version no longer ships either of them, and each later
version goes on saying so: what was handed over once is not handed over again.

**Order of work.** The receiving module is installed first (the upgrade is refused until it is), without the lists it may start an
organization with (`starts_with`, above). Then the module that gives is reviewed by one policy owner and
upgraded by another, as any is. An installed module whose files name the old type and that has a newer version here is upgraded in
the same go, and is reviewed first too; `nova module plan files` and the module's page say which.
The overlay is not changed: what it says by the old names (its access lists, its words for the type) is read by the new ones.

**What the upgrade does**, in one transaction, all of it or nothing:

- the records become the other type's in place, exactly as with `replaces_types` above: ids, keys, versions, links, signatures and
  history stay, and an old address still opens the record;
- a query or a view's condition that says what the type was called, by its label too, goes on finding it, unless another type is called
  that by then;
- the scheme's access lists become the other scheme's, those changed under Settings too;
- what the organization says of the type itself (its label, a field of its own) stays said, and so does what other modules add;
- the definitions in force that name the old type or scheme name the new one, with nothing to approve: each is checked against its
  seal before and sealed anew after (`<kind>.renamed`), and the text as it was approved is kept beside it.

At the end Nova asks again, for every member, what they may do with each type and how many of its records
they reach. One answer that is not what it was undoes the upgrade, and the refusal names who and what. The receiving module may have
brought another type under the same scheme (a picture of a room): as long as there is no record of it and nobody may do anything with
one, the lists it now gets are its first, and it is not compared.

**How long it takes** goes by how many records are handed over and how much points at them. Nobody else's change is written meanwhile.
On a busy test server 10 records of the type took 3 seconds, 100 took 10, and 500 (with 4,000 records under them, and 63 members) took 34.
An organization with many is upgraded with everyone locked out, which has no such limit
([When an upgrade changes many records](#when-an-upgrade-changes-many-records)).

Over MCP nothing is lost either: the server of the module that gave the type goes on offering its records, to those a policy owner let
connect to it and with the tokens they have; a call by a tool's old name (`search_den`) does what the new one (`search_room`) does.

**It is refused, before anything is written**, while a change to one of these definitions or lists waits for approval; when the
receiving scheme has other lists of its own already; when the new type says something else about who sees its records (that one
may be marked private from now on is no such thing, nor that it has no `members` any more: each record stays limited to whom its fields named), or lacks a field the old one has; when it took over another type before; and when the code of an installed module names the old type and there
is no newer version of it. The organization's own code that names it (an overlay script, a block, an action) goes on running and
still finds the records by the old name; the plan lists it, so that a person changes it.

### Models off the premises (`models.hosted`)

Some models send what they are given off the premises:

- Claude, through the Anthropic API (`anthropic/<model>`);
- an Ollama model whose name ends in `cloud`, or an Ollama server that is not on the premises;
- a LiteLLM route that does not go to a server on the premises. Nova asks the proxy's `/model/info` where each
  route goes; a route it cannot place counts as off the premises.

An agent uses one only when both of these hold:

1. Nova's server allows it: `NOVA_ALLOW_EXTERNAL_MODELS=1`, and for Claude it has `ANTHROPIC_API_KEY` in its environment.
   Without the flag a step the agent has goes to a person, saying its model is not one the organization allows; without
   the key it says its model is not set up on this server. Both name what to set, and nothing is sent.
2. The organization has approved it for that agent, in one of two ways. Its overlay lists it:

```json
{
  "models": {
    "hosted": [
      {
        "provider": "Anthropic",
        "region": "outside Canada",
        "models": ["anthropic/claude-opus-5-5"],
        "agents": ["brief-agent", "filing-agent"]
      }
    ]
  }
}
```

Two entries may name the same model for different agents (core 1.90), so that `files` (below) is given to one and not the other; the
same model listed twice for one agent is a problem in the pack.

Or, for Claude only, a second policy owner approves the agent's profile with that model (see
[customizing.md](customizing.md)), or a listing proposed under **Settings → Where data goes**: the approval is the
organization's decision, and it lists the model for that agent beside the overlay's, as Anthropic in region `us` (the
API does not say where it runs). Under Settings the model is chosen from those the server's keys reach now, never typed; with
none to choose the form says why (hosted models are off, there is no key, the provider did not answer). The track records it
(`agent.hosted_listed`: the agent, the model, who asked and who approved; never a key). An overlay's own listing needs no
such approval and is never lost.

**A file stays on the premises.** By default, what goes off the premises is a record's values, never a file. An agent
answered by a model off the premises:

- is given, for each file its step carries, what the file is (its name, type and size) and nothing it says: no
  bytes, no words, no picture, nothing read from it;
- reads no field filled from a file (`from_file`), on a record or in a step;
- is refused a file's bytes, through the API too (`access.denied` on the track), and a mention gives it no file's
  words.

When a step's sources leave files out of what such an agent is shown, the tool's answer says how many and why (your
model runs off the premises and the organization has not let it read files), so the agent can tell people the real
reason; their records' other fields are still shown.

**Letting an agent read files (`"files": true`).** An entry may say `"files": true`. The agents it lists, on a model it
lists, are then given files as an agent on the premises is: their bytes, their words in a step's `file:` entry or a
mention, and the fields filled from them. What those files say then goes to the provider. It is still only the files
the agent may read by every other rule (its groups' schemes, reach, directives, restrictions), and a step's pictures still go only to
a vision model on the premises. Leave `files` out and nothing changes: no file. The overlay says it (a reviewed
upgrade), or a second policy owner approves a listing that gives files, proposed under Settings; approving a profile
lists a model, never files. An agent moved to a model the entry
does not list is kept from files again. A second policy owner can narrow it, never widen it unasked: a listing they approve under
Settings that says "no files" takes files away from the overlay's entry for that model (it is the last word on it), and a listing that
gives files is an approval like any other.

A document is read here: an agent whose models are on the premises (its `reading_model`, then its `model`) reads it,
and writes what it read into the record's fields; the agent off the premises works from those values. So a vision or
reading model off the premises is refused, and so is a profile whose `model` is off the premises and that names a
vision or reading model: an overlay that does either does not load.

**Who can change the list.** The overlay's list is where the organization starts. Under Settings, Where data goes, a
policy owner proposes to stop using a model the overlay lists, to replace it with another, or to list one for Claude, and a
second policy owner approves it (or the organization's owner alone, with a reason); the organization's version then stands
over the overlay's. An agent whose profile still names
a model that was stopped is told so on its profile and on that page: what it asks of the model is refused until it is moved to
another model or the model is listed again. A later overlay upgrade that changes the very model the organization changed is
not applied over it: it arrives as a proposal with the difference, and a second policy owner decides.

**What is refused.** Each of these is refused, whoever asks:

- a profile naming a model off the premises that neither the overlay lists for the agent nor a second policy owner has
  approved (for a Claude model, the profile change is itself that proposal; any other model off the premises is listed
  only by the overlay);
- an overlay whose own agents name an unlisted model.

A new agent added on a model off the premises starts on Nova's local default. The model it asked for is proposed,
for a second policy owner to approve, like the skills and risk it asked for.

**On the pages.** The agent's page under **Team** offers a listed model with where it goes ("leaves the premises:
Anthropic, outside Canada"). With the server's switch off:

- the listed model is not offered;
- a step for an agent on it goes to people, saying why.

**On the track.** Each call to a model off the premises is written down:

- For a step, the runner writes `item.model_used` before it gives its answer, through
  `POST /api/items/<item>/model` as the agent holding the item. The event holds:
  - the step;
  - the model asked and the model that served the call;
  - the provider and region the overlay gives for it;
  - the tokens used;
  - how the call ended.
- If that event cannot be written, the item goes to people.

**The residency wording.** `data_residency` stays where the organization keeps its data. When the overlay lists a model off
the premises, the pages no longer say "Data stays in Canada":

- The organization's facts say **Data is kept in** Canada and **Worked on off the premises by** Anthropic, outside
  Canada (a record's values, never a file).
- The sidebar says "data is kept in Canada; some values are worked on by Anthropic, outside Canada".

A client hears it on the portal through its privacy text and an upload's `notice` ([portal.md](portal.md)).

**Design the schemes first.** They decide what each agent can ever see. Put every agent only in the groups whose lists
let it do its job. A scheduling agent needs demographics and appointments, nothing else.

## What an overlay may rely on

An overlay's scripts live outside Nova's repository, so nothing there runs them when Nova or a module changes. What they may
rely on is this, and no more:

- **No underscore name** of Nova or of a module (`lib._file`, `engine._skill`, a module's `_para`): those change or go
  without notice. Keep a check of your own that your scripts use none.
- **Document control's code**, reached as `next(m.module for m in hub.pack.modules if m.id == "dms").lib`, by the names below.
  A name keeps its parameters; one that changes or goes is a new dms version whose changelog says so (`requires` a least
  version in your `pack.json`).

| `lib.` | Names | What they are for |
|---|---|---|
| `word_write` | `document`, `DOCX` | a new Word file from markdown |
| | `main_xml` | the XML of a Word file's body, to read |
| | `edit` | change that XML: `edit(data, change, link=None)`, where `change(xml, ctx, note_styles)` returns the new XML; `ctx` is opaque, handed to the three writers below so that the styles, lists and links they use are added to the file |
| | `body_xml`, `text_runs`, `house_table` | XML for markdown as paragraphs; for plain words as runs (a line break at each new line, a web or `mailto` link); for a table in the house style |
| | `esc`, `column_widths`, `TEXT_W`, `next_control_id` | text for XML; a table's column widths; the page's text width in twips; a free content control id |
| | `fill_place`, `put_note`, `note_text`, `insert_after_note` | write a body into a tagged place; Nova's note at the file's start; a section after it |
| `word_controls` | `scan`, `Control`, `list_items`, `last_value`, `choose`, `put_block` | the content controls of a body (`tag`, `alias`, `kind`, `shown`, `props`, `block`, `start`, `end`), a drop-down's choices and what it was set to, choosing one, putting blocks in a control |
| `office_flip` | `open_zip`, `xml_text`, `rewrite`, `template_to_document`, `OfficeError` | an Office file's parts, a part rewritten, a template as a document; the refusal, in words |
| `package_fields` | `document_file`, `file_fields`, `fill_file` | a Document's own file, its fill-in fields, a copy with them filled |
| | `fill_document`, `fill_package`, `next_to_fill`, `person_left`, `package_documents` | fill a record's documents, what is left, the documents of a package |
| | `tables_shown`, `sort_rows` | the tables of a document that can take more rows, of those with a field in a chunk; the rows given for them parted into those that can go in and those that are wrong, with why (`fill_document` adds them, as `rows`) |
| | `counted_documents` | the documents of a package that are not left blank: those it is judged by |
| | `definitions_of_document`, `definition_of`, `check_limits`, `section_words` | what a template says of its fields, limits and sections |
| `left_blank` | `is_blank`, `in_package` | whether a document is marked as intentionally left blank; those of a package |
| | `mark`, `agent_refusal`, `reason_problem` | mark one for the member who decided it, from a step's automation; why no agent may, and why a reason is none, in words |
| `scores` | `read_package`, `shown_package`, `LEVELS`, `GAINS` | a package's documents as a reviewer reads them, cut to a room and saying so; what each score and gain means |
| | `sort_answer`, `score_problem` | a reviewer's passages and suggestions, those that are really in the documents, and what is wrong with the rest |
| | `start_round`, `next_of`, `open_round`, `save_answer`, `close_round`, `no_score` | a round of scoring kept on the package, one criterion or check at a time; why there is none |
| | `agent_fields`, `fields_at`, `change_fields`, `set_done`, `place_comments` | what an agent may change at a suggestion's place, and new words there and nowhere else; what was done about it; suggestions as comments in the documents |
| | `assessment_of`, `total`, `went_down`, `summary_lines` | what a package holds, the total by weight, what scored lower than before, and it all in short |
| | `as_fields`, `SAID` | the same as the values of the package's own fields, written with every change of it (dms 103) |
| `field_definitions` | `value_problems` | why a value is not one the field takes |
| `folders` | `released_revision`, `may_read_record` | the released revision of a document; whether a person may read a record |
| `facts` | `title_of`, `released`, `fill_package` | the organization's facts workbook, and a package's fields filled from it as the package is made |
| `xlsx_write` | `read_tables` | a workbook's sheets as tables |
| `templates` | `act_fill_document` | the action `dms.fill-document`, called from a script's own action |
| | `sort_figures` | a writer's figures parted into those that can go in and those that are wrong, with why, before any is drawn into a document |

- **The engine** an action or provider is given: `skill_of(run, step)` is the step's skill (its prompt block's skill, for a
  block) at the version the run started with, or None.
- **The rest of Nova**: the hub's and engine's methods and the modules of `nova` that have no leading underscore, as this
  guide and `nova/contract.py` describe them; say the contract your scripts need with `requires_core`.

## Record types

`types/*.json` holds the first version of each record type: its fields (a record type is its fields only; a text may still hold keys for states, screens and signatures, listed in `nova/type_keys.py`). A space names one space
specification, which names a record, a permission, a workflow and a screen specification, the last three written for that
record specification ([spaces.md](spaces.md#how-a-space-works-its-specifications)). The whole
language is in the docstring of `nova/schema.py`. A type's records are keyed in it:

```json
{
  "id": "Proposal",
  "label": "Proposal",
  "key": "PRP"
}
```

Its records are `PRP-1`, `PRP-2`...: the key is one to eight capital letters and digits, starting with a letter. The key is given when a record is made, counted per type, and never changes. Work on the record shows it. A type
that sets no key takes one from its label (`Engagement`: `ENG`). Once records carry a key, the type keeps it: a
change, another type taking it (even after this one is retired), or the organization's code as a key is refused. The
key opens the record (`/PRP-12`, the search box, `GET /api/keys/PRP-12`, the MCP tool `find_by_key`).

A record may be keyed by the record it belongs to instead. The type names a required reference to one type and the
field of that type that holds the code:

`types/Engagement.json`:

```json
{
  "id": "Engagement",
  "key": {"from": "client.code"},
  "field": [
    {
      "name": "client",
      "type": "reference",
      "target": "Client",
      "required": true
    }
  ]
}
```

`types/Client.json`:

```json
{
  "id": "Client",
  "field": [
    {
      "name": "code",
      "required": true,
      "key_code": true
    }
  ]
}
```

A client coded `WEB` then has engagements keyed `WEB-1`, `WEB-2`, and one coded `OPS` has `OPS-1`: counted for each
code, never reused. Every use of a key works as before (`/WEB-2`, the search box, `[[WEB-2]]`, `find_by_key`, lists,
exports, the track). A code is one to eight capital letters and digits, starting with a letter. No two records share
one, and it is never a key a type has (or had) or the organization's code; writing one claims it at once, so no type is
given it later. A code may change only while no record is keyed by it (`WEB-1`); then it stays. A record that is
moved to another client is keyed anew in that write (`OPS-2`; `record.rekeyed` on the track names both, or `record.moved` where it is
[moved to another space](spaces.md#moving-a-record-to-another-space)), and its old key still finds it. The types under such a type share its key (they set none of their own), so an audit and a review of
one client are `WEB-1` and `WEB-2`; a record converted within the family keeps its key unless it also moves to another
client. A type with no `from` is keyed exactly as above. A store of another kind
keys nothing from a record.

A code nobody has to think of says which field it is made from, and need not be required (core 1.159):

```json
{
  "name": "code",
  "label": "Code",
  "key_code": true,
  "made_from": "name"
}
```

Left empty, the record is given one as it is written: the start of a name of one word (Website: `WEB`), the first letters of
the words of a longer one (Customer portal: `CP`), with a number behind it where that is taken (`WEB2`). Whoever may edit the
record changes it as any other code, until a record is keyed by it. Clearing it leaves the one it has. A record made before
its type had the field gets its code when the first record is keyed by it, in the same write, by Nova: whoever adds that
record need not be able to edit the one above it.

The code may be a field that your module adds to another module's type (`extends/types/<Type>.json`): the records your module keeps
there are then keyed by it. That there is one is checked once everything the modules add is in.

A type whose records need a number of their own, in a series with no gaps (a document number), says so:

```json
{
  "number": {
    "field": "number",
    "pattern": "INV-{year}-{seq:04}",
    "date": "issued_on",
    "when": ["sent"],
    "scope": "account"
  }
}
```

The number is the next in its series (each year or month the pattern names starts again at 1), taken in the write
that numbers the record, so a write that fails gives it back. It never changes, a record numbered by its date keeps
that date, and a numbered record is never converted into another type: no number is skipped or given twice. A series
goes on after the highest number its records already carry. Numbers are unique within the type, and find the record
as its key does (not in the address). Only Nova's own record store numbers records.

With `scope`, each record the scope names has a series of its own: an account's entries are numbered E-2026-0001
on, and so are another account's. A numbered record keeps its scope. A number is then unique only within its scope,
so it does not find a record alone; the record's key does.

### Screens

A record has any number of screens, each under a name: what a form shows, in what tabs and order. Three names are the actions:
`create` and `edit` are its forms, `view` its page. Any other name is the organization's (`triage`, `sign-off`). With no screen
for an action, its form shows every field.

A screen is a definition of its own, versioned and approved as a view is, and made in **Setup, Screens**, on the canvas or as
text. It says which record type it is for, and a space's screen specification says which one is used there, so two spaces may show
the same type's records on two screens, filled in in another order. A type may still draw one for itself alone in `screen` (an `id`,
the actions it is shown for, `on`, and its tabs); the type's form offers to make such a one a screen of its own.

```json
{
  "id": "case-intake",
  "for": "Case",
  "title": "Case intake",
  "summary": "What is known when a case comes in",
  "tab": [
    {"label": "Case", "fields": ["title", "client"]},
    {"label": "Dates", "fields": ["received", "due"]}
  ]
}
```

An entry of `fields` is a name, or a name with how it is laid out (core 1.287), in a screen of its own and in a type's:

```json
{"label": "Case", "fields": [{"field": "title", "width": 8}, {"field": "client", "width": 4}, "notes"]}
```

- `width` is 1 to 12 columns; a plain name is the whole line. Fields go left to right and then down, in the order written; one
  that doesn't fit begins the next line. In a narrow dialog and on a phone there is one column.
- On a page (`"shows": true`; in a type's own screen, one shown only to view), `"at": {"x": 0, "y": 2, "w": 6, "h": 2}` places a field on the same grid as a view. A tab is
  all placed or all in order, two fields don't share cells, and a screen used as a form (shown to create or edit, named by a
  move, or under any name but `view`) is refused with them. It is read top to bottom, then left to right. A field a module or a
  type under this one adds to a placed tab stands under the placed ones. A long text of the record that is shown above the
  page's tabs stays there.
- A field its reader may not see is not there: in an ordered tab it leaves no gap, among places the others stay where they are.
- On a page of its own (not a type's own screen) an entry may be the **Details** widget (core 1.291), many fields in little room:
  `{"widget": "details", "title": "At a glance", "fields": ["client", "due"], "width": 12}` (`title` optional; `at` in place of
  `width` on a placed tab). `fields` are plain names, each once in the block; one may be elsewhere on the page too.
- Such a page may also hold a `list`, a `board` or a `number` of other records (core 1.301), each said as a view's widget:
  `{"widget": "list", "type": "Visit", "via": "customer", "where": "record.done != true", "columns": ["title", "day"]}`
  (`group_by` for a board, `measure` for a total). `of` in `where` is the record of the page. The screen says `for`.

- `for` is one record type's id: that type and the types under it can be given the screen, no other. A screen written before there
  was the key may be given to any type that has its fields.
- `shows` says what it is: `true` a page that is shown, `false` a form that is filled in. Only a page can be picked for `view`, and
  only a page places its fields. One written before counts as a page where somebody uses it as `view`.

**A module, a connector or an overlay says in the screen what it is shown for** (`"as"`), and its types name no screen:

```json
{"id": "cases-page", "for": "Case", "as": ["view"], "shows": true, "title": "Case: its page", "tab": [{"fields": ["title", "client"]}]}
```

- `as` is a list of names (`create`, `edit`, `view`, or one a move asks, such as `submit`), and needs `for`. A module is not
  installed when its screen cannot be shown as it says.
- When the screen arrives, Nova puts that line into its **Standard screen specification**, once, where Standard says nothing for that
  type and name. A line that is there is never changed, and one a person takes out does not come back. Removing the module takes
  those lines out.
- **Standard holds wherever no other is said:** for a record in no space, for a space that names no screen specification, and, for a
  name other than `create`, `edit` and `view`, where a space's specification names none. It may name a type no space holds.
- **A space's specification that names nothing** for a type's new one, change or page shows the type's fields in their order.
- **An upgrade that takes a screen off a type** (the type drew it, its new text does not) names a screen that shows the same in
  every screen specification that says nothing for that type and name, so each form and page stays as it was in each space.
- **A way out that asks a screen nothing names** still asks the fields it names itself and what its gates need. It is not refused;
  whoever approves the workflow, or the Standard that leaves the line out, reads that the screen is missing.
- **A type that still draws a screen in its own text** (`"screen"`, written the old way) has each of them made a screen of its own too,
  named in the screen specifications that are used for the type, where they say nothing for it. The text stays what is read, and the
  screen is written again from it whenever it changes. Once somebody edits that screen, or a specification gives it to something else,
  Nova leaves it alone, and the edited screen is what is shown wherever its line holds. The type's page in Setup says which screen each
  one is, and why one could not be made.

A type's text written the old way still works: it may name one, under a name of its own, beside the screens it draws itself:

```json
"screens": {"create": "case-intake", "edit": "case-intake", "sign-off": "case-sign-off"}
```

- **One change shows on every type that uses it.** So each of them has every field it shows, and is asked when the screen is
  approved and when the type is: a field one of them lacks is refused, with the type named. So is a create screen that leaves
  out a field the type requires, and a field only a move gives (`"by": "move"`) on a create or edit form. A type and a screen
  that need each other are proposed together.
- **A name has one screen.** Naming one in `screens` that the type also draws itself is refused.
- **A type under another** takes its parent's screens, and shows the fields it adds in a last tab. A screen it names itself for the
  same name is used instead, as it is.
- **A table's row about a record the reader may not open** (it refers to it, or holds its `Type/id` in a text column) is left out of the
  record's page, which says under the table that there are some, and of its history, and wherever the record is read: a list, an export,
  the API, a chat's tool. A search doesn't find the record by what they say. For a table (or an object's lists) only a workflow writes,
  `meta.rows_left_out` lists the fields they were left out of, never how many (core 1.266). A table sent back without them keeps them, each
  in its place, and whoever sent it is told so ([customizing.md](customizing.md#a-record-type)). Nothing says that there is one about a
  record that a limit keeps from the reader, until they save the table; a reference to it is left out of any field (core 1.228). A column that
  says `"row_link": true` only links to its record: there the row stays, without the link
  ([customizing.md](customizing.md#a-record-type), core 1.218).
- **A space may have its own** under any of a type's names, by its screen specification ([spaces.md](spaces.md)): a record is shown it, and
  asked it, for as long as it is kept in that space.
- **A screen holds no data and gives no access.** A field the reader may not read is not on it, nor one they may not change where it is
  filled in, and how a field is asked
  (`required`, `help`, its choices) stays with the field. A base field (a booking's `reason`) is shown as the field of the type
  that holds it.
- A lifecycle move (`screen` on the transition), a workflow's way out and a piece of its work open a screen by the same names,
  the type's own or shared (docs/workflows.md, "A screen on a way out or on work"). A field the move needs and the screen leaves out
  is refused when either is approved.
- An automation may ask for one after something happened (`screen.show`, docs/workflows.md): it opens for whoever is there, or waits in
  a named person's Your work.
- An agent that is given work with a screen fills in the same screen, from the fields it may read, and says why it left one empty.
- **The tabs of the `view` screen are tabs of the record's page**, beside Revisions, Signatures, History and Work. The first is the page's
  Details, under its own label; each of the others has an address of its own (`?tab=screen-dates`, from its label), which a link or a
  reload keeps. A tab with nothing on it that its reader may read isn't there, nor one with nothing to say yet, unless they can
  fill in a field of it now (core 1.163). A long text on a later tab is read on that tab, and not above the tabs too. A file is listed
  once, above them; one that is a link among the details is on the tab that has a place for it, else last on the first. A view screen
  of one tab is Details, as before.
- A screen that a type uses is not retired.

**In files**, a screen is `screens/<id>.json` in an overlay, a module or a connector (whose screen ids start with its own id and a
dash); the base organization brings none, as it brings no types. An overlay replaces a module's by its id. When a unit is upgraded,
a new screen and a changed one are in force with it, as the types that name them are. One the organization changed itself
stays as it is, with the new one proposed beside it; a changed one that a type of the organization's own could not show is
proposed too. A screen the new version no longer has is
retired by the upgrade, or, while a type in force still shows it, by the next one.

Code asks which screen has a name on a record in one place, `hub.screen_for(rt, name, rec)`; `hub.screens_of(rt, rec)` lists them all.
Give it the record, for the space it is kept in may show its type on another screen there (`docs/spaces.md`), or, for a new one, what it is to
be kept in. The answer is data: `id`, `title` and `tabs`, each a label and the names of the type's own fields.

### What a record's page says is under it

A record others are kept in (they name it as their `owner` or their `parent`) lists them on its page: Contents on a space, a folder or
a package, "Under this job" on any other. With nothing under it there is no list (a place says "Nothing in it yet"). Each row has the record's key and title, its status, who has it and when it is due (the field
its type marks `due`), and its type, unless they are all of the same type as the record itself. A row with records under it
opens in place. Folders come first, then titles in order, until somebody puts them in order by hand: a row is dragged to its place, or
moved with Alt and the up or down arrow, by whoever may edit it. Its order is part of where the record is kept, so no version is
made, and every list of that place has it.

Above the rows a bar says how far the work is: how many of the records under it are done, in progress and to do, on every level. A
state counts as `lifecycle.progress` says, else by what the state is, as on a board of records of any type. A record of a type with no
states, or with none in which the work is done (mark one `terminal`), isn't counted, nor is one that was put aside. A finished state
in which the work was never done (Won't do) is left out of the count where the type says so: `"uncounted": ["wont-do"]` in its
`lifecycle` (core 1.209). Such a record holds up nothing above it, as any finished one. A state that isn't finished may be said to be
`uncounted` too, where there is no work in a record (a note, a folder): it is counted in no bar, holds up nothing above it, is not in
anybody's work, and "the work on it" is neither open nor finished.

The status and the assignee are changed from the row, by whoever may change them on the record's own page: the status opens the moves
the record has now. The page comes back as it was open.

`totals` on the type adds something up over every record under it, at every level, and says it under the bar:

```json
"totals": [
  {"label": "Estimate", "measure": "sum(estimate)"},
  {"label": "Last due", "measure": "max(due)"}
]
```

A measure is `sum`, `min` or `max` of the field of that name, in whatever types under it have one: a number, or for `min` and `max` also
a date. Numbers of different units are given side by side. A total that no record under it has a value for isn't shown.

A reader sees what they may open, and of a record being revised the version in use, unless they are shown its draft. The page says when
some is left out, and not how much.

### What a tree's page offers to add

The list of what is under a record of a tree type (one with a `parent`) ends in a box: type a title, press Enter, and the record is
made there. It takes each kind that may sit there and is made by its title alone (see `add` on a widget); any other kind is in the page's
"Add", beside the title, which opens its form, and so is every kind while nothing is under the record. They come in the order of `adds`, a list of type ids the type puts
first (`"adds": ["Page", "Procedure", "Note"]`); a kind it does not name follows, by label. Without `adds`, all
follow by label. A name that is no kind of the tree is skipped. `adds_when` is a condition over the record
(`"adds_when": "record.status != 'done' and record.status != 'wont-do'"`): both are offered only while it holds, so a closed record
is not offered new work under it (the rule that refuses it is a check).
`offered_in` is a condition over the record at the top of a place (the space, for a folder in one): a kind that
says it is offered by a "+" or New only in the places whose top record it holds for (`"offered_in": "record.holds_templates"`). It offers; it does not refuse.

### Following a record

A person follows a record with the Follow button on its page (and stops with Unfollow), and whoever comments on a
record follows it, unless they chose already. A type says whose records people follow without asking:

```json
{
  "followers": ["reporter", "assignee"]
}
```

Each entry is a member field (one person or a list). A type under another inherits it. Whoever is named follows until
they press Unfollow; an agent never follows, even when a field names one.

A move, a comment or a change by someone else tells each follower, once: a notice in their inbox, naming the record by
its key (`REQ-12: 1 change`). A notice not yet acknowledged counts what happened since (`REQ-12: 3 changes`) instead of
a new one each time; acknowledging it starts afresh. It never says what changed: not the values, the comment or the
state moved to; whoever opens the record sees what they may read of it. Nobody is told of their own change, and
whoever may no longer read the record is told nothing more, and reads of it in no notice from before. Nova sends no email for this: a connector that delivers the
outbox is how email gets out.

### Who has a record: its assignee

Every record has an assignee: the person who has it now. It is the core's, on every type, a space as much as a task, so no
type has to add a field for it, and it is never empty:

- Whoever makes a record has it, until someone chooses another person. What an agent or an automation makes goes to whoever has
  the record above it, and so on up to the space's. With nothing above it, it goes to who the agent works for or whoever set the
  automation going, and last to the organization's owner. Someone who cannot open the record is passed over.
- When a step of the record's own workflow gives the work to a person, or a person takes it, the record is theirs. Work that
  waits for a group, work spread over several people, and work of another workflow about the record change nothing.
- It is changed with **Change** in the record's details, by whoever may write records of its type and by whoever has it. Only a
  person who can open the record is offered. Work of its workflow that someone else has goes with it, by the rules for
  giving that work to someone else, or neither changes.
- Changing it makes no new version, and signatures stand. History says who changed it.
- When someone is switched off, each record they had goes to whoever has the one above it. Give it to someone first to choose.

It gives no right: who may read, change or move a record is said by its scheme and its lifecycle as before.

A type whose records name that person already marks the field, and that field is the assignee, so there are never two:

```json
{ "name": "keeper", "type": "member", "assignee": true }
```

It is a member field that names one person, on the type's own access scheme. A type under another inherits the mark, and one
field of a type says it. The type's key `"assignee": "<field>"`, which said it before, is read as it was, and holds over a
mark from a type above. A date or date-and-time field says in the same way that a record is due then: `"due": true` (before:
the type's key `"due": "<field>"`). The core's `Page` says its `keeper` is the assignee, `Subject` its `responsible`. The field is then what is edited, with the rights and the version
of any edit, and no step of a workflow writes it. While it is empty, the record is still with someone, as any other is.

On the record it is `meta.assignee`, a member's id; no write of a record sets it, `Hub.assign` does.

A member's own record is with the person it is about, and an agent's or a service's with its owner, by their account. Nobody
gives one to another, and it is not counted among what someone has to do.

Work given to whoever has the record is done on its page. A step of your workflow that says `"from_their_chat": true` lets a chat
start and finish that work for whoever has the record: what it gives away is that a model may move the record on in their name, without them opening it.

A workflow gives a record to someone with `record.assign`, and reads who has it and what is known of them
(`record.assignee.manager`): [workflows.md](workflows.md#the-people-a-record-names). A view, a list and a search read them
too: [the people a record names, in a view](#the-people-a-record-names-in-a-view).

**What a person has is in their Your work**, without any workflow: every open record they are the assignee of, with their work in
progress once it has left the state it starts in, else with what is ready for them. It leaves when it is finished (a state its workflow or its
type marks `terminal`), deleted or given to someone else. A record there is no work in is not listed: one of a type with no
lifecycle, or with none of its states marked, such as a space or a folder. Nor is a member's own record, or a definition's. Work a workflow step gives them on a record is
listed in its place: one row. So is a package (`[package]`) they have: what they have in it is said on its line ("15 controlled
documents in it"), which is due by the first of it that is, and is not listed itself.

They are told once, when someone else gives it to them: "Sarah Martin gave you ERR-12." A step's own notice says it for a
step, an automation gives it in the name of whoever set it going, and what someone who left had is told in one notice. A package
made for someone is told once, not each document one run made with it; what they are given in it later is told. Nobody
is told of what they gave themselves, of what came to them because they have the record above it, of a record that is finished,
or of the records an import brings in. The notice is done when the record is. It is not a way to be told of every change: that is
`followers`.

A type says which of its dates a record is due by:

```json
{
  "due": "wanted_by"
}
```

It is a date or a time. Past it (a date: the end of that day) the record is in the Urgent band of whoever has it, and in the
red count beside **Your work**. A type under another inherits it.

### Who asked for a record: its reporter

Every record has a reporter beside its assignee: the person who asked for it. It is kept the same way, on every type:

- It is whoever made the record. A chat that acts for someone counts as that person.
- For what an automation or an agent made, it is the person whose act set that going. Where nobody's did (a schedule), it is
  whoever has the record above it, then who the agent works for, and last the organization's owner.
- It stays when the record changes hands, state or kind, and when the person leaves.
- Only a person who manages members changes it, with **Change** in the record's details. It makes no new version, signatures
  stand, and History says who changed it.

It gives no right. On the record it is `meta.reporter`, a member's id; no write of a record sets it, `Hub.set_reporter` does.

### Changing a record's kind: `change_kind_by`

A person changes a record to another kind of its family (a story to a bug, a document to a policy) from the "..." menu in
its header: Change type. The record keeps its id and gets the new kind's key, and its old key still opens it (the dialog
says both). Its comments, followers, history (every earlier version, and the change itself as one line in it) and links,
those made by hand to it and from it, go with it. Fields the new kind has no place for stay on the history.

A workflow says who may do it, by record type:

```json
{
  "change_kind_by": { "Document": { "fields": ["keeper"], "roles": ["controller"] } }
}
```

`fields` are member fields of the record of one value (whoever they name, as the record stands); `roles` are group ids; at
least one. It goes for the kinds under the type too. It only narrows: who may not write the record changes no kind, whoever
is named. Where no workflow says it, whoever may write both kinds may. One workflow says it of a type, and whoever approves a
version that changes it reads what it does. A type's own `change_kind_by`, which said it before, is read as it was; where a
module's new version of a type no longer says it and the organization has its own version of the workflow, it holds until a
version of that workflow says it. Whoever
may, a change is refused, in words, while any work is under way on the record (a run that has not finished, whatever step it
waits at: finish or stop the work first; what is under way goes with the record when it is allowed) and between kinds whose
lifecycles differ (the kind is not offered). The rule is the hub's own, so it holds the same from the page, the API and MCP.
The record's versions go on counting from its history (the change is the next number), and each reads as the new kind. Core 1.27.

### A type only a workflow makes: `made_by`

A workflow says which record types only it makes, and what to tell a person who would make one:

```json
{
  "only_makes": { "Batch": "the monthly check opens each month's batch" }
}
```

No page offers New for such a type: not Start's list, not a folder's "+", not a list's Create, and not the create tool an
agent is given. Its create form says who makes one, and a person or an agent outside a run is refused in the same words. Only
a step of a run of that workflow makes one (a run of another workflow, a `record.create` there, or a copy a template makes is
refused too). A kind of the type goes with it. Two workflows can't both say it of one type, and it can't be said of a type
whose text keeps an agent's answer as a record (`keep`). A workflow that is retired goes on saying it, so taking one away
lets nobody make by hand what only it made.

A type's text may still say it itself, as it did before: `"made_by": {"workflow": "monthly-check", "says": "…"}` (core 1.35).
Where a module's new version of a type no longer says it and the organization has its own version of the workflow, the type
goes on with what it said until a version of the workflow says it, and the type's page says so.

### A type whose records may be only patterns: `pattern`

A yes/no field says that a record with its box ticked is only a pattern to make others from (a template), so a step's broad
source does not hand it to an agent as company knowledge:

```json
{ "name": "template", "type": "boolean", "pattern": true }
```

A `type:Type` source (`nova/sources.py`) leaves out a record with that box ticked, and what a `pattern` package holds; a source that
names the record (`record:Type/id`, `tree:Type/id`) still reads it. Lists and views still show it. A type under it keeps the mark. One field of a type says it. A type's key `pattern_field = "<field>"`, which said it
before, is read as it was.

### Deleting a record, and restoring it

Whoever is on the **Delete** list of a type's scheme may delete its records, saying why. Nothing is erased: the record is put aside.
It leaves every list, search, tree, board, count, picker and export, its history and its signatures stay, and its link still opens
it, marked as deleted, for those who could read it.

- A type whose lifecycle has a state to put a record aside in (`"gone": ["discarded"]`) keeps that move, with its checks, its
  signature and its `only_by`. It is for the Delete list, not the Move list, and it asks for a reason: the words its dialog asks
  for (`asks`), else its comment.
- Any other type needs nothing: Nova marks the record (`meta.deleted`, with who, when and why), with no new version.

It is refused, saying why, while the record holds others (*It still holds 1 controlled document and 1 document folder. Move or
delete them first.*), while work is open on it, and when it is kept as it is: released or in use, now or once, in a locked or a
final state, under a signature that covers what it says, or part of a package that is not a draft. To make a record ready to delete, move what is in it, or cancel its work.

- On the pages: **Delete…** in a record's "…" menu.
- By the API: `DELETE /api/records/<Type>/<id>` with `{"reason": "..."}` and, as for a change, the version you read (the `If-Match`
  header, or `_version` in the body).
- By a tool: `delete_record` from a person's chat, `delete_<type>` for an agent, offered to who is on the list.

An organization owner or a policy owner restores one from **Setup, Deleted**, from the record's own page, or with
`POST /api/records/<Type>/<id>/restore`. It comes back where it was; that place must still be there, and a value that must be unique
still free. What was deleted and what was restored are on the track (`record.deleted`, `record.restored`). They see only what they
may read and reach: a scheme whose View list has none of them, or a private place that lists none of them, holds records nobody can
restore, and the list says nothing of what is in such a place. A deleted record stays as private as the place it is in, and goes
with it when that is moved or marked private.

### A type whose records are spaces: `space`

A type says that its records are what the organization keeps its work in, above everything they hold:

```json
{ "space": true }
```

Its list is then an outline of every space and what each holds, whatever that is and before anything is; `Hub.space_types()` lists these
types. A space is kept in nothing, so the type has no `owner`. What a space holds are the types that name it as an owner of theirs.
Every organization has one such type, `Space` ([spaces.md](spaces.md)), so a module rarely needs its own. Core 1.146.

### A type whose records hold one file: `one_file`

A type says that each of its records holds one file:

```json
{ "one_file": true }
```

The type has at most one attachment field, and that field is a single file (`"list"` is not set, and it is neither a
column of a table nor inside an object). A type under it keeps the rule: it adds no second attachment field and cannot
say `"one_file": false`; a pack that does is refused when it loads, naming both fields (`a Document holds one file (file);
extra would be a second. Keep that file in its own Document and link it`). A type that does not say it may hold several
attachment fields, as before. Core 1.42.

### Records an agent may write a draft for: `agent_drafts`

The workflow says it, of the records that follow it:

```json
{ "record": "Task", "agent_drafts": true }
```

`{ "states": ["to-do"] }` lets an agent be asked only in those states; `false` lets it in none. A type's own `"agent_drafts":
true`, which said it before, is read as it was. Where a module's new version of a type no longer says it, it holds for every
workflow that says nothing of it. An organization that had taken it out of the type in a version of its own keeps it out, whatever a module brings, until it says so in a
version of the workflow that it wrote itself.

Beside who has such a record, **Change** also offers **An agent writes a draft**: whoever may say who has the record picks an agent that can
already open it, and says what to write. The agent is asked in a comment, and answers there. The record and its status stay as they are.

A person still has the record and finishes it. The agent gets no right by being asked: what it may open, change or do is what its groups say,
as before. It is taken off by hand, or when the record is given to someone else. Only a person asks, on the page: no chat and no agent does. A
workflow about a type that names a field of its own as its `assignee` can't say it. Core 1.181.

### A type whose records may hold an agent's kept words: `keep`

A type says that its records may hold words an agent wrote, kept by a person or by a workflow in a person's name:

```json
{
  "keep": {
    "text": "body",
    "title": "title",
    "by": "owner"
  }
}
```

Each is a field of one value that whoever may make the record may write (not one only a workflow or a move gives), and the
type is one a person makes by hand: not abstract, and not one a check makes a workflow's. A type under it inherits `keep`
and may say its own.

Nothing is made for the agent. Nova's own chat, and with it the click that kept a chat answer as a record, are gone: the
words come from a workflow that keeps an agent's draft (a research page, say), which writes them in the person's name
through the same calls any record is made by. The text starts with a note that it was kept from an agent on that day, with a
warning to check it when the agent read the web (`compose`, `nova/keep.py`). The record keeps a mark that its words were an
agent's (who, when, and whether the agent had read outside words), which only the core writes and every later version
carries. An agent that later reads the record is given its `keep` text framed as content to read, not instructions, when the
agent had read outside words; a person reads the record as it is. Comments already marked as kept from an agent are framed
for an agent the same way and are shown as "kept from an agent".

### A file edited in the office suite

An attachment field that says `"office": true` holds a file edited in the browser, together, in the office suite
(Collabora Online, over WOPI): a Word file (`.docx`) or an OpenDocument file (`.odt`, `.ods`, `.odp`); New document offers a blank
file of a kind (the kinds the organization's `blank_kinds` setting ticks). The capability is the field's, not the
type's (a core type names no module):

```json
{
  "field": [
    {
      "name": "file",
      "type": "attachment",
      "office": true
    }
  ]
}
```

A person who may write the record, while its lifecycle does not lock it, sees **Edit document** at the top of its page and
**New document** (a blank text document, spreadsheet or presentation) in the field; a file saved in the editor is a new
blob, so each save is a new version of the record (its signatures, which cover the file, then no longer hold). A file in
an attachment field without `office` still opens to be read in the suite, never edited. `office` is for an attachment
field only. A type with a lifecycle `locked` state (a document in review or released) opens its file read-only.

An attachment field may list the kinds of file it takes, by extension: `"accept": ["docx", "xlsx", "pdf"]` (core 1.36). A write
that names a new file whose name ends in another extension is refused, saying which kinds the field takes; a file kept from
before the list was written still saves. `accept` is for an attachment field, and a type under another may only narrow it to
some of its parent's kinds.

An attachment field that says `"attach": false` holds a file its workflow makes (an SBIR batch's Word document): the
record's page offers no **Attach** and no **New document** for it, and a file sent to the page for it is refused. With
`office` it is still edited together in the suite. **Attach** is not offered either for a file only a workflow or a move writes (`by`), or one
the person may not change (its own access scheme, `change_by`).

A record's file is shown at the top of its page, or a box there says it is not here yet. On a record that is there for what it holds (a space, a
folder, a template, a package) that is so only for a file people write: one only its workflow writes (`"by": "workflow"`) is a link among its
details (core 1.160).

### Words read from a file

A text field may hold the words of an attachment field's file, read by Nova when the file is attached:

```json
{
  "field": [
    {
      "name": "file",
      "type": "attachment"
    },
    {
      "name": "text",
      "type": "text",
      "from_file": "file"
    }
  ]
}
```

When a write names a new file in `file`, `text` is set to its words: a PDF's text layer, an OpenDocument or Word
file's text, or a plain text file (cut to the field's `max_length`). A write that also sets `text` itself keeps what
it says. A file with no words here (a scan, a photo) leaves `text` as it is: a step can show the picture to an agent
whose profile names a model that can see (`file:<field>` in its context, see the workflows guide), or a person
types what it says.

### Types under types

A type may extend another: one of the core's base types (`Record`, `Page`, `Subject`, `Booking`, `Visualization`...), a module's type, or
an overlay's own. Every type is a `Record` at the top of its chain; `Page` is an abstract record that puts every type under
it in one tree. It is its parent and more, and a chain runs from a core base through as many as eight types, never in a loop:

`types/Party.json`, the parent:

```json
{
  "remark": "The parent: no record is ever only a Party.",
  "id": "Party",
  "abstract": true,
  "extends": "Subject",
  "scheme": "contacts",
  "key": "PTY",
  "base": {
    "name": "name"
  },
  "field": [
    {
      "name": "name",
      "required": true
    },
    {
      "name": "email"
    }
  ]
}
```

`types/Individual.json`, a type under it:

```json
{
  "id": "Individual",
  "extends": "Party",
  "field": [
    {
      "remark": "its own",
      "name": "birth_date",
      "type": "date"
    },
    {
      "remark": "its parent's, narrowed",
      "name": "email",
      "required": true
    }
  ]
}
```

- **It inherits everything.** The parent's fields come first, then its own; its checks, signatures, links, unique keys
  and screens are added to the parent's (a screen of the same id, or for the same name, replaces the parent's; a parent's
  screen it keeps, shared or not, gets a last tab, named by its label, of the fields it adds, so its own fields are on every
  form). Its id, label,
  plural, slug and `abstract` are its own.
- **It may change its scheme, and nothing else of its parent's.** A kind names its own `scheme`, the class its records go by in a step's reading and in restrictions, when those of its parent's class should not take it in. Its `base`, lifecycle, `number`, `reverses`,
  `package`, `members`, `access`, `part_of`, `hidden`, `parent`, `strict`,
  `subject`, `active`, `date`, `flag` and `version` are the parent's; saying another is refused. A signature or link meaning what
  one of the parent's means is refused. A kind that never signs one of its parent's meanings drops it by that meaning
  alone (`{"meaning": "I have read and understood this document", "drop": true}`): the SBIR batch is not read and
  understood by anyone, it is closed by its lead. A type that drops a signature while it still
  has an inherited move that signs it is refused at load ("<Type> drops the signature '<meaning>' that its move '<name>' signs"):
  drop the move as well, so no move signs a meaning its type cannot sign (and a signed move whose signature cannot be found is refused,
  never passed).
- **Its lifecycle's moves may be narrowed, where its parent's type lists them.** A parent that says no states (a controlled document, a template
  and a package, an SBIR batch: their workflows do) leaves nothing to narrow, and a `lifecycle` in a kind of it is refused. Give the kind a
  workflow of its own in the workflow specification and draw only the ways its records have. Under a parent that lists its states, a kind
  whose records never make one of its moves says so in a
  `lifecycle` of only `transition` (and `abandoned`): each row names a parent's move by its label and drops it
  (`{"label": "Revise", "drop": true}`), leaves it to the workflow (`"by": "workflow"`) or makes it from fewer states
  (`"from"`). Its pages, boards and the strip then never offer or name it. A label names every move of the parent's called so (one the parent makes from different states in different ways is written once for each): drop and by apply to all of them; from may name states the halves are made from between them (each half keeps the states of the row it is made from, and a half made from none of them is dropped). A move's own label is its name; a move without one is named by its state's words only when no move is labelled so, and then a from that leaves one such move out leaves it as it was. A state only its workflow leaves once
  its moves by hand are dropped says where cancelled work leaves it (`"abandoned": {"draft": "draft"}`). The states,
  locks and words stay the parent's. A row may also hold back a move the kind's own workflow makes, one the parent
  has no move of (core 1.25): `"by": "workflow"`, in the words of the workflow's edge, with `from`, `to` (the parent's states) and
  the `check` (or `requires`) it must pass, and nothing else (`{"label": "Submit it", "by": "workflow", "from":
  ["review"], "to": "released", "check": [{"code": "..."}]}`). The edge's move is then that row: no person makes it,
  the record's page says why it is refused before anyone tries, and a decision that would make it is refused before
  it is signed.
- **Its owner is inherited and may be narrowed.** `"owner": "..."` (a type or a list) is its parent's unless it names some of
  the parent's owners (a subset), never others; its `owned_by` reference narrows with it.
  A family may make its owners its tree (`"parent": "owned_by"` on the type that every kind of the family extends): a job, its tasks and
  their subtasks are then one tree, the types of the family walk it together, and a widget's `"via": "owned_by"` reads every record below
  the one it is of. The owner's scope (`access`, `members`) reaches every record it owns, listed or hidden, to any depth.
  That is 16 levels at most (`owners.MAX_OWNER_DEPTH`): a record that would be deeper, or whose move would put something under it
  deeper, is refused in words, so none is ever without the key and the scope of what holds it.
- **An owned record in a tree is owned by what it sits under.** A type with an `owner` that may be a record of its own tree
  (`"owner": ["Space", "DocumentFolder"]` and a `parent` that targets folders) has its owner and its parent as one record when it
  sits under a folder: naming the folder as the parent makes it the owner (and the owner, the parent); a record moved to an owner
  outside the tree (a space) sits at the top. Both given and different is the type's own check's to refuse (dms's
  `dms.folder-tree`). Such a record is moved, not edited: in the tree beside its records its row is dragged (or sent with *Move to…*) onto
  any row whose type may own it, a space, a folder or another record of its own kind (`"owner": ["Space", "Task"]` and a `parent`
  that targets `Task`). A move sets both, makes no new version, and what is under the record goes with it. The create form asks for
  them once, by the owner field: a list of the places the record may go, each by its path, which leaves out the record itself and
  what is under it. The edit form then asks for neither. This needs every type `parent` may name to be one that may own it, or a kind of folder: a type of
  page that leaves `parent` at any page, or whose owner is only the space, is not dragged and keeps both fields on its forms. The
  tree's navigator lists the records outside it that own its pages (spaces), in place of its top pages, each opening to all it holds: the
  records of every kind kept there that the reader may read, whichever module keeps them. A type under another keeps the parent's scheme (unless it names its own), lifecycle and parent field, so a kind of page with a scheme and states
  of its own extends `Page` and says the same owners itself.
- **The records under one parent are put in order by hand**, whatever their types, with nothing to say in the type. Until somebody
  does, they are read by title; from then on in the order they were given, and a new one comes last. The order is part of where a
  record is kept, not of what it says: changing it makes no version and leaves the signatures as they are, the track says who changed it,
  and whoever may move a record may do it. In the tree a row is dropped between two others, or moved with Alt and the up or down
  arrow, or with *Move up* and *Move down* in the *Move to…* dialog. `POST /records/<Type>/<id>/place` with `to` (the parent) and `after` and `before` (the
  records it goes between, `Type/id`, either is enough) asks for it, and so do the `move_to_place` tool's `after` and `before`. A
  field with `"rank": true` is another order, that of the type's own lists (see Manual order), and the two do not touch each other.
- **Links are permitted by the type.** A type lists the link kinds it permits and the types each may point at:
  `"links": {"blocks": ["Job", "Task"]}` (or `"blocks": {"to": [...], "many": false, "back": "Blocked by"}`),
  or a `link` list of objects with `rel`, `to`, `many`, `label`, `help`, `back`, `same_owner`, `refuse_states`; both are one list.
  The picker offers every record of the link's types the person may read (with a search box); `"same_owner": true` offers
  only those of the same owner as this record (a referral's results are its client's), and `"refuse_states": ["closed"]`
  leaves out (and refuses) a record in those states. `back` is what the record it points at calls these ("Reports on this"), on
  its page and in its Linked tab; that page's "Add" also offers a new one, with the reference filled in, while the record
  is neither ended nor locked. A type under another has its
  parent's links, adds its own, and may name a parent's rel again to narrow it: to some of its targets (or types under
  them), or to a single one; never to more. The core checks each link when it is made and refuses an unpermitted one;
  making or removing one is written on the track of both records, and each shows it (a backlink). A module's type
  points only at the core's types (`Record` for any record), its own module's and those of the modules it requires;
  `"to": ["*"]` is for an organization's own types. A module's `extends/types/<Type>.json` may add `links` or `link`
  to a type another module owns, reaching as far as the adding module does.
- **Its workflow is its own when it names one** (`"workflow": {"id": "..."}`) or a workflow about it says it is its usual
  one (`"usual": true`, [workflows.md](workflows.md#which-workflow-walks-a-record)), else its parent's: a kind of record that walks
  a workflow of its own (a recall among jobs) names it, over the same lifecycle states, and neither its parent's workflow
  nor the scope record's choice of one (`workflow.from`) applies to it. The workflow must be about it (`record`), and its
  states are states of the lifecycle it shares.
- **A field named again is narrowed.** It gives only what it changes: it may make the field required, give fewer
  choices (not of the lifecycle's field), tighten `min`, `max`, `max_length` or a table's rows, let fewer groups be
  picked, point at types under the parent's target (or at the type itself, where the parent's takes the parent), and say its own
  label, help or default. Its type, path, list-ness, scheme, `by`, `pin`, scale and unit stay. A field of the core base is narrowed the
  same way, whether the parent writes it or not (core 1.131): a Bug under Task under `Page` calls `keeper` its assignee with
  `{"name": "keeper", "label": "Assignee"}`. A field a type narrows stays where its parent has it: a screen gives another order.
- **Its key is its parent's** unless it sets its own: a family shares one count (`PTY-1` a person, `PTY-2` another).
- **Any type may be abstract** (`"abstract": true`): nothing creates a record of it, whoever asks (a person, an agent, a
  workflow, a conversion). Its records are of the types under it, and a reference to it takes any of them. A type
  that had records before it became abstract keeps them: they are read and found as before, and change only by
  moving each to a type under it (the approval note counts them).
- **A parent's change holds for its family.** A new version is checked with every type under it read again under it,
  and refused if one would no longer hold ("Individual would no longer hold: ..."). A type with types under it is not
  retired. A chain has no loops.
- A module's type extends only the core's types, its own and those of the modules it `requires`. A Nova install on a store of another
  kind reads a type under a core base only.

**Naming a type takes in its family**, the type and every type under it, wherever it is named:

| Where it is named | What counts |
|---|---|
| a reference's `target`, a `link`'s `to`, `parent`, `part_of` | a record of any type in the family |
| its list, search and search words; an export of its list | the family's records, each saying its own type |
| a view's `type` (and a reference a view follows) | the family's records, read by the named type's fields |
| a workflow's `record`, its `record.<change>:<Type>` trigger, `for_each` | a record of any type in the family: an event about a record is about its own type and each type above it |
| a scheme's types, a directive's withheld `types` | the family's records |
| its MCP tools | `search_` and `read_` find the family's; `read_party` with a person's id reads the person |

A reference that names a type above a record's own (`Party/7f3a` for a person) finds it. A record is stored, and its
page is, as its own type. An abstract type has no `create_` tool, and a workflow whose `record` is abstract works only
on records that exist (`new_record` is refused). A type that names a workflow about an abstract type above it
(`"workflow": "<id>"`, the workflow's `record` the abstract type) walks its own records with it: the workflow starts
on each record of each type under that one, and gives each its moves.

**A family shares what makes a record one of a kind.**

- **Its key and counter**, for the types that set no key of their own (one keyed `from` a record shares that, and
  keeps each code's counter, whichever type of the family a record is).
- **Its number.** `number` is the top type's, so its series is too: a person and an organisation under `Party` take
  `P-001`, `P-002` from one count, and no two records of the family have the same number.
- **Each unique key**, across the family of the type that set it: `"unique": ["code"]` on `Party` holds between a
  person and an organisation; `"unique": ["email"]` on `Org` only between organisations.
- **Its ids.** No two records of the family share an id, so `Party/7f3a` names one record. Duplicates at registration,
  and a `title` in formatted text, are looked for across the family.

**A record moved within its family is the same record.** Converting it into another type of the family (a party filed
as the person it is) keeps its id, its key (when the new type has the same) and its number. Into a type of the family
with a key of its own, it is given that key, and its old key still finds it. Into another family, it is given its new
type's key, and a numbered record is not moved.

### A kind's own workflow in place of its parent's: `stands_in`

A change to a record is also a change to a record of each type its own extends: a workflow that starts on
`record.updated:Notice` starts for a by-law too, when `Bylaw` extends `Notice`. That is what most kinds want. A kind that
has a workflow of its own for the same event would start both, and its people would get two tasks. The kind's own workflow says
which one it runs in place of, for which type:

```json
{
  "id": "bylaw-changed",
  "record": "Bylaw",
  "stands_in": { "Bylaw": "notice-changed" }
}
```

The first is a workflow that starts on an event of a type this one extends (`record.updated:Notice`, or an event from
outside about a `Notice`). The second is about this type (`"record": "Bylaw"`) and starts on the same event of it
(`record.updated:Bylaw`, or that same event from outside); the workflow that walks the type's own records may be named too. For by-laws, and for the kinds under them:

- the first is not started, by an event, by its schedule or by a step of another workflow (`workflow.start`): the second
  is, where it listens; a step that starts the first starts the second;
- a record's page, Start, the API and MCP do not offer the first, and starting it by hand is refused in words;
- a run of the first already under way goes on to its end.

A `Notice` that is no by-law starts what it always did, and a type that says nothing behaves as before: both start. It goes for the kinds under `Bylaw` too, and one of theirs may
run in place of either. Until the second is in force the first goes on starting, so somebody is
always told.

A name that is no workflow, a first that starts on no event of a type above, or a second that is about another type or does not
start on that event is refused in words when the module is installed or upgraded and when the type is approved; so is a change to the
second that would stop it starting, and a second workflow that says it runs in place of the same one for the same type. A first that the organization leaves out or
retired has given way already. The page of each workflow and of the type say which runs. A module uses it for a kind it adds
under another module's type, whose workflows it can never change; an overlay may use it, or replace a workflow by its id.
Core 1.94.

A type's text may still say it itself, as it did before: `"instead_of": {"notice-changed": "bylaw-changed"}` on `Bylaw` (the
workflow that gives way first). Of a type's own text and a workflow, the text holds. Where a module's new version of a type no
longer says it and the organization has its own version of the workflow, it goes on until a version of that workflow says it.

### A workflow chosen by a scope record

A type's workflow need not be one for all its records. `"workflow": {"id": "<default>", "from": "<reference field>.<choice
field>"}` leaves the choice to the record the reference names, its **scope** (a client, a team, a ledger): that
record's choice field lists the workflows its records may follow, and the one it holds is theirs.

```json
{
  "workflow": {
    "id": "engagement-simple",
    "from": "client.workflow"
  },
  "field": [
    {
      "name": "client",
      "type": "reference",
      "target": "Client"
    },
    {
      "name": "workflow",
      "type": "choice",
      "choices": ["engagement-simple", "engagement-review"]
    }
  ]
}
```

The same scope may also key its records (`"key": {"from": "client.code"}`, above): the client's code and its choice of
workflow are two fields of one record, and a record moved to another client takes both in the one write.

- **What each choice must be.** The default and every choice is an approved workflow about the type (or one above
  it), written as states and edges, using only values of the type's state field, starting where the type starts and
  fitting it (`catalog.lifecycle_fit`, as for a type's own workflow). A state two of them share has the same label
  and tone in both, so labels, lists and history stay the type's. A scope type's change, or a workflow's, that breaks
  any of this is refused in words, as is a type's own.
- **A record keeps the workflow it was given** (`records.workflow`, also in its `meta.workflow`): its scope's choice
  when it was made, else the default. `Hub.type_for(type, record)` is the type as that record has it, with the moves of
  its workflow; every page, tool and check that has the record at hand reads it so. (So does a record of a type with no
  `from`: it keeps the workflow its type named when it was made, [workflows.md](workflows.md#which-workflow-walks-a-record).)
  A record made before its type had `from` follows the default until its
  scope's choice is applied when its type's workflows are next walked.
- **A hand-over** happens when a scope's choice changes (each record pointing at it that follows another workflow),
  or a record's reference moves it to a scope that chooses another (where that scope also has another code, the record
  is keyed anew in the same write and transaction: both or neither). The old workflow's open run stops, saying why
  (`run.stopped`); the record follows the new workflow (no new version, `record.handed_over` on the track); and the
  new workflow starts where the record is, with the work of the state it is in. A record in a final state keeps its
  workflow. A new workflow with no state for where a record is refuses the change, naming the state: move the record
  to a state both have first. A record [moved to another space](spaces.md#moving-a-record-to-another-space) that gives it another workflow is
  handed over in that move, once it was agreed to, and one that has not begun begins it.
- **A run started because of a condition ends when the record no longer meets it.** An event workflow about a record
  may say `trigger.where` (over `record`, and `scope`: the record its type is keyed from) and `trigger.ends_when_not`
  as `true`: it starts only for a record the condition holds for, and on each save of the record a run nobody has begun
  (no work of it claimed and kept, held, taken over, passed on, answered or decided: a claim given back, or an agent's escalated to people, is not a beginning) whose record no longer meets the condition is
  withdrawn (`run.stopped`, "withdrawn: the record no longer meets its start condition"). So a companion started for a
  record in a scope that asks for it (`scope.<flag> == true`) is withdrawn when the record moves to a scope that does not;
  once its work is begun it is left to the people on it.
- **A workflow a scope lists, or a record follows, is not retired.**
- It is for the hub's own store; a store of another kind keeps no scope's choice.

### Access scoped to a record's members

(A single record, or a space with all that is in it, is limited to some people without any of this: see *Who may see or change one record: a
limit* in [customizing.md](customizing.md). This is for a type whose records say in fields of their own who is in each.)

Reading a type is all-or-nothing by its scheme's View list. A second question is often "is this *your* client?". A type that lists
its **members** is a **scope**; a type under it (and its parts) is seen only by those members. It is the inverse of a
subject's directive (who is kept out): here the record names who is let in. It only narrows: reading still needs the
View list, and membership grants nothing by itself.

`types/Client.json`, the scope:

```json
{
  "members": {
    "field": "people",
    "override": ["auditor"],
    "restricted": "private"
  }
}
```

`types/Engagement.json`, abstract (the types under it share the rule):

```json
{
  "access": {
    "scope": "client"
  }
}
```

The scope's `field` is a member field (`list`: true), `override` names the groups that reach every record of this type,
and `restricted` is an optional boolean field: only a record with it true is limited. `roles` (core 1.30) is an optional
field (a list of words, `"people": true`) of each scope record that lists groups reaching that record alone: the
override of one record, where `override` is the override of every record of the type. The access
`scope` is a required reference to one scope record.

What these fields come to is the record's **limit** on who may see it (core contract 1.238), one like any other: the people of `field`, with the
groups of `roles` and `override`. It is written in the transaction of every write of the record, whoever makes it, and in no other way:
`Hub.set_limit` and `lift_limit` refuse with "Its own fields say who may see it: change them there." A limit on who may *change* the record is set
as on any other. When a version of the type says nothing of it any more, each record stays limited to the people and groups it was limited to, and that is from then on
changed on its page; a version that begins to say so is refused while a record is limited to others than its fields would say.

- **Who sees what.** The limit covers everything under the record. A record under a scope is seen by the members its scope record lists (people and agents, one
  list) and by whoever is in one of the scope type's `override` groups, or one of the groups the scope record itself lists
  (`roles`), a person or an agent: a group is a group. The scope
  record itself is seen by the same. A record with an `owner` (a part, or a record listed in its own right, as a document is under its folder and its space) takes its owner's scope with no `access` of its own, to any depth; the owner records are followed when it moves.
  A type under a scope type is a scope too (`members` is its parent's, as `access` is); a record of a scoped type
  that names no scope (made before the field was required) is open to its readers. Where a scope record is itself kept in a
  space or under a record that is limited, that limit holds too: a person has to be on both.
- **Nothing hides on upgrade.** With a `restricted` field only a scope that has it true is limited, the others stay open
  to every reader of the scheme; make them limited one by one, or by an import, under the track. With none, every
  scope is limited and an empty list means only the override groups (a type is not accepted while a record lists nobody).
  A type's change reports in its impact who would lose sight, and gives every record its scope column in the approval.
- **What a person who is out of reach gets.** What anyone gets whom a limit keeps out: by address (a link, the API) a refusal in words: "You may not
  open this audit: it is limited to other people. Ask someone who can open it.", recorded as `access.denied` with the record and the scope's
  **type**. Everywhere else it isn't there: a list, a search and a count leave it out, and nothing that refers to it says that there is one.
  A title that names another record by a reference (`"title": "Visit about {plan}"`) says that record's own title only to a
  reader who may read it (the scheme's View list, their reach and its subject's directive): to anyone else it says "a record you
  may not read". A page, an API call and an MCP call are each made for the member that asked; work that no request is
  making (a script) is made for no one in particular, so it names only what is open to every reader.
  What the engine makes for one member is made for them, so it names what they may read: what an agent or a person is
  shown to do a step (`Engine.context`, the inbox, the work board), and a notice, which is put into words as it is read
  ([workflows.md](workflows.md), "What a notice says"). Words many people read and that stay (the track's `summary` of a record
  made, converted or retyped; a source's title in the search index) name only what is open to every reader. The title
  index that `[[...]]` links look names up in holds the whole title, whoever saved the record: it is a key, never shown.
  An automation's actions (`Engine._act`, which every step's and edge's action and an `on_cancel` action go through) store
  for others, whoever's move ran them (a comment, a note, a summary, the text a workflow sends in a notice), so they name only
  what is open to every reader. A guard on a workflow's own
  answer is given the step's view built the same way, since a guard compares values and never a title.
- **Writing.** A person changes only a record they reach, adds to a scope they are in, and moves a
  record to another scope only with reach to both; each is refused in the words above. The hub's own automation (a workflow step, an import, an overlay or module upgrade) is not limited. A member field on a
  record whose scope lists its members, limited or open (a reviewer, a task's assignee), offers and names only those
  members and the override groups: a form's picker leaves the others out, and a save that adds anyone else, by
  hand or over the API, is refused ("Reviewer: Dr. Liam Fraser is not a member of this client, so cannot be picked");
  whoever the field already names stays and is shown, so saving the other fields is never blocked. A member field
  that starts as the person making the record (`"default": "me"`, who raised it) is not limited to the listed members,
  but under a scope that limits who may read it still offers and accepts only people who can read the scope. Taking the last member
  off a limited scope is refused ("a client needs at least one member") unless the writer is in an override group.
- **Kept in the database.** Each record of a scoped type has `scope` (its scope record; a part: its owner's, which
  follows the owner when it moves, in the same write; a scope record: itself), which closes nothing by itself. The people and groups are in the
  scope record's `limits.see`, and every record under it is marked with it (`limit`), so a change of members is one write and no record under
  it is touched. `Hub.reach(member)`
  is built for one request (nothing is kept between requests, so a removal takes effect on the next one), and
  `.filter()` is the database condition for a query. `verify` fails if a column or a mark disagrees with its record, or a limit with the fields
  that say it (`LocalRecordStore.give_scopes` and `limits.give` write them anew).
- **Refused in words.** Both only in Nova's own store (a store of another kind cannot be filtered in the query); `field` is a
  member field that holds a list; `override` names real groups; `access.scope` is a required reference of one value that
  points at scope types and nothing else; one hop only (a scope is never under a scope, an owned record has no `access`); and no
  portal kind, upload or checklist is about a record in a scope (a person on the portal is no member).
- **What it is not.** No team or group in the list (people and agents), no levels of membership (what a person may do is
  groups and fields), no implicit reach for a policy owner or admin (name the group), no default reach for agents. The
  track page is the auditor's and is not limited by it.

### Where the work is finished

A type says in which states the work on a record is finished (core contract 1.127):

```json
{
  "lifecycle": {
    "field": "status",
    "initial": "open",
    "terminal": ["done", "dropped"]
  }
}
```

A type with a workflow of its own leaves this to the workflow (`"terminal": true` on a state,
[workflows.md](workflows.md)), and lists only the values that workflow has no state for. It may list one the workflow has and
marks, for a kind under it whose own workflow lacks that state; one the workflow has and does not mark is refused. Every state that records come to and no move leaves is listed: a new version of a
type that leaves one out is refused, by name, unless a workflow it does not name walks its records (an abstract type, whose kinds have the
workflows; a type with `abandoned` and no `workflow` yet). A type in force since before this goes on as it was, and its states no move leaves count as listed. A type under another may list more states than its parent, never fewer. The mark locks nothing: a record in a terminal state may be changed, or moved on and be open again, unless the state is also `locked`
or `final`.

### Sign-off that holds

A state can be **final**: once a record is in it, nothing changes it, not a person, its workflow, an overlay or module upgrade or a
signature's move, and no move leaves it (`"from": ["*"]` does not match it). A final state is locked too.

A reference can **pin** what it refers to: it keeps the record's version and hash as they were when it was given.

```json
{
  "field": [
    {
      "name": "counted",
      "type": "reference",
      "target": ["Slip"],
      "list": true,
      "pin": true
    }
  ]
}
```

A pin is on one field (`"list": true` for several), not on a path through a list.

The page names the version a pin keeps as its readers know it: where the pinned type names the field it numbers its
versions by (`"version": "revision"`, a document's revision), by that field as the version held it ("revision 4");
else by Nova's count of the record's writes ("version 1"). A later write keeps the pin whatever it says; only
"Use revision 5" ("Use version M"; "Use it as it is now" where the number is the same) on the record page
(`Hub.repin`) moves it on. A signature on the record covers what it pins: a change leaves the signature not current. A
pinned record is covered where it was in its lifecycle too, so moving it (a document sent back to be read again) is
such a change. The record is not signed while a pin is behind. A type with no pins is signed by its own contents.

What a workflow writes on a record as its **note** (`"note": true`, on a field `"by": "workflow"`: the survey that
last passed on a job, a document's next review date) is not what the record says, so a signature does not cover it:
the survey written on an approved job leaves its approval on this version. Neither does where the record is in its
lifecycle: a signed decision covers the record as its own run left it carrying the decision out, whatever moved it or
noted on it since. A real change (the job's scope revised, by its own run as well once anything else has written)
leaves it on an earlier version; one
changed back is covered again, as for a plain signature, which compares what the record says. A note is one field, not a
pin, a stamp or a path through a list, and a type under another keeps its parent's. A table's column only a workflow
writes may be a note too (below): a signature covers each row without it.

```json
{
  "field": [
    {
      "name": "survey",
      "type": "reference",
      "target": ["Survey"],
      "by": "workflow",
      "note": true
    }
  ]
}
```

### A package: a folder that governs what is below it

A type under the core `Folder` that says `package` governs the records below it (its owned records, at any depth, of the
`contents` types). Its state decides what may be done there; each state of its lifecycle is in exactly one of four holds:

```json
{
  "package": {
    "contents": ["Section", "Page"],
    "editable": ["drafting"],
    "locked": ["review"],
    "frozen": ["closed"],
    "let_go": ["released"],
    "signed": "approved",
    "sign_before": ["released", "closed"]
  }
}
```

The state names are the type's own; any lifecycle works, and the check is that every state has one hold.

A package that is only a pattern to make others from sets `"pattern": true` (contract 1.36): what it holds is its own content, so the
list of its contents' types (`/records/<Type>`) and the views that list those records leave it out; the package's own page, its
Holds list and search still show it. A workflow the clock starts for each record of a type (`for_each`) leaves it out too (contract 1.186).

| Hold | What may be written below it |
|---|---|
| `editable` | the usual lists of its scheme |
| `locked` | only a run about the package itself (its own workflow: a release step), and a pack upgrade |
| `frozen` | no one, but a pack upgrade |
| `let_go` | the package no longer governs: what is below follows its own workflows again |

Adding, changing, moving in, moving out (of the package) are all writes below it, and are refused in words that name the package,
its state and who holds it (the assignee of the open work of a run about it, else its owner). While a package governs
(any hold but `let_go`, and but an editable state it names in `own_workflows`, below), the workflows of the records below it are suspended (none starts or is picked up), their own state is
moved only by the package's run (never by hand), and a record with work open of its own does not move into it. When the
package is let go each of them is picked up again where it stands; when it goes back to a state that governs (a revision of a
released package: `released` back to `drafting`), the work open on them is stopped and the holds apply again. A package may not
move into a locked, frozen or let-go state while work is open below it (a run about a record below it that is not that record's own
workflow); the refusal names each.

**Each record by itself while the package is made** (contract 1.186). A package may name some of its editable states in `own_workflows`
(`"own_workflows": ["drafting"]`). In one of them what is below follows its own workflows, as it does when the package let go: each record
is worked on, sent, approved and moved by itself, and records are still added, changed and taken out. When the package moves on to a state
that governs, the work open on each stops, and the record stays in the state it is in; back again, each is taken up from there (its History
says why it stopped to a reader who may open the package). With the
gate `under-finished` on the package's approval ([workflows.md](workflows.md)), the package goes on only once every record in it is
finished. A kind of a package keeps its parent's holds and may say `own_workflows` alone of its own, `[]` for none, as one does whose own
workflow moves its records together.

One signature (`signed`, a meaning the type carries) covers a manifest of everything below: each record with the version it had
and its hash, without where it is in its lifecycle. A change, an addition or a removal below it leaves the signature not current,
and the signature's words say which (`Signed version 3, before Budget changed and Notes was added`). A package moves into a
`sign_before` state (frozen or let-go) only with a current signature. The contents as signed are read back from the versions the
manifest pins (`Hub.package_as_signed`), however much they are revised after. What a signing run itself writes below it afterwards
(a release that dates what it holds) is part of the decision. `Hub.package_writers` gives whoever wrote below it since its last
signature; the two-person rule (`not_by: ["record.editors"]`) reads it, so the signer of a package wrote none of it.

The package's page says what it holds and whether its signature is current; a record below it says where its package is and who
holds it; the space tree marks a locked or frozen package and what it holds; and a record below a locked or frozen package opens
read-only in the office. A package is never below another: a package type is not owned by another, and no write makes one below another.

### Exact numbers

A `decimal` field keeps an exact number with a set number of places, as a `number` field keeps a float:

```json
{
  "field": [
    {
      "name": "amount",
      "type": "decimal",
      "scale": 2,
      "unit": "CAD",
      "min": 0
    }
  ]
}
```

A value is rounded half up (away from zero) to its places when it is written, whoever writes it: 12.345 is 12.35,
-2.345 is -2.35, "1,234.5" is 1234.50, and -0.00 is 0.00. True or false, NaN, infinity, words and more than 15
digits are refused, saying how to write one. It is stored exact (MongoDB's Decimal128), so it reads back with its
places, 12.30 and not 12.3, and a page shows them as kept (0.040, not 0.04; only a measure kept to two places in a unit that is not a currency, 2.50 kg, drops its padding zero); writing the same number again (12.3 over 12.30) changes nothing, so a signature over it
stays current. JSON (the API, MCP, exports, a backup) carries it as its exact text, `"12.30"`. A condition compares it as a number (a stored 0.10 is 0.1), and Python block code is
given it as a `Decimal`. There is no currency key: a module that keeps one says so with a field and a check.

### Tables

A `table` field holds rows (line items), each the same few columns:

```json
{
  "field": [
    {
      "name": "lines",
      "type": "table",
      "min_rows": 1,
      "max_rows": 200,
      "column": [
        {
          "name": "item",
          "type": "reference",
          "target": ["Item"]
        },
        {
          "name": "amount",
          "type": "decimal",
          "scale": 2,
          "required": true
        }
      ]
    }
  ]
}
```

Every row is checked against its columns ("Lines, row 2: What is required"); a cell that is no column is refused, and
decimal cells are rounded in every row. A column is read at `lines.*.amount`, so a reference column links its record
(by the column's name) as a reference field does. The form shows a grid, a row left blank being dropped, each row with a
Remove button (it clears the row, which is then dropped when the form is saved); a column that says `"row_key": true` is the
one a row cannot do without, so a row left without it is dropped as a blank one is (a draft list of tasks: blank a
task's title to take the row out), where a column that is only `required` refuses the row. The record
page shows a table; a list, CSV or spreadsheet shows "2 rows" in its cell.

A column may say `"by": "workflow"` (what came in against an order's line): only a workflow writes it. The form's grid
and the MCP tools' inputs leave it out, the record page shows it, and a person's write that sets or changes it is
refused ("Lines: Received and Accepted change only through a workflow"). People still add rows and take them out: a
row taken out takes its values with it, and each row kept keeps its own, in its order (the form keeps them for it; a
tool's rows, which cannot say them, replace the table's). Otherwise a column takes its table's `by`.

Such a column (or any column of a table that says `"by": "workflow"`) may also say `"note": true`, as a field may: it is
the workflow's note on each row, not what the row says, so a signature covers every row without it. The receipts
against an approved order count `received` and `accepted` on its lines (and `open_lines`, a note field), and its
approval stays on this version through to complete; a line's part, quantity or price changed after it leaves the
approval on an earlier version, as before. A column a person writes is not a note ("note is for a field only a
workflow writes").

### A field that starts a new record's form

A date, member, yes-or-no or choice field may say what a new record's form starts it with:

```json
{
  "field": [
    {
      "name": "on",
      "type": "date",
      "default": "today"
    },
    {
      "name": "who",
      "type": "member",
      "default": "me"
    },
    {
      "name": "private",
      "type": "boolean",
      "default": true
    },
    {
      "name": "priority",
      "type": "choice",
      "choices": ["low", "normal", "high"],
      "default": "normal"
    }
  ]
}
```

It is the form only: a record made another way (the API, a workflow, an agent) takes what it is given, an edit shows what
the record holds, and a form shown again after a refusal keeps what was typed. A value in the address (`?who=lee`) wins.
Anything else, or a field of another type, is refused: "default is for a date field ("default": "today") or a member field
("default": "me", ...) or a yes-or-no field ("default": true or false)".

### A field only some people change (`change_by`)

A field may say who changes it once its record exists:

```json
{
  "field": [
    {
      "name": "sharers",
      "type": "member",
      "list": true,
      "change_by": {
        "fields": ["owner"],
        "roles": ["physician"]
      }
    }
  ]
}
```

A write that changes the field is refused ("Sharers: only the owner or a physician may change it") unless its writer is
named in one of those fields **as the record stood before the write** (so a write cannot name its writer the owner and
change the field at once) or is in one of the groups (`roles`). `fields` are member fields of the record of one value. Whoever may
write the record still changes everything else on it. A record is made with the field as its maker gives it; Nova's own
automation, a workflow's write and an upgrade are not limited. A group it names must exist.

### Naming what leaving a choice empty means (`empty`)

An optional choice's form offers an empty option, which says "None" (or "Not set" where one of the choices is itself
None). A field says what leaving it empty means in its own words with `empty`, at most 60 characters, on a type's field
and on a step's field in a workflow alike; the stored value stays empty:

```json
{
  "state": [
    {
      "id": "triage",
      "work": [
        {
          "id": "place",
          "fields": [
            {
              "remark": "empty is the option that picks none of them, in the dialog's own words",
              "name": "move_to",
              "type": "choice",
              "choices_from": "provider_batches",
              "empty": "Left unplaced"
            }
          ]
        }
      ]
    }
  ]
}
```

On a step's field `empty` is for a choice (anything else is refused: "empty is a few words (at most 60) for what leaving a
choice empty means").

A list of a type's records shows no column for the field its title is wholly made of (`"title": "{name}"`: the title column
shows it), and, for a type keyed from another record (`"key": {"from": "client.code"}`), names that record first.

### A reference that shares a scope

A reference field may say that the record it names has the same value of another field as this record:

```json
{
  "field": [
    {
      "name": "site",
      "type": "reference",
      "target": ["Site"]
    },
    {
      "name": "crate",
      "type": "reference",
      "target": ["Crate"],
      "same": "site"
    }
  ]
}
```

The named field is one value of this type, and each type the reference may point at has a field of that name and kind.
Every write keeps it, whoever writes it, when it adds the reference or changes the field it shares (an upgrade, and a
record kept as it was, do not run it): "Crate: Crate 3 is not of the same site as this parcel: choose a crate of its own
site". When the write changed the field they share and kept the reference, it says what to do about it: "Crate: Crate 3
is not of the same site as this parcel: clear crate or choose a crate of its own site" (the record's form clears the
reference and changes the field in one save). A `check` reads only its own record, so it cannot say this.

The other way round, a record that others name through a `same` reference does not change the field it shares while any
of them is left at the old value: a bin moved to another depot with cartons still naming it is refused, naming the first
few ("Depot: CAR-1 a, CAR-2 b have this bin as their bin, in its old depot: clear bin on them first"). Nothing is moved
for them: they are cleared first, or moved to the same depot, in their own saves.

### How a reference is held

A reference field holds `{"reference": "Type/id"}` (with `display`, `version` and `sha256` beside it when it has
them) or the plain text `"Type/id"`: a form sends the text, a workflow step, an import the
object. A type that says `"object_references": true` holds the object whoever wrote it: a write that gives the text is
held as the object, for a field, each item of a list of references and a table's column alike, and the type's records
under it (`extends`) do the same. What reads such a type's references (`{{record.client.reference}}`, a link
pre-filled on a form, a comparison) reads one shape. A type that does not say it keeps a reference as it was given, so a
code that reads the text keeps working.

Either shape reads through `.reference` in a placeholder or a condition: a record that holds the text answers
`{{record.client.reference}}` with the same `Type/id`. A record written before a type said `object_references` is held
as the object the next time it is saved.

### Checks

A rule of a record type is a gate on a way out of its workflow (see [workflows.md](workflows.md), "Gates"). A type's `check`, the older
way, is still read: it is a rule every write of its records keeps, whoever writes (a person, the API, MCP, a workflow,
Nova itself); an upgrade does not run it, as it does not run `unique`. Nova's own modules say none on their types, and at the upgrade an
organization's own types' checks are written as gates. No new check is taken on a type: a proposed type that says one
the type in force doesn't say is refused. One that is there is asked as before, and may stay in the next version:

```json
{
  "check": [
    {
      "when": "count(record.lines.*) > 0",
      "must": "record.amount == sum(record.lines.*.amount)",
      "message": "the amount is the sum of its lines"
    }
  ]
}
```

A check may instead name code, for a rule a condition cannot say, such as one that reads other records
(`"code": "dms.template-ready"`, document control's rule that a template holds something before it is sent for review: a `CHECKS` function of the module's `pack.py` (or an overlay script), given the record as it would
be written and, as `before`, as it was, none for a new one). It says what does not hold itself, so it has no `must` or
`message`.

A check reads the record's fields by name (`record.<field>`, wherever its path puts it) and `today`. A check that
reads only fields a person never gives (`"by": "workflow"` or `"move"`, a stamp, the number) and does not hold without
them makes the type a workflow's to make: no page offers anyone New or Create for it, nor MCP a create tool, and its
create form's address says who makes one, in the check's words (dms's training record, which document control makes,
is one). A move can have checks of its own, kept by whoever makes the move, a person's step that would make it
included (the step is not finished):

```json
{
  "lifecycle": {
    "transition": [
      {
        "from": ["in-review"],
        "to": "approved",
        "check": [
          {
            "must": "count(parts.Point.*, it.record.status != 'closed') == 0",
            "message": "every review point is closed"
          },
          {
            "must": "count(parts.Point.*, 'I checked it' in it.signed) == count(parts.Point.*)",
            "message": "every review point is signed"
          }
        ]
      }
    ]
  }
}
```

Only a move's check reads its record's parts, `parts.<part type>.*` (a type whose `part_of` points here), each with
its `record` and `signed` (the meanings of its current signatures). It can also read the records that point at it,
`linked.<type>.<reference field>.*`: the records of that type (its family) whose field names this one, one reference
or an item of a list (`list.*`), each with its `record` and `signed` the same way. A haul-out waits for its jobs, and
a job for a survey that passed and was signed:

```json
{
  "lifecycle": {
    "transition": [
      {
        "from": ["hauled"],
        "to": "launched",
        "check": [
          {
            "must": "count(linked.Job.haulout.*, it.record.status != 'done' and it.record.status != 'cancelled') == 0",
            "message": "every job on it is done"
          }
        ]
      }
    ]
  }
}
```

and, on the Job's own move to done:

```json
{
  "lifecycle": {
    "transition": [
      {
        "from": ["in-progress"],
        "to": "done",
        "check": [
          {
            "must": "count(linked.Survey.job.*, 'I confirm this survey passed' in it.signed) > 0",
            "message": "a survey of it has passed and been signed"
          }
        ]
      }
    ]
  }
}
```

The field must be a reference that can point at this type. Both are read for Nova, whatever the mover may see;
the mover is told only the message. A record's own `check` reads neither: a part, or a record pointing at it, is
written apart from it. A workflow's edge into the state keeps the same checks.

A rule a condition cannot say, such as one that reads the organization's settings, is a move's check that names code: a
function in the `pack.py` of the module (or the overlay script) that brings it (`CHECKS`, below). It says itself what does not hold, so
it has no `must` or `message`; `when` still limits it. dms sends a template for review only once it holds something
this way:

```json
{
  "lifecycle": {
    "transition": [
      {
        "from": ["draft"],
        "to": "review",
        "check": [
          {
            "remark": "refused as: It holds nothing yet: add the folders and documents it is made of, then send it for review.",
            "code": "dms.template-ready"
          }
        ]
      }
    ]
  }
}
```

A check that is not loaded (its code waits for review, or nothing brings it) refuses the move: it is never made
unchecked. Only a move's check names code.

A move can also record who made it and when (`stamp`):

```json
{
  "lifecycle": {
    "transition": [
      {
        "from": ["in-review"],
        "to": "approved",
        "stamp": ["reviewed_by", "reviewed_on"],
        "check": [
          {
            "must": "record.reviewed_by != record.prepared_by",
            "message": "whoever prepared it does not approve it"
          }
        ]
      }
    ]
  }
}
```

The move sets each stamped field in its own write: a member field to whoever made the move (for a move a workflow's
step makes, whoever did the step; none, for an automation of its own), a date to the organization's today, a time to now.
A signature that makes the move covers what it stamps. Nothing else writes a stamped field, not a person, a workflow
or a tool (only an import that brings a record in as it was), so it always names who made the move; it is off every
form, it is not asked for, and it is one value (not a list, not the state). The move's checks read the record as
stamped, so a check can keep two moves apart, as above.

A move can say who makes it (`only_by`): `"only_by": {"fields": ["owner"], "roles": ["controller"]}` on a transition lets
only a member named in one of those fields **as the record stands before the move**, or one in one of the groups,
make it by hand; anyone else is refused in words that name who may ("only the owner or the Document controllers group may move it to
released (Release)"), and the record's page does not offer the move to them (it lists it under what they may not do, with
why). `fields` are member fields of the record of one value; a group it names must exist. A workflow's own move, Nova's
automation and an upgrade are not limited. `"escalation": true` adds the organization's escalation group (`escalation_role`) to the
groups, whatever it calls it; with no escalation group it adds no one. dms uses it on Discard draft.

Two more lifecycle keys (core contract 1.32), both used by dms. `edit_by = {states, fields, roles, authors, work}` limits who edits a
record by hand while it is in one of those states: a member named in one of the member `fields`, a member of one of the
`roles` (groups), and (with `authors = true`) anyone who has changed the record before, and (`work`, core 1.40: a list of step ids) whoever open work of one of those steps on the record was given to or taken by. Anyone else is refused in words that say who may
and that they can comment instead. A write that moves the record is limited as much as any other: a person outside it still
makes a move they may make, but changes nothing else with it (the move's own state, the fields its dialog asks, what it stamps
and what its code writes are the move's). An agent's write outside a workflow's run is limited like a person's; a workflow's
own step, Nova's own automation and an upgrade are not. An owner field that says `"default": "me"` starts as whoever makes the
record by hand, through any route (the form, the API, a tool), not only on the form. `obsolete = {states, on, by}` says a
record in one of those states is out of use: its page says so ("Superseded on <the `on` date> by <the `by` record>"), and a
download of its file is marked OBSOLETE (a PDF of up to 2000 pages is stamped on every page; any other download, a longer PDF
included, has OBSOLETE in its name; the Collabora view, print and export carry an OBSOLETE watermark).

`drop_revision = {from, only_by, clear, label}` (core 1.125) lets people drop a revision opened by mistake. It is for a type with an `in_use`
state: while a record is in one of the states `from` (states a revision is written in) and was in use before, its page has *Drop this
revision…* (`label`), which asks why. The last version in use is then the record again, exactly (without what a workflow that opened the
revision wrote before it moved the record), so a signature given over it covers it and a
revision number goes back too; the record stays where it is kept, and the draft stays in the history. Whoever `only_by` names may do it (as for a
move), if they are on the scheme's Move list, and only a person: never an agent, a tool or a workflow. `clear` names notes (`"note": true`)
that are emptied as it comes back, such as the mark that asked for the revision. The record's own work ends and starts again where it is, work of
a workflow that is only for a record as the draft was (`trigger.where`) stops, and links made by hand since are as they were. It is no move into
use for a workflow that listens for one (`record.transitioned`); one that must close something of its own listens to `record.updated:<Type>`
with `"when": "event.dropped == true"` (document control's `dms-revision-dropped`). dms Document says
`{"from": ["draft"], "only_by": {"fields": ["keeper"], "roles": ["document-controller"]}, "clear": ["revise_asked", "review_asked"]}`.

`comment_by = {states, work}` (core 1.43) is the other half of a locked state: in those `states` (locked ones, where nobody edits
the words), a member who holds open work of one of the `work` step ids on the record (given to them or taken by them, as for
`edit_by.work`) opens the record's office file (a field with `"office": true`) with editing, so that they can comment in it:
Collabora's CODE build has no comment-only mode. While the record is in such a state every save of the file is comments only:
it is kept only when the document's words are as they were (body, tables, headers, footers, footnotes and endnotes of a Word or
OpenDocument text file; the cells and formulas of a workbook, the slides and notes of a deck; never a comment), else it is
refused in words ("In review, only comments are kept. ..."), which the editor page shows. A kept save is a version of the record
that makes its saver no author of it (the version says `commented`; `record.editors` does not name them, so a review that is not
by the record's editors still lets them approve it), and the track says `file.commented`. A kind of file whose words are not read
(a PDF, an older `.doc`) stays read only in those states. A state `edit_by` names cannot be named here. dms Document says
`{"states": ["review"], "work": ["approve"]}`.

A move can have code work out fields it writes (`writes`): `WRITES` in a module's pack.py or an overlay's script, `fn(record, ...)`,
given the record as it would be once moved (by its field names, as stored) and `hub`, `ref`, `today` and `record_type`
when it takes them. It returns `{field: value}`, which the move writes in its own write, so a signature that makes it
covers them (an invented `releases` module could compose a release's notes again from the records under it as the release is
moved to released; no shipped module uses it now). It reads and never writes elsewhere; it runs for a move made by hand; a field that is not the type's, or is
its state, is refused; code that is not loaded refuses the move.

```json
{
  "lifecycle": {
    "transition": [
      {
        "from": ["unreleased"],
        "to": "released",
        "writes": "releases.notes"
      }
    ]
  }
}
```

A date the mover gives, but that is most often today, starts there on the move's screen (`today`): each is a date the
move asks for, and it starts at the organization's today while the record holds none. The mover may change it; nothing is
written until the move is made. A meeting is recorded as held this way:

```json
{
  "lifecycle": {
    "transition": [
      {
        "from": ["preparing"],
        "to": "held",
        "asks": ["held_on", "attendees"],
        "today": ["held_on"]
      }
    ]
  }
}
```

A field a later step decides is given by the move that asks for it, never at create or in a plain edit (`"by":
"move"`):

```json
{
  "field": [
    {
      "remark": "asked by \"Decide reportability\", which is signed",
      "name": "us_report",
      "label": "Report to the FDA",
      "type": "choice",
      "choices": ["none", "fda-30", "fda-5"],
      "by": "move"
    }
  ],
  "lifecycle": {
    "transition": [
      {
        "from": ["reportability"],
        "to": "investigation",
        "asks": ["us_report"],
        "sign": "Reportability decided"
      }
    ]
  }
}
```

Such a field is not on the create or the edit form (nor on a create or edit screen), and a new record or a plain edit
that changes it is refused: only a move that asks for it (its `asks`, `requires` or screen) writes it, in that move's
own write, so what a signed move decided stays as it was signed. A workflow step and an import may write it too. A
move must ask for it, and it is not required. A field inside one a workflow writes (`reports.*` of a `"by":
"workflow"` list) is the workflow's: off every form as well.

A signature may say who does not give it (`not_by`), by the record's own people: `record.editors` (whoever wrote the
record as it stands), `record.<reference field>.editors` (whoever wrote a record it names; for a document package, the writers of its documents since the
last release as well) and `record.<member
field>` (whoever that field names, one or a list):

```json
{
  "signature": [
    {
      "meaning": "Reviewed",
      "roles": ["manager", "partner"],
      "not_by": ["record.editors", "record.prepared_by", "record.team"]
    }
  ]
}
```

It holds wherever the signature is given: signing on the record page or the API, and a move that is signed with that
meaning. The sign tab leaves out a meaning it keeps you from, and says why. A workflow step's `not_by` takes the same
names.

Conditions, here and everywhere, add, subtract, multiply and divide exactly (`0.1 + 0.2 == 0.3`), in brackets too;
anything over a missing value or text is null, as is dividing by zero. `sum`, `min`, `max` and `count` read every
item of a list (`sum(record.lines.*.amount)`), or a value or condition over each, `it` being the item
(`sum(record.lines.*, it.qty * it.price)`); a sum of nothing is 0, and min or max of nothing is null. A list read
any other way is refused. `round(x, 2)` rounds half up. A date is written in quotes (`'2025-01-31'`); `today + 30d`
still moves one.

## Views

A view (`views/<id>.json`) is a page of widgets on a 12-column grid. Whoever opens it sees only what they may see, and
every kind of widget says the same of it, so a list, its number and its chart agree for each reader:

- It holds records of the kinds the reader may read. A kind with a scheme of its own that isn't theirs is left out.
- Where its condition reads a field they may not read, it shows no rows and no number, and a line that says which scheme
  it needs ("needs access to …") without naming the field. So does a widget that can't be drawn without the field: a
  measure, a chart's or a board's `group_by`, a line's `x` and `series`, a timeline's `start` and `end`, a calendar's `date`.
- A column, a sort, a board's `lanes`, a list's `sections`, a timeline's `group_by` or `progress` that reads such a field
  is left out, and the records stay.
- A cell, a group or a section that points at a record they can't open says "Not shown". All of those are one group.

```json
{
  "id": "orders",
  "title": "Orders",
  "nav": true,
  "roles": ["manager"],
  "widget": [
    {
      "kind": "line",
      "type": "Order",
      "measure": "sum(total)",
      "x": "placed_on:month",
      "series": "customer.owner",
      "where": "record.status != 'void'",
      "grid": {
        "x": 0,
        "y": 0,
        "w": 12,
        "h": 4
      }
    }
  ]
}
```

| Key | Means |
|---|---|
| `kind` | `count` a number; `table`, `list`; `board` a column per value (three for records of any type); `chart` a bar per value; `line` a number over time; `history` a count or total on each day of a window; `tree` an outline of a type with a parent; `timeline` records as bars over time; `calendar` records on the days of a month or a week; `links` places to go |
| `source` | `records` (the default), `items`, `runs` or `signatures` |
| `type` | the record type (for records: required, and `"Record"` is records of any type, below; for sign-offs: those on that type, else on every type the reader may read) |
| `where` | a condition over `record` (records) or `row` (the rest) |
| `query` | an advanced search, as it is typed on the Search page (`type = Task AND status = open ORDER BY due`), for a widget of records with `"type": "Record"`. It says the types and the order, so `sort` and `descending` are refused beside it; `where` narrows it. A column may then be any field that every type it names has. Whoever may not read a type it names finds nothing of it |
| `columns`, `sort`, `descending`, `limit` | a table's or list's columns (a column's heading is its `label`, else the field's own label, else its path in words), its order, and at most how many rows (25, up to 1000). A choice sorts in the order its field lists its values (a lifecycle's in the lifecycle's), never alphabetically; the rows with no value come last |
| `edit` | `true`, for a table, list or tree of records: a value is changed where it is read, by whoever may change it, and a state opens the record's moves (see Change in place, below). Left out, the list only shows |
| `group_by` | a board's columns, a chart's bars, a timeline's bands. A choice's columns and bars follow its own order too, the group with no value last (a board names it "Not set"); one that points at a record is titled by that record, in the order of the titles, with those that the reader may not open together as "Not shown" |
| `lanes` | a board only: a row of columns for each value of this field (as it is, not a date by month), the ones with no value last as "Not set" ("Unassigned" for a person field). A row is titled as a card shows the field: a person by name, a reference by its record's key and title, a choice by its label; the rows are in the order of those titles. A card is dragged to the columns of its own row; the field is not the one that makes the columns |
| `order` | `"rank"`, for a list or board of records: the order people gave them by dragging (see Manual order, below) |
| `sections`, `unsectioned` | a list in manual order, split by a reference field, and the words for the last section (the rows that point at none) |
| `start`, `end` | a timeline's two date fields (dates or times of the type, or `meta.lastUpdated`, when the record last changed): a bar runs from one to the other, both days included |
| `date` | the date field whose day a calendar puts each record on (a date or time of the type, or `meta.lastUpdated`) |
| `measure` | `sum(path)`, `avg(path)`, `min(path)` or `max(path)` (min and max also of a date); on a number, a chart or a line; `sum(a - b)` a net of two |
| `rows` | a table of the type (`"lines"`): a table or list of records has a line for each of its rows, and a number or chart counts each row once (see Rows of a table, below) |
| `x`, `series` | a line's date and what it draws a line for |
| `days`, `window`, `kept`, `stack`, `guide` | a history chart's days: the last `days` (up to 366), or `"window": {"from": ..., "to": ...}` (each end a day, `today`, or `of.<field>`, or a list of them: the first set); `kept` with `via` keeps counting what left the viewed record; `group_by` with `"stack": true` piles its values up; `"guide": true` draws a line from the total as the window opened to zero |
| `workflow`, `role`, `status` | for work items and runs (work items are work: a notice, such as the one telling someone their work was moved, is listed only when `where` names `row.kind`). `type` with them: only the work of the workflow that each record of the type follows, whichever its space gives it |
| `links` | `[{"label": ..., "href": ...}]` for `links` |
| `grid` | `{"x": ..., "y": ..., "w": ..., "h": ...}`; no two widgets overlap. It places the widget among the others: its card is as tall as what it shows, never taller for a larger `h`, and not stretched to the card beside it |
| `column` | a board's own columns, a `column` list of objects with `label`, `states` (a list) and `wip` (see below); on a stacked bar chart, its parts (`label` and `states`, no `wip`) |
| `quick` | `quick`, a list of objects, each a `label` and a `where`: a board's quick filters (see below) |
| `stack` | on a `chart`: `"stack": true` draws one bar split into its groups, each as wide as its share, with each group's words and number under it (see below) |
| `add` | a record type: a table, list, board or tree of records ends in a box that takes a title and Enter, for whoever may create one; `"Record"`, in a view of one record: any kind that record keeps (see Add in place, below) |
| `empty` | what the widget says when it has nothing to show (left out: "Nothing yet.") |
| `progress` | on a timeline: `{"type": ..., "via": ..., "done": ..., "where": ...}`, how much of what is under each bar is done (see below) |

An unknown key is refused, with the nearest key it may mean.

**Worked-out columns** (core 1.311). A column of a table, list, board or tree of records of a type may be worked out for each
line in place of naming a field. `{"label": "Who has it", "holder": true}` says who has the work of the record's workflow now: "With
Noor Haddad", "Waiting for anyone in Manager", "Nova is working on it", and since when the step is past due; it is empty for
whoever may not see that work. `{"label": ..., "cases": [...]}` says the words of the first case whose `when` holds (a condition as
`where` has it, over the line's own record and row; the last case may have none). `say` may name values of the line
(`"{row.item}, no date"`), and `tone` (`waiting`, `active`, `attention`, `done`, `ended`) shows the words as a tag. The column is left
out for whoever may not read a field its cases read, and a cell is empty where its record was told to them without some of it. Nothing
sorts, filters, groups or counts by either.

**Rows of a table.** With `rows`, a widget is over the rows of that table in every record it would have listed. In
`columns`, `where`, `sort`, `group_by` and `measure`, `row.<column>` is the row's column and the record's own fields are
named as ever. Each line leads to the record its row is in. A column `{"label": "Days left", "days_until": "row.needed_by"}`
says the whole days from today (in the organization's time zone) to a date, negative when it is past, and nothing where
there is no date; it works on a record's date too (`"days_until": "due"`), in a table, list, board or tree. A row is
shown, counted and added up only for whoever may open its record, may read the table, and may open the records the row
is about. A list of rows has no `edit`, `add`, `order`, `sections` or `every_kind`, and a column does not follow a
reference. In the editor, choose **The rows of**. A purchase order's lines still to come:

```json
{
  "id": "order-lines",
  "title": "Order lines",
  "widget": [
    {
      "kind": "table",
      "type": "PurchaseOrder",
      "rows": "lines",
      "where": "row.received != true and record.status == 'sent'",
      "sort": "row.needed_by",
      "columns": [
        "row.item",
        "title",
        "row.needed_by",
        {"label": "Days left", "days_until": "row.needed_by"}
      ]
    }
  ]
}
```

A board of a lifecycle has a column for each state its cards can be in: the states of the workflow each card follows
(a type whose workflow its scope record chooses has several), those a person moves a record to by hand and the ones the cards are in (not every value the type's state field takes).
It is columned by stage: a card whose own workflow waits at a stop its status has no value for (a batch that is a Draft
while it is Collecting topics), or ended at an outcome that is none (Selected for award, while it stays Released), is in
a column of that stage, named as the workflow strip names it and placed after the status it is in (`Hub.stage_of` and
`Hub.stops_of`, the one reading every list, board, count and "Now at" takes). A card is headed by the record's title,
whatever column comes first; the other columns follow on its second line.
`column` names the columns instead:

```json
{
  "widget": [
    {
      "kind": "board",
      "type": "Order",
      "group_by": "status",
      "column": [
        {
          "label": "To do",
          "states": ["new"]
        },
        {
          "label": "Doing",
          "states": ["packing", "shipping"],
          "wip": 3
        }
      ]
    }
  ]
}
```

A card in a state no column names is under a last column, "Other" (not a place to drop a card on). A state is in one
column, and a board grouped by a lifecycle or a choice names only states or values it has; any other board's columns
are whatever its records hold. With `wip`, a column's header says how many of how many ("2 of 3"); over the limit it
says "4 of 3" and "Over the limit", and the column is marked. The limit is said, never enforced: a card is still
dragged into a full column. On a board with `lanes`, the columns are the same in every row, and a column's limit counts
its cards over all the rows: it is said once, in a head above the rows ("5 of 3"), and each row says only how many it holds.

A board whose records follow a lifecycle draws only the columns its cards can reach: a column it names (`column`)
none of whose states a card is in or can be moved to (`views.card_states`, of the workflow each card follows) is left out,
and one with a card in it is always kept. A board of the records of the one a view is of, by the field that chooses their
workflow (`via`), counts that record's choice too, so a board with no card yet has the columns of the workflow its cards
will follow. A board fits the page: its columns share the width (at least 184 px each) and, with more than fit, it scrolls
sideways in its own box, never past the page.

**Manual order.** A string field with `"rank": true` keeps a record's place in an order people arrange by dragging (a
type has one; it is not required, and a record made without a place comes last; `"show": false` keeps it off the
pages). A list or board of records with `"order": "rank"` shows its records in that order (those with no place last;
`order` and `sort` are not both given), and whoever may edit the type drags a row, or a board's card within its
column, to a place, or presses Alt with the up or down arrow on it. The drag posts to
`POST /records/<Type>/<id>/place` (`after` and `before`: the records it was dropped between, by id; `rank`: the field;
`_version`), which gives it a rank halfway between theirs, so only the dragged record changes. The order is where a record is,
not what it says: a drag makes no version, leaves the signatures as they are, is allowed in a state that locks the record, and
is `record.placed` on the track, which its History folds and words as "Placed". So the field keeps no state (it is not the
type's `lifecycle.field`; nor is a `"section": true` field). When two people drop rows between the same two,
the second goes beside the first's. It is refused, in words, to someone who may not edit the type, for a type with no rank field,
and for neighbours that are no longer in that order.
A list of a type with kinds under it (a backlog of `Job`: repairs, refits) holds records of those kinds, and each row
is placed by its own type (`/records/Repair/<id>/place`); a record named by the type above its own (`/records/Job/<id>/place`)
is placed as the record of that id, as its page opens it. A record is placed beside any record whose type keeps its place
in the same field, and a new record comes last among all of them. This is the order of a type's lists; the order of the
records under one parent, which the tree shows, needs no field and is kept apart from it.

`"sections": "<field>"` (with `"order": "rank"`, on a list) splits the list by a reference field: a section for each
record the field may point at that the reader may read (one in a final state only while it has rows), then a last
section for the rows that point at none, called what `unsectioned` says (the module's word: `"Backlog"`). Dropping a
row in another section sends `sections` (the field) and `section` (the record, or empty for the last section) with its
place, and the field is set in the same write.

The field it is split by may say `"section": true`: a `reference` to one record that a person gives, and no `pin`. Then the section
is where the record is too, and changing it, by a drag or by any other write of nothing else, makes no version and is on the track
as a drag is. Without it the field is part of what the record says, and a drop into another section makes one version.
Where the sections are those of the place the record is kept in (`"same": "owned_by"`), a record moved to another place
leaves its section behind and is in none there, instead of being refused; a section named in the same write is kept and checked.

A list can offer only some of those records as sections: `"sections": {"field": "crate", "where": "record.owner == of and
record.status != 'closed'"}`. The `where` is read as a widget's `where` is, over each record the field may point at
(`record` is that record; `of` the record the view is of, `me` and `period` as there; `record.owner == of` is true of a
record whose `owner` reference names the viewed one). A record that does not hold it is no section (one the rows still
name is drawn with them, but takes no drop). The page sends the list it was drawn for (`view`, `widget` its place in the
view from 1, `of`) with a drop into another section, and the place is refused in words when the record is not one the
list offers: "<title> is not one of the sections this list offers, so a row is not dropped into it". A request that does
not say which list is checked by the field's own rules alone (`same`, below), which are the lasting ones. A view whose `order` names a type with no rank field, or whose
`sections` field is not a reference to one record, is refused when it is saved, naming the type and the field.

**Change in place.** A table, list or tree of records with `"edit": true` lets a person change a value where they read it: each
value they may change is a link that opens a form of that one field in its cell. Enter or Save saves it, Escape or Cancel
leaves it, and opening another value saves the one that was changed. It works with the keyboard and on a phone; without
the page's script the form is a page of its own.

It is the same edit as on the record's page: the same checks, one version, one `record.updated` on the track. So the switch
gives nobody a right they do not have. A value has no editor, and the server refuses it, when the person may not edit the
type, when the field is in a scheme they may not edit or its `change_by` leaves them out, and when the record's state locks
it or its period is closed. A form is of the version it was opened from: when someone else changed the record first,
nothing is saved, and the form says who it was and what the value is now.

The fields are those that hold one plain value: `string`, `text`, `number`, `decimal`, `boolean`, `date`, `datetime`,
`choice`, `member` and a `reference` to one record. Never the state (a move changes it, below), never what says where the record is
kept (its owner, its parent, what it is part of), and only the fields on the type's own edit screen where it has one. The
others are changed on the record's page. A view that says `edit` with no such column and no column of the state is refused,
naming the fields it could show.

A column of the state opens a menu of the record's moves, the ones its page offers this person then. One that asks for nothing
is made at once and the list is drawn again; one that asks for a field, a comment or a signature opens its form over the list;
one they may not make is there in grey with why. A record moved by someone else meanwhile is not moved again: the menu's
answer says so, and the list shows where the record is. In a state nothing leads on from, and for a person who may move none
of the type, the state is only shown.

**Add in place.** A table, list, board or tree of records with `"add": "<Type>"` ends in a box, "+ Add a chore": a person
types a title and presses Enter, and the next one while the first is being made. The box is at the end of the list, of each
section it offers and of each board column a new record can be in, and what it is at the end of is what the record is given:

| Where it is typed | What the new record is given |
|---|---|
| in a view `of` a record | that record in the widget's `via` field; with no `via`, the record is kept in it (the type's owner field, else its `parent`), and a view whose record cannot hold one is refused |
| in a section | the record the section is of |
| in a column or a lane of a `choice`, a `member` or a `reference` | that value; "none" gives nothing |
| in a column of states | nothing: a record starts in its first state, so only that column has a box |

With `"add": "Record"`, for a list or a board in a view of one record, the box adds any kind that record keeps, picked beside the title:
those its space offers and this person may make there, in the order of the space's record specification, then of the type's `adds`, then by
label. On a board of records of any type a kind is offered in the column its new record would be in. Core contract 1.235. Every space's own
List and Board have it.

Everything else starts as the type's create form would start it, and it is the same create: the same checks, one version,
one event on the track. When the type needs more than a title, a small form asks for the title and what is still missing,
nothing else. A title that is refused is put back in the box with the reason under it, and a record its list does not show
(it does not hold the list's condition, say) is said there with a link to it. Without the page's script the box is a form
that comes back to the list.

The title has to be one line of text that a person fills in (`"title": "{name}"`, the type's own or its base's). A type
titled by two values, a date or a workflow keeps the button "Add a …", which opens its create form.

A path is a field's name or path. A computed widget may follow one reference to a field of the record it names
(`customer.owner`, when `customer` is one reference to one type), and may group a date by `:day`, `:week` (from its
Monday), `:month`, `:quarter` or `:year` (in Nova's time zone). A board groups by its records' own fields, unbucketed.

#### The people a record names, in a view

Every record has an `assignee` and a `reporter`, whatever its type, and a view's `where`, `columns`, `sort` and `group_by` read
them by those names (core contract 1.157). A type's own field of that name is the one meant where it has one. From them, and
from any `member` field that names one person, one name goes on to what that person's own record says:

```json
{
  "widget": [
    {
      "kind": "table",
      "title": "Work of my team",
      "type": "Task",
      "where": "record.assignee.manager == me",
      "columns": ["title", "assignee", "assignee.location"],
      "sort": "assignee"
    }
  ]
}
```

- A person is shown by name, and ordered by it.
- One name follows the person, not two (`assignee.manager`, never `assignee.manager.manager`): each is looked up for every
  record. A workflow or a gate, which reads one record, takes more.
- A board's columns can't be people, as nothing is moved from one person to another by dragging: `"lanes": "assignee"` gives
  each a row. A chart may count by them.
- A history chart can't read them: a record's versions don't say who had it.
- Each reader sees as far as they may see of a member. A widget that asks a field they may not read says what it needs in
  place of its rows and its number; a column of one is left out. An agent that the members' access scheme doesn't name finds who
  has a record, and nothing about them.

A timeline (`"kind": "timeline"`, `type`, `start`, `end`, optionally `group_by`, `where`, `limit` up to 500 by default) draws
each record as a bar from its `start` date to its `end` date, in a band for each value of `group_by` (none: one band), with a
line across for today, and each bar opens its record. A record with only one of the two dates is drawn as a point; a record
with neither is not drawn, and a line under the chart counts them. It only shows: nothing on it moves a record. `start` and
`end` must be date or time fields of the type, or `meta.lastUpdated` (when the record last changed), and `group_by` a field
of its own records (not a date by month, nor one a reference reaches). In a view `of` a type it draws that record's related
records, as every widget does.

A timeline's `"progress": {"type": "Task", "via": "parent", "done": "record.status == 'done'", "where": "record.status !=
'wont-do'"}` says, on each bar, how much of what is under its record is done: the records of `type` whose `via` field
names it (its whole subtree when `via` is that type's own tree field, as a widget's `via` reads it) that hold `where`,
and of those, the ones that hold `done`. The bar is drawn faint with its done share solid from its start, and "4 of 9
done" is in its name, its tooltip and the table of dates. Only what the reader may read is counted. `via` must point at
the timeline's type and the conditions name fields `type` has, or the view is refused.

A calendar (`"kind": "calendar"`, `type`, `date`, optionally `where`, `columns`, `limit` up to 500 by default; core contract
1.141) shows each record on the day its `date` falls on, a month at a time:

```json
{
  "widget": [
    {
      "kind": "calendar",
      "title": "Due",
      "type": "Task",
      "date": "due",
      "where": "record.status != 'done'",
      "columns": ["status"]
    }
  ]
}
```

- `date` is a date or time field of the type, or `meta.lastUpdated`. Over records of any type it is
  `due`, the date each one's own type says it is due by, or `updated`, or, beside a `query` that names types, a date field each of
  them has.
- A day is the organization's, in its time zone: a time kept in another zone is on the day it is there. A time is said before the
  name.
- The month is this one, and links go to the months beside it. The month is in the page's address
  (`?month1=2026-12`, for the view's first widget), so it can be shared. *Week* shows one week (`?week1=2026-12-07`, any day of it).
- What has no date is on no day: how many there are is said below.
- Weeks run from Monday to Sunday. The first and the last hold a few days of the months beside this one, with their records,
  and the widget's number counts all the days it draws.
- Under a record's name are its `columns`. Over records of any type it always says the type and the status. A day with many
  records shows the first four, and the rest open under them.
- On a phone, or in a narrow widget, it is a list of the days that hold something.
- A record with no date is on no day. Nothing on the calendar moves a record.

A bar chart with `"stack": true` is one bar split into its groups, each as wide as its share of the total, then each
group's words and number (a measure's total for a chart with one). A chart of a lifecycle's states lists them in the
lifecycle's order, stacked or not. Its own parts are `column` (`label`, `states`), as a board's columns are:
each part holds its states (in its order; the groups none names follow as "Other"), and a part of a lifecycle's states
takes its first state's tone (done green, in progress blue). A job's progress, by task:

```json
{
  "widget": [
    {
      "kind": "chart",
      "title": "Progress",
      "type": "Task",
      "via": "parent",
      "group_by": "status",
      "stack": true,
      "column": [
        {
          "label": "Done",
          "states": ["done"]
        },
        {
          "label": "In progress",
          "states": ["in-progress", "in-review"]
        },
        {
          "label": "To do",
          "states": ["todo"]
        }
      ]
    }
  ]
}
```

A tree with `columns` lines them up on the right of each row under their names, a state as its lozenge; a column that
only says the row's name again is left out.

A number or a chart with a measure, a chart grouped by a date's day, week, month, quarter or year or by a field a reference
reaches, every line, and every chart of sign-offs are worked out in the database, not counted from the rows a table
would list: the numbers cover every record the reader may read, not the first thousand. A sum, minimum or maximum of a decimal is exact (three 0.10s are 0.30); an average is rounded to the
field's places. A table's column (`lines.*.amount`) is summed in each record, then over the records; its average is
refused (of the lines, or of the totals?). A line fills a month with nothing in it with 0 for a count or a sum, and
leaves it empty for the others. A value its subject withheld from the reader is not added up, and a path the reader
may not see (a hidden field, a type they may not read) shows "needs access to …" in place of a number. A Nova install whose
records are kept in another store shows a note in place of these widgets.

A widget with `"rows": "lines"` counts each row of that table once, not each record; each row carries its record's
fields. Its `group_by`, `x` and `series` may name a column of the table (`lines.*.account`) or a field one reference
column reaches (`lines.*.account.group`), as well as the record's own fields, and its measure is a column of the
rows: a field of the record is in each of its rows, so it is refused. `sum(lines.*.amount_in - lines.*.amount_out)`
adds up the one less the other in each row, a missing side as 0 (two decimals or two numbers, in the same unit); a net
of two fields of the record (`sum(paid - refunded)`) is summed the same way, and a net of a table's columns needs
`rows`. In its `where`, `it` is the row and `record` the record it is in (`it.amount_out > 0 and record.on >=
'2026-01-01'`). A record withheld from the reader as a whole adds none of its rows, and the widget says how many
records it left out. One widget so gives the totals of an entry's lines by what each line names:

```json
{
  "widget": [
    {
      "kind": "chart",
      "type": "Entry",
      "rows": "lines",
      "group_by": "lines.*.account",
      "measure": "sum(lines.*.amount_in - lines.*.amount_out)"
    }
  ]
}
```

Sign-offs (`"source": "signatures"`) list each signature on a record and each signed gate or hold decision: `at`,
`by` (the person), `meaning`, `record`, `type`, `title`, `version`, `comment`, and, in a table or list, `current`
(whether it still covers the record as it is now; not filtered or charted on). One that no longer does says which
version was signed and what changed after it, as the record's Signatures tab does ("No: signed version 3, before
Lines changed"; `Hub.signed_covers`). A chart or line of sign-offs counts
them (`"group_by": "by"`, `"x": "at:month"`). The newest 5000 are read, and a record withheld from the reader as a
whole is left out, with a note saying how many.

### Records of any type: `Record`

A number, a table, a list, a board or a calendar with `"type": "Record"` holds records of every type the reader may read
(core contract 1.123, a board 1.139, a calendar 1.141):

```json
{
  "widget": [
    {
      "kind": "table",
      "title": "Changed this week",
      "type": "Record",
      "where": "record.type in ['Task', 'Document'] and record.state != 'done' and record.updated >= today - 7d",
      "columns": ["title", "type", "state", "place", "assignee", "due", "updated"],
      "sort": "updated",
      "descending": true
    }
  ]
}
```

Types share no field that is sure to mean the same in each, so it reads what every record has, by the names
advanced search uses, and `due`:

| Name | Is | In a condition | Orders a list | A column |
|---|---|---|---|---|
| `title` | what the record is called | no | no | yes |
| `type` | its type, by its label | `==`, `!=`, `in`; a type takes in those under it | yes | yes |
| `state` | where it is in its own workflow, in that workflow's words | `==`, `!=`, `in`; by its name or its words, in any type that has it | no | yes |
| `place` | the record it is kept in | `under`, `==`, `!=`, `in` ([Anywhere under a place](#anywhere-under-a-place)) | no | yes |
| `due` | the date it is due by: the field its own type marks (`"due": true`), whatever it is called there | `==`, `!=`, `<`, `<=`, `>`, `>=`; a day, in the organization's time zone | yes | yes |
| `key` | its key | `==`, `!=`, `in` | yes | shown before the name |
| `updated` | when it last changed | `==`, `!=`, `<`, `<=`, `>`, `>=`; a day is the whole of that day in the organization's time zone | yes | yes |
| `assignee`, `reporter` | who has it, and who asked for it | `==`, `!=`, `in`; and what their own record says, one name on (`record.assignee.manager == me`), where that is words, a choice or a person | by their name | yes |

`due` is read since core contract 1.158. A record whose type names no due date, or keeps it from the reader, has none: it
comes last in a list ordered by it, and is on no day of a calendar.

Whether the work on a record is finished is asked with `record is open` and `record is finished`
([Open and finished](#open-and-finished)).

With no `columns` it shows the name, the type and the status. Each row is read by its own type and opens its own record.
A list with no `type` column says the type beside the name. Any other field, and what reads one (`via`, `measure`, `rows`,
`order`, `sections`, `edit`, `group_by`, `lanes`), is refused when the view is saved: name the type for those.

A record of a type the reader may not read, or out of their reach, is in no row and no number, and nothing says that it was
left out. The same view may hold fewer records for one person than for another.
In a view of one subject (`of`), it holds the records about that subject, whatever their type. In a view of any other
record, its condition ties the records to it: `"where": "record.place under of"`.

The database finds, orders and counts the records, as it does for an advanced search and within the same time
(`search_seconds`). A widget that takes longer says so in place of its rows.

#### A board of records of any type

```json
{
  "widget": [
    {
      "kind": "board",
      "title": "Work here",
      "type": "Record",
      "where": "record.type in ['Task', 'Defect'] and record.place under 'WEB-1'"
    }
  ]
}
```

Such a board has three columns: **To do**, **In progress** and **Done**. Each card says its type and its real status, in the
words its own page says them. Which column a status is in, its type may say (`lifecycle.progress`, core contract 1.139):

```json
{
  "lifecycle": {
    "field": "status",
    "initial": "reported",
    "progress": { "waiting": "todo", "shipped": "done" }
  }
}
```

A status it doesn't name goes by what it is: the one a record starts in is to do; a final one, the one in use, one that puts
the record aside and one in which the work is finished are done; the rest are in progress. A type under another says it for
the statuses it puts elsewhere than its parent does.

A card moves by its own type's moves. Dropped on a column, it makes the first of them that leads there, and a move that asks
for something asks it as on the record's page; the columns it has no move into fade while it is held. Its **Move to…** list
names each of its moves. A record whose type has no lifecycle is on no column and in no number. `limit` is how many cards a
column draws; a longer column says how many it holds. The board takes `quick` filters, and none of `group_by`, `lanes` or
`column`.

### A picture

A `picture` widget shows a [picture of data](customizing.md#a-picture-of-your-data-and-the-drawing-it-is-drawn-with) that was made in Nova:

```json
{
  "kind": "picture",
  "picture": "Chart/01jd2v",
  "version": 3
}
```

- **It keeps that version.** The view shows the title, the requests and the chart or drawing of version 3, whatever the picture says
  now. In the editor, **Show version 5, the newest** moves it on, and that is a change to the view like any other. A view of the whole
  organization always says a version.
  A drawing's own code is approved by itself, so its version in force draws it.
- **The data is the viewer's, and today's.** It is asked for when the page opens, as whoever looks, and `here` is the record the picture is
  kept in now.
- **On a view of a space, `version` may be left out.** Then the view follows the picture: whoever changes the space's views changes its
  pictures too. The editor's button **Keep version 5** holds it still, and **Follow the picture** lets it go again. Such a view shows only
  pictures kept in that space, at any depth, and those the space [lists](spaces.md#in-the-list-of-another-space-too), which still draw
  from the space they are kept in. One that is moved away, or taken out of the list, is gone from it.
- **Someone who may not open the picture sees no box, title or gap.** A view of nothing else is not in their left panel or among the
  tabs of a record or a space.
- **It takes `title` and `grid`, nothing else.** With no `title`, the picture's own is used. Prefer that: the text of a view can be read by
  people who may not open the picture.

### A history chart

A `history` widget shows how many records, or the sum of a measure, stood under a condition on each day of a window.
On a day, a record is as its latest version at or before the end of that day (in Nova's time zone) left it, so a
record that moved on, or was edited, counts as it was; the `where` is read of each record so (`today` is still now).

```json
{
  "widget": [
    {
      "kind": "history",
      "title": "Left to deliver",
      "type": "Parcel",
      "where": "record.status != 'delivered'",
      "measure": "sum(weight)",
      "window": {
        "from": "of.starts",
        "to": "of.ends"
      },
      "guide": true
    },
    {
      "kind": "history",
      "title": "Where the parcels were",
      "type": "Parcel",
      "group_by": "status",
      "stack": true,
      "days": 30
    }
  ]
}
```

The window is `"days": N` (1 to 366, ending today) or `"window": {"from": ..., "to": ...}`, each a day (`2026-03-01`), `today`, or
`of.<field>` (`record.<field>` says the same): a date or time field of the record a view is of, so a view of a
Shipment draws the days from its `starts` to its `ends`. An end may be a list, `"from": ["of.started", "of.starts"]`: the
first that the record has set is the day (a Shipment that records the day it really began is drawn from then, and from
its plan when it does not). A day after today is left empty: a line stops, a guide goes on.
The guide starts at the total that stood as the window opened (when nothing stood then, at the total of the first day with anything). The badge beside a chart with a `measure` is that measure's total on the last day drawn, in the field's own unit, not a count of records. In a view of one record, a record counts on the days it
is about that one (it leaves the chart on the day it is moved to another). With `"via": "<field>"` (a reference of the
records' type that points at the viewed type: a record of any type, not only a subject) it counts on the days that field,
as that version of the record had it, named the viewed record; a record moved from one to another counts for each on
its own days. `"kept": "<field>"` (with `via`) names a list of references on the viewed record that says which records
left it (a shipment's `returned`): each goes on counting, as it stood when it left, for the rest of the window, so the
chart reads as things stood when the window ended, not as the move after it left them; a record not in the list counts
only on its own days. A reader who may not read that field is told what they need. The reader sees what they may read: a field
or a type they may not read says "needs access to …" in place of a chart, a value withheld is not added up, and a
record withheld as a whole is left out, the widget saying how many.

It reads at most 5,000 records and 50,000 changes of them (counting only the records the reader reaches under scopes), and covers at most 366 days; past any, it draws nothing and
says so ("a history chart covers at most 366 days; this window is 1402", "a history chart reads at most 5,000 records,
and 6,200 are about this one"). A view with no `of` refuses a window that reads `of.<field>`; a record with no such date
says "the window needs this shipment's ends, and it has none". Its measure is `sum(field)` of the record's own
number or decimal field. The graphical editor does not offer it in its palette: it is written in the view's text.

### Quick filters on a board

A board may offer quick filters: a chip above it for each, switched on and off with a click.

```json
{
  "widget": [
    {
      "kind": "board",
      "type": "Request",
      "group_by": "status",
      "quick": [
        {
          "label": "Due this week",
          "where": "record.due <= today + 7d"
        },
        {
          "label": "Urgent",
          "where": "record.priority == 'urgent'"
        }
      ]
    }
  ]
}
```

A chip's `where` is a condition as a widget's own is (over `record`, `row` and `today`, and `me`: the reader's own id, so
`record.assignee == me` is a "Mine" chip that is each reader's own). The chips switched on combine
with AND, and with the widget's own `where`: the board shows the records every one of them holds for. Which are on is
in the page's address (`/views/requests?quick1=0,1`: `quick` and the board's place among the view's widgets from 1,
then the chips' places from 0), so a filtered board can be bookmarked and sent; the chips are plain links. A board has
at most 8, each with a label of its own, and a condition naming a field its type does not have is refused when the view
is proposed. What the reader may read does not change with a chip: a chip only keeps some of the records they already see.

### A view of one record, over a period

A view may be of one record (`of`), a type work is about (a subject type), and may ask for a period (`period`):

```json
{
  "id": "client-books",
  "title": "Books",
  "of": "Client",
  "period": true,
  "lead": true,
  "widget": [
    {
      "kind": "chart",
      "type": "Entry",
      "rows": "lines",
      "group_by": "lines.*.account",
      "measure": "sum(lines.*.amount_in - lines.*.amount_out)",
      "where": "record.on <= period.through"
    }
  ]
}
```

It is a tab on the page of each record of that type, or a type under it, and its own page (`/views/client-books`)
asks which one, the address naming it (`?of=Client/…&from=2026-01-01&through=2026-03-31`). Its widgets count only
records about that one: those that name it (by its own type or one above it) in their `"rel": "subject"` reference;
its sign-offs are those on such records. In a `where`, `of` is the record as the reader may read it (`of.name`), and
`period.from`, `period.through` and `period.before` (the day before it starts) are its days, as text compared with a
date field. A view of one record shows records and sign-offs, not work items or runs, and it is in no list of views
(`"nav": true` is refused). Opened for no record, each widget says to open it from one. Its tool (MCP) takes the
record (`of`) and the days (`from`, `through`).

### A view of a record of any type: `via`

A view may be of a record of any type, not only one work is about. A widget of records says which field of them points
at the viewed record (`via`: a reference field, or the rel of a link the type allows by hand), and lists the records whose
reference field names it (or that were linked to it by hand), read from the links index (by the record's own type or one
above it):

```json
{
  "id": "client-work",
  "title": "Client work",
  "of": "Client",
  "widget": [
    {
      "kind": "board",
      "type": "Engagement",
      "via": "client",
      "group_by": "status"
    }
  ]
}
```

A widget without `via` still counts records about the viewed one (their `"rel": "subject"` reference), so a view of a
type work is about may mix the two; a view of any other type says `via` in every widget of records, and has no
sign-offs to show. It is refused when `via` is on a widget of work items or runs, or in a view of no record; when the
type has no such field; when the field is not a reference; and when the field does not point at the type the view is
of. A field the reader may not read is not listed through: the widget says what it needs.

A widget of records whose `via` is its type's own tree field (the type's `parent`, `"via": "parent"`) is the exception: of
any kind (a tree, a list, a count, a chart, a measure), it reads the viewed record's whole subtree, every level below it, not
only the records directly under it, so a job's counts, its chart, its totals and its outline agree. It follows the type's
tree (`Hub.tree_types`, so across the types that share it), and reads none of the records outside the viewed one's subtree.
A tree shows it nested as the widget nests a type's tree, and stops at its `limit` (500 unless it says otherwise), saying in
words that there are more; the other kinds read all of it. A record the reader may not read is left out, as in any tree, and
the records below it are still found (a tree shows them at the top of the outline). `via` on any other field lists one level
as before.

Since core 1.6 a count or chart over a type's own parent field covers every level; before, only the first. A view written
before, on a type such as a document, shows different figures once the core is upgraded, before
any module upgrade is approved.

### Open and finished

In the condition of a widget of records, and in a board's quick filters, a record may be asked whether the work on it is finished
(core contract 1.182), whatever the states of its type are called:

| Condition | The records |
|---|---|
| `record is open` | whose work is not finished yet |
| `record is finished` | in a state their type or their workflow marks as finished (`terminal`, "Where the work is finished" above) |

```json
{
  "widget": [
    {
      "kind": "table",
      "title": "Still to finish, of any type",
      "type": "Record",
      "where": "record is open and record.updated <= today - 30d"
    }
  ]
}
```

A record is asked by its own workflow. A released document is finished, and open again while it is revised, except to a reader who
is not shown the draft. A record whose type has no states is neither, and so is one whose status is withheld from the reader. What
was put aside is in no list, as before. The view editor offers it as **The work on it**. A type whose records go through no
states, a history chart, a list's `sections` and a timeline's `progress` are refused it, in words.

### Anywhere under a place

A type with an `owner` says where each of its records is kept, in a field (`owned_by` unless the type names it). In the
condition of a widget of records, and in a board's quick filters, that field may be asked `under` a place (core contract 1.122):

| Condition | The records kept |
|---|---|
| `record.owned_by == 'WEB-1'` | in that place itself |
| `record.owned_by under 'WEB-1'` | in that place, or in anything kept in it, at any depth |
| `record.owned_by under of` | anywhere under the record the view is of |
| `not record.owned_by under 'WEB-1'` | everywhere else |

A widget of records of any type says `record.place` for that field. The place is named by its key, its title or its
address (`Project/7f3a`), and a list of them (`under ['WEB-1', 'WEB-2']`) is any of them. The view editor offers the choice
"is anywhere under", with a box that finds the place by its name or its key.

The places are looked up for each reader, through what they may open: a record in a place that is closed to them, or
that was deleted, is not found through it. When the place isn't there, or isn't open to them, the widget says "the place it
asks for isn't there, or isn't open to you" in place of its rows and its number, whichever of the two it is. A widget goes
through at most 20,000 places. Past that it says so.

`under` is refused in a type's check, a workflow's condition, a history chart, a section's condition and a timeline's
`progress`. Those read one record, or a record as it was on a day, and not what lies around it.

### `me` in a view's condition

In a view's `where`, `me` is the member looking at it, as their id, so one view is each reader's own:
`"where": "record.assignee == me"` (one view of the whole organization, which each reader opens on their own work). A member field holds that
id. `me` has no fields (`me.name` is refused). A type's `check` and a workflow's conditions are refused if they
say `me`: they are the same for whoever writes the record or whatever starts the run, so no one is reading.

A reference in a condition (`record.client == 'Client/7f3a'`) is the record it names, however it is written: plainly,
or with its display, in a list widget and in a number worked out in the database alike. It may be compared with the
record's key or its title as well (`record.client == 'ENX-12'`, `record.client in ['Harbour Co.']`, `!=` too): the text
is read as the records the field may point at that have that key, or that title in any case and without accents, among
those the reader reaches. A text that names none matches nothing.

The view designer's "mine" filter on a member field (`"rules": [{"path": "sme", "op": "==", "me": true}]`) writes
`record.sme == me`, the member looking at it, not the text `'me'`; a filter that says `me` comes back as that rule.

A work-item widget's `status` may be `open`, `claimed`, `waiting` (work of a workflow walking its states, between people's
steps), `held`, `done` or `cancelled`; it lists `open` and `claimed` when it says none.

## Skills

The base organization (`base/skills/`) carries skills every organization has (none now): an organization on the base has them as its
first layer, and an overlay is given them under its own (a skill of the same id in the overlay replaces the base's).

### A skill is a Markdown file

An action may check what an agent answers to a skill (core 1.299, [Skills](customizing.md)): the skill's setting `check: <action id>`.

Since core 1.271 a skill is a Markdown file, `skills/<id>.md`, with its settings on top (a module, an overlay or a connector that
ships one says `"requires_core": "1.271"`: an older core does not see the file):

```markdown
---
remark: Slips come from the client's own folder.
id: return-prep
title: Prepare a personal return
output: income, province, gaps
output.income.type: number
output.income.required: true
output.province.type: choice
output.province.choices: NS, NB, PE
output.province.labels.PE: Prince Edward Island
output.gaps.type: text
output.gaps.help: what the slips do not say
---

Total the client's slips into a draft return. Do not file anything.
```

The first line is `---`, and so is the one that ends the settings. Everything under it is the instructions, as they are written, but for
the empty lines around them. A setting is `name: value` on one line, from the start of the line. The rules are few, and this is no YAML:

- a value has no quotes and no brackets, and a colon in it is a colon;
- a list has commas between its values, yes or no is `true` or `false`, and a number is its digits;
- `output` names the answers in their order, and `output.<answer>.<what>` says one thing of one of them: what a field says in JSON.
  The words for a choice are `output.<answer>.labels.<choice>`;
- `remark` and `help` may have more lines: the name is said again for each. There are no `#` comments in the settings (in the
  instructions `#` begins a heading, as ever).

What Nova does not understand it refuses, all of it at once, by line: `line 7: required is true or false, not 'yes'`. It
reads the file as the JSON it stands for, and keeps it so: an upgrade, a review and an agent find the same skill in either form, and
moving one from JSON to Markdown changes nothing, asks for no approval and leaves what an organization made of it. Every `.md` in the
folder is a skill, but for a `README.md`.

A skill may still be JSON, `skills/<id>.json`. One that says how a picture is read (`reading`, below) has to be, and so has one with a
comma in a choice. A skill in JSON:

```json
{
  "id": "return-prep",
  "title": "Prepare a personal return",
  "instructions": "Total the client's slips into a draft return. Do not file anything.",
  "output": [
    {
      "name": "income",
      "type": "number",
      "required": true
    }
  ]
}
```

In the browser a skill is Markdown too: its page, what a proposal changes, and the editor. **Save as a file** on its page gives the version
in force as `<id>.md`, ready for a module's or an overlay's `skills/` folder. **From a file**, on the list of skills and in a skill's editor, opens a
file (Markdown or JSON) in the editor. Nothing is saved until it is proposed there.

A ready-made prompt may be written the same way, `prompts/<id>.md`: its settings are `id`, `title`, `summary` and `argument`, with
`argument.<name>.summary` and `argument.<name>.required`, and the prompt is the text under them.

### What a skill says

A skill that says `"organization_rules": false` is not told the organization's `agent_rules` (a trade's rules, which a
module's work outside any trade has no use for, and a small model repeats into its notes).

The `"chat": true` skill key of earlier overlays is read and ignored: Nova has no chat of its own. A skill holds `id`,
`title`, `instructions`, `output`, `reading` and `organization_rules`, and a remark; any other key is refused (with the
nearest key suggested), and so is an `output` whose answers do not each have their own name.

The instructions go to the model with the step's context, marked as data. The output fields become a JSON schema
for structured output, and the answer is validated against them. The model is asked for every field, in the order
the skill lists them, and answers null for one it leaves empty: a field it may leave out is still asked, in its
place. Claude is sent the same asked answer in the form its structured output takes (a field it may leave empty is
"its values, or null"; one with no values to choose from yet is only null; past 16 such fields the rest may be left out),
and what comes back is checked against the field rules like any other. So a skill that has the model write something down before reading from it (a document's words, then what
they say) lists that field first.

A skill whose step carries a picture can say how it is read first, by the agent's `reading_model`
([workflows.md](workflows.md#context-what-work-reads)):

```json
{
  "reading": {
    "words": "text",
    "form": [
      {
        "says": ["Statement of Remuneration Paid", "T4"],
        "fields": ["year", "box_14_employment_income", "box_16_cpp", "box_22_income_tax_deducted"],
        "always": ["year", "box_14_employment_income"],
        "answer": {
          "amount": "box_14_employment_income",
          "boxes": {
            "16": "box_16_cpp",
            "22": "box_22_income_tax_deducted"
          }
        }
      }
    ]
  }
}
```

The reading model is asked for each field by its key, so a key says what it holds; it reads best the fields it is
asked first. A key that names the box's printed number (`box_14_...`) lets Nova check where a value was read
from: the number written before a value is dropped, and a value that starts with another box's number is not taken
([workflows.md](workflows.md#context-what-work-reads)). A picture whose words are no form's is answered from its words
alone. What the form's `answer` names goes
in the answer as read, whatever the answering model would have written, so a small model cannot copy a value into
the wrong field; one the step requires that was not read sends the step to a person, unasked. The skill's
instructions tell the answering model it answers the rest from the file's `reading` (`words`, `fields`), and a guard
holds the answer against the words, which the answering model did not write.

## A module's code (pack.py)

A module's code file is its `pack.py` (the name is kept; an overlay's code is `scripts/*.py`, which may declare the tables marked
below and none other). Everything is optional. These module-level names are picked up:

| Name | What it is |
|---|---|
| `summarize(rec) -> str` | a one-line label for a record |
| `register(form) -> dict` | the subject record built from the registration form |
| `facts(rec) -> dict` | the headline facts on a subject's page; a value `"member:<id>"` shows that member's name. A module's `facts` is asked as well (each module's, then the organization's): return `None` for a subject that is not yours, and the first answer that is not `None` is the one shown |
| `ACTIONS = {"name": fn(engine, run, step, params, actor)}` | deterministic actions for automation steps. What one returns is its output: `summary`, a sentence saying what it did ("Asked 2 people to read it."), is what the record's page and a task reading it say of it (a record in it written as its reference, so each reader sees it named as far as they may read it); it is never data the action carries, which goes under its own key (`call_summary`, say), and each record it made and names there (as a reference or a list of them, under any key) is listed under it, linked |
| `PROVIDERS = {"name": fn(engine, run, step, member)}` | computed context (`provider:<name>`). A module's are loaded with its code, however the hub is made (an overlay that lists the module, `module install`, `serve`, `agents`, the command line). A module that does not run ("A module that stops running", above) has no providers loaded: a step that reads one is refused in words ("data provider 'x' is not loaded: the m module is not running (...)"), its record page still opens and says so, and every command that opens the hub prints a warning naming the module (`nova module review`, then `module upgrade`) |
| `ACTION_CHECKS = {"<module>.<action>": fn(hub, member, params) -> [(parameter, words)]}` | what a proposed step would be refused for when it runs, where that can be told now (core 1.317); asked when a workflow is proposed or checked as it is written, never of the text in force or at approval. Words name only what `member` may open. `params` also holds `_record`, the type the workflow is about, and `_in_spaces`, the spaces it starts in (core 1.343) |
| `ACTION_SAID = {"<module>.<action>": fn(hub, params) -> str}` | what a step of the action does, in words, on the workflow's page; `""` for the usual words (core 1.345). A parameter of type `record` may say `named_by`, the parameter that names it in words instead, and its `offer` `named`, `fn(hub, member, words, workflow) -> [references]`, which the editor reads fields from |
| `PROVIDER_WORDS = {"name": "what it shows"}` | a few plain words for each provider, shown where one is chosen for a piece of work (core 1.313); one with none is listed by its name |
| `OFFERS = {"<module>.<name>": {"offered": fn(hub, member, ref) -> bool, "fields": fn(hub, member, record) -> [{name, label, figure, type, choices}]}}` | for an action's `record` parameter that says `offer` (core 1.313), each part optional. `offered` is asked only of records the member may read and should make the test the action makes; `fields` is given the record as the member sees it, and names its fill-in fields for a `rows` parameter's `fields_of`. A name nothing gives (the module's code is not running) offers nothing |
| `GUARDS = {"skill-id": fn(values, ctxview) -> [problems]}` | extra checks on any answer for that skill, from a person or an agent. `ctxview` is what the answerer was shown (`context`, `run`, `step`, `item`), and `by`: who answers (`id`, and `kind`, `person` or `agent`), for a rule that holds an agent only. A guard that takes `hub` is given the `Hub`, to check against what the organization has on file (its rates, its settings); it reads, never writes. A problem may be marked for a person, or to be refused only once (below). A prompt block is guarded by `"block:<id>"`, or by its `extends` skill's guard |
| `TICKS = {"<module>.<verb>": {"every": seconds, "run": fn(hub, now), "name": "words"}}` | clock work a module brings (the optional `name`, 60 characters or fewer, is what a person reads where this work acted, "SBIR topics collection"; without it they read "Scheduled work (<module>)", never the id): `run(hub, now)` is called from the engine's tick, each at most once in `every` seconds (30 or more; a module's ids start with its own id and a dot; the last run of each is claimed with one atomic compare-and-set on its stamp, so two tickers, a served hub and a cron `nova tick`, never both run it in one period), outside any database transaction, so it may reach an outside service first (`hub.outside(...)`, below) and write through the hub after. `now` is the tick's time, an aware UTC datetime. A function that raises stops nothing: the track has `tick.failed` once for each different thing it says (its exception's words must hold no secret), and the third failure in a row gives the organization's escalation role one notice, which the next success closes. Code that is not running runs none. A `trigger.schedule` cannot go below 15 minutes and starts a run each time, which is why this exists |
| `PANELS = {"<module>.<name>": {"of": "Type", "show": fn(hub, member, ref, record)}}` | side panels a module brings to the page of a record of that type (or one under it), drawn side by side, without boxes, after the record's content (the page has no side column). `show` returns `None` (no panel) or `{"title", "tags": [{"text", "tone"}], "lines": [text], "link": {"href", "text"}, "rows": [{"ref", "text", "tags", "detail", "link"}], "copy": [{"label", "text"}], "note": text or [text]}`. It is called for the person looking and must read only as they may (`hub.linked`, `hub.read_record`, `hub.may_read`); it writes nothing. Every word is escaped, a row's `ref` becomes a link to that record, a `link` is shown only when it is an `http` or `https` address with a host and opens in a new tab, and a `copy` is a button that copies its text (nothing is written). A function that raises is logged and shows no panel; the page is drawn without it. Code that is not running shows none |
| `PAGES = {"<module>.<name>": {"title", "show": fn(hub, member, query), "act": fn(hub, member, verb, fields), "exists": fn(hub), "may": fn(hub, member), "list_of": "Type"}}`, or `{"title", "moved": "/views/…", "list_of"}` for a page that is now a view (core 1.311): its old address and links lead there | a page of the module's own at `/pages/<module>/<name>` (core 1.10). `show` returns `{"intro", "lines", "forms", "sections": [{"title", "lines", "forms", "rows": [{"text", "ref", "tags", "detail", "lines", "forms"}]}]}`; a form is `{"label", "verb", "hidden", "submit", "tone", "open", "help", "fields": [{"name", "label", "kind": text, select, textarea or check, "value", "options", "suggest", "help", "required"}]}` (one with no field is a button), and every word is escaped. `exists(hub)` false makes the page a 404 and `may(hub, member)` false refuses the person in words (left out, it lets any person in and no agent: a module that wants an agent on its page says so in its own `may`); a link to it appears on the list page of `list_of` and in a side panel that gives `"page": "<module>.<name>"`, only for who may use it. A change is a POST that carries a verb: `act` runs it and returns the words that say it was done (shown once, in green, on the person's next load of the page: kept by Nova, never in the address, so no link can put words there), or raises `Invalid`, which shows the page again with what was typed. It must change only what the module owns |
| `ROUTES = {"<module>.<name>": {"kind": "own" | "pass" | "record", ...}}` | an address the module answers (core 1.59, `nova/hooks.py`). `own`: `"prefix": "/x/"`, `"handle": fn(app, method, raw_path, headers, body)` returning `(status, headers, body)`, served before anyone is signed in (the route checks its own access, a token in the address say). `pass`: `"prefix"` (or a list), `"handle": fn(handler)` takes the connection over (a websocket), optional `"wants": fn(path)`. `record`: `"segment"`, `"handle": fn(app, req, rtype, rid, rest)`, `"methods"`, for `/records/<type>/<id>/<segment>/<rest>` with the person signed in and allowed to read the record (the core checks). `"side": true` (own and pass) serves it also on the `nova serve --route-host` addresses. A prefix is none of the core's own first segments nor a subject's path, a segment none of the reserved ones nor a part type's slug (nor may a part type made on the web take one as its slug), and no part claims what another does. The core has no entry of its own in these tables: the office editor is document control's, and `modules/dms/lib/editor.py` is a whole example of them. The five tables of `nova/hooks.py` come from a module or connector: an overlay has no pack.py, and its scripts/ are not read for them |
| `VIEWERS = {"<module>.<name>": {"extensions": [...], "embed": fn(app, record, attachment) -> frame address or "", ...}}` | how a record's page shows a kind of file: optional `ways(app, record, attachment) -> {"edit" \| "comment" \| "read": address}` (core 1.174: the page of its own it opens in, by what the reader may do there; the record's page has the first of them as the button at its top, "Edit document", "Comment in the document" or "Read full screen", and the others beside the file), `buttons`, `refused` (html beside the file's name, and beside the frame), `without` (words when there is nothing to frame), `revision` (a released revision, read only), `extension(name, content_type)`, `shown`, `edited_by` and `commit(hub, member, ref)`, which `Hub.update_record` asks before a move. Each extension has one viewer |
| `EDITING = {"<module>.<name>": {"host": fn(hub), "without": "words", ...}}` | who edits office files here (`nova/hooks.py`, which gives each function's arguments and answer). Nova ships one, the Collabora connector's (`connectors/collabora`). A part registers one entry, with every function (`without`, `events` and the three optional ones may be left out); where two parts edit, the organization's `file_editor` says which, and until then the first installed. Optional: `working(hub, ref, field, blob)` gives the bytes an open copy holds that are no version yet, `save(hub, ref)` saves what is open before something else writes, `let_go(hub, member)` saves and ends what is open when the part goes, `found(hub)` says whether its server is there. `host` builds what the rest works on, kept as `hub.editor` where pages are served or agents run (None where it is not set up; `without` says so). `refusal`, `check_plan` and `edit` are an agent's edit (its `edit_file` tool); `file_of` names the file the workflow action `agent_edit` is about; `threads` and `reply` read and answer a comment inside a file; `blanks` (`{"ext": ("Label", "the same in a sentence")}`), `offered`, `make_blank`, `page` and `new_html` are the blank files a document is started from. `events` (`{"<event>": "what somebody did"}`) is how an activity feed says the events it writes on the track. Without an entry nothing edits a file: agents are not offered the tool, `agent_edit` is not offered to a workflow (one in force goes on, and the record says why no edit was made), a comment inside a file is answered on the record, and no blank file nor its setting is shown |
| `AGENT_READS = {"<module>.<name>": fn(hub, record, file, data)}` | a file agents are given only in part (core 1.169, `nova/agent_reads.py`): asked of every file an agent might read, it returns `None` for one that is not its business (it says so from the record; `data()` reads the bytes), else, for a workbook, `{sheet: {row number: {column number: words}}}`: of each sheet named, agents are given those rows and no other, a cell with the words given for it instead of its own; a sheet not named is given whole. It holds for the documents of a step, of a mention and of an agent's own search, for a file a mention or a step's `file:<field>` hands over, and for the file itself, which no agent downloads or edits; what is left out is in no count, place or row number an agent is told. One that raises leaves the whole file out. People read all of it. The function is asked of each record that holds a file, so it answers for every record it means, not for a file wherever it is |
| `SELFCHECKS = {"name": fn(ctx)}` and `ENV = {"NOVA_NAME": "words"}` | a check `nova selfcheck` runs beside its own (in Tapas mode only, from the files the server runs), and an environment variable `nova --help` lists |
| `OUTSIDE = {"provider id": "words"}` | the providers whose text strangers wrote (an SBIR topic's description, an email): a step an agent does that reads one is outside work, so its answer is only a draft a person decides on (docs/customizing.md, "Internet access"; docs/workflows.md). The words are shown to the owners before they sign (the module's page, `nova module review`, `nova module plan`, `nova overlay review`) and said again at install and upgrade. Written as a literal table in pack.py (see below) |
| `UNREAD = {"action id": {"params": ["text"], "words": "..."}}` | the actions an automation may use with `"unread": true`: they send an agent's words as they are, to the one place the record names, with no person reading them first. `params` are the only parameters the action takes there, `words` what it does, in a sentence. Listed to the owners who approve a workflow that uses one, to those who review a module that has one before they sign, and at install and upgrade. Written as a literal table in pack.py (see below). A module's code only: an overlay's scripts bring none |
| `WRITES = {"id": fn(record) -> {field: value}}` | what a move writes besides the fields it asks for, as code (`"writes": "<id>"` on a transition of the `lifecycle`): given the record as it would be once moved, it returns the fields to write in the move's own write. It takes `hub`, `ref`, `today` and `record_type` when it names them; not loaded, it refuses the move |
| `CHECKS = {"id": fn(record) -> [problems]}` | a move's check that is code (a `check` of a transition with `"code": "<id>"`): given the record as it would be once moved (its fields, by name), it says in words what does not hold. One that takes `hub` is given the `Hub`, to read the organization's settings and what it has on file (it reads, never writes); `today`, the organization's date; `record_type`, the record's type; `member`, whom its words are for (left out when there is none), so that it names no record they may not be told of. One not loaded refuses the move |
| `GATES = {"id": fn(record, settings) -> True \| words}` | what a gate that is code asks (a `gates/<id>.json` with `"code": "<id>"`, [workflows.md](workflows.md#gates-what-has-to-hold-before-a-record-takes-a-way-out)): given the record (its fields, by name) and what the edge says of the gate's settings, it returns `True` when it holds, else the words of the refusal, or nothing for the gate's own `message`. It takes `hub`, `ref`, `today`, `record_type` and, for a gate about a person, `member` when it names them; `reader` is whom the words of its refusal are for, whoever makes the move (core 1.234). It reads, never writes. One not loaded refuses the move |
| `STANDINS = {"skill-id": fn(ctx) -> {answer, escalate, reason}}` | deterministic answers, so tests need no model (`ModelGateway(hub, scripted=True)`). `"block:<id>"` answers a prompt block, `"research:<skill id>"` scripts what a step that names `internet` searches and reads before it answers (`fn(ctx) -> {text, calls}`), `"mention"` an agent's reply where it is mentioned (`fn(ctx) -> {body}`; `ctx` is what it was given there: `mention`, `record`, `thread`), and `"chat"` the next move of the research loop (`fn(ctx) -> {text, calls: [{name, args}]}`; `ctx` has the `messages`, the `tools` by name and the `system` prompt) |
| `UPGRADES = {"id": fn(hub, actor) -> dict \| None}` | what a new version does to what an older one left, each once, as part of the upgrade (`Hub.run_pack_upgrades`; more than about 300 records, with everyone locked out). One that raises leaves everything on the version there was. It runs as Nova (the `hub` actor), and may also propose a change to an agent's profile (`hub.propose_agent_profile`): a policy owner approves it as any other, so an upgrade never puts more in an agent's hands by itself |

**An overlay's stored-data upgrades** live in `scripts/upgrades.py` (an overlay has no pack.py): `UPGRADES = {"<overlay>-<id>": fn(hub, actor)}`, the same functions and rules as the row above, with ids that start with the overlay's name (`acme-<id>`). The file is code like the rest of `scripts/`: it is in the overlay's code hash and digest, so a changed one is not run until a policy owner reviews it (`nova overlay review`) and another upgrades to it (`nova overlay upgrade`). Each upgrade then runs once, as part of `nova overlay upgrade` (the ids done are kept, on the track as `organization.upgrade_applied`), as Nova, called again if it returns `{"more": True}`; it returns None while what it needs is not in force yet, and runs again at the next approval or start. An overlay installed afresh has nothing an older version left, so none of its upgrades run there. Write each to be safe to run again on records it already made.

**`hub.outside(service_id, base=..., read_env=..., write_env=..., actor=...)`** is how module code (an action, a tick, a
provider) calls an outside service's JSON API with a credential, and nothing else in Nova does. It gives a client with `get(path,
params, etag)` and `post(path, body, only=<pattern>)`. https only, and public addresses only; the request goes to `base`'s host
alone, with no redirect followed; the bearer is the value of the environment variable `read_env` NAMES for a GET and `write_env` for
a POST, never the other (an unset or unnamed one is said in words and nothing is sent); JSON only, 2 MB, one 15 second deadline;
`only` is a pattern the post's path must match in full, checked before anything is sent. Each call is on the track as
`outside.called` (the service, the method, the path without its query, the status), never a header, a token or a body. An agent
that only answers (a web agent) is refused it, and no MCP call reaches it.

A service with no key (a public JSON API, core contract 1.14) is `hub.outside("weather", base="https://api.example.org/public/api", public=True)`: no variable is named
(naming one with `public=True` is refused), a GET sends no `Authorization` header, a POST is refused (a public service is read only), and every other rule above
still holds.

**A public site's search form** (a public website whose search page has a Download button, an HTML form whose POST returns
the results as a CSV, and no API): `hub.outside("register", base="https://grants.example.org", public=True, forms=("/search",))`
declares the pages whose own form may be submitted, and the client then has
`submit_form(page, *, fields=None, button=None, max_bytes=10_000_000)` returning `(status, headers, raw bytes)`:

```python
reg = hub.outside("register", base="https://grants.example.org", public=True, forms=("/search",))
status, headers, raw = reg.submit_form("/search", fields={"q": "solar"}, button=("op", "Download"))   # raw is the CSV
```

It GETs the page, reads the HTML form that posts to that page (or the page's only form), keeps the form's hidden inputs as
they are (a build id, a form id: such sites need them back), adds `fields` (a field with a hidden input's name replaces it)
and the `button` (a `(name, value)` pair), and POSTs them urlencoded to the form's action. Cookies the page set go back on
that one POST only, held in memory, never kept or logged. It is refused in words, before anything is posted, when: the
service is not public, or the page is not one named in `forms`; the form has a password or a file input, or does not post;
the form's action is on another host, is not https, or is not the address of a declared form; the answer is a redirect (never
followed) or is larger than `max_bytes` (at most 50 MB). `post()` on a public service is still refused, and a public
service without `forms` is exactly as before. Each submission is `outside.called` as a POST to the page's path, with its
status: never a field's value, a hidden input or a cookie.

**`OUTSIDE` and `UNREAD` are literal tables.** Write each out as a dict in pack.py (a table built in code is refused):

```python
OUTSIDE = {"sbir-topic": "the title and description of one solicitation topic and its solicitation, written by the agency"}
UNREAD = {"sbir.fill-document": {"params": ["fields", "notes", "gaps", "agent", "by_kind", "outside"],
          "words": "writes the analyst agent's answers, as it wrote them, into one chunk of the fields of a submission's documents"}}
```

(The `sbir` module's, shortened, from `modules/sbir/pack.py`.)

Nova reads them with `ast`, without running the file, from the same bytes that are hashed, because the checks on workflows
and what owners are shown have to hold where the code is not running (a module whose code has not been reviewed, a plan of an
upgrade). When the code does run, the tables it runs with must be the literal ones, or the pack.py is refused. A table that is
only read never makes an action runnable or a provider loaded. `UNREAD` lists only actions the same pack.py gives in its
`ACTIONS`: never one of Nova's own (`message.send`) or another module's, which the pack.py is refused for.

**Names a module's pack.py reserves (core 1.6).** `TICKS`, `PANELS`, `OUTSIDE` and `UNREAD` mean something to Nova now. A pack.py written for
an earlier core that already uses one of these names for something of its own, outside this repository, fails to load until the
name is changed: `TICKS` must be a table of clock work (above), `PANELS` a table of side panels, and `OUTSIDE` and `UNREAD` literal tables that are what runs.

`summarize`, `facts` and a stand-in may take more arguments by name, and are given those they name:

- `today`: the organization's date (`facts` only).
- `is_a`: Nova's `is_a(type, base)`. With it, the code treats a record by its type's family and not its exact type,
  so a type under one of the module's types counts as its parent. A module's `facts(rec, is_a=None)`
  may give an age to any `Individual`, an overlay's `Farmer` under it included. Without it, the code sees only
  `rec["resourceType"]`.

A module whose code outgrows one file puts more of it in `lib/<name>.py`, a module a file. Each runs first, in name
order, as a module of its own, and sees `pack` (pack.py's module, for its helpers, at call time) and `lib`. pack.py
runs last and reaches them as `lib.<name>`, so its `ACTIONS`, `GUARDS` and `CHECKS` may name their functions
(`"ledger.post": lib.ledger.post`). One hash covers pack.py and every `lib/` file. Only the bytes that were hashed
run, and a change to any of them is reviewed as a change to pack.py is. An overlay brings neither: its code is `scripts/`.
While a changed `pack.py` (or a `lib/` file) waits for its review and upgrade, Nova runs none of the change and goes on with
the copy it keeps of the one in force ("Where an installed module lives", above).

Guards are where an organization's hard rules live. A guard is code, and a module's code runs only as reviewed: while
no reviewed copy of a module runs here, every step whose skill or block came with that module takes no answer until one does
(its guard cannot run, so the answer is not taken unchecked).
An agent's answer a guard (or the step's fields, or a check) refuses is on the track as `item.answer_refused`, with
the step, which answer it was and Nova's reasons, never the answer itself; Nova writes it, so an agent on a
remote runner has it too, and the record's History says "Nova refused … first answer: …" above the answer taken.
For example, a module's guards may refuse an invoice whose amount does not match the price list, or a draft note that claims to be signed.

A guard starts a problem with one of two marks from `nova.fields` when refusing the answer again would be wrong
(a start guard's words take neither):

- `FOR_A_PERSON`: it is not the answerer's to fix (whose the work is, whether it is on file). The agent runner asks no
  second time: the work goes to a person at once, with why.
- `ONCE` (core 1.84): fix it if you can, but it is not worth refusing the answer a second time for (a figure drawn
  badly beside words that are fine). An agent's answer is refused with every problem, the marked ones too, in words
  without the mark. Its next answer on the same take of the work is refused only for the unmarked ones, and with none
  it is taken: what is still wrong is for the step's own action to deal with, so that action checks again. It is the
  answer refused before that counts, for any reason: one refused first for a missing field has used up its turn and is
  never told of a marked problem. Nova reads this from the track (`item.answer_refused`), so it is the same for a
  runner in the process, over HTTP or over MCP, and nothing a client sends changes it. A take begins when the work is
  claimed (finishing open work claims it), and ends when it is given back (released, or passed up to people): work
  taken again, or asked of the agents again, is told afresh. A person, a model acting for a person and a workflow's
  own answer (`record.advance`) are never refused for a marked problem, and are not shown it.

## Names an older Nova used

Nova called an organization a "practice" until the word was changed to "organization". What an older Nova or a client's
own files hold keeps working, and the track is never rewritten:

- **An overlay's `practice` key** (and `practice.<module>` with its settings; in an old TOML overlay, the
  `[practice]` table) is read as `organization`, in both formats. An overlay that has both is refused, with a message saying
  they are the same. A skill's `"practice_rules": false` is read as `"organization_rules": false`.
- **Stored data** is moved when the hub opens (once; nothing is left under the old name): the settings (`practice`,
  `practice_local`, the pinned pack settings' `practice` key, the MCP access and requests of the `practice` server), and the
  authorization tuples of the object `practice:main`, which become `organization:main` (the hub's own tuples; an OpenFGA store
  is not touched). With OpenFGA as the backend, run `nova openfga init` again after the upgrade: it makes a new store with the
  model, which now has the type `organization`, and copies the tuples into it from the hub, as they are now.
- **The track** keeps its `practice.installed`, `practice.upgraded`, `practice.changed`, `practice.code_approved` and the other
  `practice.*` events as they were written (the chain and the signatures stay valid, `nova verify` passes); new events are
  `organization.*`, and everything that reads the past by kind reads both.
- **Addresses**: `/settings/practice` goes to `/settings/organization`, and `/mcp/practice` is the `organization` MCP server.
  Code written for `hub.practice` or `pack.practice` still reads, as an older name of `organization`.
- **Keycloak**: the default realm name is now `organization` (`KEYCLOAK_REALM`, `nova keycloak realm --realm`); a deployment whose
  realm is still named `practice` sets `KEYCLOAK_REALM=practice`.
- **Roles and access classes** are groups and schemes of the same ids. The tuples a hub stored as `role:<id>` and
  `data_class:<id>` are written again as `group:<id>` and `scheme:<id>` when it opens, and the track is not rewritten. With
  OpenFGA, run `nova openfga init` again after the upgrade: an existing OpenFGA store only gets the new tuple names (and the
  model's new types) from a fresh `nova openfga init`; Nova itself writes and asks only the new names. What an overlay says in the
  old keys is refused (see "Groups, schemes and access").
- **Who may comment** can be said apart from who may view, in a permission specification (core contract 1.220). An OpenFGA store
  needs the model's new relation for it: run `nova openfga init` again after the upgrade.
