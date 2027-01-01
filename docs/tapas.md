# Nova as a Tapas app

Nova can run as an app on Tapas (the platform behind powershift): Tapas signs people in and sends their name in headers,
Nova keeps nothing on disk, and every address Nova writes carries the prefix Tapas serves it under. This page is how it
is set up and how to read it. The plan, with the reasons, is `docs/plans/nova-in-tapas.md` (Phase 3 is what is here); the
local twin, and the laptop's data services behind it, are in `docs/tapas-laptop.md`.

Turning it on is one setting, `NOVA_AUTH=tapas`. Without it Nova is what it was.

## Settings

Each is an environment variable of the app. The ones marked **secret** are Tapas secrets, entered by a person and
given to the app by name; Nova never prints one, and the self-check says only that one is set or missing.

| Variable | What | |
|---|---|---|
| `NOVA_AUTH` | `tapas` turns Tapas mode on | |
| `NOVA_PUBLIC_URL` | the app's address as Tapas gives it (its `status.url`). Its path is the prefix Nova expects. Nova will not start as a Tapas app without it. Links that leave the page (notices, OAuth metadata) are built from it | |
| `NOVA_SECRET` | the key that seals the track and signatures. Required in Tapas mode: Nova writes no `.secret` file | **secret** |
| `NOVA_DATABASE` | a MongoDB address (a replica set, for transactions). Unset in the image: the start script then runs mongod in the pod, on `127.0.0.1`, and makes the address | **secret** |
| `NOVA_ANCHORS` | the track's anchors, which must be a `mongodb://` address in Tapas mode: a database of its own (`nova_anchors`), written by a user who may only find and insert, so a track that was cut is still noticed (an address naming the hub's own database, on the same servers, is refused). Made by the start script when mongod is in the pod | **secret** |
| `NOVA_BACKUP_DATABASE` | the address of the backup user (MongoDB's `backup` role: it reads and writes nothing). `nova backup` runs as it, and makes no index and no event. The start script does not pass it to Nova: it keeps it in a 0600 file, `/tmp/nova-run/backup-database`, for a backup job | **secret** |
| `NOVA_BACKUP_S3_ENDPOINT`, `_BUCKET`, `_REGION`, `_PATH_STYLE` | where backups go (an S3 bucket, or a server that speaks S3). Not secrets. Their values on the laptop are in `docs/tapas-laptop.md` | |
| `NOVA_BACKUP_S3_KEY_ID`, `NOVA_BACKUP_S3_SECRET` | the bucket's key pair | **secret** |
| `NOVA_SEED` | a seed to load into an empty database instead of `nova init` (below, "Starting from a seed"): a path inside the app's home folder, or `s3://<bucket>/<key>` | |
| `NOVA_SEED_SHA256` | the sha256 of that seed (`nova seed save` prints it): any other is refused before it is read. A seed whose own overlay holds code is loaded only with it, and so is one with a module that the image does not have and no publisher Nova trusts signed | |
| `NOVA_SEED_OWNER` | with `NOVA_SEED` and `NOVA_TAPAS_OWNER`: the member of the seed (id, or name) that Tapas name is linked to as the seed is loaded (below, "Who the people are") | |
| `NOVA_SEED_NEW_OWNER` | `1`, with `NOVA_SEED` and `NOVA_TAPAS_OWNER`, and in the place of `NOVA_SEED_OWNER`: the owner is a new member under their own name, and the seed's people are switched off (below, "An owner of their own"). It may stay set | |
| `NOVA_OVERLAY` | the overlay `nova init --if-new` sets up at the first start (a name under `overlays/`, or a path). The overlay decides which modules are installed. Nova keeps its files in the database from then on; a seed's own overlay wins over this setting | |
| `NOVA_SHARED_ORIGIN_OK` | `1`: accept serving an organization while `NOVA_PUBLIC_URL` has a path. In path mode every app on the host shares one origin, so another app's page can act in Nova as whoever opens it; `nova serve` refuses that for every hub unless this is set. For test apps with no real data only (the twin's apps and staging). Never set in production | |
| `NOVA_TAPAS_OWNER` | the Tapas name of the first owner (`<owner>`, as it shows in the app's addresses): an empty organization has no people, and their first visit makes them its owner (a policy owner and member admin, holding the organization's owner relation, in every group a person may be in) and sponsor of the overlay's agents; everyone else signs in and leaves a request that a member admin admits into groups. With `NOVA_SEED_OWNER`, the name linked to that member of a seed; with `NOVA_SEED_NEW_OWNER`, the name of the new member who owns it | |
| `NOVA_SEARCH_URL` | the web search agents use (SearXNG: the image runs one on `127.0.0.1:8888` and sets this), for an organization whose `internet.search` names no `url` | |
| `NOVA_TOOL_KEYS` | JSON from the exact host (with `:port` when not 443) to the key of a tool server a policy owner added on **Settings > Where data goes**; sent to that host only (`docs/customizing.md`) | **secret** |
| `NOVA_FRAMES_URL` | the MCP address of the organization's Frames registry (`https://<registry>/mcp`), whose Frames agents can be given (`docs/customizing.md`). It may be a private address. Unset, nothing is offered | |
| `NOVA_FRAMES_TOKEN`, or `NOVA_FRAMES_TOKEN_FILE` | the credential Nova shows that registry and nobody else: an account there that may only read. `_FILE` names a file read at each call, for a credential something else renews; set one of the two | **secret** |
| `NOVA_ALLOW_INTERNET` | `1`: agents the organization names may read the web. Without it a step that reads the web is people's work | |
| `NOVA_ALLOW_EXTERNAL_MODELS` | `1`: agents may use a model hosted outside the premises, if the organization approved it for that agent | |
| `ANTHROPIC_API_KEY` | the key for hosted Claude agents. Without it those agents cannot run (the self-check says so, as a note) | **secret** |
| `NOVA_PORT` | Nova's port (8200) | |
| `NOVA_OIDC_ISSUER` | the Keycloak realm, exactly as its tokens name it (`iss`), for Tapas's connector (below, "Nova over MCP from Tapas"). This and the next three are set together or not at all; with none, `/mcp` takes only Nova's own tokens | |
| `NOVA_MCP_AUDIENCE` | the name a token's `aud` must hold (`nova`: the client's audience mapper puts it there) | |
| `NOVA_MODEL_CLIENTS` | the Keycloak client ids (`azp`) whose tokens are accepted, separated by commas: Tapas's connector client (`nova-connector`). A token from one of them is a model acting for the person | |
| `NOVA_MCP_RESOURCE` | Nova's MCP address exactly as it is registered in Tapas: the Service address ending in `/mcp/all`. Tapas refuses a server whose metadata names any other | |
| `NOVA_OIDC_JWKS_URL` | where the realm's signing keys are read, when the pod cannot reach the issuer's own address (on the twin, Keycloak's Service). Optional: without it they are read from the issuer's metadata | |

## Signing in

Tapas drops every `X-Tapas-*` header the browser sends, and only its gateway reaches the app's pod, so Nova believes them
whatever the peer's address. `X-Tapas-Id` is the person's Tapas name: unique, never changing, and the key Nova stores.
The others are for display. A request without it is a 401, and so is a name that is not one Tapas makes.

- **A name Nova knows** is that member. A member who is switched off is refused, not asked again.
- **A name Nova does not know** is made a member at once, by the name and email Tapas sends, with the groups their sign-in
  gives them (below): with none, they have what everyone in the organization has. Who reaches Nova at all is the app's
  sharing, so nobody is added by hand; an admin switches someone off to keep them out. It is on the track (`member.joined`). A
  person is never matched by a name or an email, so two people of one name are two members: the Team page shows an admin
  the Tapas name each signs in as.
- **The name and the email** are Tapas's: when they change there, they change here at the next visit
  (`member.details_changed`). A member a seed's load linked to a Tapas name (below) keeps their name: what they did
  before was done by the person of that name.
- **Groups come with the sign-in.** Settings > Groups from signing in keeps one list: for each group people are in where
  they sign in (`X-Tapas-Groups`; a `/` in front makes no difference), the groups here it gives. A group that is not on it
  gives nothing. A policy owner proposes the list and a second one approves it, signed: whoever runs the sign-in decides who
  is in a group there, so a group that approves changes may be given this way, and nobody is asked each time. An overlay may
  bring a list (`organization.sign_in_groups`); the organization's own replaces it.
  - It is read at every visit. Who leaves a group there loses here what only it gave (`member.roles_changed`, by "their
    sign-in"). A group given on the member's page stays, and their page says which came with the sign-in: those are not taken
    away by hand.
  - A smaller list takes groups away when it is approved; a larger one gives at each person's next visit.
  - The organization is never left without a policy owner or someone who manages members: that group is kept until someone
    else is in it (`member.sign_in_group_kept`).
  - A call over MCP follows the `groups` of the token, when it has them, but only ever takes away: a model gives a person
    nothing.
- **Before the organization has an owner** nobody joins: whoever is to be the first owner must not become a plain member
  first.
- **An organization that asks first** (Settings > Organization, "Ask before joining"; `ask_to_join`) makes nobody a member
  by itself. A name Nova does not know is told to ask an admin, and Nova records one **access request** for that name (with
  the username, email, display name and groups Tapas sent). It shows on the Team page, where someone who manages members
  admits it, choosing roles, or declines it. Either is on the track. A request still open when the setting is turned off is
  closed by that person's next visit.
- **An invite** (only where the organization asks first) is an email an admin adds ahead, with roles. A request with that email is shown to the admin as "email
  matches an invite from <admin> (email not verified)", with the invite's roles suggested in words and none ticked; the
  person asking is told nothing of it. It is never admitted by itself, because Tapas says an email may be unverified and
  someone may put another's on their own account. The card warns when another open request or a member has the same
  email. Admitting leaves the invite in place until it is withdrawn, or the admin ticks "use this invite".
- **The first owner** is the name in `NOVA_TAPAS_OWNER`: on a fresh install, their first visit makes them the owner, in
  every group a person may be in: nobody changes their own groups, and nobody else is there yet to put them in one. (So they can
  make the first space.) Take them out of what isn't theirs to do once someone else manages members. Later owners join like
  anyone and are in the groups their sign-in gives, or are given them.
- **Signing** asks for no passphrase. The signature event itself records the person's Tapas name and that they signed in
  through Tapas (`through`), and the signature covers it. Nova holds no token of theirs to check, so this is what it can
  say.
- **The same person over MCP** (below) is found by the hash Tapas puts on a name; if that stops matching, MCP calls
  are refused, never given to someone else. A call makes nobody a member: a token of the realm does not say that Nova was
  shared with whoever holds it, so they open Nova once in a browser first.

Nova's own `/login`, `/setup`, dev sign-in and passphrases are off in Tapas mode.

### Signing in and signing

Everyone signs in through Tapas, which Keycloak backs, and no one holds a passphrase in Tapas mode. A signature asks for
none: it records the person's Tapas name, and that they signed in through Tapas (the signature's `through`), since Nova
holds no token of theirs to check. Passphrases and set-up codes stay for installs that do not run under Tapas.

## Nova over MCP from Tapas

Tapas's chat reaches Nova through a **connector**: Tapas calls Nova's MCP address inside the cluster with the person's
own Keycloak access token, and Nova answers as that person, read through a model. Nova serves every server it has at one
address, `/mcp/all` (a Tapas connector is one address), each tool named `<server>__<tool>`; Tapas shows them as
`nova__<server>__<tool>`.

**What Nova checks.** A Keycloak token on `/mcp` is accepted only with all four settings above. Its RS256 signature is
checked against the realm's keys (the JWKS, read once and again when a new key id arrives); then `iss`, `exp` and `nbf`
(60 seconds' leeway), an `aud` that holds `NOVA_MCP_AUDIENCE`, an `azp` that is one of `NOVA_MODEL_CLIENTS`, and a `sub`.
The person is the member whose Tapas name the token's `iss` and `sub` make (the hash Tapas puts on a name); none, or more
than one, is refused. `X-Tapas-*` headers are ignored on `/mcp`, and Nova's own member tokens (`nova_…`) work as before.
Nova serves `/.well-known/oauth-protected-resource` (RFC 9728) naming `NOVA_MCP_RESOURCE` and the issuer, and a 401 on
`/mcp` points to it.

**What a model may read and do for the person.**
- It reads with the person's groups, minus every group marked `"people_only": true` that is not opened to chats (below); the
  organization's `owner` relation gives it nothing. In openteams the SBIR batches and submissions (the private SBIR space, reached only
  through the three people-only SBIR groups) are never read from the chat, because their text comes from strangers.
- **A group opened to chats.** On the page of a group for people only a policy owner may propose "A person's own chat may
  act with this group" (a chat may propose it too, `group.chat`); another policy owner approves it, or the organization's owner
  alone with a reason. It is off by default. What the people in it may see and change, their own chats may then too, and what a
  chat reads goes to the model it runs on; the group's page and the approval say so. Signing,
  deciding and approving stay theirs: no chat is offered them, and no model approves anything or takes a record out of
  force. It shows nobody else's chat anything more. A newer definition that changes whether the group is for people only
  closes it again. Nova's own group of agent sponsors cannot be opened.
- **A view for a space.** Where only people may put views in a space, a view the chat saves for it is kept outside the space,
  where only its person sees it, and the chat says so: they open it and use "Copy to another space". (Where the chat may
  not make a view of the whole organization either, nothing is saved.)
- What it writes is marked as an agent's words, so a later reader gets it framed as content.
- A move that puts a record into force, a signed one and a decision are not offered, and are refused with the link to the
  record's page, where the person makes them: a chat sends for review and gives the link. It is also refused where a call
  would set it going (a task whose finishing moves the record on, a workflow that does so at once): the whole call is
  undone. Where it would follow later, from a queued job or a wait the clock ends, the step stops there for a person to
  try again.
- Nova also remembers that a model last changed a record (or that work a model set going did), until a person writes the
  record or tries its failed step again; an agent's or a workflow's write does not clear it, nor does a person finishing
  a task. While it is remembered, a wait ending, a scheduled sweep, and work a
  later write starts or walks on (a trigger, the record's own workflow) do not put that record into force: the step
  stops, as above, and a policy owner tries it again. It is remembered for the record itself only: a model's change to
  another record that a wait or a sweep's condition reads is not.
- People and records go by name ("give ENG-12 to Sarah"). When two fit, nothing is written and both are given back for the
  chat to ask which; a person or a record the model may not see is never named (README, "MCP").
- A plan of several changes is one call (`change_several`), so the person confirms once: all of them are saved, or none.
- A move that needs something first (who does the next work, a field) changes nothing and says exactly what is missing, so
  the chat asks once.
- A chat comments on a record for the person (`add_comment`) and tells people by name. The page says a chat wrote it, and
  an agent named in it, or already in the thread, is not set to work: a person asks one, on the page.
- A module's ready-made prompts are offered by a client that shows MCP prompts. Plain sentences work without them.
- A server admits a model on the groups it holds: one turned on only for a `people_only` group does not let it in.
- Each call and each change it causes is on the track with `via: "model"` and the client.

### Changing configuration from the chat (the `setup` server)

A person can ask the chat to change how Nova is set up: its record types, workflows and views, which are data
(JSON definitions, and records for the views). Code in a block or an action is only proposed, never run. Overlay scripts and the values of
settings are changed in Nova.

**Switching it on.** `setup` is a server like the others, and off until a policy owner asks for it and a second policy
owner approves, in Settings, Connections: it has its own roles and members, so an organization can open its data
servers to everyone and `setup` to a few. A person on `setup` may propose what they may propose on the pages. Through
`/mcp/all` its tools are `setup__<tool>`, and Tapas shows them as `nova__setup__<tool>`.

**The tools.**
- `list_definitions` and `read_definition` list and read record types, workflows, views, screens, skills, gates, settings pages, agent profiles, blocks and actions (the JSON text, with
  its remarks). `read_definition` without an `id` says how one of that kind is written (`writing`, with an `example` or a specification's `fields`: `nova/mcp_shapes.py`), and its JSON schema. Of actions, both also know those Nova and its installed modules bring: the list says whose each is, and reading one gives its parameters (those the workflow editor's form is drawn from), what a later step may read of its answer, and an example step.
- Where `NOVA_PUBLIC_URL` is set, the addresses a chat is given are whole, prefix and all: an answer's `link`, the same address in
  its words, and those of a page read by its address. Such an address is taken back where a record or a page is asked for; one of
  another host is not. What a record holds is given as it is written.
- A chat's model is sent the list with every message, so the list leaves out what only a check needs: the bounds `maxLength`, `pattern` and
  `additionalProperties: false`, and a title said a second time. A call is checked against them as before.
- The list of tools is worked out anew for each message, from the database as it is then, so a change of groups, of a specification or of
  a definition is in the next one. Those who ask for the same list at once have it worked out once, by work begun after each asked.
- `check_change` takes `kind`, `id`, and one of `ops` (structural operations, such as add a field or a state, where the
  kind has them), `edits` (`{"old", "new"}`: a passage of the text to replace, written there once) or `text` (a whole
  definition), and optionally `based_on` (a version still waiting). It stores nothing and answers with the
  problems, a diff against what is in force, what approving it changes (new required fields, removed fields, what agents
  may now do) and the workflows approval would refuse.
- `propose_change` takes the same and a short `note`, and proposes it. It answers with the version, the diff and the link
  to the version's page in Nova. `list_my_proposals` gives the person's own, with their status.
- **A view needs no approval** ([A view](customizing.md#a-view)): `propose_change` saves it, as that person may change it, and it is in
  force at once. Its history says that a model wrote it in the chat. The tool asks the model to show the diff first. For a new view of a space,
  `space` names the space, and the person must be one who may edit it.
- **Blocks and own actions** may hold code. A chat only proposes it: it is read for faults and never run before it is
  approved, on its page, which says a model wrote it.
- **A work step made with ops** takes `title`, `instructions`, `assign_to` and `due`. Who does it is no part of the
  definition: the answer links the workflow's Access tab, and a `role` or `group` named there is said back, not written.
- **Specifications** (`record-specification`, `workflow-specification`, `screen-specification`) are records: a chat writes
  one (a new one has the id `new`) and sends it for review, and whoever may approve it does so on its page.
  Who may do what (a permission or space specification) is written only in person, so a chat drafts none. One at a time,
  each after the ones it names, but for a new space specification with the new ones it names (ids like `new:records`): that
  is one ask on a page of its own (`/asks/…`), which shows every part; a yes there writes them all as the person and sends
  them for approval together, and another policy owner approves them. In the set, one names another
  as `{"reference": "new:records"}`, with no type before; what is wrong with a set is said fault by fault.
- **An agent** (`kind: agent`) is what it may do: its models, highest risk, skills, thinking, whether it settles its
  questions and changes records directly. It is proposed by itself, by a member admin or its sponsor, and waits for approval
  on the agent's page, also when it only takes something away. What it reads to answer a mention and its Frames are changed
  on its page. A new agent is not proposed: with an id that is not there yet and the text
  `{id, name, title, sponsor, groups, model, skills}`, the answer says what the add form would refuse and links the form
  filled in (`/team/new`). A person presses Add.
- **A space's own workflow.** A record type's move tool also lists the moves of another workflow that records the person
  sees follow, so a chat in a space with a review finds "Send for review".
- **Several definitions as one change.** A new record type and the workflow that moves it need each other, and so do a
  type and a workflow when a field both use is renamed. `check_change` and `propose_change` take the others in
  `together_with`: up to five more, each with its own `kind`, `id`, `ops`, `edits` or `text`, and `based_on`. More than five, or a
  block, action or view among them, is refused: a view is saved by itself, once the record types it shows are in force. For an equipment loan:

  ```json
  {"kind": "type", "id": "EquipmentLoan", "text": "{...}",
   "together_with": [{"kind": "workflow", "id": "equipment-loan", "text": "{...}"}],
   "note": "to keep track of what is lent"}
  ```

  - `check_change` checks each as if all of them were in force, and answers with `ok` and one entry for each in
    `definitions`. When one cannot be read, only that is said.
  - `propose_change` stores all of them or, when one has a problem, none, and names the one with the problem. It answers
    with each one's version, diff and impact, and one `link`: the page where all of them wait (`/define/together/<id>`).
  - `list_my_proposals` gives them as one entry, with its `definitions` and that link.
  - A version proposed this way is built on (`based_on`) only by a change that builds on every one it was proposed with.
    `check_change` says which are left out.

  The tools' descriptions ask the model to propose a new record type and its workflow together.

**Who approves.** A change from the chat changes nothing until a second policy owner approves it on its page (the organization's owner may approve alone from the page, never from the chat). It never
takes the shortcut that puts a remarks-only edit into force at once, even for a policy owner; the proposer never
approves it; and the page says "Proposed from the Tapas chat: a model wrote this for <person>" above its changes. The
track shows `<kind>.proposed` with `via: "model"` and the client. The chat cannot approve, withdraw, retire, roll back or
sign. Definitions proposed together are approved once, by a second policy owner who wrote none of them (or by the
organization's owner alone, on their page), and come into force together or not at all; none is approved by itself, and
declining one declines all. Each keeps its own `<kind>.proposed` event,
with `via: "model"`, the client and the id they share (`together`).

**Tapas tool marks.** Tapas reads `readOnlyHint` only as a first guess: each tool's mode (read, write or off) is the
admin's, and a tool with no mode counts as a write. Mark `list_definitions`, `read_definition`, `check_change` and
`list_my_proposals` as `read` and `propose_change` as `write`; a tool added later is a write until marked. `search_records`
and `read_record` only read, so an administrator can mark them `read` and leave `delete_record` and `move_record` as writes. On the laptop
twin, `scripts/tapas_local.py connect` sets the modes from Nova's hints again each time it runs. Tapas treats a write as
destructive (an extra "cannot be undone" confirmation) unless the tool says `destructiveHint: false`, which
`propose_change` does. The person approves a write in Tapas on its arguments alone (each top-level argument is a row on
the plan card); the answer, with the diff, comes back afterwards. So the model is told to call `check_change` first: the
person sees the diff in the chat before they approve `propose_change`. Several definitions proposed together are one write
and so one card: the first one's `text` is a row, and `together_with` is a row holding the rest as JSON.

### Setting it up

1. **The Keycloak client** (a Keycloak admin, in the realm Tapas signs people in with):
   - a confidential OpenID Connect client, for example `nova-connector`: standard flow (the code flow) on, PKCE `S256`,
     direct access grants (passwords) off;
   - its one redirect address is Tapas's callback for the connector, `https://<tapas host>/settings/connections/callback/nova`
     (`nova` is the connector's short name; Tapas shows the address as `redirectUri` once the connector exists);
   - an **audience mapper** (`oidc-audience-mapper`, "Included Custom Audience" `nova`, added to the access token);
   - the realm's **`basic` client scope** among its default scopes. Keycloak 25 and later put `sub` in a token only
     through it, and Nova refuses a token that names no one (it says the client needs the basic scope).
2. **Nova's settings**: `NOVA_OIDC_ISSUER` (the realm's address as its tokens name it), `NOVA_MCP_AUDIENCE=nova`,
   `NOVA_MODEL_CLIENTS=nova-connector`, `NOVA_MCP_RESOURCE=http://<owner>-<app>.<apps namespace>.svc:8200/mcp/all`, and
   `NOVA_OIDC_JWKS_URL` if the pod cannot reach the issuer's address.
3. **Registering the connector in Tapas** (a Tapas platform admin, Settings, Connectors, a custom MCP server):
   - short name `nova`; address the same `/mcp/all` Service address as `NOVA_MCP_RESOURCE`, whose host must be in
     Tapas's `connectors.internalHosts`;
   - the client id and secret from step 1, and the realm's authorize and token endpoints when Tapas cannot discover them
     from the issuer (scope `openid`);
   - the groups that may use it;
   - each tool's mode: `read` for the tools Nova marks read-only (`readOnlyHint`), `write` for the rest. Tapas asks the
     person before each write (it becomes a plan they approve).
4. **Attesting the client in Nova** (two policy owners, Settings, Connections): for each server the chat may reach (core,
   and the modules', such as dms), a policy owner names the groups or members who may connect and, under Clients, the
   connector's client with where its model runs (`nova-connector | <where the chat's model runs>`), ticks that they
   checked where it sends what it reads, and asks; a second policy owner approves (or the organization's owner alone, with a
   reason). No client connects to a server until it
   is named there.
5. **Each person connects their account once**, in Tapas, Settings, Connected accounts. They must be a member of Nova
   already: opening Nova once in a browser makes them one.

**On powershift** these are asks of its admins: connectors switched on (`connectors.enabled`); Nova's Service host in
`connectors.internalHosts`; a connector rules file (`connectorPolicy`: with none, Tapas refuses every call); the OAuth
client of step 1 in its Keycloak; and, if the pod cannot reach the issuer's address, a way to its keys.

**On the laptop twin** `scripts/tapas-twin.sh` does the Tapas and Keycloak side (connectors on, the internal hosts: the
`nova` and `nova-staging` apps and Keycloak, a rules file that refuses nothing, a NetworkPolicy that lets the apps reach
Keycloak's Service, and the `nova-connector` client with its mapper and the basic scope, its secret in
`~/.config/nova/twin/nova-connector.secret`); `scripts/tapas-local.sh up` gives the apps the settings;
`scripts/tapas-local.sh connect` registers the connector as alice (a platform admin on the twin), connects her account,
and sets the tool modes from Nova's `readOnlyHint`. The twin's Tapas cannot reach `keycloak.localhost` (it is the
laptop's loopback), so the connector names the authorize endpoint at that address (the browser follows it) and the token
endpoint at Keycloak's Service. The policy owners' step is done in Nova (step 4); `docs/tapas-laptop.md` has the order.

## The prefix

In path mode Tapas serves the app at `/u/<owner>/<app>`, takes that off each request and names it in
`X-Forwarded-Prefix`. Nova takes it from there, whatever the peer's address, as a plain path only, and writes it in front
of every link, form action, script and stylesheet; a small script in each page does the same for addresses the page
builds later (fetches, live updates, address changes). In subdomain mode there is no header and nothing changes.

Nova logs the first prefix it gets, and each new value once:

    nova prefix: /u/<owner>/<app> from the gateway, matches NOVA_PUBLIC_URL
    nova prefix: /u/other/app from the gateway, differs from NOVA_PUBLIC_URL (/u/<owner>/<app>)

A request from this machine (the self-check's) never counts as the gateway's. A page must not build an absolute path that
skips `NovaPfx` (the script's helper); `tests/test_tapas_prefix.py` fails if one does.

## Nothing on disk

The app can be restarted or moved, so it keeps no file: the secret is `NOVA_SECRET`, the anchors are in Mongo, and the
image writes only to `/tmp` and `/scratch`, never under `$HOME` (Tapas mounts a shared app's home read-only). Nova does
not start as a Tapas app without `NOVA_SECRET`, or, with a state folder, without a Mongo `NOVA_ANCHORS`, and says which.

**Code runs with its limits, and without the OS boundary where the host gives none.** Python blocks and own actions
(`nova/sandbox.py`) run in a fresh child process with an empty environment, time, CPU, memory and size limits and an audit
hook. Where `unshare --user --net` works (the laptop) the child also has no network and no privileges. Tapas runs apps under
Pod Security `restricted`, which may not allow that: there the child runs as the server's own user, so it could read the
server's secrets, files and database if it tried. The limits guard against runaway code, not hostile code. That is accepted
while the pod holds nothing worth protecting (sandboxing is deferred, issue #27); a model key or a Mongo password set as a
Tapas secret counts as something worth protecting. The self-check reports which it is: `nova selfcheck: note: sandbox:
boundary yes` or `boundary no`.

## The image and its start script

`scripts/tapas-start.sh` is the image's command. As any uid, with a read-only root, it:

1. starts mongod on `127.0.0.1` as a one-member replica set with auth, and makes its three users, while `NOVA_DATABASE` is
   unset (`scripts/tapas_mongo_setup.py`: `nova_app` read and write on Nova's database, `nova_anchors` with only find and
   insert on `nova_anchors.anchors`, `nova_backup` with the `backup` role; the passwords are made there and never shown);
2. starts SearXNG on `127.0.0.1:8888`. mongod and SearXNG are started with `env -i` and a short list (PATH, HOME, the locale and
   time zone, the cache and config folders, SearXNG's own settings path and key, and a web proxy if the pod has one), so
   they never hold `NOVA_SECRET`, `ANTHROPIC_API_KEY` or a database address;
3. loads the seed `NOVA_SEED` names into an empty database, or else runs `nova init --if-new` for `NOVA_OVERLAY`: the
   overlay's definitions in force and nothing else, no people and no records;
4. starts `nova serve --agents` on 8200 last, since Tapas counts the app ready once its port takes connections;
5. runs `nova selfcheck` once Nova answers, and on a stop stops it, then Nova, then Collabora, then SearXNG, then mongod.

Collabora (below) is started between steps 2 and 3, when the image has it, and waited for just before Nova starts.

`/tmp` and `/scratch` are emptyDirs, so they outlive a restart of the container within the pod. A start with its own mongod
is therefore always a clean one: it removes `/scratch/mongo` and `/tmp/nova-run` (the old keyfile and the users' data, whose
passwords are gone) and makes the replica set, the users and the organization again. With `NOVA_DATABASE` set, nothing of
the database is touched. A database kept in the pod is for staging and showing Nova only.

### Starting from a seed

A seed is an organization's whole state saved as data (`nova seed save <dir>`): its records, documents, workflows and
track, with no secret and no anchors, and the overlay and the modules it runs. With `NOVA_SEED` set, a start whose database is empty
loads it (`nova seed load`) in place of `nova init`.

- **Only an empty database is seeded.** With mongod in the pod that is every start, so the app comes back to the seeded
  state each time. With `NOVA_DATABASE` outside the pod it is the first start: after that the database holds something,
  the seed is not fetched or loaded, the log says it was skipped, and Nova starts on what is there. Nothing is
  overwritten. To seed again, empty the database yourself.
- **Set `NOVA_SEED_SHA256`** to the sha256 `nova seed save` printed, and only that seed is loaded. Without it the seed's
  own checks show that it is whole and agrees with itself, not that nobody rewrote it: whoever can write it can make it
  agree again, signatures' names included.
- **A seed that is missing, damaged, made by newer code or does not verify stops the start,** with words saying which,
  and the database is left empty, so the next start tries again. Nova never serves a failed load. A load killed half way (the container
  stopped in the middle, into an outside database) leaves its mark on the database, and Nova then refuses to start on it,
  saying so (`nova seed save` and `nova backup` refuse it too): empty that database (drop its collections, `locks` among
  them) and start again.
- **The seed's own overlay runs.** Its files travel in the seed, so no overlay folder need be in the image, and
  `NOVA_OVERLAY` does not replace it. **When that overlay holds code (`scripts/`), set `NOVA_SEED_SHA256`:** the code is
  whatever whoever wrote the seed put there, so an unpinned seed with code is refused. Only a seed that carries no overlay
  (saved before Nova kept it) is run on `NOVA_OVERLAY`, or on the image's overlay of the same name. The load never takes
  a place from the seed, connectors are only ever the image's own, by name, and a file the seed's manifest does not name
  refuses it.
- **The seed's own modules run,** in the version that was in force where it was saved, also one the image does not come with.
  **Set `NOVA_SEED_SHA256` for this as well.** Without it a module's copy in the seed runs only when a publisher this Nova
  trusts signed exactly these files (`nova/publishers.json`, or the file `NOVA_MODULE_PUBLISHERS` names), or when they are the
  files the image has. A copy that is not let in is dropped: the image's module runs if it is what was put into force, else
  the module does not run until it is reviewed and upgraded. If the image does not come with the module, or has an older
  version, the start stops, and the log says what would let the copy in. `nova seed check <seed>` says all of this for each
  module beforehand.
- **An image with a newer module** changes nothing by itself, on a database that is kept or with a seed that is pinned: the
  version in force goes on running, the newer one waits on the Modules page, and the log says so as Nova starts. With mongod
  in the pod, upgrade it, then export and set the new seed, or the next start is back on the old version.
- **An image that cannot run a module of the seed** (it needs a library the image does not have, or was written for a core
  older than this Nova still runs) still starts, with the log and the Modules page saying why that module does not run.
- The seed keeps the source's people as they were, unless an owner is named for it (below). The self-check writes
  nothing to a seeded organization.
- A load seals the track under this app's `NOVA_SECRET`. A seed holds real records and files: treat it as you would a
  backup, and never put one in a repository.

**Who the people are.** A seed carries each member with the Tapas name they had where it was saved. A load keeps every
one of them as it was, with their tokens, so a seed loaded on the same Tapas brings the state back as it was. The first-owner rule of
`NOVA_TAPAS_OWNER` acts only on a fresh install, which a seeded organization is not, so where the names differ (another
Tapas, or a seed from a Nova that was not on Tapas) name an owner:

    NOVA_SEED_OWNER=<member id>   NOVA_TAPAS_OWNER=<your Tapas name>
    nova seed load <seed> --owner <member id> [--tapas-name <Tapas name>]     # the same by hand

- That Tapas name is linked to that member, who must be a person who is switched on, a policy owner **and** a member
  admin. The member's id is the end of their page's address (`/team/<id>`); their name as the Team page prints it also
  does, if only one member has it (the log says who was linked).
- **Every other member's Tapas name is cleared** (and the hash kept of it for MCP calls, the owner's own old one
  included): those names no longer sign anyone in.
- **A cleared person cannot be given their old record back.** When they open Nova they are a **new** member (for Jo
  Tremblay, whose seeded record is `jo`, the new one is `jo-tremblay-1a2b3c4d`), in the groups their sign-in
  gives, if any. The old record keeps its history, its groups and whatever is assigned to it, has no Tapas name, and no page or
  command links a Tapas name to it. Hand its work on to the new member, and switch the old one off. To keep people on
  their own records, load on the same Tapas with no owner named.
- **Everything the seed carried that signs someone in is ended,** the owner's own too: every API and MCP token is
  revoked, and sign-in sessions, setup codes, passphrases and the portal's sign-ins are deleted. Access
  requests are deleted. So each API or MCP client, a `nova agents run --url` process and a separate portal
  process needs a new token. The agents that `nova serve --agents` runs (the start script's) use no token and go on
  working.
- The change is on the track as one `member.linked_at_seed` event: the owner's old and new name, the names cleared, and
  how many of each thing were ended.
- No member of that id or name, one who is not a person, is switched off, or is not both a policy owner and a member
  admin, or `NOVA_SEED_OWNER` without `NOVA_TAPAS_OWNER`, refuses the load: the database is left empty and Nova does not
  start.
- Like the seed, this acts only on a load into an empty database. On a database that already holds something, the
  seed is skipped and nothing is changed.

**An owner of their own.** With `NOVA_SEED_OWNER`, whatever the owner does is done under the name of one of the seed's
people. Where those people are examples, or worked for whoever made the seed, ask for a new owner instead:

    NOVA_SEED_NEW_OWNER=1   NOVA_TAPAS_OWNER=<your Tapas name>
    nova seed load <seed> --new-owner [--tapas-name <Tapas name>]             # the same by hand

- **The owner is a new member,** named by the readable part of their Tapas name (`ana-ng-1a2b3c4d` is Ana Ng) until their
  first visit gives their own name. They hold the organization's owner relation, and are in every group a person may be
  in, since nobody changes their own groups.
- **The seed's people are switched off** and nothing signs them in. What they wrote and signed stays exactly as it was,
  under their names.
- **Whoever came in by themselves stays as they were:** someone who joined, was admitted or was the owner where the seed
  was saved, and has a Tapas name no load linked to them. They keep that name, their groups, their agents, their work and
  their records. If the seed is from another Tapas, their name there signs nobody in here: switch them off on the Team page.
- **The agents and services of the seed's people stay on,** and the owner sponsors them. One that can reach something the
  owner cannot is switched off instead; the log names it.
- **What was theirs to do is the owner's:** the open work they had or were given, the draft records they keep (the fields
  that say who may edit a record, move it on, answer for it or work on it), their places in private spaces, and the
  settings that name a person. Each change of a record is a version of it that says why.
- **Some things keep the name they have.** A record that is signed as it stands keeps its owner field, because a change
  would make the signature read as given before it; the new owner revises such a record as a member of its groups.
  Finished records, and fields that say who did something, are history. Work that was about the person (their own reading
  of a document) is ended, because nobody else can do it.
- **Two people are still needed where a record's rules say so.** The owner approves alone what the seed's people wrote and
  sent, and changes to the organization's own rules. What the owner writes, someone else approves: share the app with a
  second person and give them the group.
- The track has one `member.owner_at_seed` event with all of it, beside an event for each change.
- **It may stay set.** An export of this same app has the owner as a member of their own. Such a seed is loaded as it is:
  nobody is made or switched off, no Tapas name is cleared, and nothing is ended. A seed whose owner was linked with
  `NOVA_SEED_OWNER` is not one of these: that member is one of the seed's people, and the owner is made anew.
- An owner who is in the seed as themselves, and is switched off there or is not both a policy owner and a member admin,
  refuses the load, and so do both settings at once and `NOVA_SEED_NEW_OWNER` without `NOVA_TAPAS_OWNER`: the database is
  left empty and Nova does not start.

**In the app's home folder** (no setting besides `NOVA_SEED`; an upload through Tapas is limited to 100 MiB). Set
`NOVA_SEED=seeds/staging` and upload the folder `nova seed save` wrote, as a tar, with Tapas's archive call
(`PUT /api/files/archive?path=seeds/staging`). The path is relative to the home folder: an absolute one, or one with
`..`, is refused. Nova only reads it.

**As one `.h5` file.** `NOVA_SEED` can name an HDF5 seed instead of a folder: `NOVA_SEED=seeds/staging.h5` (or an
`s3://<bucket>/<key>` that is the file). It is loaded as a folder seed is, with the same pin, checks and owner rules. The
image has h5py (what the `hdf5` extra adds); outside the image, steps 1b and 2 need `pip install 'nova[hdf5]'`. To move an organization onto powershift this way:

1. **Make the file**, either way:
   - a policy owner signs in to the source and chooses *Export everything* on its settings page (the download leaves out
     credentials: tokens, passphrases, sessions, sign-in codes and the hash of each member's Tapas identity); or
   - `nova seed save --hdf5 staging.h5` on the source, which copies every collection, credentials included, so keep it
     as you would a backup.
2. **Check it**, with no database: `nova seed check staging.h5` shows its digest, files, counts and that the track's
   chain holds, prints the sha256 to pin, and says which version of each module would run on the Nova that checks it (so run
   it in the image the app will have). A file that does not check is not worth uploading.
3. **Upload it** into the app's home folder (100 MiB at most; send it with the same archive call as a folder, `PUT /api/files/archive?path=seeds/`, so it lands in `seeds/`), or put it in the bucket
   (`rclone copyto staging.h5 <remote>:<bucket>/seeds/staging.h5`) for a larger one.
4. **Set** `NOVA_SEED` to its path (or `s3://` address) and `NOVA_SEED_SHA256` to the sha256 from step 2. Where the
   Tapas names differ, also name an owner (`NOVA_SEED_OWNER` with `NOVA_TAPAS_OWNER`, "Who the people are", above), or ask
   for a new one (`NOVA_SEED_NEW_OWNER`, "An owner of their own").
5. **Restart the app.** The start loads the file into the empty database; read the log for the load, the owner link
   and the self-check. Anyone who needs a token gets a new one after an export.

Two cautions:

- **With mongod in the pod, every restart reloads the seed**, because every start is a clean database, and that includes
  restarts nobody chose: an idle stop, a redeploy after a settings change, the pod being moved. Whatever was done in the
  app since the last start is gone, and each cycle ends tokens and passphrases again. Export before any restart. Changing
  `NOVA_SEED` is itself a restart, so the order is: export, upload, set `NOVA_SEED` and `NOVA_SEED_SHA256`, restart.
- **Remove `NOVA_SEED_OWNER` when `NOVA_SEED` names an export from that same app.** Naming an owner clears every other
  member's Tapas name, so they no longer reach their own records, and come in as new members.
  Without it, everyone signs in to their own record as before. (An export carries no tokens or sessions: they are
  written empty, so nothing is ended by the load.) `NOVA_SEED_NEW_OWNER` may stay: it changes nothing in such an export.

**In the bucket** (for a larger seed). Put it beside the backups, or in a bucket the same key pair can read, and set
`NOVA_SEED` to its address: `s3://<bucket>/<folder>/` (ending in `/`) for a seed folder, `s3://<bucket>/<key>` for a seed
that is one file.

    rclone copy ./staging-seed <remote>:<bucket>/seeds/staging
    # NOVA_SEED=s3://<bucket>/seeds/staging/

The start fetches it with the image's rclone, using `NOVA_BACKUP_S3_ENDPOINT` (empty on AWS), `_REGION`, `_PATH_STYLE`,
`_KEY_ID` and `_SECRET` (the bucket is the one in the address). The keys are handed to rclone in its environment, never
on a command line or in the log. It is downloaded under `/scratch`, and removed once loaded.

### Collabora in the app

The document page shows a `.docx`, `.xlsx` (and the other office files) live, with no download, in Collabora Online
(CODE) running inside Nova's own pod. `coolwsd` listens on `127.0.0.1:9982` only; the browser reaches it through Nova at
`<prefix>/cool/...` (document control's `lib/coolpass.py`: a checked pass-through, websockets included), so the app still has the one
port and the one address Tapas gives it. It takes WOPI calls from Nova on loopback. Viewing is what is in: a field is
edited together only where its type says `office = true`. The pages and the pass-through are the document control module's
([dms.md](dms.md)): an organization without it, or whose new version of it is not approved yet, offers the file to download.

- **The build argument.** `docker build --build-arg NOVA_COLLABORA=0 .` leaves Collabora out entirely: nothing is
  fetched or installed, there is no `/etc/passwd` link, and the start script and the self-check say nothing of it. The
  default is 1. The packages are pinned (`coolwsd` 26.04.7.1-1, `collaboraoffice` 26.04.7-1, `code-brand` 26.04.7.1-1, from
  Collabora's signed apt repository; the keyring is pinned by checksum) and the versions are checked after the install.
- **The switch.** `NOVA_COLLABORA_IN_POD=0` turns it off in an image that has it. It also needs `NOVA_PUBLIC_URL`, whose path
  is coolwsd's service root. If coolwsd cannot start or does not answer within 90 s, the log says why
  (`nova start: Collabora is off: ...`), Nova starts without it, and its office buttons stay off. The self-check says the
  same as a note (the check is document control's), and, when Collabora is in the pod, checks that coolwsd answers on loopback and that its discovery offers
  to view `.docx`, `.xlsx` and `.pptx`.
- **How it runs under Tapas's limits.** As the pod's uid, with no capabilities, `no-new-privileges`, a read-only root and
  tmpfs only on `/tmp` and `/scratch`: coolwsd keeps documents apart with Landlock and seccomp (`security.capabilities=false`).
  Its forkit insists on a user named `cool`, so `/etc/passwd` in the image is a link to `/tmp/nova-passwd`, which each
  start writes with a `cool` line for the pod's uid. The proof key that apt makes at build time is removed (every copy of
  the image would share it); each start makes a fresh one. The first-run "Explore the new ..." dialog is off: `home_mode.enable` is the setting that does it in CODE 26.04.7.1
  (the page then says `data-auto-show-welcome="false"`); the `welcome.enable` key changes nothing there.
  Its short tour of the screen ("Welcome to Collabora Online ...") starts unless the browser's stored preference
  `<kind>.onboardingTourSeen` is set, so Nova's editor page sets that (for text, spreadsheet, presentation and drawing)
  before it opens a document, which works because Collabora is on Nova's own origin here. (Since 26.04.7 coolwsd has a
  setting for it as well, `welcome.onboarding.enable`; Nova does not use it.)
- **Memory.** About 0.5 GB idle and 150 to 300 MB for each open document. A medium pod size is enough.
- **Licence.** CODE is MPL-2.0 and a development edition: in `home_mode` it is capped at 20 connections and 10 open
  documents. Production needs a Collabora subscription build, and shipping the
  name needs Collabora's trademark permission. Both are settled before production.

### Running the image outside Tapas

The image's own command, user (`100000:100`) and state folder (`NOVA_STATE=/tmp/nova-state`) are Tapas's. Docker Compose
and Helm (`deploy/`) do not use them: each runs `nova` as its own command (`serve`, `agents run`, `init`), sets its own
`NOVA_STATE` (`/state`), `NOVA_DATABASE` and `NOVA_ANCHORS`, and brings its own MongoDB. The image holds no volumes, so
those are mounted and, in Compose, their owner is set to `100000:100` once (the `state-owner` service). A second service
that runs Nova from this image (Compose's `agents`) must set the same `NOVA_STATE` as `hub`, or it would make a sealing key
of its own.

mongod, SearXNG, rclone, Graphviz and the rest of the image are not part of Nova's runtime (which is the standard library, pymongo,
pypdf and mypy), and nothing of Nova depends on them.

### The icon and the card picture

Nova's mark is a nova drawn as a cartoon: a pink shock ring round blue layers and a white core, tilted, on a starry
sky. Every page links it as the browser tab's icon (`/static/nova.svg`, the file `nova/web/mark/nova.svg`, read into
`ICON_SVG` in `nova/web/assets.py`, under the app's prefix like any other link). The app's card in Tapas shows a picture
only where the Tapas has thumbnails on (powershift does: its `/api/openapi.json` lists
`/api/workspaces/{name}/thumbnail`). The picture is `deploy/tapas/nova-card.jpg` (960x540), drawn from
`deploy/tapas/nova-card.svg`. On powershift a holder of the owner account uploads it on the app's page; on the twin,
`scripts/tapas-local.sh` sets it with each deploy (or alone: `scripts/tapas-local.sh card <app>`). An agent's
token can't set it on an app that holds a secret, so it is the owner's upload.

## The self-check

`nova selfcheck` is how a person or an agent who cannot open the app learns that it works: its result is in the app's
log. At the first start, and every hour after (a tick of `nova serve --agents`, the read-only checks only), one of:

    nova selfcheck: passed (commit <sha>)
    nova selfcheck: failed (commit <sha>)
      <check>: <what is wrong>              one line for each check that failed
    nova selfcheck: note: <check>: <text>   something worth knowing that is not a failure

The checks: Nova answers on its port; a request with no viewer is a 401; MongoDB is a replica set and completes a
transaction; the anchors store answers; each secret Nova expects is set (named, never shown); the prefix (whether a request
has come through the gateway yet, and whether its prefix matched `NOVA_PUBLIC_URL`: a difference fails); the installed
modules run as they were reviewed (a newer version that waits for review is a note, not a failure); SearXNG answers JSON;
when Collabora is in the pod, coolwsd answers on loopback and its discovery offers to view `.docx`, `.xlsx` and `.pptx`; Anthropic's
host answers a TLS handshake (no key sent). The server tells the check its prefix and its modules on `/api/selfcheck`. That endpoint exists only in Tapas mode,
and answers only a request from the same machine that carries this start's token: `nova serve` makes a random token at
each start and writes it to `selfcheck.token` in the state folder (mode 0600), and the self-check, the same user in the same
pod, reads it and sends it in `X-Nova-Selfcheck` (compared in constant time; anything else gets a 404, as if there were no
such endpoint). A loopback address alone is no proof, since behind a proxy or beside a sidecar every peer is loopback.
Outside Tapas mode the checks that need the endpoint (modules and prefix) have nothing to ask and pass quietly.

The check only reads. It writes no record, access request or pick, sends no `X-Tapas-*` header, and renders no page as
anyone. Nothing it writes holds a secret's value or a record's content.

## Backups

`nova backup <dest>` copies the database, its files and the anchors, and runs as the backup user (`NOVA_DATABASE` set to
`NOVA_BACKUP_DATABASE`'s address): it opens the database read-only, makes no index and writes no event. Putting a backup on
the track is the scheduled backup's job, which runs inside the server as the app's own user (a later phase). `nova restore`
is run from a developer's computer, against a scratch database first.

## See also

- `docs/tapas-laptop.md`: the local Tapas twin, the laptop's Mongo and S3, and `scripts/tapas-local.sh`.
- `docs/plans/nova-in-tapas.md`: the plan, its phases and its checks.

**Approving alone.** The first owner is a policy owner and member admin, in every group a person may be in, so they give those groups as any member admin does. A group that approves changes or manages members, and any that reaches further than whoever gives it (for an owner who has left some groups, or came later), waits for a second policy owner, and the owner may approve it alone: on the request, "Approve alone, as the organization's owner", with a reason that is signed and marked on the track. That is how a second director is made. Whoever holds the server and the track's secret can still give a person a policy owner's role with `nova owners recover --grant <member>` (`NOVA_SECRET` set) when the owner is gone.

**The organization's key.** A new organization's lists may name nobody yet, so its first owner also holds its key. While they are signed in on a page themselves, they may see, make, change, move and start everything, whatever the lists say, put themselves in groups, and approve alone with a reason. A chat, a token, an agent and an automation never have it, and a private space or a record that somebody limited stays shut to them. The History and the track say what was done with the key where the lists would not have allowed it. Settings > Organization says who holds it; the holder hands it over or puts it away there. After that only whoever holds the server and the track's secret gives it, to one person: `nova owners key --give <member>`, which is also how an organization that was there before gets one. A seed carries none.
