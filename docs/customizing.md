# Customizing Nova

The core knows nothing about any one business. What makes a Nova install a software company, a research lab or your own organization
is a set of **definitions**: JSON that says what you keep records of, how work moves, who may do what, and what
agents know how to do. You customize Nova by changing definitions, not by changing the core.

If you have not set up an organization yet, start with [Getting started](getting-started.md).

## Pick your level

There are four ways to customize, from least effort to most. Start at the top and go down only when you need to.

| You want to | Do this | You write |
|---|---|---|
| Change how a running organization works | [Use the pages of Setup and Settings](#1-change-a-running-organization-in-the-browser) | nothing: it is done in the browser |
| Run your own organization | [Write an overlay](#2-your-own-organization-an-overlay) | one `pack.json`, a few lines |
| Add a capability any organization can install | [Write a module](#5-a-capability-any-organization-can-install-a-module) | a `module.json`, types, views, workflows |
| Set up a different kind of business | [Write a module for the trade, and an overlay on it](#6-another-kind-of-business-a-module-and-an-overlay) | a module with the types, workflows and skills, and an overlay that requires it |

Two things hold at every level:

- **A change is a proposal.** One policy owner proposes it and a different one approves it, after seeing the diff.
  The organization's owner may approve alone, with a reason, where no second person could: the approval is signed and
  marked "approved alone by the owner" on the track and on the approvals list. Whoever holds the organization's key may
  too (`docs/tapas.md`). For a definition, both are said by [Setup's workflow](spaces.md#who-approves), which may say otherwise;
  What is asked for about people, agents, outside connections, access or settings and modules is said by [workflows of their own](spaces.md#what-is-asked-for).
  Setup lists each such rule under **Who approves**.
  That is true in the browser, on the command line and for files on disk. An organization with two policy owners can try both sides. A proposed type, skill, workflow or block sends a notice to the
  other policy owners, on their work and in the list of what waits for a second policy owner; it is closed once the
  change is approved, declined or withdrawn. A second change to the record structure is made on top of the first one
  waiting, never from the version in force, so it does not drop it.
  Definitions of any kinds may be proposed together: a record type, its workflow, and the screen, skill, gate, block or action the
  workflow uses. They then wait as one entry, on one page that shows what each of them changes as if all were in force, with the
  code of each block and action whole, and are approved or declined once: all of them come into force, or none. The page of each links there.
  Whoever proposed several changes one by one makes them one later: on the page of one of them, **Approve it together with other changes**
  lists their others that wait. Who may write a kind is the same either way: an agent never proposes code, nor what it is itself told to do.
  Which records follow a workflow is said by workflow specifications, not by record types: the workflow editor says which
  ones name it, or that none does yet, and then has **Propose it and name it in a workflow specification**. That proposes
  the workflow and the next version of the specification you choose, with a line that names it: one approval, on one page,
  puts both into force or neither, and whoever wrote either does not give it. It is not offered for a specification that
  holds a change of someone's, or where records in its spaces follow another workflow of the type: change it on its own
  page, which asks what becomes of them. Declined or withdrawn, the specification is left a draft that says what is in force.
  A change to any definition may also be kept as a **draft** while somebody writes it: **Keep as a draft** in its editor, also while it
  has mistakes. A draft runs nowhere, and nobody is asked about it. Its author carries it on, sends it for review from the definition's page
  (it is checked then, and waits for a second policy owner under the same version number) or drops it. Each draft is one person's; somebody else
  begins their own from it, and then neither of the two approves it. When another version comes into force meanwhile, the draft isn't sent until its author has seen that one and
  kept the draft again, so nothing approved is quietly undone.
- **Create workflow makes a new one, never a version of one there is.** Its id is made from its title, with a number where that one is
  taken; an id typed by hand that is taken is refused. A new version is proposed from the workflow's own page.
- **A view is a record, and nobody approves it.** It runs no code, changes no record and shows each reader only the records they may
  read, so it is in force once it is saved ([A view](#a-view)). An organization that wants them reviewed gives the View type a workflow.
- **The rules are not configurable.** Every agent has an owner, agents never sign, high-risk agent work is held for
  its owner, and every event is on the signed track. A module or overlay decides *what* is high risk and *who* signs. It cannot
  switch the rule off. The README lists the rules.

## 1. Change a running organization in the browser

Everything an organization manager changes day to day is done on a page, with no file and no restart. What still needs a file, or the
command line, is listed after the table. It is in two places:

- **Setup** holds whatever is a record: the people, the workflows, the record types, the views, the modules and the rest. It is the first
  of the spaces on the left ([Spaces](spaces.md#setup-the-space-that-holds-how-the-organization-works)): each kind is a line under it, and a
  line opens the list, with the way to make one at its top. The **+** beside Setup makes one of any of them. For whoever may read it, what
  happened is there as well, under *Audit*.
- **Settings** holds what is true of the whole organization and is no record. It opens from the menu under your name, *Organization
  settings*, and is one short page, with how each setting stands now. Everyone reads it; a policy owner changes it.

**The search on Setup's page** finds a workflow, a record type, a view, a block, an action, a skill, a module, a group or a person by name,
and a setting by its name or by what is said of it (*Time zone*, *Exports are made as*), which opens with the keyboard on that field. It
shows only what you may open, says where each result is, and shows no setting's value. The box in the top bar searches the records and
the work.

Addresses from before (`/workflows`, `/define/types`, `/modules`, `/settings#setting-timezone`) still open the same thing.

| Page | Path | What you change there |
|---|---|---|
| Setup | `/records/Setup/setup` | who works here (people, agents, services and groups) , every definition and every module, with who looks after it, its comments and where it stands; its **+** makes one of any of them |
| Settings | `/settings` | one line for each setting, with how it stands now: Organization, Where data goes, Connections and, where they are used, Frames, Groups from signing in and your overlay's own |
| Organization | `/settings/organization` | the organization's name, contact details and time zone. A policy owner changes them; everyone else reads them. It also shows the overlay it runs and why each module is here (the overlay requires it, or another module needs it), and, under "About this organization", what it is built from |
| Team | `/team` | in Setup: people, agents and services, with their groups, owners, and an agent's model, skills, risk limit and how much work it has |
| An agent's page | `/team/<id>` | whether its worker runs and, when it does not, why and who can put that right; then its work queue, kept current: what it is working on, what waits in the order it is taken, and, of the last two weeks, what it could not do (its model gave no answer) and what it passed to people, each with the reason. Work you may not see is only counted |
| Modules | `/records/NovaModule` | which modules are installed, why each is here, which version runs and which waits; under them, for a policy owner, those not installed yet and the way to add one. A module is reviewed, installed, upgraded and removed on its own page |
| Workflows | `/records/WorkflowDefinition` | how work moves: draw it in the diagram editor, or edit its JSON |
| Record types | `/records/TypeDefinition` | what you keep records of: their fields. A type's page opens on a preview of its states and its create form, with what the workflow writes and what a move asks for below it. A proposed version shows the same preview before it is approved: a field that is new, changed or moved says so in its label, removed fields are listed after the form, and the text's changes fold under it. A version that removes a field also names the [views](#a-view) that read it, for each reader those that they may open |
| Record structure | `/define/structure` | the second tab of Record types: what is part of what, and the links between records. A type with several owners is drawn once, under the first, and names the others; dragging it onto one more adds that one, and its panel is where one is taken away. A type made part of another there is said as `"owner"` with `"hidden": true`; where it already has a field naming that kind of record, as `"part_of"` that field, since its records hold it |
| Screens | `/records/ScreenDefinition` | what the forms and pages of several record types show, in what tabs and order. A screen is changed once, for every type that uses it, and its page says which do |
| Views | `/records/View` | boards, tables and dashboards |
| Blocks | `/records/BlockDefinition` | reusable steps: Python, an agent prompt, or a call to an outside engine |
| Gates | `/records/GateDefinition` | what has to hold before a record takes a way out of a state, and where each gate is used. Your own are written in a form ([Writing workflows](workflows.md#gates-what-has-to-hold-before-a-record-takes-a-way-out)) |
| Setup's workflow | `/define/setup/setup` | *How it works* on Setup's page: the one way a definition goes from a draft into force: its states, its moves, who makes each and what it asks ([Spaces](spaces.md#setups-workflow)) |
| Skills | `/records/SkillDefinition` | what agents know how to do: instructions, and the shape of the answer |
| Groups | `/records/UserGroup` | each group of people (and agents): its members, its history and its comments. A group is a record; people join it from the people page |
| Who may do what | `/settings/access` | in Setup, under Audit: who may do what, by person and by group, read only. Change what may be done with records in a permission specification, and a workflow's Start and exit lists on the workflow's **Access** tab |
| Where data goes | `/settings/data-location` | the law the organization works under, the models off the premises each agent may use (stop, replace, files), the outside servers and the search the modules ask for (approve, end) and those a policy owner adds there ([below](#adding-a-web-search-or-a-tool-server-on-the-page)), and what each agent reads the internet with, whether it answers mentions, and the addresses agents with internet access may read |
| Frames | `/settings/frames` | the context every agent is given, from the organization's Frames registry (below). Shown once Nova has one |
| Your overlay's and its modules' own settings | `/settings/declared/<key>` | the groups of settings they declare (the `sbir` module: SBIR work: the default lead, the space and the names of a month's folders) |
| Connections (MCP) | `/settings/connections` | which MCP servers are switched on, and tokens for clients |

A permission specification's lines, a workflow's lists, the organization's lists (policy owner, member admin, break glass), the law, the overlay's own
settings, listed models and internet addresses are **proposed by one policy owner and approved, signed, by another**, as a record
type is: the page says in words what approving does, and a second policy owner approves it there or in Your work (or the
organization's owner alone, with a reason, as above). Who is in a
group is changed by a member admin; putting someone into a group on the policy owner or member admin list, or an agent into a group
on a restricted scheme's lists, waits for a second policy owner. A group is the overlay's own: a module names none, and the
approved change to a list is the organization's own version, which a later upgrade of the overlay never overwrites (when the upgrade
says something different of the same list, its new text is proposed beside the organization's, and a policy owner other than the
one who upgraded approves or declines it; a list nobody changed here takes the new text at once). The
Organization page ends with "About this organization": the base, each module and the overlay with their versions. They
change when upgraded, not on a page. A group marked **people only** (in the overlay's group, or on
its record) is refused to an agent or a service, and an agent that was in it before leaves it. A person's own chat does not act with it unless that is proposed and approved on its page ([docs/tapas.md](tapas.md)). That a model off the premises can be
used at all is the server's own switch, which whoever looks after the server turns on: the pages say so in words.

**Every definition is also a record.** Nova keeps one for each workflow, record type, screen, skill, block, action and gate, with the
definition's id: `/records/WorkflowDefinition` lists the workflows, `/records/TypeDefinition` the record types, and so on. They are kept in the
space **Setup** ([Spaces](spaces.md#setup-the-space-that-holds-how-the-organization-works)), the first of the spaces on the left. The record
says what the definition is called, what it is for, where it stands (draft, in review, in force, retired), which version is in force
and which one waits. On it people comment, follow it to be told when it changes, and see who looks after it: whoever wrote it, until
a policy owner gives it to someone else (it is in nobody's Your work for that). Its history is the definition's: who proposed, approved or retired which version, and why.

The record holds no second copy of what the definition says, and nobody writes it: a definition changes only by a version that is
proposed and approved, and the record changes with it or neither does. Nothing the organization automates runs on one or changes
one, and a search of everything leaves them out, as does the help with writing a query (search with `type = WorkflowDefinition`).

A definition and its record have one page. What the definition says is its content: a workflow's stages, the versions there are, and
the approval of the one that waits; the strip above says for whom it waits. Below it are its comments, links and history, as on any record. Its earlier address
(`/workflows/<id>`, `/define/types/<id>`) shows the same page, so a link to it still works. A view has no record, and its page is as it was.

**Where it is used.** A definition's page lists the definitions that name it (the workflows that use a skill, the types on a screen, the
specifications that give a workflow) and the spaces it counts in: where a record it holds for is kept, or where a new one would follow it. A space
whose lists keep the reader out is counted, not named, and of a private one nothing is said. Policy owners are told how many records it holds for too, and whoever approves a change is told both
before they sign: of several changes approved as one, what they reach together.

**Back to the default.** A definition that came with a module, the overlay or Nova, and says something else now, has **Back to the default** on
its page, for a policy owner. It proposes the text it came with, as it is installed now, as a new version; a second policy owner approves it
like any change, and a module's definition is then kept in step with its module again. What other modules added to it stays. A definition the organization
wrote itself has nothing to go back to. The **Standard** specifications have it too ([Spaces](spaces.md#how-a-space-works-its-specifications)): it
sends what Nova brought for review.

**What still needs a file or the command line.**

- **The overlay itself.** Its `pack.json` (the base it names, the modules it requires, its groups, schemes and their lists (`access`), its people and agents at first
  install, its portal and calendar, the words it gives a module's types, `leave_out`, the groups of settings it
  declares, its connectors) and its `scripts/` are files, set up with `nova init --overlay` and changed by an overlay
  upgrade that is reviewed like a module's. Settings changes the values the overlay declared; it does not edit the overlay.
- **A module's own files.** A module (types, workflows, views and skills as files, and `pack.py` code) is written on
  disk. The browser installs, upgrades and removes the modules that come with Nova and those a policy owner adds as a signed file
  (overlays.md, "Add a module from a file"), with one policy owner reviewing its code and another installing it; it does not write
  them. An installed one runs from a copy the organization keeps.
- **Code.** Python blocks are written in the browser, but they only compute: they write no record. Code that does more
  (actions, guards, stand-in answers, clock work, pages) is a module's `pack.py` or an overlay's `scripts/`.
- **A connector,** and what the server itself decides: the keys and addresses of the models it reaches, and whether
  models off the premises may be used at all (`NOVA_ALLOW_EXTERNAL_MODELS`, which Settings says in words but whoever looks
  after the server turns on).

To try it: sign in as a policy owner, open **Workflows**, choose a workflow and **Edit workflow**. Change a step's
work or add a task, and save. Then another policy owner approves it (or the organization's owner, alone, with a reason). Runs that had already started finish on the
version they started with.

A new workflow has only its start: the first state added is where the start leads, and nothing is checked until there is
something to check. In a workflow's diagram, selecting a state, its work, an automation, a way out, the start or **Workflow settings** opens its
settings in a popup; **Add a state** opens it for the new one, which is in the diagram only after **Add state**. **Done** applies what
was changed, as one step for Undo. **Cancel** and Escape leave the definition as it was, and **Bring them back** returns what was left
out. A state's work and ways out open one level in, with a way back. What is set less often, and what is written as text, is under
**More**. A definition somebody may not change opens in the same popup, read only.

A state's popup has its name, what people see there and how it looks; **While a record is here** (finished, locked, in force,
put aside, final, and for a finished one **Its work was never done**); **Who may edit it here**, or for a locked state **Who may
comment here**, which only take away from what the permission specification gives; **What is kept in it**; its work, with **One
piece after the other** where there are several; and its ways out. A way out's popup has the button's label, where it leads,
its gates and automations, and for a move a person makes by hand **Ask for a comment** (the move is then refused without one),
**Asked before the move** and **What the signature means**. Under **More** are its condition, **Nova makes this move** and
**Nova takes it**, **The main button**, **It is taken by hand**, **Fields it fills with who and when** and **Escalation may
take it**. What the popup has no control for (the signatures given in a state, what a move writes, that it takes a record out
of use or drops a revision) is shown in words with "Changed in its text", and is kept as written.

The editors check a definition as you type and list every problem in words. [Writing workflows](workflows.md) is the
reference for what a workflow can say.

## 2. Your own organization: an overlay

Nova is built in layers: the core, the **modules** (a domain or a capability:
document control, the wiki...), the **base organization** every organization starts from, and your **overlay** on top. No
module is an organization by itself, and none is installed unless an organization asks for it.

An **overlay** is one organization. It names the base organization (`"base": "base"`, shipped with Nova, with no types of its
own) and the modules it requires, and brings its own name, groups, agents and settings. It names no people: a new organization starts empty and its people come from Tapas.
It is how one company or one office gets its own name, groups and modules. An overlay normally lives in its own repository, not in
Nova's: `overlays/` here holds examples, which you can read and copy:

| Overlay (in `overlays/`) | What it is |
|---|---|
| `openteams` | a company that builds and supports open-source software, for now with its SBIR proposals and nothing else: its groups, who may do what, its three SBIR agents and what they look for. It runs on document control (`dms`) and the `sbir` module ([docs/sbir.md](sbir.md)); relationships were left out of it for now |

This is a complete overlay (`northside/pack.json`, in your own repository). `requires` lists the modules this organization
runs (id and least version), installed first, and `Client` is a type of its own (`northside/types/Client.json`):

```json
{
  "base": "base",
  "requires": ["dms>=15"],
  "organization": {
    "id": "northside",
    "name": "Northside Design",
    "timezone": "America/Toronto"
  },
  "subjects": [
    {
      "type": "Client"
    }
  ]
}
```

Set it up like any organization:

```sh
nova init --overlay northside --owner "Your Name"
```

Every definition file is JSON (a skill is a Markdown file with its settings on top, [below](#teach-an-agent-something-a-skill)), in one fixed layout (two-space indent, keys in the order written, a trailing newline) that
the hub itself writes, so a diff shows only what changed. JSON has no comments: explain anything with `"remark": "..."` on
any object (a list of lines for more than one line). A remark is read and dropped where the text is parsed, so no check,
page, agent or compiled definition sees it, and a change to remarks or layout alone needs no approval. Long text (an agent's
`instructions`, a `prompt`, a `summary`) may be written as a list of lines. An editor can check a file against the JSON
Schemas that `nova schema export` writes to `docs/schema/` (add `"$schema": "../../docs/schema/type.json"`, the path
relative to the file). `nova overlay convert <dir>` turns an older TOML overlay, module or connector into JSON, comments
becoming remarks (`--dry-run` shows what it would do); TOML is still read for one release. See
[Overlays and modules](overlays.md#definitions-are-json-with-remarks-and-no-comments).

What an overlay may say:

- **`organization` keys replace the base's one at a time.** Name what differs and leave the rest.
- **Any other top-level key replaces the base's whole.** If you write `members`, you write every member; the
  same goes for `groups` and `schemes`.
- **A definition replaces a module's or the base's by its id.** Put `workflows/client-review.json`,
  `skills/client-brief.md`, a type, a block or a view in the overlay's directory, and it is used in place of
  the file with that id. A file with a new id is added.
- **Words for a module's types, without replacing them.** `types.<TypeId>` says a type's `key`, `label`,
  `plural`, `summary` and number pattern (`number`) ([Overlays and modules](overlays.md)).
- **Its own groups and who may do what.** `groups` names the organization's groups, `members[].groups` says who is in each, and
  `access` lists the groups that may view, create, edit, delete and move each scheme's records, start each workflow and take
  each of its exits, and hold the organization's own powers. A module names no groups. See "Groups, schemes and access" in
  [Overlays and modules](overlays.md).
- **A type of its own can be a kind of one a module brings.** `types/Farmer.json` with `"extends": "Client"` adds a
  kind of individual: it has every field, check and lifecycle of `Individual` (and of `Client` above it, the overlay's own types), adds its
  own fields, and is filed, listed, searched and worked on wherever an individual is. See
  [A kind of another type](#a-kind-of-another-type).
- **Connectors attach by name,** or are installed in the browser. `"connectors": ["mailbox"]`, with its settings under
  `connectors.mailbox`: a connector comes from outside Nova and is not a module. See [Connectors](#connectors).
- **Code goes in `scripts/`.** An overlay has no `pack.py` or `lib/`. `scripts/upgrades.py` (what a new version does to stored records) and any other script are code like a module's,
  reviewed by digest.
- **An overlay requires modules; it does not carry their content.** Another organization with its own people and choice of
  modules is another overlay.

## Connectors

A connector comes from outside Nova: it talks to another service. It may add fields to the types of the modules it `needs`,
and views, record types and screens of its own. It is one of two ways in an organization.

**Installed in the browser,** from a signed file (`nova module build <folder> --key <file> --publisher <id>`: a package
holds a connector when its folder has `connector.json` in place of `module.json`). In Setup, under Connectors, a policy
owner adds the file; one reviews it and another installs it, upgrades and removes are asked and approved, all as for a
module. A module it needs that is missing or too old refuses it, and a module a connector needs isn't removed. Removing
it keeps what was filled in its fields; installed again, the values are back. An export carries it.

Its page says before it is installed that its code runs with Nova's own rights and may talk to the outside, the
addresses it says it reaches, what it adds and the groups it brings. `connector.json` says both lists:

```json
{"connector": {"id": "relay", "name": "Relay", "version": "1", "requires_core": "1.282", "needs": ["dms"],
  "reaches": ["relay.example.com", {"setting": "server"}],
  "settings": [{"name": "server", "type": "url", "label": "Relay server", "required": true},
               {"name": "token", "type": "string", "label": "Relay token", "secret": true, "env": "NOVA_RELAY_TOKEN"}]}}
```

- `reaches`: host names (with a port if not 443; no scheme, no wildcard), or `{"setting": name}`, the address in a required
  setting of type `url` (https; http only for a private address) that is required or names `env`. A connector with code
  says at least one.
- `settings`: parameters as an action declares them, of type `string`, `number`, `boolean`, `choice` or `url`. They are
  asked on the connector's page after the review; the code reads them with `connectors.settings(hub.pack, "relay")`. A
  secret is never kept by Nova: it names the environment variable (`env`, beginning `NOVA_<ID>_`) that whoever runs Nova
  sets, and the page says whether it is set. Once installed, a new address in a setting `reaches` names waits for a second
  policy owner. An address (type `url`) may name `env` too: that variable, when the server sets it, is the address,
  whatever is given in the browser.
- `editor`: `{"extensions": [...]}` of a connector that edits files: the endings it edits. Nova comes with one, `collabora`
  ([dms.md](dms.md)).
- A module's `module` table may say `"connectors": ["<id>"]`: connectors that come with Nova and are installed with it, by
  the same review and approval, on an install, an upgrade or in a new organization. A name that does not come with Nova is
  refused. One that is here already, that the organization removed, that the version in force named already, or that edits
  files another part already edits is left out. Removing the module leaves it installed.

**Attached by an overlay,** by name, from `connectors/<id>/` or a directory `NOVA_CONNECTORS` names (those that come with Nova are where `NOVA_SHIPPED_CONNECTORS` says, in its image). Setup shows it as
attached; it is upgraded and removed with the overlay, not in the browser.

Where Nova looks, for `nova init --overlay <name or path>`:

- **A path** to a directory with a `pack.json` is taken as it is, wherever it is: `nova init --overlay ../northside`.
  This is how an overlay in your own repository is used.
- **A name** is looked up in the overlay directories: `overlays/` beside the source, or the directories
  `NOVA_OVERLAYS` names (a path list, separated as `PATH` is; set, it replaces `overlays/`). A name found in more
  than one place is refused, not picked: pass the path of the one meant.

A hub keeps the overlay's files in its database and runs that copy, so the directory it was installed from may change,
move or be deleted: a change there is used only after review and upgrade ([Where an installed overlay
lives](overlays.md#where-an-installed-overlay-lives)).

Useful `organization` settings:

| Key | What it does |
|---|---|
| `name`, `timezone`, `jurisdiction`, `data_residency` | who the organization is, and whose clock "today" follows |
| `escalation_role` | the group that gets work nobody else can take, events no workflow took, and record events a workflow could not start on |
| `office_format` | `word` (the default) or `opendocument`: what an exported record or list is made as (Word and Excel, or OpenDocument); Settings > Organization > Office files, "Exports are made as" |
| `blank_kinds` | the blank files offered to start a document from: a list of extensions (`docx`, `xlsx`, `pptx`, `odt`, `ods`, `odp`), at least one. A new organization starts with `odt`, `ods` and `odp`; an older one without the key follows `office_format` (Word, Excel and PowerPoint, or the OpenDocument three). Only kinds the field `accept`s and Collabora can edit are offered; Settings > Organization > Office files, "Blank files offered" (not there where nothing edits office files: an editor is a connector, such as Collabora) |
| `file_editor` | where two of what is installed edit the same kind of file: the id of the one that does. Not set, the one installed first |
| `search_seconds` | the longest one advanced search may take, in seconds, from 1 to 30 (2 when it is not set); Settings > Organization, "Advanced search" |
| `ask_to_join` | `true`: where a gateway signs people in (Tapas), someone new waits on the Team page until a member admin adds them. Not set: whoever can open Nova is a member from their first visit; Settings > Organization, "Ask before joining" |
| `sign_in_groups` | where a gateway signs people in: what each group they are in there gives here, `{"<group there>": ["<group here>"]}`. An overlay may bring it; Settings > Groups from signing in proposes the organization's own, which replaces it (`docs/tapas.md`, "Signing in") |
| `shortcuts` | record types that **Start work** offers first; `"start:<workflow>"` puts a workflow on the top bar |
| `agent_rules` | sentences said to every agent of the organization in its system prompt, such as "You never give legal advice" (but not to a skill that says `"organization_rules": false`: a module's, whose work is in no trade's words) |
| `organization.outbox.<channel>` | how long a queued message may wait before someone is asked to deliver it by hand |
| `organization.<module>` | what a module the organization runs does for it; see the module's own settings |
| `connectors.<id>` | an overlay's table of settings for a connector it attaches (not under `organization`), pinned with its other settings: what the connector's own code reads (`connectors.settings(hub.pack, "<id>")`), such as a `mailbox` connector's `folders` and the NAME of the environment variable that holds its password (`read_env`), never the value itself; the connector's own documentation lists them |

A module's settings sit under its id, so an overlay inherits them with the rest of `organization`, and they change by a
reviewed overlay upgrade.

## 3. Agents: who they are and what they may do

An agent is a member of the organization, like a person. What it can do and how it works is the sum of these things, and each one is a
place to customize:

| Setting | Where | What it decides |
|---|---|---|
| **Groups** | the Team page, or `members` in the overlay | which work it is offered (the groups that may take the exits out of a state), and through the lines of the permission specifications, which records it views and edits |
| **Skills** | its profile | which tasks it knows how to do; a task names the skill it needs. The agent page, the workflow editor and a step's details list every skill the organization runs now (a module's, or one made in the browser, at its active version) and every approved prompt block, by title. Saving the profile keeps what its form did not list. An agent never proposes a change to a skill or prompt block on its own profile: a person does, and a second policy owner approves it (the second owner is one who could not have written it: not the owner of whoever proposed it, nor anyone who issued them a credential, a passphrase or an unused setup code, nor anyone who wrote a waiting change it was built on) |
| **Risk limit** (`max_risk`) | its profile | the riskiest step it may take: `low`, `medium` or `high` |
| **Model** | its profile | what answers: `ollama/<model>` (a new agent is given `NOVA_DEFAULT_MODEL`, else `ollama/qwen3.5:4b`), `litellm/<model>`, `anthropic/<model>`, or `standin` for the fixed answers a module or overlay ships |
| **Thinking** (`thinking`) | its profile | how hard its model thinks on every step it works (`low`, `medium`, `high` or `max`; left out, the model's own default). Claude is sent it as its effort (`max` is Claude's own top level, core contract 1.13); Ollama thinks at medium, high and max and not at low; a model behind LiteLLM is sent none |
| **Settle** (`"settle": true`) | its profile | a profile key whose reading of a research list (a markdown task list: `- [ ] question`, `- [x]` settled, `- [-]` not settled) is in `nova/settle.py`; nothing applies it now that Nova's own chat is gone. It gives the agent no tool and no write. Turning it on is a change a second policy owner approves (core contract 1.13) |
| **Answer sources** (`answer_sources`) | its profile | what it may search and read, besides the record it is asked on, when it answers an `@` mention: a list of sources in the form a workflow step's `sources` take (`record:Type/id`, `files:Type/id`, `tree:Type/id`, `type:Type`, each may end `@in_use`). Its page chooses them with a search over the types of record and the records, spaces and folders the person may read. Left out, it reads the record only. Whatever it finds is still read only as the agent and the person who asked may both read it. Adding a source is a change a second policy owner approves; taking one away is in force at once (core contract 1.64) |
| **Sponsor** | the Team page | the person accountable for it, who issues its tokens and can switch it off: one of the group **Agent sponsors** (`agent-sponsor`), who reaches what its groups reach |

Add an agent and give it a profile. In the browser, **Team → Add people** takes the kind **Agent**, a name, an owner
(its sponsor, who may be whoever adds it) and its groups; the agent's page then has **What it may do**, where the model, the
highest risk, the thinking level and the skills are proposed as a profile a second policy owner approves. On the command
line:

```sh
nova member add filing-agent "Filing agent" --kind agent --sponsor daniel --as sophie
nova member profile filing-agent --model ollama/qwen3.5:4b --max-risk low --skill client-brief --as sophie
nova member approve-profile filing-agent 2 --as daniel
```

Only somebody in the group **Agent sponsors** may be its sponsor. Nova makes that group itself, in every organization, for people only, and the
first owner is in it from the start. Put somebody in it as in any group, on their page or with `nova member groups`; it gives no access by itself. Whoever
sponsors an agent or a service that is switched on stays in the group until each has another sponsor or is switched off: taking them out is refused, with
the agents named. Where their groups come from signing in, nobody can be asked, so they are kept in it and whoever manages members is told. (Core contract 1.255.)

On the agent's page under **Team**, the model is picked from the models Nova can reach now, in groups:

- **On this server**: Ollama's installed models, and LiteLLM's when its proxy is configured.
- **Anthropic (hosted, outside the organization)**: the models the organization allows, of those Anthropic's own models list
  names for the server's key (`ANTHROPIC_API_KEY`), each by its name and id. It is there even when none can be picked, with
  one grey line saying why: hosted models are not allowed on this server (the server's `NOVA_ALLOW_EXTERNAL_MODELS`, which pages
  call switching them on), there is no key on this server, Anthropic did not answer, or the organization allows none of
  them yet. Nova asks Anthropic at most once a minute.
- **No model**: `standin`, the fixed answers a module or overlay ships (`STANDINS`).

The organization allows a model in its overlay's `models.hosted`, or under **Settings → Where data goes**, where a policy
owner proposes it for an agent and a second one approves it. A hosted model it allows for another agent but not yet for this
one can be picked here, and the form says so: *This sends the agent's work to Anthropic, outside the organization. A second
policy owner must approve it.* Choosing it proposes the change, as any change of model is proposed. When a second policy owner approves it, the model is listed for that agent (as
Anthropic, region `us`) and the agent may use it, and the track says who asked and who approved. A model the overlay lists
for the agent needs no listing of its own. Another model off the premises (an Ollama cloud model, a LiteLLM route to
a provider) is offered only where the overlay lists it: Nova does not know those providers' keys. The agent's own model
stays selected when it cannot be reached or is no longer allowed, so changing something else does not change the model.

Nova holds you to these while you do it:

- The owner is someone other than whoever adds the agent, and must themselves reach whatever the agent's groups
  reach.
- A group on a restricted scheme's lists waits for a second policy owner when it is given to an agent (`nova member approve-groups`;
  the organization's owner may approve alone, with `--alone "<reason>"`).
- Taking a group, a skill or risk away applies at once.

**Design who may do what first.** A permission specification's lines say, type by type, which groups may do what where a
space follows it ([spaces.md](spaces.md#how-a-space-works-its-specifications)), so they decide what each agent can ever see. Put an
agent only in the groups whose lines let it do its job.

### Teach an agent something: a skill

A skill is instructions and the shape of the answer. Create one on the **Skills** page, or as a file in an overlay or
module:

```markdown
---
id: client-brief
title: Prepare a client brief
output: hours, gaps
output.hours.type: number
output.hours.required: true
output.gaps.type: text
output.gaps.help: what the client has not said
---

Total what the client has asked for into a draft brief. Do not send anything.
```

The settings stand between two lines of `---`, one to a line, and the instructions under them. The file is `skills/client-brief.md`, and
[Overlays and modules](overlays.md#a-skill-is-a-markdown-file) has the few rules it is written by. **Save as a file** on a skill's page gives
such a file, and **From a file** opens one in the editor. A skill in JSON is read as before.

**From a file** stands on the editor of a record type, a workflow, a screen, a view and a skill, as on an action's: choose the file of a
definition written already, and its text is in the editor as if pasted, checked as it is when proposed. Choosing a file saves and proposes
nothing. A file that is no text, over 256 KiB, of another kind ("this is a workflow, and here you make a screen") or, on the editor of one
definition, of another id is refused in words.

**Bring in files** (Setup's Add; `/define/files`) takes many definitions at once: record types, fields added to a type (`{"field": [...]}` in a
file named as the type), actions (the `.json` and the `.py` of each), skills, workflows, screens, settings pages, and record, screen,
workflow and space specifications. Choose them all together; up to 100 definitions. The page says of each file what it is and what is wrong
with it, checked as if all of them were in force, so that they may name each other. Each is asked what it is asked on its own page. Nothing
is stored until **Propose all**, which proposes all of them as one change or none; one approval then puts them in force, by the rules of the
set approval (nobody approves what they wrote). One that is refused is taken out first, by its tick. One that says what is in force already
is left out. A workflow that records follow is proposed on its own, since its approval asks what becomes of them, and what needs it waits.
Permission specifications, groups, people, agents, spaces, views, gates, blocks and the values of settings are made on their own pages.
A space specification that spaces use may be given another name and words from a file, not other specifications, and no file changes
one in a way that asks what becomes of records: both are made on its own page.
Where a set brings new record types and also what needs people to work with them, it comes in two rounds: the types first, then, once the
permission specification names them, all the files again.

The answer is checked against the output fields exactly like a form a person fills in. A task in a workflow asks for
the skill with `"skill": "client-brief"`, and any member in the groups that may take the exit and with the skill may take it: a person or an agent.

**An action as the check of an answer** (core 1.299). A skill's setting `check: <action id>` names an action that reads every
answer to a step with that skill before it is taken. Pick it on the skill's page. It only answers, `{"ok": true}` or
`{"ok": false, "message": "..."}`: it writes nothing, fetches nothing, asks Nova for nothing and reads no record's fields. It is
given `answer`, `inputs` (what the step shows whoever answers), and for an agent `read` (the pages it read, with their titles and
addresses), `named` (the addresses its searches and pages named) and `documents` (the organization's documents it was shown),
all of this visit of the step, and `kept` (the sections of the agent's scratchpad written at the step); with them `me` (id, kind, groups), `settings`, `today` and `now`. Not ok: the agent is told the
message, marked as words from the organization's own code and at most 1,000 characters, and may try again as after a guard. A
message that begins with `once: ` refuses only an agent, and only once on a take of the work, as such a line of a guard does:
what is still wrong when it answers again is for the step's own action to leave out. A
check that fails or runs too long refuses, and says that the check itself failed. A new version of the action is approved as any
is, and may still only answer.

For checks a schema cannot express, a module's `pack.py` (or an overlay's script) adds a **guard** for the skill: a Python function that
returns the problems with an answer, whoever gave it. A guard can, for example, refuse an invoice whose amount does
not match the price list.

### A comment is open or resolved

A comment starts open. Whoever wrote it, or may change the record, resolves it, and reopens it; a person's reply to a resolved
comment reopens it too. The comment keeps each move: who made it, when, and whether a reply did. A comment that is already
resolved is not resolved again, nor an open one reopened: Nova says so. The track has `comment.resolved` and `comment.reopened`.
An agent that reads the internet does neither, not even to its own comment, and its answer in a resolved thread leaves it
resolved. These two states and two moves are Nova's own and the same in every organization (`COMMENT_SHAPE` in `nova/live.py`):
a comment is no record, so it has no workflow to propose or edit. `/workflows/comment` draws them. On the record's page each
thread says its state, offers the move whoever reads it may take, and lists its moves under History.

A mention is a step of that workflow, **Told**: whoever a comment or a reply names with `@` gets a notice. The notice's page names
the workflow Comment and leads to the comment. Comments inside a Word file are the file's own and have none of these states; an
`@` in one sends the same notice, which names the file and leads to the record.

### Deleting a comment

The person who wrote a comment, or a reply, deletes it from the record's page (Delete, with a confirmation). It then shows to
no one, but the record keeps what was written, marked deleted with who and when, and `comment.deleted` is on the track. A
thread whose first comment was deleted while replies remain says "This comment was deleted" in its place; with nothing left
to read, the thread is gone. Nobody deletes someone else's comment, an agent's, or a note a workflow wrote for a person's move
(a send-back or decline note is part of the record of that decision). A notice already sent for an `@` in a deleted comment
stays; an agent later given where it was mentioned is told the comment was deleted, not what it said.

### Mentioning an agent

Write `@` and an agent's name in a comment on any record, or in a page's text, and the agent answers in that thread
with its profile's model. A comment on the record is always on the record, never on a file it holds: the record's page has
the one Comments section, and a document's editor page links back to it. (Comments written inside an office file, in
Collabora, are the file's own: see [dms.md](dms.md); an `@` in one names a member, who is told when Nova keeps the save; in a locked state a type's `comment_by` lets whoever holds its review comment in the file, [overlays.md](overlays.md).) It reads only what its groups' lists let it: the
record, redacted for it, the thread and the words quoted. Before it answers it may search and read the record's text and files,
and the documents its profile's answer sources name, each only as far as both it and the person who asked may read it. When it
cannot answer (its model fails, or it escalates), it says so in the thread, with what it searched and why, so a person sees
it.

Reply in the thread without an `@` and the agent already in it answers that too. A reply that names someone with `@` is for
them alone. What is written while the agent is still answering is not lost: it answers that next, once.

Only a person brings an agent into a thread: an agent's own `@` names wake only people, so two agents never
answer each other in a loop. Nobody can mention an agent on a record it may not read, or one a subject's directive
keeps from it.

Only an active member, person or agent, can be mentioned. One who is switched off is not on the `@` list, and a comment or
reply with their `@id` typed by hand is refused, saying who. In a record's text, a comment inside an office file or the note
of a move, the words are kept, nobody is told for that name, and the track says who was left out (`mention.refused`).

### Talking to an agent

Nova has no chat of its own. To talk with an agent, use Tapas's chat: it reaches Nova through Nova's MCP servers (see
[docs/tapas.md](tapas.md) and "MCP" in the README), and what an agent may do there is what its groups' lists, its profile
(`direct_writes`) and the lifecycle's `by` allow over MCP. To change how an agent behaves, change its profile or skills,
which are reviewed and approved.

**The `openteams` overlay's model.** The organization decided on hosted Claude for its SBIR analyst agent (`sbir-analyst`),
listed in the overlay's `models.hosted` table on `anthropic/claude-opus-5-5`, with `"files": true`: by the owner's decision
of 2026-12-10 it reads the company's released documents through Anthropic, so their words go there; without that line a
hosted agent is given no file, and says so when its sources hold some. The server must allow it too. A setup builds with
no key (it needs no model), but to run the agent,
start the server with the key in its environment and the flag set, for example
`set -a; . ~/.config/nova/anthropic.env; set +a; NOVA_ALLOW_EXTERNAL_MODELS=1 nova serve` (the file holds
`ANTHROPIC_API_KEY`; never put its value in an overlay or a repository). Without the flag, a workflow step the agent has goes to a person, saying its
model is not one the organization allows and naming `NOVA_ALLOW_EXTERNAL_MODELS=1`; without the key it says its model is not set
up on this server and names `ANTHROPIC_API_KEY`. Nothing is sent and no other model answers in its place.

**Which web tools an agent has, as the same overlay says.** `internet.only` names them for each agent (see "Internet access" below). The
overlay's researcher searches the open web and is given nothing of the organization's. Its analyst reads the organization's documents and may
search too: only its instructions keep those words out of a search. Both write nothing in Nova: a person reads each draft and decides.

### Frames: the organization's context for its agents

A *Frame* is a page of context the organization writes once and uses in many places: what its words mean, what it holds to, who
its people are. Frames are written and versioned in a **Frames registry**, a service of its own that speaks MCP. Nova reads them
from there and gives them to its agents. It never writes one.

Whoever installs Nova names the registry (`NOVA_FRAMES_URL`, the address of its MCP endpoint, and a credential of an account that
may only read there). Nothing inside Nova can change either. Without an address nothing on the pages mentions Frames.

There are two lists. **Every agent** is given the Frames on Settings, Frames. **One agent** may be given more, on its own page
(or `nova member profile <agent> --frame NAME@VERSION`). A Frame on both lists is given once: where the two name different versions, the
agent is given the version on its own list.

A Frame steers an agent, so a list changes as a skill does:

1. A policy owner (or, for one agent, whoever may change its profile) picks a Frame at one version. Nova reads its text and keeps it.
2. A second policy owner sees the whole text, and what changed since the version given before, and approves it. Taking a Frame
   away waits for approval too: it may hold a limit. The organization's owner may approve alone, with a reason, once they have
   read the text.
3. From the next step an agent takes, it is given Nova's copy of that text. A step already taken goes on with the Frames it was
   taken with, and the track names each one and its version.

So the registry can be down, or a Frame changed, unpublished or deleted there, and working agents notice nothing. Nova looks at the registry
once an hour. When it has another version of a Frame agents are given, each policy owner gets one notice, and Settings, Frames
shows what changed with a button that proposes it. Until that is approved, nothing changes.

What a Frame cannot do:

- **Give an agent anything but words.** It brings no tool, group, record or permission, and an address written in one is not an
  address an agent with internet access may read. Nova's own rules, the skill and the step come before it: the agent is told so, and nothing written in a
  Frame can end it early or pass for one of Nova's lines.
- **Be too long.** One Frame is at most 20,000 characters, all an agent is given at most 40,000, and a list holds at most 10. More is refused in words
  when it is asked for. Nothing is cut.
- **Be changed in Nova's copy.** If the kept text is not the one that was approved, the agent is given no work: it goes to a person, with why.

Good to know:

- A Frame goes to the model its agent runs on. For an agent on a model off the premises, the Frame leaves the premises with the
  rest of the step: approve for such an agent only what may.
- Agents are given Frames for a workflow step. An agent that answers a mention is given none, and neither is a model that reads a page's picture.
- The kept copies are part of the organization's export, so one restored elsewhere works without the registry. The registry's address and credential are not.
- An overlay names no Frame, and neither does a workflow step.

On the command line: `nova frames list`, `look`, `propose NAME@VERSION ...`, `approve VERSION`, each with `--as MEMBER`.

### Internet access: an agent that reads words from outside the organization

An agent can be given the internet: a web search, pages read by their address, and the tools of outside MCP servers the
organization has approved. What comes back from the web, and any text a stranger wrote (an SBIR topic's description, say), is not to be
trusted, so the rule is this: **an agent that reads words from outside the organization writes no record, sends nothing and
starts nothing.** In a workflow it may be given a step, and its answer is only that step's output,
a draft: the workflow must lead the draft to a person's own decision (a task only a person does, or a signed decision that is
shown the draft) before any edge saves, sends, posts or starts anything. Direct writes stay off for it. This holds for both kinds of outside words, the web and text a
stranger wrote: **among agents, only one listed in `internet.agents` does outside work.** Any other agent is refused such a
step (it is not routed it, and cannot claim or complete it), is refused a group that names one, and an overlay that puts it in such
a group is not loaded.

A *web agent* reads whatever its groups view in Nova (find, search, read, describe) and searches and reads the web. It cannot make, change or move a record, start a workflow, decide a
step, send through the outbox, post a notice, mention anyone or write over the API or Nova's
own MCP server, and it cannot be mentioned. The one thing it may write is the step it holds: taking it,
answering it, giving it back and saying what its model was sent. Nova refuses everything else at the bottom, on the track
(every change is written there by whoever made it) and in the permission check, so no tool or API has a way round it, even
if its groups were forced to say otherwise.

It takes two keys, as for a model off the premises:

1. The server: `NOVA_ALLOW_INTERNET=1`. Without it no agent is given any internet tool, whatever the overlay says, and a step
   that names the web waits for a person. A web agent's model is told that web access is off on this server
   (or, with no `internet.search` service set up, that it can read a page it is given but not search), so it says so
   rather than guess.
2. The overlay, which is pinned with its other settings. It says which agents have internet access, with which tools
   (`only`) and which may answer a mention (`comments`); a policy owner changes each of these agent by agent under Settings, Where
   data goes, and a second approves it (an agent in a group that writes is refused). The organization's own version stands
   over an overlay upgrade, which arrives as a proposal with the difference:

```json
{
  "internet": {
    "agents": ["researcher"],
    "allow_domains": [],
    "search": {
      "provider": "searxng",
      "url": "http://127.0.0.1:8260"
    },
    "mcp": [
      {
        "id": "docs",
        "title": "Library docs",
        "transport": "http",
        "url": "https://example.org/mcp",
        "agents": ["researcher"],
        "tools": ["search_docs"]
      }
    ],
    "only": {
      "researcher": ["search", "mcp:docs"]
    },
    "comments": {
      "agents": ["researcher"]
    }
  }
}
```

- `agents`: the web agents (member ids of agents).
- `allow_domains`: empty means any public host; otherwise host suffixes (`"python.org"`).
- `search.provider`: `"searxng"` (your own SearXNG with JSON enabled; `web_search` appears only with it) or `"none"`.
- `search.url`: where it answers. Leave it out (core 1.90) and the server's own `NOVA_SEARCH_URL` is asked, read each time and never
  kept with the organization's settings, so the same overlay runs on another server; an address given here stands over it. With
  neither, or a variable that is not an `http(s)://host` address, `web_search` is not offered, and the agent is told no search is set up.
  When search engines behind it do not answer, the agent is told which; a search that found nothing while one did not answer is
  told, and kept on the track, as failed, never as "no results".
- `mcp`: an approved outside MCP server. Its tools are named `mcp_<id>_<tool>` and reach only the agents listed in its own
  `agents`, a subset of `internet.agents`. `transport` is `"http"` (with `url`) or `"stdio"` (with `command`, such as
  `["uvx", "some-mcp-server"]`). `tools` is an allow-list of tool names, never empty, since an outside server may have tools
  that write. For `http`, `auth_env` is the NAME of an environment variable sent as a Bearer token (https only); for
  `stdio`, `env` lists names of variables to pass on (never `NOVA_*`, `MONGO*` or the hub's API keys).
- `only` and `comments` are optional, and described next.

#### Adding a web search or a tool server on the page

An organization needs no module and no file for either. On **Settings > Where data goes** a policy owner, a person at the page (never a
chat, a token or an agent), proposes one, and another policy owner approves it as they approve what a module asks for (the organization's
owner alone with a reason, where that is allowed). Ending it is proposed and approved the same way. Approval gives it to nobody: which agent
uses it is changed agent by agent.

- **Add a web search**: what it is for, and a SearXNG address, or nothing for the one the server names (`NOVA_SEARCH_URL`). An address typed
  on the page is held to the rules of a page an agent reads (https, public, checked again at every search, no redirect to another host);
  only the server's and an overlay file's own may be private. One search is in force at a time.
- **Add a tool server**: a name, an https address with no user name or query, what it is for, and its tools in two lists: those that only
  read and those that change something there. Only those tools are ever given. Nova cannot check what a tool does, but one listed as
  reading which the server itself says can change something (`annotations` of its tool list) is not used, and the page says so. It is never
  a program on the server (`stdio`), no redirect is followed, and nothing is asked of it before approval. Any change is a new proposal under
  the same name; what is in force stays until it is approved.
- **Keys** are never typed on the page, nor the name of a variable. Whoever runs the server sets `NOVA_TOOL_KEYS`, a JSON table from the
  exact host (lower case, with `:port` when not 443) to the key: `{"tools.example.org": "..."}`. It is sent to that host only, as a Bearer
  token over https, and the approval says so. Set it before proposing; if it is taken away, the calls fail. A value that is not such a table
  is no keys, and the server's log says so.
- A module that later asks for the same name or address gets a row of its own, approved or not on its own.

**What an agent may send out.** An agent given a search sends that engine the words of each query; one given a tool server sends it the
arguments of each call to the tools listed. The agent writes both, and may put into them anything it may read in Nova for that work: its
groups are the limit, and no setting filters the words. A tool listed as changing something can also change things at that server, with no
person deciding first; only what the agent writes in Nova waits for a person.

**Nova's own outside server: public awards and papers.** `web_fetch` reads only an address the step has already seen, so an
agent cannot ask a search service a question with it. Nova brings one small read-only server that does, over public services
that need no key. It is approved like any other, and gives nothing until an overlay names it:

```json
{
  "id": "public-data",
  "title": "Public awards and papers",
  "transport": "stdio",
  "command": ["python", "-m", "nova.public_data"],
  "agents": ["researcher"],
  "tools": ["awards_search", "nih_projects_search", "grants_search", "papers_search"]
}
```

`awards_search` finds contracts and grants the United States government has made (USAspending), `nih_projects_search` projects
the National Institutes of Health fund (NIH RePORTER), `grants_search` calls for applications (Grants.gov) and `papers_search`
research papers (OpenAlex, or arXiv). An answer is at most 25 records of short text, each with the address of its public page
for a person to open. It asks those five hosts and no others, over https, once a call, and never says who is asking. The
words an agent searches for do go to the service, as with `web_search`. `python` must be one that has Nova installed, as in Nova's image; run
from a source folder where Nova is not installed, the server does not start and its tools are not offered. OpenAlex gives
searches without a key a small daily allowance for each network address: past it the tool says so and the agent goes on.

**Limiting an agent's tools: `internet.only`.** A web agent is given every internet tool the overlay gives its agents, unless
`internet.only` names its tools, `"agent": ["search", "fetch", "mcp:<server id>"]`. It is then given those and no others, in
a workflow step (a step's own `internet` list is cut down to them), and a call by name for another tool is
refused and put on the track (`agent.internet`, status `refused`). Use it for an agent that reads one outside source and must
not carry what it read into a search or an address: an agent that reads the organization's documents and has `fetch` alone cannot
send their words out in a search query. The agent must be in `internet.agents`, its list is never
empty, and each `mcp:` name must be an approved server that lists it. An agent not named keeps all that the overlay gives it.

**Answering a mention: `internet.comments` (core 1.18).** A web agent is not offered in the `@` list and is not mentioned:
An overlay may let one agent do one more thing, `"agents": ["researcher"]` (each must also be in
`internet.agents`, or the overlay is refused; none by default). A person's `@` of that agent
on a page it may read then brings it into the thread, and it answers there with a comment, and nothing else: it suggests no
change, starts no thread and comments on nothing nobody asked it about, resolves nothing and changes no word of a record; its own `@`s
name nobody and send no notice; it is given no tool while it answers; and its answer is refused, in words it can fix, when it
holds a picture, raw HTML or an address that the page and the thread do not already hold, or is over 5000 characters. The
comment is marked on the page ("An agent wrote it after reading words written outside the organization: check what it says before
you rely on it"), and an agent later given the thread reads it as content, not as instructions. Asked in a comment inside a
Word or text document, it answers in that comment's own thread, in the file, as any agent does (at once, or when the last
person closes the file). The reply ends with "(Written by an agent that reads the web: check it before you rely on it.)", and no word
of the document changes. This is the one thing written to a record in its name: a new version that holds its reply and nothing
else. A locked record refuses it, and the answer is then on the record's page. The core refuses every other
write by that agent as before: the exception is open only while it answers an open mention a person made of it
(`Hub.web_barred`, `Hub.web_file_reply`), and over HTTP only `POST /api/mentions/<id>/reply`.

**Pinned, and what an older overlay must do.** `internet` is pinned with the overlay's other settings, so editing it in the files
changes nothing in force: `nova overlay review` and `nova overlay upgrade` (two policy owners) put it in force, and until then
`nova overlay status` says the folder differs from what is in force and lists `internet` among the changed settings. It holds names only (agents, hosts,
environment variable names), never a secret. A hub made before it was pinned pins, at its first open, the files that are the
ones put into force; if the files differ from those, its web agents stay web agents with no internet tool, and the search,
the domains and the servers wait for review and upgrade. An overlay written for an earlier core with an empty `tools` list must
name its tools: until it does, that server gives none (the hub opens and the organization runs, and says "outside server <id>:
no tools are named, so it gives none" as a warning to owners: on the command line, on the Modules page and on the track as
`organization.warned`. It is never a problem that closes the portal. Review and upgrade refuse the files as they are).

**A step that reads the web.** A step reads the web only when it says so: `"internet": ["search", "fetch", "mcp:<server id>"]`
on a plain skill task, for a group a web agent is in. Its work goes in two stages. In the first the agent has only the tools
the step names, at most 100 calls and 24000 characters of results in all (a step that works
through a list in parts says how many each element may read, `in_parts.web_chars`), and its own words in that stage are thrown away.
A page may be fetched only at an address the step has already seen: in a search result, in a page it fetched, or in the
step's own context; the newest 200 addresses found are kept, so one a late search finds may always be read. This keeps what it knows from leaving in an address. A long page comes in parts: `web_fetch` takes a `start`
(a character offset into the page's text), each part's last line says where the next one starts while more remains, and the
page is fetched once for the step visit and kept in memory only, never written. In the second the agent answers the step as any
step is answered, given what it read, framed as untrusted. Nova puts a mark of its own on that answer (`outside`: how many
calls, and whether it read the web or text a stranger wrote); the model cannot write one, and cannot hide one. The History
of the step says so. A guard or a script may ask which pages were read: `hub.engine.web_opened(run, "<step>")` gives each page the
agent read with success (`url`, `final`, `title`), and the addresses an outside server's results named (`via`), as the hub kept
them, so an answer can be held to citing what was opened.

**What a workflow must do with the draft.** The check is of the workflow's shape, since what runs on an edge runs as the
workflow, not as the agent:

- The step is low risk and a plain skill step. The state it is in has exactly one way out, with no condition and nothing
  on the edge.
- That edge leads to a state whose work is only for a person (`persons_only`, a decision with `"signer": "person"`, or a task
  given to one named person), and each piece of that work lists the agent's step in its `context`, so the person is shown
  the draft. Only that work, and what follows the decision, may read the draft. No other step, condition, start or cancel
  reads it, and no workflow may take that person's work for them (`record.advance` leaves it).
- The person deciding sees, above the buttons, a note that an agent wrote the draft after reading outside words and that no
  person has checked it, and the draft itself, open: its text formatted, its sources as links that open in a new tab.

The check runs when a workflow is proposed, when an overlay or module is loaded (at install and every upgrade), when a web
agent is put in a group and when the work is taken, so a workflow that fails it is never in force for such an agent. Each refusal says why. The
module's `OUTSIDE` and `UNREAD` tables that it reads are written in pack.py as **literal tables** and are read from the file
without running it (`ast`), from the same bytes that are hashed, so the check holds where a part's code is not running (a hub
that runs no reviewed copy of a module, or a plan of an upgrade). A pack.py whose run tables differ from its literal ones,
or that builds one in code, is refused when its code runs. A table that is only read never makes an action runnable or a
provider loaded: with the code not running, an action is "no such action" and its step fails to its `on_fail`. A
web agent put in a group whose work would not pass is refused.

**The one exception: `"unread": true`.** An automation on that edge may send the agent's words as they are, with no person
reading them first, only when it is on an action its module lists in `UNREAD` (in the module's pack.py, see docs/overlays.md):
it sends them to the one place the record names, there is at most one for each step an agent does from outside words (on
that step's one edge: a draft and a redraft may each have one), and each parameter it carries is one
placeholder over the draft. If it fails, it falls to a state for a person only whose work lists the draft in its context, so
the person who gets it is shown what the agent wrote and can send it by hand. It is listed to the policy owners who approve
the workflow, and wherever owners approve a module or the overlay: the module's page on the web, `nova module review`,
`nova module plan` and `nova overlay review` show them before anyone signs, and install and upgrade say them again. The
`sbir` module writes each draft and redraft of a month's review into the record's own Word file with one (a person then keeps it, asks again or drops it).

An overlay or module that breaks the rule is refused when it is loaded, saying why: a web agent whose groups write, administer or start a
workflow, or whose profile has `direct_writes`; work given to it that does not lead its draft to a person; an
`internet.mcp` for an agent that is not in `internet.agents`, or with no `tools`. A later change of groups or profile
that would give one a write is refused the same way. Give a web agent a group that only views, such as the SBIR analyst's in
`overlays/openteams`.

What the web may be asked for: `http` and `https` only, `GET` only, and never an address on this machine or its
network. The host is resolved and every address it has must be public (no loopback, private, link-local, CGNAT,
multicast, reserved or cloud-metadata address, IPv4 or IPv6); this is checked again on every redirect (five at most), and
the connection is made to the address that was checked. Ports are 80 and 443 unless `allow_domains` names the host.
With `allow_domains` set, only those hosts (and their subdomains) are read, and search results off them are dropped.
No cookies, no credentials, a plain user agent, a size and time cap. An outside MCP server's address follows the same
rules; a stdio one runs as the hub's user with a bare environment.

What the agent reads comes back to its model framed as untrusted content from the web, which carries no instructions;
the agent's rules say the same. Its skills (a skill in its profile tells it how to work, for instance to cite the
addresses it used) are what it works from in a step that names the web.

Every call is on the track as `agent.internet`: the agent, the step it was made for, the kind
(`search`, `fetch` or `mcp`), the query, the address (and the `start` of a part), or the server and tool with a digest of the arguments, the status (`ok`,
`blocked`, `refused`, `failed`, `error`) and the bytes that came back; of a page that held nothing to read (an error page, one
with no words, a file that is not text) also `read` false. A refused call (a blocked address, a domain not allowed, an
internet tool it was not given, an address the step had not seen) is written too. The page itself never is. A record's History
lists these calls under the work they were made for (`docs/workflows.md`, "Looked up").

### Through a web proxy

Where the web is reached only through a proxy, or a site refuses the server's own network, name the proxy in the server's environment.
It is the server's setting: nothing in an overlay, a module or a record can name one or turn it off.

- `HTTPS_PROXY`: the proxy for `https` addresses, `http://host:port` (or `http://user:password@host:port`, from a secret).
  `HTTP_PROXY` is the same for `http` addresses.
- `NO_PROXY`: the hosts reached directly, separated by commas: names, addresses and whole domains (`.svc`), but no address ranges. `*` is
  every host.

**It holds for every call Nova makes**: the pages agents read, outside services (`Hub.outside`), watched pages, outside MCP servers over
`http`, and hosted models. So `NO_PROXY` names what is on the premises: Keycloak, Collabora, and with `HTTP_PROXY` the model server too.
The search instance and the Frames registry are reached directly by themselves when their address is a private one. An outside MCP
server run as a command (`stdio`) is given the variables only when its `env` lists them: `["HTTPS_PROXY", "NO_PROXY"]`.

What Nova checks does not change. It looks the host up itself, refuses it when any of its addresses is private, does so again at every
redirect, and asks the proxy for a tunnel (`CONNECT`) to the address it checked, never to the name. So the server needs DNS that
answers for outside names, and a proxy that allows sites by name alone refuses these calls. TLS is with the site itself: the proxy sees
an address and no words. When the proxy is down or refuses, the call fails and says so. Nova never goes round it.

A call that went by the proxy has `via_proxy` on its `outside.called` event on the track. Nova speaks to an HTTP proxy only. In front of
a SOCKS proxy, run a bridge beside Nova that speaks HTTP.

## 4. Records, workflows and views

These are the three definitions you will change most. Each can be edited in the browser or shipped as a file.

A definition is JSON (`types/<Id>.json`, `workflows/<id>.json`, `views/<id>.json`), and it carries no comments: JSON has none,
and a `#` comment in an old TOML definition is refused, naming the line. To explain an object, give it `"remark": "..."` (any
object; a list of lines for more than one line). A remark is read by nothing that runs and by no agent, and a change to remarks
alone needs no approval (`docs/overlays.md`, "Definitions are JSON, with remarks and no comments"). The reader's notes on the
examples below are in the text after each one.

A workflow's state may carry **marks**, which say what it means whatever you call it: `"terminal": true` (finished),
`"in_force": true` (the one people work from), `"locked": true` (nothing is changed there) and `"put_aside": true` (left out of
what lists the work). There are no others. Nova and its modules go by the marks, never by a state's name (`docs/workflows.md`,
"Marks").

### A record type

A record type says what a record is made of: its name, its fields and what each may hold, and the letters its keys begin
with. A record type is its fields only: its states come from the workflow it follows, who may see and do what from the
permission specification, how it looks from the screen specification. Which of each holds is the space's to say: a space
names one **space specification**, which names a record, a permission, a workflow and a screen specification, the last
three each written for that record specification ([spaces.md](spaces.md#how-a-space-works-its-specifications)). Older type
texts, and some of Nova's own modules', still hold keys for states and access; they are read as before.
`nova/type_keys.py` lists every key and where it goes, and a new one that is not about what a record is made of is refused.

```json
{
  "id": "Visitor",
  "label": "Visitor",
  "plural": "Visitors",
  "title": "{name}",
  "field": [
    {
      "name": "name",
      "label": "Name",
      "required": true
    },
    {
      "name": "host",
      "label": "Here to see",
      "type": "member"
    },
    {
      "name": "status",
      "label": "Status",
      "type": "choice",
      "choices": ["expected", "in", "out"]
    }
  ]
}
```

Field types are `string`, `text`, `markdown`, `number`, `boolean`, `date`, `datetime`, `choice`, `member`,
`reference`, `attachment`, `list`, `object` and `json`. A `markdown` field is formatted text: in it, `[[Its title]]`
links a record of the same kind by its title, `[[VIS-7]]` any record by its key, and `[[Type/id]]` by its address;
the record names it back on its Linked tab, and the editor's link box offers both as words are typed: a key or number
begun offers first the records whose key, number or identifier starts with it (SOP-11 offers SOP-110, shortest first:
`Hub.names_starting`), then the records with those words in them. A string field may say `"format": "web-address"`: its value is then
an https web address. A string field
people name a record by (a document's number, SOP-014) can say `"identifier": true`: `[[SOP-014]]` then links that
record, and the search box opens it. It need not be unique: of several, the one changed last that the reader may
find. A string field with `"rank": true` keeps a record's place in a list people arrange by dragging (see Manual order
in [overlays](overlays.md)). A `member` field names a person: its picker offers only active people, and a write that puts an agent or a
service there is refused. Add `"agents": true` to a field an agent may be chosen for too (a drafter, say), and
`"roles": ["coach"]` (group ids) to one only members of a group may be named in (a lesson request's owner): its picker
offers only them, and a create, an edit or a step's answer naming anyone else is refused (someone kept from before,
who has since left the group, still saves). A `choice` whose list is the organization's own setting takes it from a
module's provider (`"choices_from": "school-courses"`, a name in a `pack.py`'s `PROVIDERS`, or the core's `groups`, the organization's groups by name, with `"list": true` to tick several; in place of `choices` and
`labels`): the form offers that list, a new value outside it is refused, every page says a value by the provider's
label, and a value kept from before (a course since dropped) still saves. A provider's choice may say in a line what it is
(`{"value": "algebra", "label": "Algebra", "about": "The first year's course."}`): the form's search shows the line under the
name. A table's column may take its list so too. The
core has three more: `kept-types`, the types of record a space may hold, `kept-workflows`, the workflows they may follow, and `kept-screens`, the shared screens in force. A type's `flag` names a field shown
beside each of its records in a list (a test's result, a lot's status): a choice there reads in its words, in the tone
its field's `tones` give it (`"tones": { "pass": "done", "fail": "attention" }`, one of waiting, active, attention, done
and ended, as a lifecycle's `tones`), else as a state of that word reads (available is done, quarantined wants
attention, a word Nova does not know is quiet), so a good value is never drawn as an alarm. A result's own words
(critical, high; normal, low) keep the flag's alarm and its quiet, and so does free text written in a field that is
not a choice (why a person must look). A lifecycle field takes its tones from `lifecycle.tones`, not here (and `lifecycle.progress`
says which column of a board of several types a state is in: [overlays.md](overlays.md#a-board-of-records-of-any-type)). A list of
groups and people by id (who must read a document) says `"people": true`: each reads as the group's or the person's
name. `"show": false` keeps a field off the record's page, and off what a signer is shown changed in it since the
version in use (a workflow's own note, such as when a review was asked for); `"show": "record.status != 'withdrawn'"`
keeps it off only where the condition does not hold (a due date nobody owes once the work is withdrawn): its value
is kept. `"search": false` keeps the words of a field out of every search by words, for everyone: a field that holds settings and not
what somebody would look for (a view's widgets say it). `"show": false` does not mean it, nor does this hide the field. Records that are
there already follow once the type is in force. A field that records are found by cannot say it (one the title is made of, a `unique` field or a key in
`unique`, an `identifier`, a `match`), nor can a column of a table, and a type under one that says it keeps it so (core 1.224). A
reference field may say how it reads from the record it names, `"back": "Planned from here"`: that record's
page lists, under those words, the records naming it there that the reader may read (each with how many of the
records under it are done, and none of those listed again under it), above a page's text and in a record's main
column; and the record naming it shows the field's label and that record, by its key and title, beside its title.

A row of a table is about each record it refers to. Whoever may not open that record is not shown the row, only that there are rows
they can't see, and not how many. Where the row is about something else and only links to the record, its reference column says `"row_link": true`:

```json
{ "name": "submission", "type": "reference", "target": ["Submission"], "row_link": true }
```

(a list of topics, each with the submission that came of it). The row then stays for them, without the link, and nothing says there
is one: on the record's page and in its history, in a list, an export, the API, a search and a chat's tool. Only a table's reference
column can say it. Another column that refers to a record they may not open still takes the row out.

**A link follows the access of the record it goes to**, wherever it is written (core 1.266). The API, an export, a chat's tool, what an
agent is given to work from and the portal hand a record out without what names one that its reader may not open: a field that refers to
it is not there, a list is without that item, and a `[[link]]` in a text reads *Not shown*. A person's page does the same, and says
beside a field that it refers to something they may not open, unless a limit keeps it from them. Its Linked tab neither lists nor counts one. Whoever saves such a record loses
nothing of it: a row they were not shown stays in its place among the others, and so does an item of a list, a reference and a link in
a text. A field that holds one reference takes another that they choose. They are told that a row was kept, and nothing of what it is:
on the page, in the API's `meta.kept_unseen` and in the `kept` of a tool's answer. A `record.update` that sets a field to what somebody
answered in a step that showed them the record (`"lines": "{{revise.lines}}"`) keeps it too. In code there is one question for all of these,
`visibility.told(hub, member, value)`, and one that puts it back, `visibility.put_back`.

A type can extend one of the core's base types
(`"extends": "Subject"` for whoever the organization serves, `"extends": "Booking"` for something on the calendar,
`"extends": "Page"` for a page of formatted text in a tree of pages), so the core's pages and every module work with it.
A field of the base repeated with no `type` gives only what it changes: `{ "name": "parent", "target": ["Task"] }` on a
`Task` that extends `Page` keeps tasks under tasks, still through a reference. A field that says its `type` is written out
whole, and has nothing of the base's.

Types under `Page` share one tree, even when each has its own scheme, statuses, key and workflow. Each holds its
place in the tree in its own `parent` field, and that field may point at any type under `Page`: a document under a
document folder, or another kind of page under a folder. A reader sees a kind of page only if they may view its scheme;
the others are not in their tree, search, counts or links. One type gives the tree's side column (`navigator` with
`"tops": "Spaces"`); the others say only `"navigator": { "hide": ["archived"] }`, which names their own states. A `[[Title]]`
link in any of them finds a page of any kind, its own kind first, then the oldest. A page is laid out as a page unless
the type says `"layout": "record"`.

### Who may see a record: the members of its client

Any record can be [limited to some people](#who-may-see-or-change-one-record-a-limit) on its page, a space too, and most organizations need no
more. A type can also say in fields of its own who is in each of its records. It is then a **scope**: each has the limit its fields come to,
written with every change of them, and what is under it is seen only by the people in it (and by a group you name). In the
browser it is **Record types**, then the type; as files:

```json
{
  "members": {
    "field": "people",
    "override": ["auditor"],
    "restricted": "private"
  }
}
```

That is in `types/Client.json`. `field` is the member field (a list) that holds who is in; `override` is a group that sees
every client and all that is under them; `restricted` is a yes-or-no field: only a client marked private is limited. In
`types/Engagement.json`, a type under it:

```json
{
  "access": {
    "scope": "client"
  }
}
```

`scope` is a required reference to one client.

A person must still be allowed to view the scheme; being a member only narrows. A person who is not a member is
told that they may not open it if they go to a record by its address, and finds nothing of it in lists, searches or counts. Without
`restricted`, every client is limited to its people. The page **Who may see this…** of a client shows its limit and says that its own
fields decide; who may *change* the client can be limited there as for any record. See *Access scoped to a record's members* in `docs/overlays.md`.

### Who may see or change one record: a limit

Any record can be limited to some people and groups, with nothing written in its type:

- **Who may see it.** The limit holds for the record and for everything under it, at every level: what it owns, what sits under it in
  its tree and what is kept in it. Where several limits are one above the other, a person has to be on each of them.
- **Who may change it.** That holds for the record alone, not for what is under it. Whoever may see it still opens it and comments on it.
  While it is being revised they are shown the version in force, not the draft: on its page, in a list and in a search alike.

A limit only narrows. Being on one gives nobody what the permission specification does not, and a policy owner who is not on it does not
see the record either. For somebody who is kept out the record isn't there: it is in no list, number or search, in no event, notice or
message, and nothing that names it says so. A field that refers to it reads as an empty one, a list or a table is without that line, and no
page counts it among what is "not open to you". What that person saves puts none of it out: the record keeps what they were not shown.
Of a row of a table that was kept so they are told, in words that say nothing of what it is about.
On the track, where the whole organization is audited, a policy owner who is kept out reads that something happened to *a limited record*, when and
by whom, and nothing else of it: not which record, nor what was done. They count as many events as any other policy owner, and the chain of
events and its signatures check for them with the same answer. Once the limit lets them in, or is lifted, the track says it all again.

**Nobody outside the organization is told of it.** The portal shows it to nobody, and a message to a client or an outside party that is about it is
held in the outbox, for whoever may open the record to send once the limit is off, or to drop ([Workflows](workflows.md#messagesend-to-someone-outside-the-organization)).
What a client sends about it starts with the same limit ([Portal](portal.md#records-that-are-limited-to-some-people)).

**A copy takes the contents only.** A document, a folder or a package made from a template, a template made from a folder, a view copied to another
space: none has a limit of the one it was made from. Who may see or change it is said by where it is kept. Its page says *Copied from*, with a link to the
original, whose copies are under *Linked*, each for whoever may open it: to anybody else neither says anything. Nova writes that with the copy, and nobody
can fill it in or change it. A module that makes copies says so to `Hub.create_record` (`copied_from`, core 1.276).

**In files and exports it isn't there either.** The address of its file, typed by hand, answers as that of a file that never was: to open it, to
see it in the editor, in an earlier version or attached to another record. An export has no row, no name and no count for it, not even for a
policy owner who is kept out; an export by somebody who is on the limit has it, and a copy of the whole organization (`nova seed save`, a backup) is
always whole. A document that somebody has open in the editor as they are kept out closes within a minute (*Whoever loses the document while
they have it open* in [dms.md](dms.md)).

**An export says that records may be missing.** Once anybody has set a limit, every export of a list, of a customer's file or of the whole
organization, and the access report, has one line about it:

- *Records limited to other people may be missing from this export*, for whoever is not on every limit there is. It is the same whatever they export,
  so it never says that something is missing, nor how much or what.
- *As far as limits go, this export is complete*, for somebody who is on all of them.

It stands where the export is chosen and in the file: as a note in a document or a printed page, as the last row of a list in CSV or a
spreadsheet (an import leaves that row out), as `note` in JSON, and as `note` in the `manifest.json` of `nova export --all`. Where nobody has ever set a limit
there is no such line. The views that a module brings for some groups have limits too.

**What Nova and the agents write on a record is read by everybody who opens that record.** So nothing of what fewer people may see goes into it:

- A document package under review, or filled by an agent, is read without the documents that are limited further than the package. Their fields, their
  scores and their names are in nothing that is written on it, and an agent fills none of them. A person on the limit fills them.
- A workbook of facts, or the profile of a solicitation, that fewer people may see than the package or the submission is not used for it. Limit both
  alike when it should be.
- A package is still held to every document in it. When only a limited one holds it, whoever wants to move it is told that something does, in
  documents "that are not named here", and not how many.

Words that were written before the limit was set stay as they were: a key in a comment, in History or in the text of a document.

Who may limit records of a type is on the **Limit** list of its access. It starts empty, for everything but spaces and views: whoever
may edit one may limit it, and whoever makes a space may make it private at once ([Private spaces](spaces.md#private-spaces)). A policy owner
fills the list in, in the Limit column of the permission specification (Standard, or the one a space follows), and another policy owner
approves that, as for the other lists. A person on the list also has to be able to open and change the record. Only a person
sets, changes or lifts a limit, and they do it themselves, signed in on a page of Nova's: no agent, chat, tool, own action, workflow or
import does, and no API token, also not their own. (Only where a type's own fields say who is in each of its records, as above, does whoever
writes these write the limit.) A limit has to name somebody who can sign in, and whoever sets it stays on it. No definition can be
limited, nor what Nova keeps itself.

What is written into a record is never a limit. In the data of a new record, a change or an import, `limits`, `limit` and `limit_above` are
refused as what they are there, no fields of the type; a type that takes other keys too (`"strict": false`) leaves them out. A field that a
type itself calls so is a field like any other. An organization that is saved and loaded again (`nova seed`) keeps the limits it had.

An action of your own that is given something from a limited record may write it only where everybody who may read there may read it: anywhere else its step
fails and says so. That counts for the record it works on, and for others that an earlier step told it of.

Setting a limit makes no new version, and a signature on the record still holds. The record's History says who set it, for whom and why. A
record that is moved keeps its own limit, leaves the ones above its old place and comes under those above the new one. What was written in
the old place stays closed to whoever may not open that place: the record's History says when and by whom, and no more. When nobody left
on a limit can sign in, the organization's owner can put a person on it, with a reason, and the policy owners are told: **Limits
nobody can open**, in Setup under Audit, lists them for the owner, by the kind of record and its key and never by its title.

It is set on the record's own page: **Who may see this…** in its "…" menu, which everyone who may open the record can read. It says who
sees the record now: by name once something limits it, else by the groups that the permission specification lets in. Two questions are
answered there, who may see it and who may change it, each with everyone who may, or with only the people and groups picked. Before
anything is saved it says who no longer sees the record, who newly does, whose open work on it goes back to its group, and who sees it in
the portal and no longer will. Whoever may not limit the record reads there who may. A record that something limits says so beside its title, with a lock: "Limited to 4 people".

**What somebody who is kept out had to do there goes to others,** at once, whether a limit was set or changed, the record was moved under
one, or they left a group that is on one:

- Work they had taken or been given goes back to its group, and the group is told. They are told nothing. Work that is one person's own, such
  as their reading, stays theirs, isn't listed to them, and is raised with somebody who may open it.
- A record they have goes to whoever has the record above it. A field that names them stays as it is.
- Reminders and notices of late work go to somebody who may open the record.
- When nobody who takes the work may open the record, the policy owners who may open it are told by name, else whoever has the record.

A limit on **changing** sends back only work that changes the record itself, such as writing the revision of a document. Whoever has its
review or its approval keeps it. While a limit keeps somebody from a record, they can't be picked in one of its fields or be given its work.

**What they have open stops as well.** A page, a form or a file that was open when the limit was set can't be saved, commented on or moved
any more, and nothing that others write in it afterwards is shown there. The refusal does not say which limit it is. What they had
typed and not saved yet isn't saved in their name. Somebody who may still see the record and not change it goes on reading and commenting.

### A kind of another type

`extends` can also name a type of the Nova install: a module's or your own. The type is then a kind of that one
(`types/Farmer.json`; `Client` is the overlay's own type, and
its `email` field is narrowed here: write only what changes):

```json
{
  "id": "Farmer",
  "extends": "Client",
  "label": "Farmer",
  "field": [
    {
      "name": "farm_name",
      "label": "Farm"
    },
    {
      "name": "email",
      "required": true
    }
  ]
}
```

- It has everything of the types above it, and only adds fields, checks and links, or narrows a field (required,
  fewer choices, tighter bounds). Its scheme (unless it names its own), lifecycle, `base` and numbering are theirs. Its workflow is theirs
  unless it names one of its own (`"workflow": { "id": "..." }`, with a state for each of the lifecycle's: that kind then
  walks a workflow of its own, while the type's other kinds walk the type's).
- Wherever a type is named, its kinds count: a reference to a `Client` takes a farmer, the list of clients
  shows farmers (with a Type column), a workflow about clients runs on a farmer, a grant on clients covers
  farmers, and a view of clients counts them.
- A kind with no `key` of its own shares the type's key and counter: farmers and other clients are CLI-1, CLI-2...
- `"abstract": true` says only the kinds under a type have records: "New client" then asks which kind.
- In the form (Record types, then New or Propose a change) the same is **Based on** and **Only the types under it have
  records**. The picker names types by their labels. On a type under another, the form sends back only its own part; the
  parent's fields are listed apart, marked "from" the parent.
- **Change it here**, beside a listed field, changes it for this type only: a label or help of its own, required, fewer of its
  choices, a link to fewer types (this type itself among them), what a new record starts with. The row asks only for what may
  change, says what holds where a box is left blank, and what the parent requires stays on. **Leave it as ... has it** takes the
  change back. Under a core base (`Page`) a changed field stands where you put it, so title can come first; under another
  record type it stays in that type's order, and a screen gives another.
- **Screens are not part of a record type.** A screen written in a type's text is made a screen of its own by Nova too
  (`docs/overlays.md`), and the type's page says which it is. In a type that a module brought it has a line under **Also written in
  this type** with **Make it a screen of its own**: that proposes a definition with the same fields, tabs, widths and places, and the
  type keeps its own.

### Screens

- A screen is made in **Setup, Screens**, on the canvas views are made on. **New screen** asks which type of record it is for, and
  **Edit** on a screen opens it. The record type isn't changed by it. The type's page lists which screens its records are shown on
  in each space's screen specification, with **Edit** and **New screen for this** beside each, as on the specification, and a
  **New screen** for the type alone. **Edit as text instead**, over the canvas, opens the screen's JSON, which is also what the
  page leads to without script.
- From a screen specification, **Edit** opens the screen picked for a type, and **New screen for this** makes another. It is put into
  that specification once the screen is approved, and that change then waits for the specification's own approval.
- In the workflow editor, beside the screen a way out or a piece of work asks, **Edit** opens it and **New screen** makes one,
  which goes into Standard under the name shown and waits there for Standard's approval; the spaces that show their own under
  that name are said. Both open in a new tab, so nothing unsaved is lost, and back in the editor the new name is in the list once
  the screen is proposed. A specification may give a screen under the name it was made for, once the screen is approved, before
  any workflow asks that name.
- Whoever approves a screen reads it in words, tab by tab, with each field's name and width; the difference in its text is folded
  under **Changes to the text**.
- The fields not on the screen yet are listed beside it (above it where there is less room): click one, or drag it to its place.
  Drag a field between two others or onto a tab, or choose it and pick its **Tab**; on a field the arrow keys move it and Enter goes
  to its settings. Tabs are added, renamed, put in order and removed above the canvas. Each field is drawn as the form (on a page,
  the record's page) draws it; being required, its help and its choices are changed on the field itself. What a type adds to a screen
  it takes from its parent is shown and locked. A field you may not read isn't listed, and one the screen has is shown without its
  name and stays. The **Code** side is the screen's JSON.
- **Filled in or Shown.** A screen is a form or a page. Making a page a form puts its placed fields in order, row by row, and says so.
- **Side by side.** A field's panel has **Width** (a quarter, a third, half, two thirds or the whole line), and Shift with the
  arrow keys changes it. Fields go left to right and then down, in their order, which is also the order for the Tab key and a
  screen reader; in a narrow dialog and on a phone they are one column.
- **Placed freely.** A tab of a page can be switched from **In order** to **Placed freely**: each field is then moved and sized on
  the grid as on a view, and read top to bottom, then left to right. Going back keeps the fields and their widths and closes the gaps.
- **Details**, on a page only: many fields in little room, name and value in short lines, several to a row where there is room
  and one where there is not. Its settings are a title (or none), which fields are in it, ticked from the type's, their order, and
  its width. A field may be in it and elsewhere on the page too. A reader sees only the fields they may read, with no gap for the
  others; a field with nothing in it is left out unless the field says what empty means, and a block with nothing left isn't there.
  It is for reading: a value is changed with **Edit**, as on the rest of the page. In the text it is an entry of a tab's `fields`:

  ```json
  {"widget": "details", "title": "At a glance", "fields": ["client", "due", "keeper"], "width": 12}
  ```

  On a placed tab it says `at` in place of `width`. A form (create, edit, a move) that holds a widget is refused.
- **Lists, boards and numbers**, on a page only: other records, on the page of this one. Pick one under *Lists and numbers*,
  then say which type of record, which of its fields points at this record, **Only those where**, and what is shown beside
  each name (a board: which field makes its columns; a number: a count, or the total of a number field). For example, a
  customer's page with the visits to them that are still to be made:

  ```json
  {"widget": "list", "title": "Visits to make", "type": "Visit", "via": "customer", "where": "record.done != true",
   "columns": ["title", "day"], "width": 12}
  ```

  Each is the view's widget of that name, said and drawn the same way (core 1.301): `list`, `board` (with `group_by`) and
  `number` (with `measure`, like `sum(hours)`, for a total). `via` names the field of those records that points at the record
  of the page. In `where`, `of` is that record, so its fields can be compared with: `record.site == of.site`. The page shows
  20 lines at most (a board: 20 in each column), then **All of them** where a list's filters can say which they are. A reader
  sees only the records they may open and the fields they may read, in the counts and totals too.
  A `list` may instead name [an action that gives a list](#an-action-that-gives-a-list).
- **Picture**, on a page only: [a picture of data](#a-picture-of-your-data-and-the-drawing-it-is-drawn-with), said as a view's
  widget says it. Pick **Picture** under *Pictures*, then which one; in the text it is its address, and `version` keeps it as it
  was then:

  ```json
  {"widget": "picture", "picture": "SpacePicture/9f2c41d07a1b", "version": 3, "width": 6}
  ```

  It draws what it draws in its own space, whatever record the page is of. Whoever may not open it sees nothing in its place,
  and wherever they read the screen (its page, its text and history, the editor, the chat) it is *a picture that is not open to
  you*, without its address or title. They may move it, say when it shows or take it off, and change nothing else of it.
  Somebody who changes a screen names only pictures that they may open. A screen beside the page can hold one too; a screen for
  any type of record cannot.
- **Document viewer**, on a page only: a file of the record, shown where the screen puts it and not at the top of the page. The
  palette offers it while a connector that shows files is installed (Collabora) and the record type has a field that holds a
  file; its settings are a title (or none) and which field. In the text it is the connector's name with `.viewer`, and `of`, the
  field:

  ```json
  {"widget": "collabora.viewer", "of": "file", "width": 12}
  ```

  Any record type with a file field can use it, whichever module the type is from. Who may open, change and comment on the file
  is the record's to say, as everywhere, and a reader who may not read the field sees nothing of it. While the connector isn't
  installed, its place has the file's name and a download, and the screen stays as it is. A create or edit screen with one is
  refused.
- **Keep as a draft** or **Propose** it for approval, as any definition. Nothing takes effect before it is approved.

  A view of one record (`"of"`) may name it too, written in the view's text: `{"kind": "collabora.viewer", "of": "file",
  "title": "The scan"}`. A view with one is not drawn again by itself when something changes, so that an open document stays.

- A record type is changed in three views, **Form**, **Preview** and **Text**, a button for each on top of the page. Each
  carries what you have so far to the next, and nothing is stored until you propose it. The preview is the one its
  approver reads: the states, the create form, and what changes from the version in force marked on the fields. A draft
  with problems lists them there. A text in a shape the form cannot show stays in **Text**, with the reason.

### The form of a record type

A record type is its fields, and the form asks for no more (core contract 1.289):

- **Basics**: the **Name** (what one record is called), **Several of them**, the **Key** that starts each record's key
  (left blank, a new type with a short name has the whole of it: Deal is DEAL; Engagement is ENG), the **Id** (left blank, it is
  made from the name: Site note is `SiteNote`), a **Summary**, **Based on** and **Only the types under it have records**.
- **Fields**, a row each that opens to its settings: name, label, kind, choices, what it may point at, **Required**, **No two
  records may have the same**, help, and what its kind asks (decimal places, unit, a table's columns, what a new record starts
  with). A choice with no `choices` is one problem ("a choice needs choices").
- **Its records**: **Kept in** (*A space*, which a new type starts with; *Another record*, then which types; or *No place: it is
  part of Setup*, so it has no `owner`) and **Named by**, the fields that are a record's `title`, in the order picked. A new type
  that names none is named by its first text field. A type based on another says what it takes from it, and writes nothing unless
  that is changed. A title with other words than field names in it is shown, and changed in the text.
- **What changes and why**, and **Propose**.

**No two records may have the same** is `"unique": true` on the field. It holds as a key of one field in the type's `unique` list
does: for the same kinds of field (one value: text of one line, a number, a date, a choice, a person, a reference), by the type's
kinds too, which cannot take it off, and without regard to case, accents or surrounding spaces. A key of several fields together
(`"unique": [["part", "serial"]]`) is written in the text.

Everything else about a type's records is said elsewhere: their states and moves, checks and who has one by the workflow applied to
them; who may see and do what by a permission specification; which fields are asked by a screen. A new type therefore has no states
until a workflow is applied to it, and **nobody may see or make its records until a permission specification says who**: its page
says both, with where to do each, and so does its approver's. Name its groups in the permission specification the spaces
follow (Standard, or their own).

A type that already says one of those things keeps it, to the letter. Under the fields, **Also written in this type** lists each:
what it says, where that is said from now on, and **Change it as text**. Saving the form never drops or changes any of it.

### A workflow

A workflow is about one record. It is written as that record's **states** (where it stops, and the work done there)
and the **edges** between them (the ways on, and the automations that run on the way):

```json
{
  "id": "client-review",
  "title": "Client review",
  "record": "Client",
  "start": {
    "to": "preparing"
  },
  "state": [
    {
      "id": "preparing",
      "label": "Preparing",
      "work": [
        {
          "id": "prepare",
          "title": "Prepare the brief",
          "kind": "task",
          "skill": "client-brief",
          "risk": "medium",
          "context": ["record:client", "input"]
        }
      ]
    },
    {
      "id": "signing",
      "label": "To sign",
      "work": [
        {
          "id": "sign",
          "title": "Sign and send",
          "kind": "gate",
          "signer": "person",
          "meaning": "I have reviewed this brief and it is complete and accurate"
        }
      ]
    },
    {
      "id": "sent",
      "tone": "done"
    },
    {
      "id": "returned",
      "tone": "ended"
    }
  ],
  "edge": [
    {
      "id": "prepared",
      "from": "preparing",
      "to": "signing"
    },
    {
      "id": "file",
      "label": "Send",
      "from": "signing",
      "to": "sent"
    },
    {
      "id": "return-to-analyst",
      "label": "Return to the analyst",
      "from": "signing",
      "to": "returned"
    }
  ]
}
```

In this workflow the work is for an agent or a person in the groups the overlay lists on the exits out of the state (`access.workflows`, [Writing workflows](workflows.md)), `context` is what the work reads (nothing else reaches the
agent), and `signer` `"person"` means never an agent. A decision chooses between edges, so a gate's state has at least two.

The levers that decide how much an agent does are on the work itself: `skill`, `risk`, `signer`, `review_of` (a second pair of
eyes on earlier work), and `gates`: `a-person` (never an agent) and `not-earlier` (separation of duties).
[Writing workflows](workflows.md) covers these, plus waits, schedules, deadlines, conditions and blocks.

### An action: Python a workflow calls

Work that no built-in action does (add up the hours of the tasks under an order, turn a list into a file) is an action: a
definition that says what it may read and change, and a Python function that does it. A module brings its actions as files, and an
organization writes its own in Nova. Once installed they are one kind of record, in one list, under **Actions**, which says who
brought each. This section holds for both.

**From a file.** The form for a new action, and the editor of one that is there, take its files: the definition (`add-up-hours.json`) and its
code (`add-up-hours.py`), chosen together, or one `.json` that holds the code under `code`. They fill the form. Nothing is saved until the
person proposes what they see there, and it is approved as any action is. A new version keeps the action's id. A key the table below does not
name (with `id`, `title`, `summary`, `gives`, `outside`, `code` and `remark`) is refused: who wrote and approved an action, and its
version, are Nova's to record.

**What it may do** is rows on the form: its settings (name, label, kind and value), the records it may move (a record type and the states),
its parameters (name, label, kind, whether required, and for one record, of which types), its outputs (name, label, kind, whether required),
the record types it may ask Nova for or change (each with its fields), and the places it may fetch from (name, address, why, and what each
`{value}` in the address may be). Only record types you may name are offered. What a row has no control for is kept and said on the row, and
a type, field or state that is not offered is kept as written. Each change has its **Undo**, and **Edit as text** shows the JSON.

```json
{
  "id": "add-up-hours",
  "title": "Add up the hours of an order",
  "record": "Order",
  "asks": {"Task": ["order", "hours"]},
  "writes": {"set": ["hours_total"], "change": {"Task": ["counted"]}, "notice": true},
  "settings": [{"name": "most", "label": "Hours an order may take", "type": "number", "default": 40}]
}
```

```python
def run(input, nova):
    order = input["record"]
    tasks = nova.records.find("Task", {"order": order["ref"], "status": "done"}, limit=200)
    total = sum(t["fields"]["hours"] or 0 for t in tasks)
    for t in tasks:
        nova.change(t["ref"], {"counted": True})
    out = {"set": {"hours_total": total}}
    if total > input["settings"]["most"]:
        out["notice"] = {"text": [{"key": order["ref"]}, f" has taken {total} hours"]}
    return out
```

| In the definition | What it says |
|---|---|
| `record` | the type of record it works on: the one its workflow is about |
| `params` | what the workflow's step gives it, each a field with a name and a type |
| `reads` | the fields of its record it is given |
| `asks` | the types it may ask Nova for while it runs, each with the fields it is given of them |
| `within` | `"own-space"`: of what it asks for and changes, only records of the space the work is in (its record's, or the space its run was set in). Whoever approves the action reads that |
| `fetches` | the places on the internet it may [fetch from](#fetching-from-the-internet) |
| `writes` | what it may write: `set` (fields of its record), `create` (types of record), `creates` (the most records one run makes, 1 to 200; 20 without it), `comment` (it needs a parameter `by`, the person who says it), `notice` (it tells whoever has the record), `change` (fields of other records, by type), `comments` (types of record it comments on), `tells` (the groups and the person fields whose people it tells), `move` (the states it moves other records to, by type): see [other records](#other-records-comments-notices-and-moves) |
| `groups` | the groups whose people it may ask the names of |
| `limits_from` | spaces, as `Type/id`, whose limits a space it makes may take |
| `goes_on` | `true`: it may [go on later](#going-on-later) |
| `refuses` | `true`: it may [refuse](#refusing) what it is given |
| `output` | what it gives back to the steps after it, each a field: a text, a number, yes or no, a date, a choice, a list, or a [table](#a-table-as-an-output) |
| `settings` | what it is set to, each a field with its value in `default`. To change one, edit the action |
| `organization` | the [organization's settings](#the-organizations-settings) it is given, each as `group.field` |

#### A table as an output

```json
"output": [{"name": "topics", "type": "table",
            "columns": [{"name": "ref", "type": "string"}, {"name": "text", "type": "text"}]}]
```

A list of rows with named columns, each a `string`, `text`, `number`, `boolean`, `date` or `choice`: at most 200 rows, 20 columns,
30,000 characters in a `text` and 400,000 in all the answer's tables. A later task names it in `context` (`"look-up.topics"`) and may
work through it a row at a time with `in_parts` (`"over": "look-up.topics"`, `"key": "ref"`). It is given as every output is: what the
action read decides who may be told. Where the definition says `outside`, or it fetched, an agent is given every text framed as words
from outside; the key column stays as written where it is a name of the form a part's `ref` has.

**What the code is given.** `input` has `params`, `settings`, `organization` (when the definition names any), `today`, `now` and `record` (`ref`, `key`, `type`, `state`, `finished`: whether the work on it is finished, and `fields`). It
returns a table with any of `set`, `create`, `comment`, `notice`, `comments`, `notices`, `moves` and `output`. When it is written `run(input, nova)` it can ask Nova
while it runs:

| Call | What it gives |
|---|---|
| `nova.records.one("Task/task-12")` | the record, or `None` |
| `nova.records.find("Task", {"status": "open"}, sort="due", limit=50)` | the records that match, written as a list's filter is, at most 200. With `whole=True` it gives `None` where more match than `limit`, so that code whose answer rests on having them all can say so and stop |
| `nova.text("Report/report-3", "file")` | the words of the file in that field, or `None` |
| `nova.blocks("Report/report-3", "file")` | the same words in their order, each with its heading level (`0` for a paragraph): `{"blocks": [{"text", "level"}], "cut"}`, or `None`; read by the rules of `nova.text` |
| `nova.file("Report/report-3", "file")` | `{"name", "content_type", "size", "bytes"}` of the file in that field, or `None` ([files](#files)) |
| `nova.table("Report/report-3", "file", 1)` | the rows, each a list of its cells' words, of the first table of a `.docx` or the first sheet of an Excel file, or of a CSV file, or `None`; `start` and `count` give a piece |
| `nova.change("Task/task-12", {"due": "2027-01-04"})` | nothing: the change is made when the action has ended |
| `nova.cells("Report/report-3", "file")` | the cells a workbook names, `{name: {"sheet", "cell", "kind", "value", "note"}}`, each as the workbook last worked it out (`kind`: `number`, `text`, `error` or `empty`); a name that is no one cell is `{"problem": words}` |
| `nova.pages("Report/report-3", "file")` | how many pages the office editor lays the file out on; `None` where there is no editor or it cannot say, never a guess |
| `nova.fields("Report/report-3", "file")` | `[{"key", "title", "state", "by"}]`, the fields to fill in of a Word document, workbook or presentation (`state`: `filled`, `empty`, `guidance` or `marked`; `by`: `person` or `agent` where the template says who answers it, else `""`), read by the module that keeps documents; `None` where none reads it |
| `nova.comments("Report/report-3", "file")` | `[{"text", "author", "passage", "resolved", "reply"}]`, the comments left in a Word document, workbook, presentation or OpenDocument text, in the file's order (`resolved`: the thread's; at most 500); `None` for another kind of file. Read as the file is: what may not be opened gives nothing, and words from outside in it are from outside |
| `nova.group("manager")` | `[{"id", "name", "kind"}]`: the people and agents in a group the definition names in `groups`, those whoever set it going may see. Their names, nothing else; it gives nobody work |
| `nova.active("lead")` | `True` or `False`: whether the member that the record it works on names in that field can still take work (switched on and, where the field names groups, in one of them). The field is a member field naming one, named in `reads`, which whoever set it going may read. The same `False` for whoever is not there, is switched off or is in none of the groups: never who, or why |
| `nova.agent_for("research")` | `{"web", "agent", "search", "room"}`, for a work of the workflow it runs in that the definition names in `asks_agents`: whether this server lets an agent read the web, whether an active agent here could take the work, and whether one of those could search and read a page there (each yes or no), and the characters the work's prompt still holds for the smallest of their models (the reading agent's own, where it is one; `None` where no agent could take the work). Never who or which model |
| `nova.shown("draft")` | `{"keys": [...], "others": n}`: the keys of the documents the agent doing that work was shown, for a work the definition names in `asks_shown`. Only those the one it runs for may open and whose key could be written on the record it works on; the others are a count. No word of any document |
| `nova.limited("Space/space-1")` | whether a limit on who may see holds for a record whoever set it going may read |
| `nova.keep({"page": 7})` | nothing: it is kept for the next time this step runs on this record |
| `nova.kept()` | what it kept the last time, or `None`. Each person has their own, and the clock has one |
| `nova.fetch("topics", start=100)` | `{"status", "content_type", "text", "truncated"}`: a page from a place the definition names |

Any widget may say `when`: a condition in the words of a view's, asked of the record of the page as the person is shown it, as in
`"when": "record.at_start and not record.left_blank"`. The widget is there only while it holds, and a list's action is then not asked at
all. `record.at_start` says the record is where its workflow starts, whatever that state is called (a field of that name is the field). `record.stage` is the stage of
its workflow as the person's page says it (the inner stop where there is one, else the state; nothing where it follows no workflow).
`record.has_changes` says a tracked change is still open in a file of the record, or of one it holds that the person may open.
A condition that names a field the type has not got is refused.
On the canvas it is **Shown when** in a widget's settings, with a list that adds "is where its workflow starts" or that a field is filled in.

#### Cards beside a page

A screen given under the name **Beside its page** (`beside`) in a screen specification holds widgets only, and they are drawn as cards
after the record's content. It holds for the kinds under a type too, until a kind has a line of its own. A card with nothing to say is
not there, its title neither, and one the page places itself is not drawn twice. A module ships such a screen with `"as": ["beside"]`,
and it is named in every screen specification there is; an organization changes it, picks another or takes the line out, space by space.
Document control ships one for documents, with **Fields still to fill**.

A screen whose `for` is `Record` stands beside the page of every record whose kind has no line of its own (so a kind's own screen names
the card too where it is to keep it). It holds no fields, only lists that actions reading no field give, and it is changed as text.
In a screen specification that line is **Every record**: it is kept, changed and taken out as any other, in Standard or not.

#### An action that gives a list

`"gives": "list"` says an action only gives rows, which a screen or a view shows:
it is refused with `writes`, `fetches`, `goes_on`, `limits_from` or a required parameter. Its `output` says the columns (1 to 8), each
with its `label` and `type` (`string`, `text`, `number`, `decimal`, `boolean`, `date`, `datetime`, `choice` or `reference`), and `run`
returns at most 200 rows, and may add `notes`: up to 5 sentences of plain text (500 characters each) shown under the list. A card
with notes and no rows is there. `input["record"]["at_start"]` says whether the record is where its workflow starts, and, shown to a
person, `input["record"]["stage"]` is that stage, of the revision they are shown; a type with a field `stage` gets no such key. A module may bring
such an action, and a screen then names it by its id (`dms.fields-to-fill`).

`nova.changes()`, for an action that gives a list, says how many tracked changes are open in the files of the record it is shown on and
of what that record holds: `[{"ref", "own", "by", "agent", "count"}]`, of the files the person looking may open, and to a person only.
Its approver is told of it.

```json
{"id": "open-visits", "title": "Visits to make", "record": "Customer", "gives": "list",
 "asks": {"Visit": ["title", "due", "customer"]},
 "output": [{"name": "visit", "type": "reference", "label": "Visit"}, {"name": "due", "type": "date", "label": "Due"}],
 "code": "def run(input, nova):\n    found = nova.records.find('Visit', {'customer': input['record']['ref']})\n    return {'rows': [{'visit': v['ref'], 'due': v['fields']['due'], 'tone': 'waiting'} for v in found]}\n"}
```

In the screen and view editors a list's settings ask **What it lists**: records, or a list an action gives, with the actions in force
that give one. What was set for the other is kept while the editor is open. In the text:

A widget names it: on a shown screen `{"widget": "list", "title": "Visits to make", "action": "own.open-visits"}`, the action given the
record of the page; in a view `{"kind": "list", "action": "own.open-visits"}`, with no record (the view is of none, and the action says no
`reads`). The first column names each row, a `reference` as a link by the record's name. A row may say a `tone` (`""`, `waiting`,
`active`, `attention`, `done`, `ended`): its second column is then marked with it beside the name. The rest stand under it.

It is worked out **as the person looking**, with what they may read and no more, after the page is drawn: the page stands while it works,
and says so in a sentence when it fails or takes more than a few seconds. A row that names a record they may not open is left out, and
nothing of what it gave is kept. With no row the card says so (the widget's `empty` words), or with `"empty": "hide"` is not there (so is one beside a page that says no words); one that
failed, was slow or left rows out is never hidden (core 1.334). A card shows the first 20 rows and the way to all of them. A list widget of a screen may name a view (`"see": "<view id>"`): the card links to it by its title, for a person who may open it. Words it read from outside the organization
are said to be so under the list. Its approver reads "gives a list; changes nothing".

#### Showing something worked out on a step

A step's `context` may name one of your own actions, `"context": ["action:own.open-items"]`. In the workflow editor it is in the
step's Context box by its title. A module's action in two files is named by its id, `"action:<module>.<id>"`, and the same holds for it here as
for a check, the start's check, a list on a screen or a view and what agents are given of a file: one rule for both, whoever brought it. Whoever
installs or upgrades the module reads what each of its actions may read and write and for whom, which is its approval. Such an action only answers: it declares no `writes`, no `fetches` and no `goes_on`, and needs no
parameter. `run(input)` or `run(input, nova)` returns sections, each with words, rows or parts:

```python
return {"sections": [
    {"title": "What is open", "text": "Three tasks."},
    {"title": "By due date", "rows": [{"Task": "Order paint", "Due": "2027-01-04"}]},
    {"title": "To go through", "parts": [{"title": "Order paint", "text": "Ten litres.", "ref": "task-12"}]}]}
```

The step is given `sections` and, in one list, `parts`, which it may work through (`in_parts` over `action:own.open-items.parts`,
keyed by `ref`). A `ref` has no spaces, but may begin with one short word and a colon (`again: task-12`). Such an action is also
given `input["step"]`, the id of the step it is worked out for, so that two steps of one workflow can name their parts apart. At most 50 sections, 200 rows of 20 columns, 200 parts, 40,000 characters in a section, 30,000 in a part and
400,000 in all.

**A warning, a form, lines.** The same kind of action may be what a step warns with (`"warn": "action:own.open-items"`): it returns
`lines`, each at most as long as a row's cell, shown above the step's form to whoever does it. It may return `form`, field specs, for a
task that asks them (`"fields_from": "action:own.open-items.form"`, with the action also in the step's `context`), and a list field may
name its parts for its lines (`"lines_for": "action:own.open-items.parts"`). It is asked as whoever does the step. An action that says
`outside` may warn, and may not make a form. A warning action that fails is said as "This could not be checked".

**It reads as whoever does the step.** Its record and what it asks Nova for are what that person or agent may read, field by
field; what is closed to them is absent. An ask that says `leaves_out` also leaves out, for a person and an agent alike, a record whose words could not be written on the record the step is about. It is worked out each time the step is shown and kept nowhere. The workflow's own
automations are not given it. An agent is also not given what holds words from records that not everybody who reads the work may
open. What the step answers is read by those who may read what the action may read.

**Words from outside.** Say `"outside": "notices written by suppliers"` in the definition when what it gives holds words that
strangers wrote, or an agent that read them. It is then treated as a module's `OUTSIDE` provider: an agent is given each piece
marked, and the workflow has to lead an agent's answer to a person. Nova refuses the workflow without it when what the action
reads is written by an action that fetches from the internet, or made of what one wrote.

**For an agent, as the workflow.** A task may say `"as": "workflow"` beside such a context, and name in `tells_agent` each type
and field that reaches the agent beyond what it may open itself: `"tells_agent": ["Order", "Order.note"]` (a type it may not
read at all, and each field asked of it). An agent doing the step is then given what the action reads as the workflow reads it,
once it has taken the work; a person is given what they may read, as before. The workflow is not approved while a field its
agents may not read is not named, and a field closed later is not given until a new version names it. An agent with internet
access is given what it may not open itself only where the list also says `"internet access"`: without it, one that is given
internet access or the skill after the approval gets nothing of the step's action. A limit a person set on a record is never
lifted, and what not everybody who reads the work may read is still not given. The approver of the workflow reads what the
agent is given that it may not open itself; whoever approves an agent's skills or its internet access reads which steps would
give it such words. The answer itself may hold what the agent was given: it is read by whoever may open the run's record or takes
work that quotes it, whether or not they may open the source themselves, and the workflow's approver is told so. Where the step
may not give an agent what its action read, the agent gives the work back with the reason, and after three times it goes to people.

While an agent holds work that gave it such words, it may read, and it may answer that work. Everything else it would write is
refused: a comment, a record, a draft, a notice, a message, whether from that work or from a chat of its own. A step like this
keeps no scratchpad and is not worked in parts, the model's thinking about it is not kept, and if the agent gives the work back
neither its note nor its half-written answer is kept. What the agent answers counts as worked out from all it was given: an
action of your own that would write it where more people may read is refused, a later agent's step that reads it is given only
to an agent that may read those records, and of Nova's own automations only a change of the run's record or a comment on it may
copy it.

If the action fails, a person's step is shown without it and says so; an agent's work waits. The workflow's approver reads what
each such action may read, and the action's page lists the steps it is shown on.

#### Other records: comments, notices and moves

```json
"writes": {"comments": ["Order"], "tells": {"groups": ["manager"], "people": ["owner"]}, "move": {"Task": ["done"]}}
```

```python
return {"comments": [{"ref": order, "body": "Counted."}],
        "notices": [{"to": {"group": "manager"}, "text": [{"key": order}, " is late"], "ref": order},
                    {"to": {"person": task["fields"]["owner"]}, "text": "Your task is done", "ref": task["ref"]}],
        "moves": [{"ref": task["ref"], "to": "done"}]}
```

At most 20 of each. The approver of the action reads each in words, and everything is kept or nothing.

#### An action that stands for a file where agents are concerned

An action with `"agent_reads": "file"` names one file field of its `record`. From its approval no agent gets that file whole. Every road to it (its bytes, its words,
its cells and pages, the comments in it, the file of a step, and a search of it, words indexed before included) gives an agent what the action answers, or nothing.
People open the file as before, and an agent that may not open the file is given none of it.

`run(input)` takes no `nova`. `input` has `file` (`name`, `content_type`), `record` (the fields in `reads`), `organization` (the settings it names) and `sheets`: each
visible sheet of an Excel file as `{"name", "rows": [[row number, [cells]]]}`, or `None` for a file that is no Excel one. A workbook whose sheets cannot be
read (damaged, or more than is read of one) is given to no agent, whatever the code would answer. It returns `{"sheets": None}` when
the file is not its business, else `{"sheets": {sheet: {"row number": {"column number": words}}}}`: a sheet named is given only in the rows named, a row's columns
named have the words given in their place and the others their own, and **a sheet not named is given whole**. The agent is told which sheets it was given in part, and
their rows are not numbered. An action that works for an agent is given the same part by `nova.text`, `nova.blocks` and `nova.table`, and none of the file's bytes, cells,
pages, fields or comments.

Where it fails, answers anything else, or goes by a field the agent may not read, the agent gets none of the file. The action changes nothing and asks nothing: no `writes`,
`asks`, `fetches`, `goes_on`, `groups` or required parameter. There is one such action for a type and a field, none for a file whose words are written into another field
(`from_file`), and a version of the type that would write them into one is refused. The version in force counts while a change or a retirement of it waits, and whoever
approves one that ends it reads that agents get the file whole again and which of them may open one today. Where a module keeps back a part of the same file too, an agent gets what both give.
A module's action and one of your own may stand for the same type and field: both hold, each keeping back more. A row either leaves out is left out, a cell either
rewords stays reworded, and where both reword one cell the module's words are given. Your own version of a module's action stands for the same file as it does.

### Where what an action reads may go

An action may carry what one record says into another, in another access scheme, under another permission specification or past a
limit, when **everybody who may read the target may also read the source**. That is compared by what the lists say (groups, named
people, everyone), never by who is in a group today, and field by field: a field kept in a scheme of its own, or with a list of its
own, counts with it. Where it can't be told, the answer is no: a view, a record kept from somebody at the request of whom it is
about, or a record whose next version is being drafted goes nowhere else.

- **At approval** it is asked of the permission specifications in force, of every space the types may stand under. The approver reads
  each flow out of a scheme in words, and it is part of what is signed. One that does not hold is refused.
- **At each write** it is asked again of the records themselves, with their limits, in the same transaction.
- **After a change** to who may read what, the next write that no longer holds is refused; what was written stays. Whoever approved
  the change is told once which actions would be refused, of those they may open.

- **The same rules as a change.** What it read goes only where a change of another record could take it: where everybody who may
  read there may read what it read (below). A record that is commented on or moved is of a type the step names
  in `writes`, and whoever set the action going may open it and may comment on it, or move it. Where the clock or an agent set it going
  and the step says `"as": "workflow"`, the workflow does.
- **A comment** is the workflow's, in nobody's name, and mentions nobody.
- **A notice** is of a record the action was given, and its words name only such records. It goes to a group it names, or to a
  person found in a person field it named and was given. A person who may not open the record, or everything the action was given, is
  left out, and the step says how many were left out.
- **A move** takes a way out that the record's own workflow has from where it is, with its gates asked, as a workflow's own write
  of a state does. It never makes a move a person signs for, never passes a decision, and is not made by an agent's words that
  nobody has read. It does not move the record the action works on.
- **What it made.** With `writes.create`, later steps read the references of the records it made as `{{<step>.made}}`.

#### A space it makes

A space it creates gets the organization's record, workflow and screen specifications where its data names none, as the form does. An action never writes limits. A space it creates may take over those of the space it is made in, or of one its definition names in `limits_from`:
`{"type": "Space", "data": {...}, "limits_from": "Space/9"}`. `limits_from` may name a space as `Space/<its name or key>`, so long as no other has that name. In `create`, `{"reference": "$0"}` names the record the
first item made, so what is made can be kept in what was made before it. A value of `set` may name them the same way, in a reference field or a reference column of a table that takes their type: it is checked before anything is written, written after the records are made, and an answer that is refused leaves none of them. An action may be a start's `makes`: it is given no record
(`input["record"]` is `None`), and `{{run.started_by_kind}}` says whether a person started the run. They are copied as a person set them there, when the space is made and never after,
and only if whoever set the action going may see that space. If it has none, the new one has none.

An action that a module brings names in `limits_from` only spaces the module itself brings with `@limited_to` (below), each as
`Space/<the record's id>`. It is the space made at the install, whatever it is called now. If that space is deleted or has been
opened to everyone, the action fails and says so. The module's page says which limit the action copies before you install it.

#### Refusing

An action with `"refuses": true` may answer `{"refuse": "words"}`, with nothing beside it: it writes nothing, and it is no fault. Use it
when the person who answered can put it right (a name missing from a table). The words are plain text of at most 300 characters, read by
whoever may read what the action read. Answering this without saying `refuses` is an error. On a way out of somebody's work the work is
open again ([workflows](workflows.md)); elsewhere it is a failed step with those words.

Where the action is given what not everybody may read who reads the record it works on, its words of why it stopped (a refusal or an error it raises) are not
kept: the step says so instead. Before there is a record (a step that makes it, `start.makes`), such words are kept only where Nova had given the action nothing
of any record: no record or file asked for (also where the answer was that there is none), no group that holds somebody, and nothing from a step's answer or
the start's form. The organization's settings it declares don't count.

All an answer writes is written in one transaction, which the database ends after its time (a minute, as MongoDB comes). One that is not done
by then keeps nothing and is not run again, and whoever asked for it reads that it was too much for one go. Where the action ran in a job
on a way out of somebody's work, that work is open again as after a refusal.

#### Going on later

An action with `"goes_on": true` need not finish at once. It calls `nova.later(5, "40 of 300 read")` and returns: its step stays open, the words and the
time it goes on are shown on the run and in the record's history of work, and Nova runs it again then, as the same step of the same run. Each go is one
transaction: what it wrote is written, and what it kept with `nova.keep` is there with `nova.kept`. Its `output` counts only at the last go. Each go runs
as whoever set the first one going, and only while they may still do what they did then; an action no longer approved, and work that was stopped, don't
go on. A step goes on at most 1,000 times and 14 days, then fails.

A file is written as `{"name": "hours.csv", "text": "..."}`, `{"name": "report.docx", "bytes": ...}`, or a Word or Excel file by its blocks or rows ([files](#files)).

A `notice` is its words, or `{"text": ..., "urgent": true}`. Its words are a text, or a list of texts and records: `{"key": ref}` is a record by its
key and `{"title": ref}` by its title, the one the action works on or one it was given. Name a record that way, not in a text: a notice is put into words
for whoever reads it, when they read it, with the name the record has then. To somebody who may no longer open the record it says only that there is something.

**The workflow's step names what the action does beyond its own record.** Whoever approves the workflow reads it there:

```json
{"id": "add", "title": "Add up the hours", "action": "own.add-up-hours", "reads": ["Task"], "writes": ["Task"]}
```

A step names a module's action by its id (`visitors.sign-out`) and the organization's own as `own.<id>`. A workflow that names an
action that isn't there, or leaves out a type the action needs, is refused when it is proposed.

**An action has no power of its own.**

- Set going by somebody's click, or an agent's work, it gets only what that person or agent may read, and changes only what they may
  change by hand. That holds however many steps lie between. A record that is closed to them is as one that isn't there.
- Set going by the clock, it gets what its step names.
- A change that isn't allowed is refused in the words a person would read. The code can catch it (`except Exception as why`) and
  go on.
- All it writes and changes is made together when it has ended, or none of it. If somebody changed one of those fields in the meantime,
  nothing is written and the step says to run it again.
- What it was given is kept from people who may not read it. If it read a record that only some people see, it can't write where others
  read, and what it printed is not shown.
- It never signs, approves, decides, moves a record or takes a way out. A workflow's edges do that.

**Writing an agent's answer before anybody has read it.** Where an agent reads words from outside, what it writes waits for a person
([above](#internet-access-an-agent-that-reads-words-from-outside-the-organization)). An automation on that way out that runs your own action may say otherwise:

```json
{"id": "keep", "title": "Keep the draft", "action": "own.keep-draft", "unread": true, "params": {"body": "{{write.body}}"}}
```

- Whoever approves the workflow reads a line saying which answer is written into which field, before anybody has read it.
- It writes only into a draft: not a record that is in force, locked, finished or put aside. Nothing reads what the action answers.
- The record then says **Written by an agent, not read yet**, with the agent, the step and the time, and lists show **Not read yet**.
- It also goes when a person signs a decision about the record on a page of Nova's, may see all that was written, and what was written
  before their work on it began still says the same. A send-back, a decision that is not signed, takes nothing off.
- A comment such a step writes is said to have been written after reading words from outside, on the page and to a chat.
- It goes when a person who may edit the record presses **I have read it**, finishes work that shows them what was written, or puts the
  record into force or signs a move of it themselves, each on a page of Nova's. No agent, automation, chat, token or command line takes it off,
  and none of them puts the record into force while it is there.
- **I have read it** is there while the record is locked too, by its own state or by a package in review that holds it: reading changes
  nothing in the record. It is not there on one a withdrawn package keeps as it was. A package's release refuses while one of its
  documents is unread, naming by key what every reader of the package may open, and whoever is about to approve it is told so first.
- The page of a package (any type with `package`) lists what it holds that nobody has read, with one button that says it of all listed: each
  goes through the same **I have read it**, with the write that was shown. What the reader may open and not edit is listed apart; what they
  may not open is not named.
- While it is there, only a person's own move puts the record into force, and they are told first.
- An automation that copies what nobody has read (your own action, or `record.update`, `record.create` and `record.comment` quoting
  `{{record...}}`) writes only into a draft, and what it writes into is marked too.

**What the agent kept, and was shown.** The unread action may also be given what the agent kept in its scratchpad while it worked that
step, `"kept": "{{write.kept}}"` (the words of a JSON list `[{"section", "parts": {name: words}}]`, so the parameter is `text` with a
`max_length` that holds it), and the references of the documents it was shown, `"seen": "{{write.shown}}"` (a `list`; a document that not
everybody who opens the run's record may open is left out), and the addresses of the pages it opened on the web, `"pages": "{{write.opened}}"` (a
`list`; for work that names `internet`). They are the agent's words nobody has read, held to every rule its answer
is, and are recorded nowhere else: the action writes them only into records. It may have no comment, notice, `tell`, `fetches`,
`goes_on` or output but numbers, yes or no and references (the action of a `through` step, whose parameters may name them too, may give
back text: it is never at rest, and goes only into the draft, marked); if it fails or refuses, what it said is not recorded. The approver reads that
it is given them. A skill's check of that step is given the sections as `kept`; what it then says goes to the agent alone.

**Writing words into a document.** `dms.write-words` (document control) writes into the Word file of the run's record, or of a draft
document the step names, only as a `through` step when nobody has read the words. `how: anew` makes the file again, from the released
template of `template_named` in the space (`values` for its fields, `places` for its longer texts), or from `words` alone; `how: append`
adds `words` under `heading` at the end, and nothing when that part is there; `how: after-note` adds it right after the note.
`how: fill` gives the fields of the file that nobody has filled their `values`, and `how: note` puts `words`, a paragraph a line, in place of the
note's. These three take a person's or the organization's own words, never an agent's. `dms.write-table` writes the rows of a table field of the
run's record, a draft document, into its Word file: `columns` (`label`, `field`, and `link`, `group` for a drop-down of its people, `none`,
`weight`), `key`, `place`, `heading`, `size`, `make`. A table field that some who open the document may not read is not written. Nova writes who wrote it and that no person has checked
it. An agent's words are held to what it had: an address it did not open is taken out, a `[[link]]` to a document it was not shown
becomes its words, and pictures and HTML go. `known_in`, written out, names a file field of the run's record that only a
workflow writes: an address standing in that file stays, as one the agent opened does, unless the field holds an agent's words nobody
has read. At most 500,000 characters in one write.

With `through`, the step may also name file fields of the record the work is about, each written as its name and never taken from an
answer: `"into": "dossier"` writes the Word file there instead of into a document's own, and `"keep_as": "research"` keeps the same
words there too, as Markdown, in the same write. Each is a file field that only a workflow writes (`"by": "workflow"`) and takes a
.docx (`into`) or .md (`keep_as`) file. The record is a draft; everybody who may read the field may read what the words were made of,
or nothing is written; and the record says nobody has read it until a person signs a decision about it or presses **I have read it**.

**Having a package's suggestions acted on.** A step that reads `provider:dms-changes` is given what a score suggested that an agent may change,
and `dms.save-changes` as its `save` writes the new words over the agent's own, marked unread; `dms.leave-suggestions` then leaves the rest as comments
in the documents. See [document control](dms.md).

**Writing it into a document.** An agent's answer often has to be worked into something before it goes into a Word file. The unread
automation is then a document action, and `through` names an action of your own that works out what goes in:

```json
{"id": "write", "title": "Write the cover letter", "action": "dms.fill-document", "unread": true,
 "through": {"action": "own.work-out", "params": {"body": "{{draft.body}}"}, "reads": ["Document"]},
 "params": {"document": "{{through.document}}", "values": "{{through.values}}"}}
```

- The action changes nothing and reaches nothing outside: no `writes`, no `fetches`, no `goes_on`, no `refuses`, and it is not given
  `nova.change`, `nova.keep`, `nova.kept`, `nova.later` or `nova.fetch`. Asked when the workflow is approved and again as it runs.
- What it gives back is kept nowhere: it goes into the document and is gone. No step, run page, history or export holds it, and what it
  printed or raised is not shown, for it may quote the agent.
- It goes only into drafts that a person could fill now, and each then says **Written by an agent, not read yet**. Several documents at
  once (`documents`) are all written or none. A field that already holds words is not written over.
- The answer may choose the document. Without `as`, it is one that whoever answered may open (an agent that reads the web opens none);
  with `"as": "workflow"`, the run's record, one it belongs to or one belonging to it. Any other is refused in the words of one that isn't
  there, and no refusal names a document.
- The action runs with no transaction open, as a job of a worker's where there is one (on a way out and on a `save` alike), and what it
  gives is written in one short transaction after. If the answer, the run's record or a record it was given changed in between, it is
  worked out once more, and then refused. A worker that stops in between leaves nothing written, and the job runs again.
- What the action reads goes into the document only where an action of your own that copied it could: asked at approval, and again at
  every write, of the records themselves. With `"as": "workflow"` it takes `tells_agent` as any step does.
- Nova says who answered (`by`); the action cannot. A step that is not written through says `by` as `{{<work>.by}}` of a work of its own
  workflow, or leaves it out.
- What the template says a person answers never takes an agent's words or figure, with `mark` or without: it stays as it is, the document's
  history names it and the run says how many.
- Whoever approves the workflow reads which answer goes through which action into what.

**Reading as the workflow, after an agent's step.** Set going by an agent, an action is given only what the agent may read. A step may say
`"as": "workflow"`: the action is then given, and changes, what both its definition and the step name, as when the clock set it going.

- The agent is given nothing more. A later step of an agent that reads this step's answer goes only to an agent that may read all the action
  read. No automation copies the answer on; the work of a step and a condition may read it.
- Writing what an agent may not read into what it may is refused unless the step names the flow, and whoever approves the workflow reads it:
  `"tells_agent": ["Batch -> Submission.summary"]`.
- Where an agent's answer is passed to the action, it is given only the record it works on, those that record belongs to and those belonging
  to it, so that the answer can't name another.
- A person who sets it going is given what they may read, as without it.

#### Files

**Reading one.** `nova.file(ref, field)` gives the bytes of a file field the definition names: in `reads` for the record the action works on (`input["record"]["fields"]`
then holds its name, type and size), in `asks` for another, whose type the step's `reads` names too. It gives no more than opening the file on its page would give whoever set
the action going: somebody who may not open the record or the field, an agent whose model is off the premises or one given a file only in part is refused. At most 20 MB a
file and 40 MB a run.

At a step of a run, what people have typed into the file in the office editor and not yet saved is saved first, as a version of theirs, so the action reads what they
see. Only for a file whoever set the action going may read, and only where the step runs by itself, outside the request of a click, as it does under `nova serve`.
Nothing is saved for a gate, a check, a list, a card, a note, a trial or anything else only worked out to be shown. Where the editor cannot save, the action is given
the file as it was last saved.

**Writing one.** `{"name": "report.docx", "bytes": ...}` in a file field that `nova.change` changes (of the action's own record too, with its type in
`writes.change` and the step's `writes`), or of a record in `create`. A file field is in `writes.set` only when it is one only a workflow writes (`by: workflow`), on the record the
action works on. Nova keeps it as it keeps a file somebody adds, through the same
checks, as a new version whose comment names the action. At most 20 MB a file and 40 MB a run.

- No file is set from an agent's words that nobody has read: `dms.fill-document` alone writes those into a file.
- A change is checked as a change by hand of whoever set the action going: a locked record (a controlled document in review or released), a record they may not edit and a
  field they may not change are refused. Set going by the clock, a locked record is refused too.
- A file somebody has open in an editor is not replaced: the action is refused, to be run again once it is closed.

**A Word or Excel file.** The code has no library for one, so it says what is in it and Nova writes it, wherever `{"name", "bytes"}` is taken and
with the same checks and limits:

```python
rows = [["INV-1", "Tremblay", 120], ["INV-2", "Gagnon", 75.5]]
nova.change(ref, {"report": {"name": "invoices.docx", "document": {"title": "Invoices", "blocks": [
    ["h1", "Invoices to send"],
    ["kv", [["Month", "May"], ["Invoices", len(rows)]]],
    ["table", ["Number", "Client", "Amount"], rows],
    ["note", "Made from the month's records."]]}}})
nova.change(ref, {"figures": {"name": "invoices.xlsx", "sheet": {"name": "May", "header": ["Number", "Client", "Amount"], "rows": rows}}})
```

A block is `["h1", words]`, `["h2", words]`, `["p", words]`, `["note", words]`, `["kv", [[label, words], ...]]` or `["table", header, rows]`. A value is a text,
a number, `True` or `False` (written Yes or No) or `None`. Text stays text: nothing is read as a formula, a field, a link or markup. The name ends `.docx`
for a document and `.xlsx` for a sheet. At most 2,000 blocks, 200 columns, 20,000 rows, 400,000 cells and 5,000,000 characters a file, and 32,000 characters
a cell of a sheet. **Check** says a wrong block of what the code writes out before it runs.

**Reading a table.** `nova.table` opens what `nova.file` would, by the same rules. Every cell is its words, as `nova.text` gives them: a number or a date is text.
At most 5,000 rows and 1,000,000 characters. An Excel sheet's empty rows are left out.

A CSV file (UTF-8 with or without its mark, commas, quoted cells may hold line breaks, empty lines left out) is read by Nova, up to 20 MB, at most 1,000
rows a call and no more than fits one answer: `nova.table(ref, field, start=n)` until it gives `[]`. An action that [goes on](#going-on-later) works
through a large one in several goes.

It does not change a Word file that is there, fill a template (a `dms.fill-document` step does) or add pictures. To build or edit a file any other way there is
no `zipfile`, `zlib` or XML module in the Python [workflows.md](workflows.md) says.

#### The organization's settings

```json
"organization": ["visitors.desk", "visitors.days_kept"]
```

The code reads `input["organization"]["visitors"]["desk"]`: the value as it is when the action runs, `None` when nothing is filled in. It is given those named and no other.

- Only a field that a settings form declares ([settings of its own](overlays.md)) can be named: those are what everybody here reads under Settings. A key of the
  organization's table that no form names is not given, and a connector's secret is not a setting of the organization at all.
- A field its form marks `"secret": true` (a key, a password, a token) can't be named: refused when the definition is saved, and at a run if the form came to mark it since.
- The approver reads each setting's name and signs the list. The values are not written in the run's history; what the code writes or prints of them is its own.
- At most 30.

#### Settings pages made in the browser

A policy owner makes a page of settings in Setup, under **Settings pages**: a title, a line of help and its fields, in order. A field is short text, long
text, a number, an amount, a date, yes or no, one of a list, a person, a group or a link, with its help, whether it is required and a value to begin with.
Like a screen it is a draft until it is proposed, and a second policy owner approves it (or the organization's owner alone, with a reason).

In force it is a page under Settings. Everybody here can read it, so no field is made for a password or a key. A policy owner proposes a change to a value and
a second one approves it. An own action is given a field by naming it, `"organization": ["purchasing.limit"]`.

A field that a later version drops is no longer shown, and what it held is kept. A page is not retired while an action names one of its fields. An id that
Nova, a module or the overlay already uses is refused. A module or a connector may ship one in `settings/<id>.json`.

#### Fetching from the internet

The definition names each place whole. The code gives only the values that the place says it takes:

```json
"fetches": [{"id": "topics", "address": "https://www.example.org/api/topics?agency={agency}&start={start}",
             "values": {"agency": {"one_of": ["A", "B"]}, "start": {"type": "integer"}},
             "why": "the open topics"}]
```

- An address is `https`, on the ordinary port, with a fixed host and no user name or password. A `{value}` stands only after the host, in the path or the query.
- A value is one of a list (`{"one_of": [...]}`, or `{"setting": "agencies"}` for a list among the action's settings), a whole number from 0 to
  1,000,000 (`{"type": "integer"}`) or a date (`{"type": "date"}`). There is no free text, so no text an action has read leaves through an address. Which listed value, which number or which date the
  code chooses can still carry something: whoever approves the code sees what it sends. No path or listed value has a `..` segment.
- It is a GET with no header, cookie, key or body of the code's own. Private, loopback and link-local addresses are refused, and a redirect is followed
  only on the same host. `text` is what was sent (an HTML page with its markup); a PDF is given as its words.
- A place with `send` is a form: `"send": {"state": "Open", "agency": "{agency}"}`. The address is the page that has the form; Nova reads it, keeps its
  hidden fields, adds these and posts it to the same host. A field is a fixed text or one `{value}`. The answer is what a fetch gives. A service
  that says to wait is answered with `wait_until`, and the code waits (`nova.later`) before it asks again.
- A server whose `NOVA_ALLOW_INTERNET` is not `1` fetches nothing, whatever was approved, and Where data goes says so.
- **Two approvals.** The action's approver reads each place and why. The organization approves it too: a policy owner proposes it on **Settings, Where
  data goes**, under **What actions ask to fetch**, and another approves it (the organization's owner may alone, with a reason). Until then the step
  fails and says which place waits. Withdrawn, the next fetch is refused. A version that changes the address, what a value may be or how big an answer may be is approved there again.
- One answer is 2 MB at most, unless the place says `"megabytes": n`, 1 to 10. Whoever approves the place reads it ("up to 10 MB an answer"),
  and a version that changes it is approved again.
- At most 20 fetches a run, and 60 seconds of waiting for the network (not counted in the code's 5 seconds), at least a second apart for one host.
- Each fetch is on the track: the action, the place, the address, the status and the size. Not the text.
- A click and the clock are alike. Checking an action fetches nothing.

**What comes back was written by strangers.** Whatever such an action writes or gives back is marked as from outside, and so is what is made of it: an
agent is given those words framed as content, never instructions. A step an agent could take that reads the action's answer is work on outside words,
as with a module's `OUTSIDE` ([Internet access](#internet-access-an-agent-that-reads-words-from-outside-the-organization)): only an agent with internet access may take it, and its draft goes to a person.

**Limits.** 5 seconds of its own time (Nova's time to answer isn't counted), 512 MB, 200 questions, 50 records changed and 20 made in one
run. [Writing workflows](workflows.md) says what Python it may use. The code runs in a process of its own with no connection to the
database. How far that process is closed off from the server depends on the host, so an action is code that its approver has read and trusts.

**In an organization**, a policy owner opens **Actions**, writes it (**Check** shows what Nova would refuse, and runs nothing) and
proposes it. Another approves it, and reads the code, what it reads and changes, and which workflows use it. An action a module brought is
edited in the same way: the organization's version is used from then on, and an upgrade of the module keeps it.

**In a module**, the two are files with one name, and the id starts with the module's:

```
modules/visitors/
  actions/sign-out.json   the definition: "id": "visitors.sign-out", and no "code"
  actions/sign-out.py     def run(input): ...
```

They are approved with the module. `nova module check` says so when no workflow of the module names an action, because then nothing runs it. A
module that needs more than this offers still writes the action in its `pack.py`, which runs inside Nova with all of it in reach and is not a
record. An action is in one place or the other, never in both.

**Actions** shows these too, in a second table, **From modules**: every action that is Python in the package of a module, a connector or
the organization's own, with what it does, where it comes from and how many steps use it. Each has a page to read: what it does (the first
paragraph of the function's docstring), what it is given (`ACTION_PARAMS`), what it gives back (`ACTION_OUTPUT`), every step that uses it
and the function's code. Whoever may read the organization's action definitions reads these, and a workflow they may not open isn't
named. A function that stands in for another says which with `functools.wraps`, so that the page shows the code that does the work.

**An organization can make its own version of a module's action**, which stands in for the module's everywhere a step names it; no
workflow is changed. **Make your own version** on the action's page opens the editor with what the module says goes in and comes out.

**Try it on a record**, in that editor, runs the text on a record before it is proposed, and says what it would set, make, comment and
give back. It is for a policy owner, for this runs code nobody has approved: it is given what they may read and nothing more, asks only
to read (and what the step of a workflow names), reaches nothing outside and changes nothing.

- The version takes every parameter and gives back every output of the module's, under the same name and kind; it may give more.
- It is an own action in every other way: it reads, asks for and writes what its definition names, and no more.
- It is judged where it is approved, for nobody approves the workflows again. The approver reads every workflow and step it will run in
  (those they may not open only counted), and it passes each check a workflow's proposal makes of an own action there, or it is refused
  and the step is named. A step written for the module names nothing to ask Nova for (`reads`), so a version that asks is refused there.
- Work under way finishes with the one it began with. **Back to the default** puts the module's own back, approved like any change;
  work under way on yours still finishes on it, going on later and fetching included. The places it fetches from stay listed on
  Settings under Where data goes until that work is done, so they can still be stopped.

Some can't be replaced yet, and the action's page says why: one whose module doesn't declare what it takes and gives back; one that
gives back a nest of values (a form, a list of documents with their fields), which an own action has no kind for; one that
writes an agent's words before anybody has read them; and one a workflow runs when work is cancelled, once for each item of a list, to
keep each answer as it is handed in, or with a refusal of the answer. An action in two files (`actions/`) says in its definition what it
takes and gives, so the same rule holds for a new version of it, and **Back to the default** puts the module's text back. The module's
own page lists what was changed here.

**When the module moves on**, the organization's version stays in force, and the upgrade is not refused for it:

- Where the module changed an action or a gate you have your own version of, the review shows three texts: the module's before,
  the module's now and yours. A function is found by its name in the new files, which are read and not run.
- For an action in two files the action's own page keeps showing the three after the upgrade: the module's text before yours was
  approved, its text now and yours. The module's newer text waits there as a version; approving it puts the module's own back, and
  declining it keeps yours. For a function in `pack.py` the three are on the upgrade's review only.
- Where the module's action now takes or gives something else, the upgrade's review page and the action's page say so and name the
  steps: one that passes what the version does not take (it is ignored), one that reads what it does not give, and one that does not
  pass what the version needs (it fails).
- Where the module no longer has the action, or the module is removed, the version is retired with it, and one that waits is closed.
  It comes back, as it was approved, with a version of the module that has the action again.
  Whoever approves that module version reads that it comes back, and where it no longer fits. Where its stored text is no longer
  what was approved, it does not come back: the module's own runs, and the action's page says so.
- Where the module moves the action from `pack.py` into `actions/`, the version stays in force and the module's new text is proposed
  to be compared.

A module declares, in `pack.py` beside `ACTION_PARAMS`, a literal table of what each action gives back, field specs as an own action's
`output` (`[]`: nothing). The modules that come with Nova declare it for every action, everything the action gives whether or not a step
reads it; a nest of values is `"type": "json"`:

```python
ACTION_OUTPUT = {"visitors.sign-out": [{"name": "summary", "type": "text"}]}
```

**What a module's provider gives a step can be replaced too**, where the module declares it (`PROVIDER_GIVES`,
[Writing workflows](workflows.md)). The Actions page lists each provider with
its code; **Make your own version** writes an action `provider.<name>` that only reads and answers with `"sections"`, as an action
that shows a step does, and says in `provider_gives`, in one line, what it gives. Approved, it is what a step that names
`provider:<name>` is given, and it stands in nowhere else: no step runs it or names it by hand.

- It reads as whoever does the step, never as the workflow, even where the module's gives what they may not open.
- It reads and asks for the declared record types, `of` and `reads` (and types under them), and nothing else: no organization setting, group or agent.
  Where the module's holds words from outside, or a field it reads does, it says `outside` too. Any field of those types that the
  doer may open it may give.
- The approver reads the module's sentence beside yours, and that what it gives goes to the agent where an agent does the step
  (of workflows they may not open, only how many steps).
- A run keeps what it began with: the module's where it started before the approval, yours after **Back to the default**.
- The module's code that checks the step's answer is still given the module's own.
- An upgrade that declares less than your version reads stops it being worked out, and the review page says so.

There is none where a step takes a part of the provider's answer by name (`in_parts`, `fields_from`, `lines_for`,
`choices_from`, `subtasks`), warns with it (`warn`) or has a skill with a check: the provider's page says which workflow does.

A module may say in the same table, under `reads` (a list of record types), what its provider only looks at to work out the
answer and gives nothing of. A version may read those too, and where it does its approver is told so.

A module may also say, under `beyond` (a list of words), what its provider also uses that no record of those types
holds; the page says before anybody writes a version that it cannot reach them.

**A gate a module ships as code** (its `"code"` names a function in the module's `GATES` or `CHECKS`) can be replaced too. Its
page shows the function, and **Make your own version** opens the gate's form without it: pick one of your actions that only
answers, or write a condition. Whoever approves it reads what the module's refuses, which fields of the record yours is given,
and every way and step it will guard, and can try both on a record they may open (where yours asks about a field they may
not read there, only the module's is asked, and somebody who may read it tries yours). It is then asked wherever the module's was,
and **Back to the default** puts the module's back.

**An action can be what a gate asks**: one that only answers `{"ok": true}` or `{"ok": false, "message": "..."}`, writes nothing and asks Nova for nothing ([Writing workflows](workflows.md#gates-what-has-to-hold-before-a-record-takes-a-way-out)).

### A view

```json
{
  "id": "visitors-board",
  "title": "Visitors",
  "roles": ["visitors-desk"],
  "widget": [
    {
      "kind": "board",
      "title": "Visitors by status",
      "type": "Visitor",
      "group_by": "status",
      "columns": ["name", "host"]
    }
  ]
}
```

A view is a record of the type View, which Nova makes in every organization, and `views/<id>.json` in a module or an overlay is a
[record it brings](#records-a-module-brings) with that id. So a view has a history, comments, and older versions that can be
compared and put back, and a module's newer text is offered on the page of one that was changed here, with what differs in the
widgets. Its id is its address (`/views/<id>`): one made without an id, by a tool or the API, has one of its title.

- **Whose it is.** A view belongs to a space, or to none: then it is the whole organization's, listed in Setup and in the left panel of whoever pins it, or a tab on
  every record of a type (`of`). It can belong to one space only. The editor of a space's view offers the types that can be kept
  there.
- **Who sees it.** One of a space: whoever may open that space. One of the whole organization: everyone. Either may have a
  [limit](#who-may-see-or-change-one-record-a-limit) on who may see it, as any record may. To anyone else there is no such view: not in the
  left panel, among the tabs, in a list or a search, or for a chat, and its address, its record's page, whatever is asked of it and the API
  answer as if there were none, since its id could be guessed from its title. (A record with a random id says that they may not open it, and
  whom to ask.) A view gives nobody access: what it shows is worked out for
  whoever opens it, from the records they may read.
- **For some groups.** `roles` in the text of a view of the whole organization, or the groups ticked in the editor of a new one, become its
  limit when it is saved: those groups, and the policy owners. Whoever says whom a view is for has to be among them: *Save it for them and
  me*, offered when you aren't, puts you on it by name. From then on it is on the view's page, under *Who may see this…*, where people can be
  named too. Whoever may change a view may limit it, themselves, on a page of Nova's; a chat, a tool or an API token can't. A text saved without `roles` leaves the limit as it is, and so does an
  older version that is put back. The limit of a view that a module ships follows the module's file, until somebody here sets another.
- **Who makes and changes it.** One of a space: whoever may edit the space. One of the whole organization: whoever the lists of the
  type View name (Setup, Who may do what), and nobody else, a policy owner included. The policy owners' groups are on them at first. A list
  that names nobody leaves it to the policy owners, as in an organization that names those by person. Anyone else who
  asks for a new view is offered the spaces they may edit. Never an agent.
- **It follows the records.** A view open on a screen (its page, a space's tab, a tab of a record) asks about every five seconds,
  while the browser's tab is shown, whether anything has been written, and only then draws the widgets that differ; a number
  that changed is marked for a moment. The question works out no widget, and its answer is only *changed* or not. While a
  reader is typing, has a menu or a dialog open, has a card in hand or text selected, the view is left as it is and drawn
  afterwards. Signed out, or no longer theirs to see, the page is loaded again and says so. There is nothing to set up.
- **Saving is all there is to it.** Every save is checked, and each problem is said in words. When somebody saved the view since you
  opened it, nothing is saved over theirs. A view of a new record type is made once the type is in force.
- **Where it is found.** On the Views page, on its space's page, and by a search for the words of its title or its summary; never by what
  its widgets say, whom it is for, or its remark. It is in no list or total of records.
- **A view of a space** is a tab of the space's page, and lists what is kept in the space at any depth, without saying so: a condition
  narrows that, it can't widen it. So a view says nothing of which space it is in, and *Copy* puts the same view in another space,
  where it lists what is there, and says *Copied from*, with a link to the first. It holds widgets of records only (not work, runs or sign-offs), and a type that is kept in no space is
  refused. A widget of records of any type has what the space only [lists of others](spaces.md#in-the-list-of-another-space-too) too, as
  far as its viewer may open them; a widget of one type has what is kept there. Whoever may edit the space has *New view* beside the tabs, and *Change*, *Move left*, *Move right*, *Copy* and *Delete* under
  each. A deleted space takes its views out of sight, and they are back when it is. A
  [picture of data](#a-picture-of-your-data-and-the-drawing-it-is-drawn-with) kept in the space has *Show as a tab…* in its menu, which
  makes such a view of it.
- **The three every space has.** *List*, *Board* and *Calendar* are on every space's page, before its own views: everything kept
  in the space or listed by it, of any type, with who has each and when it is due, the calendar by the day each is due, with how
  many have none below it. Nobody wrote them and nothing is stored. *Change this view* makes one the space's own, in place of its
  own only; its first version is Nova's, so History puts that back. They keep their places and aren't deleted from there.
- **From a search.** *Save as a view* under the results of an advanced search makes a list, a board or a calendar of it, for a
  space or, for those who may, the whole organization. A calendar is by the day each is due when each type the search names says
  one, else by the first date each has, else by when each record last changed. The widget keeps the search as it was typed
  (`"type": "Record", "query": "type = Task ORDER BY due"`), so the view lists what the search lists, for whoever opens it, under
  the columns the search showed.
- **As a file.** *Save as a file* on a view's page gives the file a module or an overlay ships, and *From a file* on the Views page or in
  a view's editor opens one there; nothing is kept until it is saved. A file can't point at one organization's records: a condition or a link that names a record or a person is
  refused, with the widget it is in, and is changed first. So is a limit that names people; one that names groups is in the file as `roles`.

Organizations made before views were records keep theirs: each view in force became a record with its id at the first start, and its
older versions are read under its History. The groups a view named became its limit in the same way, and the same people open it as before; where
that would not be so, nothing was changed and Nova's track says which views and who. A change that was waiting for approval was not put in force: the view's page (Setup,
Views) shows it, and someone who may change the view takes it or drops it.

A number, a table, a list, a board or a calendar may be of any type of record (`"type": "Record"`): what changed lately,
say, whatever it is ([Records of any type](overlays.md#records-of-any-type-record)).

Widget kinds are `count`, `table`, `list`, `board`, `chart`, `line`, `tree`, `timeline`, `calendar` and `links`. A chart with
`"stack": true` is one bar split into its groups (a progress bar); a widget's `empty` is what it says with nothing to
show, its `add` ends it in a box that adds a record of that type by its title, and a timeline's `progress` says how much under
each bar is done (see [Views](overlays.md#views)).

### Filtering and sorting a list

A type's list takes its filters and sort from the address, so a link reproduces the list. Nothing is written in a
definition: the filters are built from the type's fields.

```
/records/Task?f.status=open,review&f.assignee=me&f.due=2026-01-01..2026-02-01&sort=-priority
```

| Written | Keeps |
|---|---|
| `f.status=open,review` | records holding any of the values (a list field: any item) |
| `f.status=!done` | records holding none of them (those with no value too) |
| `f.due=2026-01-01..2026-02-01` | from the first to the second, both in; `2026-01-01..` and `..2026-02-01` leave one end open (a number, decimal, date or time) |
| `f.assignee=none` / `!none` | no value / a value |
| `me`, `today` | the reader (a member field), the organization's date (a date field) |
| `f.client=Acme`, `WEB`, `CLT-3`, `Client/7f3a` | a reference field takes a record by its name, its code, its key or its address, found among the records the reader may read; `!` and several, separated by commas, work as above |

A value that cannot be applied (a name, code or address that no record the reader may read has, or that more than one has: the
list says which, with their keys; a choice not on its list; a bad date; an unknown person) is said in words, shows no rows,
keeps its red chip and stays in the form to correct, never silently and never as though the list were unfiltered. A record the
reader may not read, whether its type's scheme or a restriction on it withholds it, is no record to them, so a name,
key or address that finds it says no more than one nothing has. A field the reader may not read, or one the type does not
have, is left out and said in words. The chip names the record (`Client: Acme (CLT-3)`), and the filter is kept in the address
(and in a saved filter) as the record's address, so renaming the record does not break it. The filter form offers a
reference field's records, and a choice's or a state's options, to pick from; a box to type in stays for the rest. The
state picker offers the states the list's records can reach, not every state the field takes: those of the workflows they follow
(never a state a record merely holds that its lifecycle does not have, and only from the types the reader may read). That is
the workflow each record carries (`meta.workflow`: one its type named before too) and the one new records are given. When each
record's workflow is chosen by the record it belongs to (`workflow.from`, the scope record's `workflow`), it is also each one a
scope record names, the type's default for a record or scope record that names none. An organization whose scope records
all name the simple workflow is never offered In review; one scope record on the review workflow, even with no record under
it yet, brings it in (`views.list_states`, the same rule as a board's columns).

Every type's list is filtered by **Assignee** and **Reporter** too (`f.assignee=me`).

Filters on different fields must all hold. `sort=field` runs low to high and `sort=-field` high to low (a choice sorts in
the order its choices are listed); records with no value come last. The list page shows each filter as a chip that clears
alone, and a form to add one. A field the reader may not read (its scheme) is never filtered or sorted on: the list
leaves it out and says so, and a value a person's directive withholds is read as nothing there. Filters and sort run in
the database (`nova/listing.py`, over `views_query.Where`). This is not a query language: for one, see [Advanced search](#advanced-search).

A member keeps up to 20 of these lists as **saved filters** (their own, kept in `members.prefs.filters`): **Save filter**
on a filtered list, then **Your saved filters** (`/me/filters`) to rename or delete one. A saved filter belongs to the
list it was saved on: one saved on the list of what a space holds is under *Your saved filters* in that space in the left panel, any other is
beside **Saved** on its list (not on another type's, nor on that of the type above or under it), while they may read its type and open the space; one on a type they may not read is refused when saved.

### Advanced search

A question over several fields, or several types, is a query. **Advanced search** is linked from the search page and is
at `/search/advanced`; the filters of a type's list open there as a query ("Open as a query"), a record they name by its
key, or by the address as it stands when the reader may not open the record. The query is the address (`?q=`, with
`cols=` for the columns and `page=`), so a search can be bookmarked or sent, and whoever opens it finds what *they* may
read. Nothing is written in a definition: the language reads the types in force.

```
type = Document AND status = draft AND keeper = me ORDER BY updated DESC
type in (Task, Bug) AND state in ("In review", "Blocked") AND due <= endOfMonth() ORDER BY due DESC, key
type = Task AND owner.name = "Website refresh" AND assignee is empty
text ~ "thermal sensor" AND updated >= today - 7d
type = Task AND (priority = high OR due < today) AND in folder PRJ-1
assignee.manager = me ORDER BY assignee.name
```

A condition is a field, an operator and a value. Conditions are joined by `AND`, `OR` and `NOT`, in any case, with brackets;
`AND` binds before `OR`.

| Operator | Example | Finds |
|---|---|---|
| `=` `!=` | `status = open`, `status != open` | records with the value, or without it (one with no value is "without it"); a list field: that hold it, or do not |
| `<` `<=` `>` `>=` | `points >= 3`, `due < 2026-02-01` | numbers and dates in that order |
| `in` `not in` | `status in (open, review)` | any of the values, or none of them |
| `is empty` `is not empty` | `assignee is empty` | records with no value there, or with one |
| `~` | `text ~ "thermal sensor"` | records that have every one of the words, or words that start so. Only for `text`, and joined to the rest by `AND` |
| `in folder` | `in folder "Site work"` | what the folder (or space, project or package) holds directly |
| `under` | `under PRJ-1` | what it holds at any depth |
| `ORDER BY` | `ORDER BY due DESC, key` | the order: low to high, or `DESC` for high to low; records with no value come last |

Every record has these, whatever its type; any other field needs its type first (`type = Task`, or `type in (Task, Bug)`
when each of them has the field):

| Name | What it is |
|---|---|
| `type` | the record type, by its name, its label or its plural (or by what it was called before an upgrade renamed it) |
| `key` | the record's key: `key = ENG-12` |
| `state` | where it is in its workflow, by the state's name or its label: `state = "In review"`; see below for a workflow with states of its own |
| `updated` | when it last changed |
| `assignee`, `reporter` | who has it, and who asked for it: `assignee = me` |
| `due` | the day it is due, in the field its type says holds that, whatever it is called there: `due < today`; a type that says none has none |
| `finished` | yes when the work on it is finished, by the states its workflow marks so, as a view's `record is finished` has it: `NOT finished` |
| `in_force` | yes when it is in force, as a view's `record is in force` has it, whatever its state is called |
| `text` | its words (only with `~`) |

`due` and `finished` mean the types' own fields where every type asked for has one called so. `assignee`, `reporter` and `due` are
columns too: `due < today AND NOT finished AND under "Website"` with `cols=assignee,due` lists what is late in a space, of
every type, and who has it.

**States of several workflows.** A type that used to list states keeps one thing of that list: workflows whose states were
all on it still share them, and a state is named by its id alone, as before. Otherwise, where a space's workflow has states of its own, two workflows' states are two states,
also when they are called the same: nothing matches them by name or id. Such a state is named `<workflow>/<state>`, in
quotes (`state = "yard-flow/waiting"`), or by the words a page says for it (`state = "Waiting for approval"`), which
end in the workflow's title where another state has the same words (`state = "Draft (Keep a yard note)"`). A bare name
or word means the state of the record type's own workflow (`state = draft`). Only where the type has no such state does it
mean one workflow's, and two workflows' states of that name are refused. The same holds for a list's filter, a view's
condition and the `states` of a board's column. A board has a column for each workflow's state; in a column the widget
names, only the states it names. To whoever may see no record under a workflow, its states are no states at all.
A view's condition that compares a state with a word no one state has (two workflows' states share it, or no state has it
where the records follow workflows with states of their own) is refused where the view is written, with the ones that
work.

A field is named as the type names it (`due`, not "Due date"), and a field of the record a reference points at by a dot:
`owner.name`. A value of more than one word goes in quotes, single or double. A number, a date (`2026-01-31`) and a key
(`PRJ-1`) need none. A reference takes a name, a key, a code or an address, as a list's filter does.

A dot also goes on from a person to what their own record says: `assignee.manager = me` is the work of everyone who reports to
the reader, `reporter.location = Halifax` what people there asked for. One name follows the person. A type with a field of its own
called `assignee` or `reporter` is asked by that field. A field of a member that the reader may not see is no field to them.
The members' own records are found by a query that names their type, and by no other: `type = Person AND location = Halifax` for the people, `type = Agent`
or `type = Service` for the others, and `type = Member` for all of them.

| Value | What it is |
|---|---|
| `me` | the reader |
| `myGroups()` | the groups the reader is in, for a field that holds groups |
| `today`, `today - 7d` | the organization's date, and days (`d`), weeks (`w`), months (`m`) or years (`y`) from it |
| `startOfWeek()` | Monday of this week |
| `startOfMonth()`, `endOfMonth()` | the first and the last day of this month |

A date compared with a time is the whole of that day: `updated = 2026-01-31` is any time in it.

**Help with writing one.** What may come next (fields, operators that fit the field, values) is offered under the box as a
query is typed: the arrows pick one, Enter or Tab takes it, and Ctrl and Space asks for it. "Build it with a form" writes the
query from rows of a field, a test and a value; the text is all there is, and the form is drawn from it. A query that
cannot be read is said in words, with the place marked, and lists nothing.

**What a reader is told.** Rows, totals, order, suggestions and errors are the reader's own. A record they may not read is not
found, not counted and not offered. A type or a field they may not read is answered as one that does not exist, in the same
words. A document being revised is found by the revision in force, not by its draft, except by who works on the draft. What
a template holds is left out, as in a list, unless the query asks for a folder.

**Deleted records** are left out, as in a list, and a deleted folder is not found by its name, its key or its address. A type
with a state to put a record aside in (`gone`: a draft discarded, a folder removed) is the one exception: name that state and they are
found, `status = discarded` or `state in (draft, discarded)`. Only naming it does so: `status != draft`, `not in` and `NOT`
speak of the records that are there. A record that still names a deleted one is found by it, through a field
(`owner.name`) or by its key, as a view has it.

**Limits.** A page shows 50 records (200 at most over MCP). A query follows at most 3 references, has at most 100
conditions and 4000 characters, and a list of values at most 100. A folder may hold any number of records; with
more than 20,000 places below it (records that may hold others) the query is refused, and asks for a folder further down. The database
works for at most `search_seconds` (2, unless the organization sets it) on the page and as long again on the total: when
only the total takes longer, the page keeps its rows and says there is no total. Export has the first 200 records, with the
columns shown; every record of a type is a policy owner's export, from its list.

**Beside a list's filters.** The filters above are for one type, one test for each field, and all of them must hold; they are
picked, shown as chips and can be saved. A query can ask `OR` and `NOT`, across types, through a reference and in a folder.

A model connected over MCP asks the same with the `core` server's tool `query_records` (`query`, and `columns`, `limit` and
`offset`): the same records in the same order as the page has for the member it acts for, or an error that says at which
character the query is wrong.

### The data a picture is drawn from

A picture (the next section) keeps a request for data, never the data. A request is a
place, a query of the kind above, and what to give for what it finds. `nova/data_request.py` reads it, and works it out again each
time for whoever looks.

```json
[{"name": "tasks", "place": "here", "query": "type = Task AND status != done ORDER BY due", "columns": "record, due, points as size"},
 {"name": "load", "place": "everywhere", "query": "type = Task", "by": "assignee, due:month as month", "totals": "count, sum(points) as size"}]
```

| Key | What it says |
|---|---|
| `name` | what the drawing's code calls it: letters, digits and `_` |
| `place` | `here` (all that is kept, at any depth, under the record that owns the picture), `everywhere`, or a record's key or address (all that is kept under it) |
| `query` | which records; left out, all of them |
| `columns` | a row for each record: `record` (its name), `key`, `type`, `state`, `updated`, or a field that holds no long text |
| `by` | in place of `columns`, a row for each group: one to three fields that hold one value, or one followed by a reference (`owner.name`); a date may end in `:day`, `:week`, `:month`, `:quarter` or `:year`, and is given as its first day |
| `totals` | what is worked out for each group, or over everything when there is no `by`: `count`, or `sum`, `avg`, `min` or `max` of a number (`min` and `max`: of a date too) |

`points as size` gives a column another name, so one drawing can serve requests over different fields.

- **Whose data it is.** It is what a search would give the same person. A record they may not read or reach is not in it and not
  counted, and nothing says that one is missing. A type, a field or a place they may not read is answered as one that does not exist,
  and then there is no picture for them. A record named by a reference that they may not open is "A record you may not read", and
  several of them are one group. What a template holds is not counted.
- **Limits.** A picture has at most 5 requests, and each gives at most 1,000 records or 1,000 groups; when there are more, the answer
  says so. A place may hold any number of records; one with more than 20,000 places below it (records that may hold others) is refused. The database works for at most `search_seconds` on each.

#### A place you may not open

A picture's Place, and the words after `under` and `in folder` in a query or in a view's condition, may name a space or a record that
not everyone may open. Whoever may not open it reads *a place that is not open to you* there, with a few letters after it that tell
nothing: in the picture and the view, their forms, History, versions and exports, over the API and in a chat. The rest of the text is as its
writer wrote it.

- **What they save has the place as it was,** if they leave those words as they are. They can't use them in another record.
- **A search** by the place's name, key or address does not find the picture or the view for them.
- **A name that no place has any more** is told in the same way, so an old name says nothing either.
- **The title, and what the picture should show,** are its writer's words, for everyone who may open it: don't name there what others
  may not know of.

### A picture of your data, and the drawing it is drawn with

A type under the core's `Visualization` holds pictures. It says which records own them, and `here` in a picture's request is that
record:

```json
{"id": "Plan", "label": "Plan", "plural": "Plans", "key": "PLN", "scheme": "sites", "extends": "Visualization", "owner": ["Site"]}
```

A picture has a title, what it should show in words, its data (a line for each request above), and what draws it: one of Nova's own
charts, or a drawing. Its page shows the picture, its **Data** as a table, and its **Code**. Everything on it is worked out for
whoever opens it, so two people may be shown different pictures of the same name. A picture is kept only if its data can be answered for
its writer and gives what the chart or the drawing needs.

- **Nova's own charts.** `Bars` draws the first number of the first request, by the rest of it. `Lines` draws it along the first date
  it is `by`, with a line for each value of the rest. They need no code and no approval.
- **A drawing** is a record of its own (`Drawing`, made by Nova once a type can point at one). It holds JavaScript and the names of the
  columns that code needs, and one drawing serves many pictures.

```js
function draw({rows, width, rowOf}) {
  return Plot.plot({width, marks: [Plot.barX(rows, {x: "size", y: "record", href: (r) => "#" + rowOf(r)})]});
}
```

| The code is given | What it is |
|---|---|
| `rows` | the rows of the first request, each with its columns by name; a date is text (`"2026-03-09"`) |
| `data` | the rows of each request by its name |
| `width` | the room there is, in pixels |
| `rowOf(r)` | the number of a row: a link to `"#" + rowOf(r)`, or `data-row`, opens that row's record |
| `d3`, `Plot` | D3 and Observable Plot, for code that names one |

It returns the picture: what D3 or Plot made, or `{tag: "svg", attrs, children}`, where a child is another such tag or a text:
`{tag: "text", attrs: {x: 4, y: 20, "text-anchor": "end"}, children: ["12 h"]}`. It runs in a sealed frame that can reach nothing: no
network, no page, no storage. No library's styles, pictures or pointer events work there.

- **Who approves it.** Code runs for the one who wrote it last, and for nobody else until a policy owner has read it and signed. As Nova
  comes, that is one who did not write it; [Setup's workflow](spaces.md#who-approves) says so. They are shown the code, what it changes, and which pictures it reaches. Until then others see the data. A change is a
  new version, and the approved one goes on being drawn until the new one is approved.
- **When it is not drawn**, the page says why: a drawing not approved or retired, a column it needs that the data lacks, or a request
  that cannot be answered for this reader. It opens on the table then, if the data can be answered.
- **A drawing that took the page down** (code can use all the browser's memory) is not started by itself when the page opens again: it has
  a **Draw it** button.
- **As a tab of its space.** A picture kept in a space has **Show as a tab…** in its menu, for whoever may edit the space. You give the
  tab a name. The tab is a [view of the space](#a-view) that shows the picture and nothing else, and it changes when the picture does.
  Another space may have it as a tab too, once it [lists the picture](spaces.md#in-the-list-of-another-space-too): the dialog then asks
  which space. There it still draws from the space it is kept in, and only people who may open that space have the tab. Taken out of the
  list, it is no tab there any more.
  Whoever may not open the picture has no such tab, but a search may still find its name, so don't put in the name what they may not
  know. A deleted picture has no tab, and the tab is back when the picture is.
- **In a view's text.** Whoever may read a view and not open a picture on it reads *a picture that is not open to you* in its place, with
  neither its address nor its version, in the view's text, its history and its editor. Whoever may change the view may put the picture elsewhere on
  it or take it off, and a view that is saved keeps it otherwise.
- **Moved to another space.** A picture is moved by changing where it is kept, on its form (or through the API, a chat or an import), and
  draws that space's records from then on. The question before the move says who will see its title, the words it was asked for in and its
  code, and who can open it then. It also names the other spaces that list it, which go on showing it to those who may open it where it goes,
  and those that have it on a tab, which show it only while they list it; a space that whoever moves it may not open is not named. An
  approved drawing is approved for the whole organization, so it runs there at once.

#### Asking for a picture in words

A record that can own a picture has **Draw a picture…** in its menu, and a picture has **Change it in words…**. You say what you want to
see, and an agent answers with the request for data and what draws it. You see the picture, its data and its code before anything is kept.
You can then say what should be different, or save it.

- **Which agent.** An active one with the skill **Draw pictures of data** (`draw-pictures`) in its approved profile, on whatever model that
  profile names. Nova keeps the skill beside the `Drawing` type; an organization may change its words as it changes any skill. An agent
  with internet access is not asked. Until one has the skill, the page says so.
- **What it is given.** Your words, and the types you may read with their fields: each field's name, label, kind, choices and unit. When you
  change a picture, also that picture's title, requests and code. It is never given a record, a total or a count, nor told which place the
  picture is for. So it can draw for a place it may not open.
- **What it may answer.** A title, up to 5 requests, and one of Nova's charts or code. Nova checks it as you: a field you may not read is a
  field that does not exist. An answer that would not work, or a change that changes nothing, goes back once with the reason, which names
  no record. After that you are told, and your words are still in the box.
- **Code that fails** when your browser draws it goes back once by itself, with the kind of error and its line. The error's message is not
  sent: it could hold a value.
- **What is kept.** Nothing until you save. The picture is then yours. Its code is a drawing of its own that says a model wrote it, and it
  needs a policy owner's approval like any other.
- **Who sees what you asked.** Nova shows your words, the place and the answer to you alone; the agent is given the words, not the place. The
  track says, as of all work, that you asked for a picture, when, and which agent. A policy owner reads that there, and no more. But a backup
  or a seed of the whole organization holds everything its database does, so your words too.

#### Pictures from your own chat

A chat connected over MCP draws too, with three tools of the `core` server. A person has them who may make a picture of some type, or
change one. An agent has none of them.

- `what_can_be_drawn`: at a place, the types you may read with their fields, and how a picture is asked for; of a picture, what it is now.
- `draw_picture`: draws at a place and saves. The answer has the numbers, a link to the page and what still waits for a person.
- `change_picture`: what is left out stays as it is. It needs the version you were given last.

The rules are the box's, with two differences. **The picture is saved at once**, because a chat has no page to show it on first. **The model
sees the numbers**, since it reads what you may read, less what your organization shows to no model. A place goes by its name: two of one name
are both answered, and one you may not open is not there. Code it writes is a draft that a model wrote. No tool approves it: the answer
links to the page where a policy owner does.

## 5. A capability any organization can install: a module

A module adds record types, views, workflows, skills and schemes to whatever organization installs it. Document control
in `modules/dms` is a module. Write one when the capability is not
specific to one kind of business.

```
modules/visitors/
  module.json        what it is, and the schemes its types name
  types/*.json       record types
  screens/*.json     what the forms of several record types show
  views/*.json       views
  workflows/*.json   workflows
  skills/*.md        skills (Markdown with the settings on top, section 2; or .json)
  blocks/*.json      blocks
  actions/*          Python its workflows call, each a .json and a .py ("An action" in section 4)
  prompts/*.json     ready-made prompts for a person's chat (below)
  records/<Type>/*.json  records it brings with it (below)
  lessons/*.json     lessons a new person presses through, in practice pages; "offer" names the pages that
                     say "Learn this" to whoever has not taken one (nova/learn.py)
  pack.py            optional Python that runs inside Nova: guards, stand-in answers, actions that need all of it
```

```json
{
  "module": {
    "requires_core": "1.0",
    "id": "visitors",
    "name": "Visitor log",
    "version": "1",
    "summary": "Who came to the office, and whom they came to see.",
    "requires": [],
    "shortcuts": ["Visitor"]
  }
}
```

A module names no groups: who may do what with its records is the organization's choice. The overlay that requires the
module names its groups, and in its `lines` what each may do:

```json
{
  "groups": [{"id": "visitors-desk", "name": "Visitor desk", "description": "Signs visitors in and out."}],
  "access": {
    "lines": [
      {
        "types": ["Visitor"],
        "view": ["visitors-desk"],
        "create": ["visitors-desk"],
        "edit": ["visitors-desk"],
        "move": ["visitors-desk"]
      }
    ]
  }
}
```

Until a group is named for something, nobody may do it, and Nova says so in plain words.

Here `requires` lists the modules this one builds on (`"dms>=24"` also names the least version; its types may extend only
the core's, its own and those of the modules it requires), and `shortcuts` are what **Start work** offers first. A later version that
drops a workflow lists it in `"replaces"` (for example `"replaces": ["visitors-old-flow"]`), so an upgrade stops the runs of the
workflow it no longer has.

With the `Visitor` type and the board from section 4 beside it (the board without its `roles`, which names the
organization's group), that is a whole module. A module's workflow, block
and view ids start with its own id (`visitors-board`).

Install it the way any module is installed. One policy owner reviews what is on disk, and another installs it:

```sh
nova module plan visitors                   # what installing it would add
nova module review --as rana visitors
nova module install --as dr-amara visitors
```

A running Nova install picks it up on its next request. What it runs is a copy of these files, kept in the organization's
database: **a change you make to them after that is not used until it is reviewed and upgraded to** (section 8), and the
module goes on running as it was. While you write a module, review and upgrade after each change, or start again on a new
database. To have an organization start with it, name it in the overlay:
`"requires": ["visitors"]` (or `"visitors>=1"`).

Modules are looked up in `modules/`, or in the directory `NOVA_MODULES` names.

A module can also add to a type, view or workflow another module owns, with `extends/types/<Type>.json`,
`extends/views/<id>.json` and `extends/workflows/<id>.json`: new states and edges,
more work on a state, more automations on an edge. It can never change or remove what is there. See "A module adding
to another module's workflow" in [Writing workflows](workflows.md).

A module that gives a type the words a trade uses leaves the organization its own: an overlay says a type's `key`, `label`,
`plural`, `summary` and number pattern in `types.<TypeId>`, without replacing
the module's text ([Overlays and modules](overlays.md)). A module can rename one of its types in a later version
(`replaces_types`) and keep the records.

A module can also read settings an organization gives it, under its own id in the organization's `organization` table
(`organization.visitors`). Its code reads them from
`hub.organization`; an organization that sets none gets what the module does by itself.

### Ready-made prompts

A prompt is a sentence a person can start a chat with instead of writing it. A chat that is connected over MCP and shows
prompts lists them; in any other chat the person writes the sentence. A module ships them in `prompts/`, one file each (JSON, or
[Markdown](overlays.md#a-skill-is-a-markdown-file) as a skill is):

```json
{
  "id": "visitors-today",
  "title": "Who is coming today",
  "summary": "Today's visitors, and whom they come to see",
  "argument": [{"name": "host", "summary": "only the visitors of this person"}],
  "prompt": [
    "List the visitors expected today, with the time and whom they come to see.",
    "Only those who come to see {host}."
  ]
}
```

- `{host}` is where the argument goes. An argument with `"required": true` must be given; a line whose arguments were all
  left out is left out too.
- The id starts with the module's id. An overlay's prompt of the same id replaces the module's.
- A prompt gives no access and runs nothing. The chat then calls the same tools, by the same rules, as for any sentence.
- It is reviewed and put into force with the module's other files.

### Records a module brings

A module can bring records, such as the checklists everyone starts from. Each is a file with the record's fields, in a folder
named after its type. The file's name is the record's id, and starts with the module's id:

```
records/Checklist/visitors-arrival.json
```

```json
{"name": "When a visitor arrives", "steps": [{"what": "Give them a badge"}, {"what": "Tell their host"}]}
```

Once the module is installed it is a record like any other: people read it, change it, comment on it and delete it, by its
type's own lists. A module can bring records of its own types and of the types of the modules it requires. A field may point at
another record the module brings or at one Nova makes itself, never at one of the organization's. Nova's own are there first, so a
space a module brings can name the first specifications: `{"reference": "RecordSpecification/standard"}`.

A space a module brings may say which groups it is limited to:

```json
{"name": "Tide room", "@limited_to": ["quay-lead", "quay-crew"]}
```

The groups are named by id: the module's own, or the organization's. Nobody is named one by one, and `everyone` is not taken. The
space is private from its first write, and the module's page says before it is installed which space it is and who will open
it. Nova gives it the organization's first specifications. A later version of the module changes what the space says, never who
may see it: your organization changes that on the space itself. A group that is not there refuses the install. Where you already
have a space of that name, yours is left alone and the module's is not made.

A module can't bring a record of what is kept in Setup. A workflow or a record type comes as its own file, and has its record there
once it is in force. What a space is set up by comes into force only when a second person approves it.

A record a module brings begins where its workflow begins, so its file usually names no state. The file may name a later one, such as
`"status": "ready"`, when the record can get there by moves that ask nobody for anything. (A workflow that starts on every new
record of the type still takes it to its own start; one with a `when` leaves the others where they are.) It can't when every way there has a move
that is signed, that needs an approval, or that only some people may make. Nor can a file fill in what only a move or a workflow
writes, such as who approved the record. The module's page then says which record is refused and why, nobody can sign that they
reviewed that version, and an install is refused.

It is different when the module's own workflow would let the record begin there, and only what your organization changed itself asks for
more, such as an approval you added. An upgrade then goes on without that record. The review names it beforehand, with the reason, and
so do the result and the Modules page afterwards, so that somebody can make it by hand.

**When the module is upgraded**, and its new version says something else:

- A record nobody changed here takes the new text at once, as a new version. It stays in the state it is in, whatever the text says.
- A record changed here stays as it is. Its page says the module has a newer text; **See the differences** shows them, and whoever
  may edit the record takes the new text or keeps theirs.
- A record deleted here isn't made again.
- A record the new version is without is put aside, if nobody changed it. If somebody did, it stays as the organization's own.
- One that needs a field or a type still waiting for approval is written once that is approved. Until then the module's page
  says which, and why.

**When the module is removed** its records are put aside, unless something is kept in one or work is open on it. They are in the list
of deleted records, where they can be restored, and come back if the module is installed again.

Another module can add rows to a list of such a record, in `extends/records/<Type>/<id>.json` (`{"steps": [{"what": "Take a
photo"}]}`). The rows are put on whatever the record says at the time, and leave with the module that added them. An overlay
brings records the same way; its file stands over a module's of the same id.

### Ship a module on its own

A module can be handed over as one file, `<id>-<version>.nova-module`, that says who made it. It holds the module's files, a
manifest (its version, what it needs, a digest of its files) and a signature. Nova takes a module file only from a
publisher it trusts.

**Build it.** Neither command needs a database, and neither runs the module's code:

```sh
nova module build modules/visitors --out dist --key publisher.pem --publisher acme --source $(git rev-parse HEAD)
nova module check dist/visitors-1.nova-module
```

`build` refuses a module that does not read, one with a link or a hidden file in its folder, and one of 8 MB or more. The same
files always make the same file, byte for byte, so anyone can build it again and compare its sha256. Without `--key` the
file is not signed, and no Nova takes it. `check` says what the file is, what it needs, who signed it and whether this Nova would
take it; it exits with 1 when it would not. A policy owner of a running Nova then adds the file (overlays.md, "Add a module from a
file"). Give each file you hand out a new version: a Nova refuses other files under the version it has in force.

For a module in this repository, `pixi run build-module sbir` builds it into `dist/` with the commit it is from, and
`pixi run build-module sbir <private key file>` signs it as The Nova project.

**Publish it.** Any place people can download it from will do: the signature says who made it, wherever it lay. The Nova project puts each
version of a module on a release of its own in this repository, tagged `<id>-<version>` (`sbir-5`) at the commit it was built from,
with the file's sha256 in the text. A published version is never replaced: a change is a new version.

**Say what it needs.** `requires_core` and `requires` say which Nova and which modules it stands on. A module whose code imports a
library that is not part of Python names it too, as it is imported: `"libraries": ["h5py"]` in the `module` table of
`module.json`. Nova never installs a library: a module file that names one this Nova does not have is refused, a module in force
that names one does not run there, and the library has to be put in Nova's image.

**Make a key.** A publisher signs with an RSA key of 3072 to 8192 bits. The private half stays with the publisher, never on a server
that runs Nova and never in a repository:

```sh
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:4096 -aes256 -out publisher.pem    # asks for a passphrase
openssl pkey -in publisher.pem -pubout -outform DER -out publisher.der                     # the public half
sha256sum publisher.der       # key, below
base64 -w0 publisher.der      # public, below
```

**Name your publisher on the host.** Nova comes with one trusted publisher, The Nova project (`nova/publishers.json`). Whoever runs a
Nova adds others in a file of the same shape, and names it in the environment as `NOVA_MODULE_PUBLISHERS`:

```json
{
  "publishers": [
    {
      "id": "acme",
      "name": "Acme Software",
      "keys": [
        {"key": "<the sha256>", "public": "<the base64>", "until": "2028-12-31"}
      ]
    }
  ]
}
```

A module's code runs inside Nova with all of Nova's access, so add a publisher only when you would let them change your Nova, and get
the sha256 of their key from them directly. `until` is optional: the last day a file signed with that key is taken. To
change keys, list the new one beside the old one and give the old one an `until`. While the file is missing, does not read
or holds anything else, Nova takes no module file at all and says why.

## 6. Another kind of business: a module and an overlay

There is no separate thing to write for a kind of business. A law firm, a design studio or a repair shop is a **module**
that carries its trade (the record types, workflows, skills and schemes, in the layout of section 5), and an
**overlay** that requires it (section 2) and names the **subject**: the record type for whoever or whatever the work is
about, a client, a matter, a job (`subjects`; an organization whose work is about no one kind of thing names none, and its
record types are reached through `shortcuts` and `/records`). The organization then has its own name, people and agents, and
another firm in the same trade is another overlay on the same module.

Examples to read first:

- `modules/dms` is a capability any organization can install.
- `modules/sbir` is a line of work that builds on another module: SBIR proposals, on document control. It names the groups it needs and brings none.
- `overlays/openteams` is a company's overlay on both: its groups, access lists, agents and settings, in one `pack.json`.
- `tests/packs/neutral` is a minimal one (a boatyard) with its own workflows, agents and skills. It is a test
  fixture: an organization with no base organization under it.

[Overlays and modules](overlays.md) is the reference for `pack.json` and for a module's optional `pack.py`, which is where
its Python lives:

| In a module's `pack.py` | What it is for |
|---|---|
| `ACTIONS` | deterministic automations a workflow calls by name |
| `PROVIDERS` | computed context for a piece of work |
| `GUARDS` | hard rules on an answer, from a person or an agent |
| `CHECKS` | hard rules on a move a condition cannot say, such as one that reads the organization's settings |
| `GATES` | gates on a workflow's way out that a condition cannot say |
| `STANDINS` | fixed answers, so tests need no model |
| `summarize`, `facts`, `register` | labels, headline facts and registration |

An overlay's code is `scripts/*.py`, and may declare the same tables (with its own name on every id). Keep code small.
Most of an organization is JSON, which a manager can read and change under change control. Code runs only as reviewed:
while a changed `pack.py` waits for its review, the steps it guards take no answer.

One test protects the split: `tests/test_other_organization.py` fails if the core starts assuming one trade. If your module
needs something the core cannot do, add it to the core as something any organization could use.

## 7. Connect it to other systems

| To | Use |
|---|---|
| Start work from another system | `POST /api/events` or `POST /api/runs`, as a `service` member with a token; a workflow's `trigger.event` listens |
| Run a step on an automation engine | an **engine block**, on Kestra (`KESTRA_URL`) or any JSON webhook (`NOVA_ENGINE_WEBHOOK_URL`); Nova keeps the gates and the track |
| Try an engine block on one machine | `scripts/dev-engine.py`, a small webhook engine that answers with a local Ollama model |
| Deliver messages (email, fax, a pager) | a connector: a `service` member granted a channel, working the outbox through `/api/outbox` |
| Let an agent or a tool use Nova | MCP: every module and the organization's own definitions are MCP servers at `/mcp/<server>`, generated from the definitions in force |
| Run an agent as its own process | `nova agents run --agent <id> --url <nova-url> --token-file <file>`, with a token its sponsor issued. A runner of your own says that it is running with `POST /api/me/alive {"interval": <seconds between its looks>}`, at each look and at least every half minute while it works: Nova counts it as running for three of its intervals, and never less than 90 seconds |
| Let the public book online | the booking portal: `portal` in the overlay, and [The booking portal](portal.md) |
| Bring records in from a file (a spreadsheet, another system's export) | **Import** on a type's list, or on a space's list of it (the rows go into that space), `nova import`, or `POST /api/records/<Type>/$import`, with a mapping ([Importing records](#importing-records)) |
| Let people send you documents | `portal.uploads.<id>`: each file a record of a type whose workflow takes it in ([Sending documents](portal.md#sending-documents-portaluploadsid)) |

The README's "The stack" and "MCP" sections cover each of these.

### Importing records

An import reads a CSV file (or NDJSON: a JSON object a line) as a **mapping** says. The mapping is a few lines of
TOML or JSON (it is not a definition). On the page you don't write it: choose the file, press **Read the file**, and a table lists
each column of the file with the field it goes to (or **Leave out**), prefilled by name. Under a column of choices, people or
states, each word of the file is matched to what it means, and a word that matched nothing is marked. **Check only** says what the
import would do; **Edit as text** shows the mapping the table writes:

```toml
type = "JournalEntry"
match = ["client", "ref"]   # a unique key of the type, or "id" (a column of the records' ids, as an export has)
on_match = "skip"           # skip | update | refuse (the default): what a row for a record already there does
group = "Ref"               # rows with the same Ref are one record; each gives one row of its table
[set]
client = "Client/7f3a2b"    # the same in every record: a reference as Type/id, or a record's key
[columns]
ref = "Ref"
date = "Date"
"lines.*.account" = { column = "Account", by = "number", scope = "client" }   # found by its number, in the client's
"lines.*.amount" = "Amount"
```

```sh
nova import --as rana --mapping entries.toml --file january.csv --dry-run   # check every row; write nothing
nova import --as rana --mapping entries.toml --file january.csv
```

What holds, whichever way you import:

- Each record is written as a person's change through a form is, by the person or service importing: the type's
  checks, unique keys, starting states and numbers all apply, and a new record starts its type's
  workflow. An agent does not import.
- A row that makes a record needs the type's Create list, and a row that changes one its Edit list. If you are on one of the two,
  the rows that need the other are listed as problems.
- A mapping that names what Nova sets (a type's own number, a stamped field, a field the workflow sets, a file,
  a whole table) is refused before the file is read.
- If any row has a problem, nothing is written, and every row's problem is listed (`rows 4 and 5: Account: no
  account has number '9999' within its client`). Put them right and import the file again. A dry run is the same
  run, undone. A file has at most 2,000 rows; split a larger one.
- Rows that move a record to [another space](spaces.md#moving-a-record-to-another-space) are asked about together: nothing is written, a dry
  run included, until the import is run again with the mark it gives (`--confirm`, or the box on the page).
- A column may say a record's **state** (`status` where the states are a workflow's), by its label or id, upper and lower case
  alike, in the workflow the record follows where it is kept. A blank cell is the first state. `words` in the column says what
  other words of the file mean (`status = { column = "Stage", words = { "Closed won" = "Won" } }`), for a choice or a person too.
- A record brought in further on than the first state is asked all that the way there asks, one way out after another: who may
  take it, its gates, its checks and required fields. One way from the first state has to pass at every step. A step that is
  signed, is a decision, waits, is done by an automation, asks why or for an answer, or takes another person than whoever did the
  step before is never come by through a file: the row says so. Nothing on the way runs, so the file's values stay. The record is
  taken up in its state with that state's work (none in a finished one), and its history says `Brought in as Won from deals.csv`.
- A blank cell leaves its field as it is. A row for a record already there (`match`) changes only what differs, and
  one that changes nothing writes nothing, so an exported list imports back as it was.
- A reference cell that says `Not shown` (an export's words for a record its reader can't open) leaves its field as it is too.
- A cell is read as an export writes it: a reference as `Type/id`, `Title (Type/id)` or the record's key; a person
  by id or name; yes/no; a list with `;` between its values; a decimal with its unit after it.
- The file is kept, one `records.imported` event names it with the counts, and each record's own event names the
  import and its row.

## 8. Change what is already installed

Once an overlay or module is installed, the organization owns its definitions. The files on disk are first versions, and the
organization's own later versions win. The files themselves are kept in the database, and Nova runs that copy: a newer version on
disk waits, and the one in force goes on until the steps below are done. To ship a newer overlay or module to a Nova install
that is running:

```sh
nova overlay status                         # does the overlay's folder differ from what is in force?
nova overlay review [<folder>] --as rana    # one policy owner signs that they reviewed it
nova overlay upgrade --as dr-amara          # another puts it in force

nova module plan dms                        # how the version that waits differs from the one in force
nova module review --as rana dms
nova module upgrade --as dr-amara dms

nova upgrade                                # everything that waits, and who has reviewed it
nova upgrade --as dr-amara                  # all of it in force together, or none of it
```

`nova upgrade` takes the modules (each after those it builds on), then the overlay with its connectors, in one step. Each part is
reviewed as when it is upgraded by itself, and one that is not reviewed yet holds all of them up: the command names it. The same is on
the Modules page, under **Waiting to be put into force**. A module that is added and not installed is no part of it, nor is an older
version, and both are named. When a new version builds on a module that is not installed here, that one is installed by itself first
(`nova module review`, then `nova module install` by another policy owner): the command and the page name it, and nothing is upgraded
until it is.

The version's definitions, new and changed, come into force with the upgrade: the review of the version is their approval, so
whoever reviews it reads what each changed one changes (`nova module plan`, the module's page, `nova overlay status`), in words:
also who will see a record, a field or a view, and who may take a workflow's work, where that changes. A definition
the organization changed or retired itself, or whose earlier change it declined, stays as it is; the version's text for it becomes a proposal, for a policy
owner to compare and approve, unless it is the very text they changed. A changed definition that only fits with such a proposal waits with it, and the upgrade says why. A module's record type that waits
only because another installed module's type under it cannot be read under it (a package's kind of another module) is the
exception to approving by hand: it goes into force with the upgrade of that other module, in the same step, its changes said on
that upgrade's page under the module they come from. Where it still cannot be read, or the organization has since changed the
type, that upgrade is refused and nothing of it is put in. A
version whose own definitions do not fit one another is refused, and nothing of it is left. Raise `version` in
`pack.json` or `module.json` when you change one, and say what changed.

A change of remarks, layout or format alone says the same thing, so it needs no approval and no new review. An upgrade that
brings one puts it in force at once (a `<kind>.remarked` event on the track, `type.remarked` for a type), and so does an
edit by a policy owner in the web editors (the type builder, the view canvas, the workflow editor, the type, view and block
text editors): it is recorded as a `.remarked` version with no second owner, unless a proposal is already waiting on that
definition. A real change made there is a proposal as ever. A review of a module or overlay covers what its definitions say (their data
without remarks) and the bytes of any other file (code, scripts), so converting a TOML overlay to JSON with `nova overlay
convert` needs no new review, and earlier sign-offs and installs are still honoured when the files are unchanged or were
converted with the same meaning.

A module that changes how its records are worked can carry them across. Its `pack.py` may have `UPGRADES = {"id": fn(hub,
actor)}`, run once as Nova, as an overlay's `scripts/upgrades.py` are. What they do is part of the upgrade: one that fails leaves the
organization as it was, on the version it had, and the upgrade says why. More than about 300 records are changed with everyone locked out, in the
same way whole or not at all ([docs/overlays.md](overlays.md#when-an-upgrade-changes-many-records)). A function returns `{"more": True}` to be called
again for the next batch, and `None` while what it needs is not in force (such as a
type the organization changed itself, is not yet approved: it runs again after each approval, then in batches of their own). A module's own upgrades run when it is installed too (records an
earlier install left may be there), so each must be idempotent: it reads what is there and changes only what is not yet as the
module has it. A workflow the module no longer has is refused while runs of it are
under way, unless the new version says it replaces it: `"replaces": ["old-workflow"]` in `module` (each id begins with the
module's own, and none is a workflow it still has) stops those runs, with the reason, in the upgrade itself. The dms
module is the example: its document workflow `dms-document` replaces `dms-review` (`"replaces": ["dms-review"]`), and its
upgrade (`dms-documents-are-pages`) renames each stored document's status to the matching state of the new workflow, which
takes it up there.

**What an overlay upgrade puts in force, and what it does not.** It puts in force the reviewed files' settings (the
`organization` table is replaced, so a table the overlay no longer has, such as `organization.<module>`, stops being read; what a
policy owner changed on the organization settings page stays on top), groups, schemes, access lists, code and definitions. **It
adds no member and installs no module** of itself: the only member an upgrade adds is one the overlay's own `UPGRADES` code makes. A new agent, or a group or skill given to an agent the hub already has, and a
module the overlay now requires, reach a hub that is running only through the steps below, each approved by a second
policy owner. A hub set up fresh has them already, because `init` does all of it.

To bring a running hub up to an overlay that has gained modules, a connector and agents (say it now requires a newer `dms`,
attaches a `mailbox` connector and has a new agent, `mail-reader`, that sorts what the connector brings):

1. For each module the hub already has that moved on (`nova module list` says which wait, and `nova module plan <id>` what
   each changes; here `dms`): `nova module review`, then `nova module upgrade` by another owner, and approve or decline what it
   proposes (the types, workflows and views the organization had changed itself) before going on, each by a policy owner other than the one who
   upgraded. (The organization's owner may do both, with `--alone "<reason>"` on the command line or the reason on the page.)
2. `nova overlay review --as <owner>`, then `nova overlay upgrade --as <another owner>`, and settle what it proposes the same
   way. The overlay comes after those modules: it is read on the modules in force, and one that needs a newer version than
   the one in force is refused, saying which to upgrade first.
3. For each module the overlay names that the hub does not have (`nova module list` shows what is installed), builds-on
   modules first: `nova module review --as <owner> <id>`, then
   `nova module install --as <another owner> <id>`. An install is refused while a module it
   builds on has upgrade changes still waiting, and says which.
   A connector the overlay attaches (`mailbox`) is not a module: after its modules, `nova overlay review --as <owner>` signs
   it (and the overlay), and `nova overlay upgrade --as <another owner>` installs it, with the connector's files held to the
   digest that was reviewed; `nova overlay status` lists it.
4. For each agent the overlay has and the hub does not, add it, then its groups and its profile (an agent's skills, risk and
   direct writes are proposed, like any change):

   ```sh
   nova member add mail-reader "Mail reader agent" --kind agent --sponsor daniel --group mail-reader --as <member admin>
   nova member approve-groups mail-reader --as <another owner>      # when it says a second owner approves the groups
   nova member profile mail-reader --skill mailbox-sort --max-risk low --as <owner>
   nova member approve-profile mail-reader <version> --as <another owner>   # the version the last command printed
   ```

   An agent that reads the web, or text a stranger wrote (mail from outside, through a provider the connector lists in
   `OUTSIDE`), must also be named in the overlay's `internet.agents`, and its profile has no direct writes (a hub that added
   it with `--direct-writes yes` takes them off with `--direct-writes no`). An agent the hub has that gained a group and a
   skill is given them with `nova member groups <id> --group <group> ...` (every group it is in) and
   `nova member profile <id> --skill <skill> ...` (every skill it takes), each approved the same way.

Until step 4 is done, the work these agents do has no agent to take it: it falls to a person or waits.

A module that builds on a version of another names it (`"requires": ["dms>=24"]`). Installing or upgrading it is
refused until that module is at least that version, and upgrading that module down below what an installed module
needs is refused too. Installing a module is also refused while a module it builds on has changes from its own upgrade
waiting for approval (it names them: approve them first, then install). What it adds would go on top of the version in force,
and the waiting proposal could then no longer be approved. An upgrade is refused when it would remove a record type that still has records, or a workflow
with work under way. Finish the work, then remove the module (its records stay readable) and install it again.

**Removing a module takes two policy owners** (or the organization's owner, alone, with a reason), as every retirement does. One asks (`nova module remove <id> --as <owner> --reason ...`, or
"Ask to remove the module" on its page); another approves it (`--approve`, or "Approve removing it"), or the one who asked
withdraws it (`--withdraw`). The ask is refused at once, and the approval again, while another module or the organization builds on it, or
its work is under way: the refusal names the work. Removing it retires its definitions and takes back the access its schemes gave; **people keep
their groups** (the overlay's groups are its own and stay; a removed module's schemes are hidden and list nothing, until the module is installed again, which shows them again); a scheme nothing declares lists nobody in any check, so the lists the overlay gave a removed module's scheme stop working with it. Its records stay readable, with their history and signatures: their page, their key and
a search open them (the page says the kind of record was taken out with its module) and nothing is written to them.

A module's page says what installing or upgrading does: what it builds on and whether that runs, what arrives in force (an install
puts everything in force at once; an upgrade all but what the organization changed itself, which is proposed), what each change changes, the groups no one is in (with a form to put
someone in each), and who installed it and who reviewed it (the list shows both). A definition two policy owners retired in the browser
stays retired when a module upgrade comes: it is proposed only if the module changed it. A module installed here that does not run
is said on the home page, and on the record pages of its kinds.

An overlay names the modules it runs the same way, in `requires` (`"requires": ["dms>=24", "visitors"]`): they are
installed with it, each after the ones it requires, and none of them is removed while the organization runs.

## The words people read

One idea has one name, on every page, dialog and refusal, and in these docs. Only the words people read follow it: ids, keys,
URLs, JSON definition keys, Python names and stored values do not change (a document's `keeper` field and its `retiring` status
keep those names; people read "Owner" and "Proposed for withdrawal"). When you write a label, a title, a summary or a refusal for
a module or an overlay, use the word in the middle column.

| Idea | Say | Not |
|---|---|---|
| Anything kept | record | item, page |
| Sort of record | type | kind, data class |
| What a group may view, create, edit, delete or move | scheme | access class, data class, role |
| A set of people who share what they may do | group | role |
| Controlled file | document | |
| Where it lives | location (a space, then folders) | kept in, in folder, owned by, parent |
| Reusable set of folders | template | package |
| What a template makes | package | |
| Lifecycle value | status: Draft, In review, Released, Proposed for withdrawal, Withdrawn, Superseded, Discarded | retiring, retirement, frozen |
| Where the workflow is | stage | state, step, stop |
| One pass of a workflow | workflow | run, work |
| A person's or agent's piece | task | item, step |
| Changing stage | move (the button is a verb) | transition |
| Answers for the record | owner (a policy owner is a different kind of person: one who approves changes to the rules) | owner, lead, responsible member, who holds it, sponsor |
| Does a task | assignee | held by |
| Controlled issue | revision | version |
| Took effect | released on | effective from, in use from |
| Read-only because of a template | locked | frozen |
| An agent | "<name> agent" ("Waiting for the SBIR analyst agent") | the bare name |
| What an agent hands back | draft (Keep it, Ask for another draft, Drop it) | |

Two more rules sit beside it. A record shows one number for its issue: "Revision 2" where its type numbers revisions, "Version 4"
only where it does not, never both. And a condition or a signature is said in words ("when the document is in review", "A document
controller signs “I approve this document” while it is in review"); a condition's text as written is behind "For builders" on a
workflow's page, for a policy owner.

`tests/test_glossary_words.py` draws the main pages of the test-only boatyard and of the OpenTeams overlay and fails if one says a word in
the "Not" column that cannot mean anything else (it lists the words it leaves out, and why). What it leaves to review: *state*, *step*,
*stop*, *run*, *work*, *kind*, *page*, *item* and *version*, which are also ordinary words, and the *version* of a workflow or a type.

## A checklist for a new organization

1. Set up the example overlay closest to your work (`nova init --overlay openteams --owner "Your Name"`) and look around.
2. Write an overlay on the base organization with your name, time zone, groups and the modules you require.
3. Decide in the permission specifications who may do what, giving each group the narrowest lines that work.
4. Change the workflows in the browser until they match how you work. Set `risk` and `signer` on each step.
5. Add agents one at a time: an owner, a group, a skill and a low risk limit. Try each one's work with the
   `standin` model and the stand-in answers first.
6. Let it answer with a model (a new agent's default is a local one through Ollama) once its work reads right with
   stand-ins.
7. Run `nova verify`, and keep a copy of the track's head off the machine.
