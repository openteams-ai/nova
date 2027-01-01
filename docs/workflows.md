# Writing workflows

A workflow is how the organization does one piece of work, written as JSON (`workflows/<id>.json`). It is about one **record** (a renewal
request, a test result, a job), and it is written as that record's **states** (where the record stops, and the work
done there) and the **edges** between them (the ways on, and the automations that run on the way), the way an issue
tracker writes a workflow. Work is done by **groups**, never by named people: the groups that may take the way out of
a state are the ones whose members may do the work there. Whether a person or an agent does it depends on who is in
those groups and on the rules below. The workflow's text says what happens; **who** may start it and take each way out
is the organization's own, in its `access` lists (see "Who may start it and who may take a way out").

> A list of `steps` with `after` is not a way to write a workflow, and is refused wherever one is read. Write states
> and edges.
>
> A workflow's text has no comments (JSON has none, and a `#` comment in an old TOML workflow is refused): explain a
> state, an edge or its work with `"remark": "..."` (a list of lines for more than one line). A remark is read and
> dropped where the text is parsed, so no check, page, compiled definition or agent sees it. Changing only remarks or
> layout says the same thing, so it needs no approval (see [overlays.md](overlays.md#definitions-are-json-with-remarks-and-no-comments)). TOML workflows still load
> for one release (with a notice); `nova overlay convert` writes them as JSON.
> Nova still compiles a workflow to steps internally (`nova/states.py`, `compile_states`), so runs, their
> history, analytics and the BPMN export read as before.

```json
{
  "id": "contract-renewal",
  "title": "Contract renewal",
  "record": "Contract",
  "summary": "A client asks for a renewal...",
  "trigger": {
    "event": "renewal.requested"
  },
  "new_record": {
    "status": "draft",
    "service_text": "{{input.service}}"
  },
  "input": [
    {
      "name": "service",
      "type": "string",
      "required": true
    }
  ],
  "start": {
    "to": "requested"
  },
  "state": [
    {
      "id": "requested",
      "label": "Requested",
      "tone": "active",
      "work": [
        {
          "id": "decide",
          "title": "Decide on the renewal",
          "kind": "gate",
          "signer": "person",
          "meaning": "I have reviewed this renewal and I am responsible for the decision"
        }
      ]
    },
    {
      "id": "renewed",
      "tone": "done"
    },
    {
      "id": "declined",
      "tone": "done"
    }
  ],
  "edge": [
    {
      "id": "renew",
      "from": "requested",
      "to": "renewed"
    },
    {
      "id": "decline",
      "from": "requested",
      "to": "declined",
      "do": [
        {
          "id": "tell-declined",
          "action": "message.send",
          "params": {
            "to": "{{run.subject}}",
            "body": "Your renewal was declined: {{decide.comment}}"
          }
        }
      ]
    }
  ]
}
```

In this example the `id` is lower-case letters, digits and dashes; `record` is the record a run walks (required: see "The
record" below); `trigger.event` is an event that starts it (`POST /api/events`), and a person may start it by hand
or through the API when the organization's Start list for it names a group they are in, either or both; `new_record` is optional: a workflow started on what the record
is about (a client) makes its own record from it; `input` is what the starter gives, with the same field types as work
fields.

### Who may start it and who may take a way out

A workflow's text names no groups. The organization's overlay says who may do what in its `access` section
([overlays.md](overlays.md#groups-schemes-and-access)), keyed by the workflow's id and the edge's id:

```json
{
  "access": {
    "workflows": {
      "contract-renewal": {
        "start": ["front-desk", "client-portal"],
        "exits": {
          "renew": ["manager"],
          "decline": ["manager"]
        }
      }
    }
  }
}
```

- **Start** is the list of groups that may start the workflow by hand or through the API. An event or a schedule starts a
  run whatever the list says.
- Each **exit** (an edge out of a state) has a list of groups that may take it, by choosing it or by finishing the work that
  leads out that way. An exit with no list of its own is taken by the groups on the Move list of the workflow's record
  type, as the permission specification its space follows says ([spaces.md](spaces.md#how-a-space-works-its-specifications)).
- A list may name `everyone` (every person, never an agent). An exit whose only taker is `everyone` leaves its step with no group: every person is offered the step in their inbox and may take it, as far as the record, `not_by` and an assignment allow.
- The work in a state is done by the people (and the agents, where the work allows them) in the groups that may take the
  exits out of the state. They are also who can be picked for it.
- Nova warns, in plain words, about a Start list nobody is in when nothing else starts the workflow, and about an exit nobody may
  take. A change to these lists is proposed and approved by a second policy owner (or by the organization's owner alone), apart from a change to the workflow's own text.
- **Open work goes by the lists as they are.** When a list changes, the open work of its state waits for the groups that may take it now. Whoever
  has some and may take none of its ways out any more no longer has it, and is told; what was written so far stays with the work. Whoever approves the
  change reads first how much open work goes to others, and how much nobody could do any more, which refuses nothing: such work waits, and the policy
  owners are told. An upgrade of the organization's overlay that changes a list does the same, and says afterwards what nobody may do. A new version of the workflow's text
  changes no list, and work that is open goes on by the version it began with.
- A scope, `not_by`, `only_by`, a signature's groups and the rules for agents still limit who may take an exit; they are extra
  limits and never give anyone more than the lists do. On the Access tab, a way taken by hand with an `only_by` of its own
  says who that leaves it to, beside its list ("Only its owner or the Document controller group may take it").

A workflow that still says `trigger.starters` or a `role` on its work is refused where it is read, with a message that says where
to write them now: the Start list and the lists of the exits out of the state, in the overlay's `access`.

### One open run at a time

```json
{
  "trigger": {
    "one_open_per": "record",
    "allow_duplicate": true
  }
}
```

`one_open_per` is `"record"` or `"input.<name>"` (one open run per value). `allow_duplicate` is optional: the starter may
confirm "Start another anyway".

With `one_open_per`, starting the workflow by hand (the start form, a calendar slot, the API) while another open run
of it has the same value (the same record, or the same value of that input) is refused in the same transaction that
would start it, so pressing Start twice, or two people taking the same call, starts one. The refusal names the open
item: its key with a link, who holds it and the work it is at (to whoever may see it). Only with `"allow_duplicate": true` does the form offer **Start another anyway** (the API: `"allow_duplicate": true`); otherwise there is just the
link. A record's page does not offer a workflow with `"one_open_per": "record"` while a run of it is open there (unless `"allow_duplicate": true`). An event or a schedule always starts its run: a request that came in is never dropped. An empty value is never
a duplicate. Forms also post once: a second press while one is being sent does nothing.

### Cancelling a run

Whoever started a run, or a policy owner, may cancel it. Two settings change what a cancel does:

```json
{
  "cancel_by": ["manager"],
  "on_cancel": [
    {
      "id": "tell",
      "title": "Tell the client and the manager",
      "action": "message.send",
      "when": "cancel.reason != ''",
      "params": {
        "to": "{{run.subject}}",
        "body": "Your renewal was cancelled: {{cancel.reason}}"
      }
    }
  ]
}
```

- `cancel_by` lists groups. When someone claims work for one of them, cancelling passes to that group. From then on,
  only someone in it, or a policy owner, may cancel the run. Before anyone has claimed such work, the usual
  rule applies. `Engine.cancel_refusal(actor, run)` gives the reason in words, or None, so a page can leave out a
  Cancel button that would be refused.
- `on_cancel` actions run in the transaction that cancels the run. They are written like an automation's `action` and
  `params`, with an optional `when`. Their placeholders can also read
  `cancel.reason` and `cancel.by` (the canceller's name). They run inside the cancel. If one fails, the cancel is
  refused ("it cannot be cancelled now: 'Tell the client' did not go through (...)") and nothing of it is kept, so
  nobody is left untold.
- The run's record goes where its type's `abandoned` says for the state it is in (back to a draft, closed, or it
  stays where it is), unless other work on it is still open. See "What the type says, and what its workflow says".

## States and edges

`modules/dms/workflows/` and `modules/sbir/workflows/` hold worked examples.

- **`start`** is the edge a record enters by: `to` (the state it enters), an optional `label`, and automations of
  its own (`do`). A run that starts on its record again (a corrected result) enters by it too. `"open": "<id>"`
  names one of its automations that makes a record (`record.create`, or a module's action whose answer holds the
  `reference` of what it made, as Use this template's): the person who started the workflow from its
  form lands on that record's page, once it is made and when they may read it, instead of back where they were.
  `"makes": "<id>"` is for a workflow about a record that is started with none, by the clock or by hand: it names the first of those
  automations, whose answer holds the `reference` of the record it made, and the run is about that record from then on. When the answer
  has no `reference`, or says `"made": false`, nothing is to be done and the run ends there. A run that is started on a record passes it over. The record that
  step makes is that run's: where the type's usual workflow, or the one the space's specification gives it, is this one, no second run starts
  about it. The workflow can say that only it makes them (`only_makes`), and that it is their usual one (`usual`).
- **A state** (an item of `state`) is where the record waits. It takes `id`, `label`, `tone` (`active`, `attention`,
  `done`...), `phase`, `help`, `work` and `terminal` (the work on its record is finished there, below). Its id is what the
  record says while it is there (its `status`); its label and tone are what the record page shows. `phase` is optional: a few words for the stage of the workflow the state belongs to, the same words
  on each state of it. The record's page then draws the phases in place of the states, so a workflow with many small
  steps reads as a few stages. A phase made only of Nova's own automations is not drawn.
- **Its work** (the `work` list of a state) is what is done while the record is there. It is either **a person's** (`task` or
  `gate`: an agent may do a task; a decision is signed, so it is offered to people only, never to an agent, whatever its `signer` or `agent_criteria`) or **automated** (`automation` or `wait`), and both only where they are done in order (`in_order`, below). Several pieces
  of work may each have their own `when`: the ones that hold are done (a critical result's review is urgent, any
  other is not). Work takes any key a piece of work can have (see [Work and automations](#work-and-automations)),
  except `after`, `outcomes` and `state`, which the workflow works out from its states and edges.
- **A state says where the record is.** It is not there to run a script or to go round: a script that has to run before or after someone's
  work, and work that repeats, belong inside the state (see "Work inside one state" below). A record that is being filled is in one state,
  "Being filled", however many parts there are.
- **An edge** (an item of `edge`) is a way out of a state: `id`, `label`, `from`, `to`, `when`, `gates` ([below](#gates-what-has-to-hold-before-a-record-takes-a-way-out)), `help`, `main`, `screen` ([below](#a-screen-on-a-way-out-or-on-work)) and `do`. **People
  choose the edge, never the state it leads to.**
  - From **a person's state** with several edges out, the work's outcomes are the edge ids, in order, shown as one
    button each, labelled with the edge's `label`. Later work reads the choice as `<work>.outcome` (the edge id). An
    edge's `when` decides whether it is offered at all: "File as normal" only when the supplier, the sort and the range
    check all call a result normal. With one edge out, the record takes it once the work is done. A gate decides
    between edges, so a state with a gate has more than one edge out.
  - `"main": true` marks **the main way on**, the one button a record's page draws filled (core 1.126). It is said of one edge
    out of a state (of more only when each has its own `when`). Without the mark, the only edge that goes forward is the main
    one: not one back round a loop, not one to a side end (tone `ended`), and not a side step from which every way leads back
    here. Where several go forward and none is marked, or the work is finished in the state (`terminal`), no button is
    filled: Nova does not guess which is meant. `"main": false` says that an edge is never the main one. A type whose records
    people move by hand says the same on its `lifecycle.transition` (`"main": true`).
  - From **an automated state**, the record leaves by itself, by the first edge whose `when` holds once the work is
    done. Only the last edge may go without a `when`, as the otherwise. There an edge's `when` routes the record.
    The choice is made once, before any edge moves the record (by a step `<state>--route`, whose output `edge` the
    edges' steps read), so an edge whose automations change what the conditions read never sends the record down a
    second edge.
- **Edge automations** (the `do` list of an edge, any automation) run as the record moves along the edge. Each waits for
  the from-state's work and for every earlier automation on the same edge, so one that fails stops the edge: the
  later ones do not run, and the record does not move. What already ran stays done and is listed as done in the
  record's History; the record's page says plainly that the record did not move, and its Stuck box says what
  failed. An automation that should run whatever happens before it says `"run_anyway": true`: it then waits only
  for the earlier ones it names in `after` or whose output it reads (`{{x.y}}`, or `x.y` in its `when`). The
  record moves once they have all run, also where it is the only way out of a task's state (core 1.332). A version that
  was in force before that keeps the order it came into force with (its record moves as the task ends, and the
  automations run after): the next version gets the new order, its approver reads "The record now moves after the
  automations on the way …", and the automation's details say "Before the record moves" or "After the record has
  moved". A way taken by hand that is not a task's way out is made first.
- **Moving by hand along the one way out of a task's state.** The move is offered and asked as for any way: its
  gates, the Move list, the fields its window asks for, its comment and, where it is signed, the signature. Asking for it
  does the task; the record moves once the way's automations have run, as whoever asked, with their comment and the
  fields they gave, and the page they are sent to (or the chat's answer) says where the record is, or which automation it moves after. If the
  record was changed meanwhile the move is not made and the task is open again, saying who changed it: where the way is
  signed, any change of what was signed counts, also one the way's own automations made; else only a change by somebody
  or something other than the way's automations. A refusal opens the task again too (below), and an automation that
  fails stops the way until it is tried again. An own action on the way runs after the click, as everywhere. A way that
  may send the record elsewhere or refuse (`to`, `on_fail`, `refuses`) is not taken this way unless it is signed. A task
  done by its own form, a board's card or the chat, rather than by a move of the record, moves it as Nova's automation
  once the automations have run, with the fields the way asks for. An automation may have its own `when`: it runs only on this edge, and only then.
  The editor shows "Also waits for" with each earlier automation ticked, and "Run anyway when an earlier automation
  fails" unticked.
- **An automation may refuse the answer.** With `"refuses": true` an action that fails refuses the answer that took the edge, in its own words: an export that
  cannot be read, a form that is not released yet. Nothing of the answer is kept, signed or moved, and the work stays open with whoever gave it, who reads why
  in the dialog. It is for an edge out of a person's or an agent's work, and goes with no `to`, `on_fail`, `unread` or `run_anyway`. A block and an own action
  run after the answer is taken, so they cannot refuse it this way.
- **An own action may refuse what it is given.** One whose definition says `"refuses": true` may answer `{"refuse": "words"}`
  ([customizing](customizing.md#refusing)). On a way out whose move comes after its automations, the work that was answered is then open
  again for whoever answered it, with the words on the record, their answer in its form and a notice; a signature given for it counts no
  longer. The way's automations all run again after the next answer. It is so only while nothing is out yet: the record has not moved, and
  no earlier automation of that way wrote, sent or started anything. An automation that did stands for a failed step with those words
  ("Try it again"), and the check of a proposal says to put the refusing one first. A step of an agent's is given back to it three times.
  Anywhere else (a state's own automation, a schedule, a button) a refusal is a failed step with those words.
- **Every way out changes the state.** An edge, a diversion or an `on_fail` that leads back to the state it leaves is refused in a new version of a workflow
  (one in force since before still runs). What looked like a move to the same state is one of these: a try that came to nothing (`refuses`), a list of pieces done one
  after the other (`subtasks`), a script before or after someone's work (`in_order`), or a state that has no name yet. Loop back to an *earlier*
  state only when the record is there again: a send-back, or a submission that is scored again.
- **A move is checked before anything runs.** When a person's work (or a decision) chooses an edge, the move
  that edge makes is checked, before the edge's first automation runs and before anything is signed, against the
  record as the move would leave it: the answer, and the fields the edge's automations will write when their value
  is made of what the answer gives (a `record.update` of the run's own record whose `set` reads `{{work.field}}`).
  A required field that would be empty (spaces say nothing) is refused in the dialog in words, and nothing ran.
  What an earlier automation of the edge makes, or an action that may write any field, is not known first: the move
  is then refused, if at all, when it is made. When a move still fails, the Stuck box asks a policy owner for the
  missing required value and tries again with it.
- **A diversion** is an edge automation with its own `to` and `when`: when it runs, the record lands in that state
  instead of the edge's `to` (where the last diversion that ran sent it). To always send it there, make it the
  edge's own `to`.
- **A failure that must not move the record on** (an email the outbox refuses, a screen that cannot run): give the
  automation `"on_fail": "<state>"`. If it fails, the record goes to that state instead of along the edge, the
  edge's other automations that wait on it and its move are passed over, and the run goes on from that state's
  work (give it an edge out, such as "followed up another way"). Whoever is told hears where the record went; the
  step is not tried again. Without `on_fail`, a failed automation holds the record where it was until a policy
  owner retries it. When the state it names is a stop inside a status (a state
  the record's status field has no value for), the run goes back round to it, as for an edge back below.
- **An edge back** (a send-back: an edge to a state the record has already been through) is a loop. What counts as "already been through" comes from the graph: a depth-first walk from the start's state (and the states its automations divert to), along the edges as they are written, finds the edges that go back into a state the walk is still inside of: those are the loops. An edge that enters a cycle from a side branch, or joins two branches, is a way forward. The order the states are listed in does not matter (a new state added in the diagram goes after the state its first way in comes from, only to keep the list readable). Where it lands
  decides what happens next:
  - *To a state the record's status has a value for*, the move changes the status, the run ends there, and a new
    run takes the record up in that state. A send-back resumes where it was sent: when that state has work of its
    own (a request returned to its manager's review), the new run starts in that state with its work, not at the
    start edge, so the start's automations and screening do not run again. The person picked in the move dialog
    holds that work in the new run. A send-back to the state the start edge leads to is walked from the start edge,
    as a first pass is.
  - *To a stop inside a status*, or from such a stop to the status it is inside, the same run goes back round to it. The record's status goes back to the status
    the stop is inside, by the edge's own move (named for the edge, such as "Send back to the SME"). The work of
    the stop and of every state after it is open again, while its outputs so far are kept. The work before the
    stop, and the start's automations, do not run again: there is one run, and the record's History tells each
    time round within it. A workflow may have any number of loops, one inside another or sharing states: going back starts only the
    work of the state gone back to, and later work starts when the record arrives there again. Only a change of status from outside the run (a person's move, or another workflow's)
    ends the run and starts a new pass.
- **A workflow that only acts** (a sweep that must never move its record) has a `start` with automations
  (`do`) and no `to`, and no states or edges: the run ends once they are done. It may be started by an event as
  well as by hand or the clock: `"trigger": { "event": "record.transitioned:Task" }` with a `trigger.where` over the record starts
  one for each record that move concerns, and it only acts on it (for example a workflow that, when a task is completed, closes the groups above it, moving each by its own workflow's edge).
- **Marks** say what a state means, whatever it is called (core contract 1.281). They are Nova's, few and fixed: **finished**
  (`terminal`, below), **in force** (`"in_force": true`: the one people work from, so a revision keeps the last one in force
  shown; one state of a workflow), **locked** (`"locked": true`: people change nothing there but the state) and **put aside**
  (`"put_aside": true`: locked, left out of trees and lists of the work, and no way leads out of it). In the workflow editor
  each is a switch on the state: **It is finished**, **It is locked**, **It is in force**, **It is put aside**, **It is
  final**. A type written before that still lists states says the same of them (`in_use`, `locked`, `gone`):
  where a workflow marks nothing the type's counts, a lock or a putting aside the type says is never taken away, and a
  workflow's `in_force` must agree with the type's `in_use`. Code asks `Hub.marked(record, mark)` or
  `RecordType.is_marked(state, mark)`, never a state's name.
- **Final** (`"final": true`) says that nothing changes a record there any more: not a person, an automation, an action or an
  upgrade step. It is finished and locked, no way leads out of it, and a new version that takes the mark, or the state, away
  while records are there is refused.
- **When the work is cancelled.** An edge with `"on": "cancelled"` (`{"id": "drop-review", "from": "review", "to": "draft", "on": "cancelled"}`) is Nova's: it takes it when the record's work is cancelled and no other work on the record is open, unless a gate of another way to the same state does not let whoever cancels. No person is offered it, and it takes no gate, condition, screen or automation. A state with no such edge keeps its record. Where the record type says `abandoned` too, the workflow's edge counts.
- **What a state does to what is kept in the record** (`"contents"`, on a workflow about a type with a `package`): `open` (it
  can be changed), `locked`, `frozen` or `let_go` (each record goes its own way again); a state that says none is `open`.
  `"contents_go_on": true`, beside `"contents": "open"`, lets what is inside follow its own workflows meanwhile. A package in
  a state its workflow does not have, or whose type has no workflow in force, keeps what is in it locked. Who proposes a
  workflow, and who approves it, reads where none of its states locks a package, no way asks for its signature, or a signature
  can be given in none of its states. In every state
  but an open one the record's own fields are written by its workflow alone. `"signatures": ["…"]` lists which of the type's
  signatures may be given there; where any state of a workflow says it, a meaning none lists is given nowhere.
  An entry may also say who signs: `{"meaning": "…", "by": ["<group>"], "not_by": ["record.editors"]}`, the same wherever
  the meaning is given. `by` is always said (`["everyone"]` for anyone who may read the record); a group it names has to be
  one that is there. The workflow's `by` and `not_by` count for the meanings it says them of; any other keeps those the type
  says. From the first approved version that says who, what a version lists nowhere is given nowhere (no meaning becomes
  words of one's own), and a meaning it brings needs no `signature` on the type. A record is signed as the workflow it
  follows says, where an approved version of that workflow says who, or the version the record follows has an empty list;
  else as its type's usual workflow or the type says. The shipped types say no signatures of their own: a type has those the
  usual workflow of it, or of the nearest type above it, says who signs (so a type under it adds signatures and never changes
  one), and keeps the ones its module's earlier versions said. What an organization's own type says of who signs counts
  against a module's workflow, until a workflow of the organization's own says it. A signature a type gives a power to (`power`), that moves the record
  (`moves_to`) or asks its readers (`readers`) stays the type's alone to say. Whoever approves the workflow reads who may
  sign what, in which states, and what changes. Because a type under another, or a record on a second workflow, may go by
  words said elsewhere, the review of a workflow's version, of a type's, of a module's upgrade and of a workflow not used here
  names every type and workflow whose signers change. A signature given stays given.
- **A package's signature** is the one that covers what the package holds. A state's entry says which: `{"meaning": "…",
  "by": ["<group>"], "covers": "contents"}`, one meaning in a workflow, said with who signs it. What is signed with it names
  each record held, with its version, and whoever wrote what is held counts as a writer of the package until it is signed.
  It is asked by a gate on each way into the state: `{"gate": "signed", "count": 1, "meaning": "…"}`. Where one way in asks it,
  every way into that state does, a change of workflow included. A type's `package.signed` says the same and is no longer
  written: a type that says none has what the usual workflow of it, or of the nearest type above it, says, or what its
  module's earlier versions said. What an organization's own type says counts against a module's workflow. Whoever approves
  a workflow reads when a signature starts or stops covering what is held.
- **Moves made by hand** take `screen` as other ways do, `"asks": ["<field>"]` (fields the move's dialog asks for and may
  be left empty), `"only_by": {"fields": ["<member field>"], "roles": ["<group>"]}` (whose the move is: whoever a field names,
  or a member of a group, whoever holds the work of the state), `"writes": "<code>"` (what the move fills in; a code that is not
  there is refused when the workflow is proposed), and
  `"escalation": true` (the organization's escalation group may take it as well as whom its gates name). An edge with
  `"out_of_use": {"on": "<date field>", "by": "<reference field>"}` leaves a record out of use. An edge with
  `"drop_revision": {"clear": ["<note>"]}` leads back to the state in force: taking it drops the revision being written, its
  gates (`named-in` and `in-group`, in one `any`) say who may, and no work or move takes it.
- **Who edits and comments there** (`"edit_by"`, `"comment_by"`) takes away from what the permission specification gives, and
  never adds. A person passes the specification, limits and the record's own permissions first; then the state may refuse.
  `"edit_by": {"fields": ["keeper"], "roles": ["editor"], "authors": true, "work": ["revise"]}`: while a record is there only
  whom a member field of it names, a member of a group, whoever has written it, or whoever has open work of one of those steps
  edits it. `"comment_by": {"work": ["approve"], "roles": []}`, on a locked state: those it names, if the specification lets
  them comment, open its file and comment in it (the words are unchanged, and it stays locked); comments on the record's page
  stay the specification's. Where a type's lifecycle still says the same keys, a record passes both. A new version that changes
  either says so to whoever approves it, and the permission specification's page says it by state.
- **A step inside a state** (`"within": "<state>"`): the record says the outer state while the work is in this one, one level
  deep, and the marks are said on the outer state. A step may say `"terminal": true` itself, where the work ends there while
  the record goes on saying the outer state (core contract 1.352). A state whose steps have the ways out
  needs none of its own, and the work on a record there is not finished.
- **A way only Nova takes** (`"by_automation": true` on an edge): only an automation makes the move; it is offered to nobody, a
  person or an agent who asks for it is refused, and its `gates` and `when` are asked. Its `help` says when it is made, and is
  what a page says where the move is listed as one that can't be made (`Nova makes this move: when …`).
- **A workflow with no work and no automation** starts no run: its records are moved by hand, or by others' automations.
- **`"terminal": true`** on a state says that the work on its record is finished there (core contract 1.127). It is said, never
  worked out from the state's colour or its ways out. It does not say that nothing may change (that is **final**, above), nor that no edge leaves it: a released document is finished, and one that is revised is a draft, open again. A new
  version of a workflow is refused, in words that name the state, until
  - at least one of its states is marked (a workflow that only acts has none);
  - every state with no edge out is marked, or given a way out. The one its records are made in is not asked of, where their type has a
    move of its own on from there: a workflow that begins later and sends a record back there ends, and nothing is finished;
  - no marked state holds work for anyone: only a `wait` may stand in one, until something takes the record on.

  Everything that asks whether a record is finished asks its type (`RecordType.is_terminal`), which has the marks of its
  workflow and those of the type itself: the notices about it, a wait for it (`each_closed`), a count of those done. The state's
  colour is for the eye. A workflow in force since before the mark goes on as it was, and its states with no edge
  out count as marked; the next change to it marks them.

  In the workflow editor it is a switch on the state, **It is finished**, and the state's box says "finished". A new
  state with no way out asks for the tick, or for a way out, before the workflow can be proposed.
- **Moves taken by hand** (core contract 1.308). An edge out of a state that holds no work and isn't marked `terminal` is
  taken by a person, on the record's page or on a board: a pipeline of `lead`, `quoted`, `won`, `lost` needs no tasks at all.
  An edge out of a state that does hold work says `"by_hand": true`; it is no outcome of that work. Where the work is one task for
  people with one other way, to a state it lists in `moves`, asking for no field, or a single wait whose way has a `when`, saying `by_hand` on a way
  changes nothing about who takes it: moving the record along it does the task, or is what the run waits for. Where a module adds
  work beside such a task, the way stays the state's way out: once all of that work is done the record is taken along it. A way by hand whose gate is `field-value` with `"is": "filled"` asks for that
  field as the move is made, and requires it. The one way out of a state
  whose work is one task for people may say `sign` itself: the move is then made on the record's page, with a signature.
  - Whoever takes it is on the type's Move list, and on the exit's own list where it has one. Its `gates` are asked, and it is
    offered only while its `when` holds of the record.
  - The work open on the record is closed. The edge's automations (`do`) then run.
  - It may say `comment`, `confirm`, `stamp` (fields set to who and when) and `sign` (what a person's signature means). With
    `comment`, a person or an agent who makes the move says why: without a comment it is refused, wherever it is asked.
  - Nobody is asked to take it: it is in no one's Your work, and no agent is given it.
- **Pulling a record back** (core contract 1.183). An edge out of a marked state that holds no work, to a state that is not marked,
  is a *pull back*: `{ "id": "pull-back", "label": "Pull back", "from": "withdrawn", "to": "draft" }`. No run takes it, since the work
  was finished there. Someone makes the move by hand, on the record's page, a board, a list or by a chat, who may move the record.
  - It always asks why, and the reason is kept in the history. So does any other move a type writes out of a finished state
    (a released template's **Revise**), unless it requires a field in words that says it (a document's reason for the revision).
  - The record is open again, and its workflow goes on in the state it came back to, with the work there given to a named person. What
    the workflow did as it began is not done over.
  - It takes no `when`, `do`, `main` or `screen`. It may carry `gates`, which say who may pull it back and when. A state of `lifecycle.final` or
    `gone` has none: a type says `final` for what must never come back. Both ends are states of the record, not stops of the workflow.
  - What was in use stays out of use: a template that was withdrawn and pulled back has no version in force until it is released again.
  - Nothing above it moves. A finished record says on its page that an item right under it was pulled back. A workflow may listen for it,
    `"trigger": { "event": "record.transitioned:Task", "when": "event.pulled_back == true" }`, and take the one above up again
    (`record.update` on `{{record.owned_by.reference}}`). What a released package or template holds is locked, so that is taken up first.
  - **From one finished state to another** (Released to Archived, and back) is no pull back. It is a way only where the edge says
    `"by_hand": true`: taken by hand as any such way, by who may move the record and as its `gates` allow, with no reason asked, no
    work and no automations (it takes no `do`). What the states lock stays locked in both.

  In the workflow editor a finished state offers **Add a pull back** in place of **Add a way out**. Leave it out where a record must not come back.
- **Taking a record back.** Whoever sent a record on (did the work, decided, or moved it by hand) may take it back from its page
  (**Take back…**), until somebody else has acted on it: claimed or finished the work there, or changed, signed or moved the record. A
  comment is no act. It goes back to the state it was sent from, with the same work, theirs again, and nobody is asked why. The gates of
  a way out between the same two states are asked. It undoes the move, not what automations did on the way (a message that was sent).
  Agents never do it, and what is finished is pulled back instead. The event is `record.transitioned` with `event.taken_back` true.
- **A state with no edge out** is where the record ends, by itself: the type need not list it as `lifecycle.final`.
  A run that reaches an end ends for good. No new pass starts there: not when the run ends (a pass walks on only when
  the record is back where the workflow starts or in a state with work of its own), and not when a type starts naming
  the workflow (a record in an end, or in a locked state the workflow has no work in, is left as it is; one in a state
  with work is taken up there, not sent back to the start). The workflow editor's check lists the states the work is finished in. Every
  state with work needs an edge out, and an edge in.
- **A follow-up that outlives the decision** (calling the client, booking a meeting) is a record of its own, started
  by an edge's `workflow.start`, so the source record can close. Do not keep a record open only because something it
  asked for is still being done.

```json
{
  "start": {
    "to": "checking",
    "label": "Filed by the supplier"
  },
  "state": [
    {
      "id": "checking",
      "label": "Checking",
      "work": [
        {
          "id": "check",
          "kind": "automation",
          "block": "range-check"
        }
      ]
    },
    {
      "id": "sorting",
      "label": "To sort",
      "work": [
        {
          "id": "sort",
          "kind": "task",
          "skill": "triage"
        }
      ]
    },
    {
      "id": "received",
      "label": "In review",
      "tone": "attention",
      "work": [
        {
          "id": "review",
          "kind": "gate",
          "signer": "person",
          "meaning": "I have reviewed this result"
        }
      ]
    },
    {
      "id": "closed",
      "label": "Closed",
      "tone": "done"
    }
  ],
  "edge": [
    {
      "id": "critical",
      "from": "checking",
      "to": "received",
      "when": "check.band == 'critical'",
      "do": [
        {
          "id": "page",
          "action": "message.send",
          "params": {
            "channel": "page",
            "to": "role:manager",
            "body": "Critical result for {{run.subject}}. Review now."
          }
        }
      ]
    },
    {
      "id": "to-sort",
      "from": "checking",
      "to": "sorting"
    },
    {
      "id": "sorted",
      "from": "sorting",
      "to": "received"
    },
    {
      "id": "file-normal",
      "from": "received",
      "to": "closed",
      "when": "sort.category == 'normal' and check.band == 'normal'"
    },
    {
      "id": "call-client",
      "from": "received",
      "to": "closed",
      "do": [
        {
          "id": "follow-up",
          "action": "workflow.start",
          "params": {
            "workflow": "client-follow-up",
            "record": "{{run.subject}}",
            "input": {
              "what": "Call about the result",
              "because_of": "{{run.record}}"
            }
          }
        }
      ]
    }
  ]
}
```

In this example `checking` is automated: the range check runs, then the record goes out by the first edge whose `when`
holds (`critical`, which pages the managers on the way), and `to-sort` is the otherwise, with no `when`. `file-normal`
is a button only while its `when` holds. `call-client` makes the call a follow-up of its own (`workflow.start`), so the
result closes. A `workflow.start` that says `"optional": true` in its params starts nothing, and says so in its output, when
that workflow is not in force (an organization may leave it out of the modules it uses: `docs/overlays.md`, `leave_out`); one
that does not is refused when such an organization is read.

### Gates: what has to hold before a record takes a way out

An access list says which groups may take a way out. A **gate** says what else has to hold: the person is the one named on the
record, they did not do an earlier step, a field is filled. Gates are a library. Each is written once and approved once, and any
workflow about a type it is for names it on an edge, with its settings:

```json
{
  "id": "approve",
  "label": "Approve",
  "from": "review",
  "to": "approved",
  "gates": [
    {"gate": "in-group", "groups": ["director"]},
    {
      "any": [
        {"gate": "named-in", "fields": ["keeper"]},
        {"gate": "field-value", "field": "due", "is": "filled"}
      ]
    }
  ]
}
```

**All of the list must hold.** `{"any": [...]}` holds when one of its own does, `{"all": [...]}` when each does, and they nest, up
to five deep. (Work of the kind `gate` is something else: a decision a person signs.)

Nova brings twelve. Five are about the **person** who makes the move:

| Gate | It holds when | Settings |
|---|---|---|
| `named-in` | they are named in one of the fields | `fields`: member fields of the record, or a person reached through one (`reporter.manager`) |
| `in-group` | they are in one of the groups, or in the group a field of the record names | `groups`, `fields` (a text or a choice that holds a group's id or its name), or both |
| `not-earlier` | they did none of what is named | `work`: ids of earlier work of this workflow; `wrote`: writing or changing the record, since it was last in use (set back to exactly what was in use, it holds nothing of anybody's; what is then written as it was once since is still its first writers' too); `started`: starting the workflow; `fields`: being the one a member field names; `wrote_in`: writing or changing a record that a reference field names |
| `may` | they may edit the record, or take a decision of its workflow | `may`: `edit` or `approve` |
| `a-person` | they are a person: not an agent, and not a model in a chat that acts for someone | none |

The others are about the **record**:

| Gate | It holds when | Settings |
|---|---|---|
| `field-value` | a field has the value the move needs | `field`, `is`, `value` (below) |
| `date-compared` | a date is before, after or near another | `field`; `is`: `before`, `after` or `within`; `than`: the other date field, today when left out; `days` |
| `been-in` | the record has been in one of the states before | `states`; `"never": true` for in none of them |
| `under-finished` | the work on every record under this one, at every level, is finished | none |
| `place-in-state` | what the record is under is in one of the states | `states`: of the type it is under |
| `signed` | so many people have signed the record as it stands | `count`; `groups` they are in and `meaning` they signed with, when it matters |
| `only-nova` | nobody makes the move by hand: an automation does, a time that has come or another workflow | none |

**`field-value`** asks one of these (`is`):

- `filled`, `empty`, of any field.
- `equals`, `not`; `above`, `below`, `at-least`, `at-most` of a number or a date: with a `value`. An empty field is `not` anything, and nothing else.
- `matches`, of a text: the `value` is a pattern in which `#` is a digit, `?` any one character and `*` any number of them
  (`"PO-####"`). Everything else in it is itself, capitals too.
- `one`, of a field that may hold several: it holds exactly one.
- `changed`: it is not as it was when the record came to the state it is in. An edit there or the move itself changes it.

**`date-compared`** reads a time by its day, and today is the organization's. With `days`, `before` and `after` ask for at least that many
days between the two; `within` needs `days` and counts both ways. A date that is not filled in holds for nothing.

**`place-in-state`** asks the record this one sits under in its tree, or the one that owns it when it is at the top. A record under
nothing does not pass: put `place-in-state` in an `any` with what lets those through.

**`signed`** counts people, each once, and only signatures that cover what the record says now. A decision signed in a workflow counts as
one. Work that only waits for one decision needs no gate: that is work of the kind `gate`.

**`only-nova`** is not offered to anyone, and stands beside no gate about a person: the two never hold together.

**`under-finished`** counts what sits under the record in its tree, what it owns, and what is under those. A record is finished in a state
marked `terminal`. One that is deleted or put aside is not counted, nor one there is no work in, such as a folder; what is under a folder is.
Whoever is refused is told how many are still open, unless some of them are not theirs to read. The page links those they may open, ten
at most ("Waiting for DOC-1 Letter and DOC-2 Form"), and says nothing of any other.

**Work lists gates too**, those that say who may take it: `a-person` and `not-earlier`. Whoever they keep back is not given the work
nor offered it, so nobody holds what they could not finish. Any other gate goes on the ways out.

```json
{
  "id": "approve",
  "title": "Approve it",
  "kind": "gate",
  "gates": [
    {"gate": "a-person"},
    {"gate": "not-earlier", "wrote": true, "fields": ["prepared_by"], "work": ["draft"]}
  ]
}
```

**Older words for the same** are read as these gates, and a workflow or a record type that has them goes on as it did:

| Older | As gates |
|---|---|
| `"persons_only": true` on a piece of work | `a-person` on it |
| `not_by` on a piece of work: earlier work, `run`, `record.editors`, `record.<field>`, `record.<field>.editors` | `not-earlier` on it: `work`, `started`, `wrote`, `fields`, `wrote_in` |
| `only_by` on a move a record type lists: `fields`, `roles` | `named-in` or `in-group` (an `any`), of that move made by hand |
| `check` on such a move | a condition with a message, as your own gate is, of that move alone |

**Your own gate** is a condition or an action, with a message, written in the form in Setup, Gates, and approved by a second policy owner like any
definition (`/define/gates`; an overlay or a module ships its own as `gates/<id>.json`):

```json
{
  "id": "keeper-only",
  "title": "The person is the record's keeper",
  "about": "person",
  "types": ["Contract"],
  "must": "record.keeper == me",
  "message": "Only its keeper may make this move."
}
```

- `types` are the record types it is for. A workflow about one of them, or about a type under one, may name it. `"Record"` is any.
- `about` is `person` or `record`. A condition about a person says `me`, who makes the move, or `me.groups`, the ids of their groups
  (`'director' in me.groups`). This and a view are the only places `me` is allowed. A condition reads `record.<field>`, the people
  the record names (`record.reporter.manager == me`, [below](#the-people-a-record-names)) and `run.today` besides.
- `message` is what whoever tries the move is told. Name no person and no value in it: it is the same for every reader.
- What a condition cannot say is code: a module's gate, or an overlay's, names a function of its `GATES` in `code` in place of
  `must`, and lists its `settings` ([overlays.md](overlays.md#a-modules-code-packpy)). Document control brings one,
  `dms-agent-changes-settled`: no tracked change an agent made is still open in the file ([dms.md](dms.md#no-approval-while-an-agents-change-is-open-version-95)).

**An action as a gate.** When a condition cannot say it, a gate may ask one of your own actions, approved and in force, by its id:
`"action": "has-estimate"` in place of `must` (an overlay's or a module's gate may name one of the organization's too). Such an action
only answers:

```python
def run(input):
    if input["record"]["fields"].get("hours") is None:
        return {"ok": False, "message": "Say how long it takes."}
    return {"ok": True}
```

- **It is given** `record` (as the move would write it) and `before` (as it was; `None` for one being made), each as any action has
  its record, with the fields its `reads` names; `gate` (the gate's settings), `today`, `now`, its own `settings`; and, for a gate
  about the person, `me` (`{"id", "groups"}`). A field whoever moves may not read is in neither record, and `left_out` names it, so
  the action can say so. A move nobody makes leaves out every field kept in a scheme of its own.
- **It answers** `{"ok": true}` or `{"ok": false, "message": "..."}`. Anything else, an error, running out of time (the sandbox's limits
  for any action) or an action that is not in force refuses the move with "This check could not be made: ...", and the record stays
  where it is.
- **It does nothing else.** An action that writes, asks Nova for records (`asks`, `def run(input, nova)`) or takes a required
  parameter can't be named by a gate; while a gate names it, a new version that does so is refused and the action is not retired.
- **Its message** is told to the person who makes the move. Where the refusal is kept for others (work Nova carries on, an import) and to
  an agent, the gate's own `message` is said instead.
- **It is asked once a move**, before anything is written, and never to draw a page or a list, or by an import's dry run: a move with
  such a gate is offered, and says it is asked when you move it.

**What is checked when a workflow is proposed.** The gate exists and is for the workflow's record type. Its settings are complete
and name what the workflow has: a field of the type, and the right kind of field, a group, a state, earlier work. A gate about a
person is refused on a way out that Nova takes by itself (out of an automated state, or after the last piece of an ordered one when
that piece is Nova's), also inside an `any`: nobody would be there to ask about. A gate in use is not
retired, and a new version of it, or of the record type, that would break a workflow in force is refused.

**The start takes gates too**, written as an edge's: `"start": {"to": "asked", "gates": [{"gate": "field-value", "field": "due",
"is": "filled"}]}`. They are asked of a record being made, however it is made (its page, the API, an import, the chat, an
automation), before anything is written; a record that is there is never asked. A gate about a person is for a record a person makes,
so it is refused on a workflow that makes its own record. The start takes none that reads what a new record does not have:
`not-earlier`, `been-in`, `signed`, `may`, `only-nova`, `under-finished`, or `field-value` with `changed`. In the workflow editor they are
set beside how a record enters.

**Checks that became gates.** The record types Nova's modules ship say no `check` on the type: what a record has to say is asked by a gate
on a way out, or on the start, when it moves. A draft with a mistake is saved, and refused when it's sent on. A move that no shipped
workflow has a way out for (discarding a draft, removing a folder) still says its `check` on the move. Where a version of a type that had
a check is replaced by one without it, and a gate says the same code or condition, a move whose way out lists no such gate is still
asked the check: an organization with a workflow of its own, or one that hasn't approved the new one, is held as before. Approve the gates
before the workflows that name them, or both together. At the upgrade, the checks of an organization's own types are written as gates on
the start of their workflow and on every way out of a state in which a record can be edited; the upgrade's entry in the track
(`organization.upgrade_applied`) names what moved and what stays: a check stays where the type has no workflow of its own,
where no gate can say it, where it is on a move, or where the type is a module's. No new check is taken on a type that is
proposed.

**What the approver is told.** A field a gate checked can still be edited where the state after the way out is not locked. The proposal
says so for each gate about the record: the fields a condition or Nova's own gate reads, and for an action or code that what it reads
isn't known.

**When they are asked.** As the way out is taken, before anything else of the move is done: when a gate refuses, nothing is
written, signed or sent, and the work stays open for whoever may do it. Every way a record is moved is asked the same
(work that is finished, a move by hand on its page or a board, a signature that moves it, the API, an MCP tool, an import, another
workflow, work that is cancelled), by one function, and an agent is refused as a person is. A gate only narrows: whoever the access
list keeps out stays out.

- **Who makes the move** is the person or agent whose act sets it going. For work that is finished, it is whoever answered. For an agent's
  work that waits for a person's approval, it is the agent. Where several people answer the same work, everyone who chose that way
  out must pass.
- **What Nova does by itself** (a route, a time that has come, another workflow's write) passes gates about the record, and is refused by one
  about a person, because nobody is there to ask about.
- A gate about a person reads the record as it stood before the move, so nobody names themself in the same change. A gate about the
  record reads it with what the move writes.
- They are asked once, before the edge's `do`. What those automations then write is not asked over, nor is a second try of one that failed.
- When Nova takes a way out by itself and a gate refuses, the record stays where it is, and the step is shown as failed with the
  reason. **Try again** asks once more. The edge's `on_fail` is not followed: the way out was never taken.
- A record made in a state other than its first is asked those of the way out from its first state to that one, as if it had taken it
  ([a record made in another state](#moving-the-record-on-its-page)).
- They are not asked when a deleted record is restored, and when a record is converted or an organization upgraded: none of these takes
  a way out.

**In the workflow editor.** Select a way out: its popup has **Only if**. It starts with the groups of the access list
(the way out's own, or the record type's Move list) and with what the record type itself asks of that move, because all of these have to
hold together. Under them are the gates, each in words: "Only the assignee", "Only the Director group", "Due is filled in".

- **Add a gate** searches the library and offers what goes with this record type and this way out. A gate about a person or a group is added
  by picking the field or the group. Beside the type's own fields are the record's assignee, its reporter and the manager of each. One
  with more to set opens with its settings, each picked from a list where there is one.
- Click a gate's words to change its settings, and × to take it off. **Any one of several** adds a group of which one has to hold.
- A piece of work has the same under "Who may do it", with the two gates work may list. The older words are shown as gates, and are
  written as gates once you change one of them.

**The library's page** (Setup, Gates) lists every gate, what it asks and the ways out and work it is used on. **New gate** is a form
for one of your own: what it is for, whether it asks about the person or the record, the condition, and what a refusal says.
**Edit as text** gives the JSON above. The page of a workflow says the gates of each way out in the same words.

**What the page shows.** A way out that a gate about the person closes to you is not offered, and the page says who may take it. One that
waits for something about the record is grey, with what has to hold first. The words never name a person or a value in the record, and a
field you may not see is only "a field of the record".

### Reading a workflow's page

A workflow's page draws its states and edges as a graph, and the graph opens its details (the same graph is drawn under
each proposed version, so an approver reads what an automation does before signing). Select a stage, a way out (an
edge's name), an automation box or where a record enters (**Enters**), by a click, a tap, or the keyboard (Tab to it,
then Enter or Space). Its details open in a popup, which on a narrow window fills the screen; the selection stays marked
in the graph. Escape or **Close** puts them away and gives focus back to what was selected.

Under **Versions**, each proposed version says **What changes** from the version in force, in the order of the flow:
stages, work, ways out and automations that are new, changed or removed, and settings such as the title or the deadline.
Its graph tags those parts **New** (with a solid ring) or **Changed** (dashed), says so in their accessible names, keeps
the rings visible however far out it is zoomed and in the overview, and its key explains them; what was removed is only
in the words. Parts are matched by id, so a part given a new id is one removed and one new; remarks and order are no
change, except the order of an automated stage's work and ways out and of the automations on a way. The text's diff is
folded under the words (**The text, line by line**). With no version in force, everything is new and nothing is marked.

**Who each way will wait for** is said under a proposed version, by the lists as they are: for each piece of work, the
group it will wait for, and for each way out the groups that may take it (a way with no list of its own goes by the
Move list). It names groups, never a person or a record.

**Who may take it**, proposed with the version. A policy owner can say, on a version that waits, who may start the workflow
and take each way out of it. The lists are the usual ones (the workflow's **Access** tab), not part of the workflow's text,
and they are kept beside the version. One approval of the version puts both in force, or neither: it is made on the
workflow's page, by a policy owner who wrote or sent neither, under the rules for both (where the organization's owner
approves alone, the reason is recorded for both). The lists have no approval of their own. A newer version (proposed, approved
or put in force by a module), or the version being declined or withdrawn, takes them back, and the track says so. A way they name that the version has not is refused
at the approval. Not for a version proposed together with other definitions (nor can one with lists be joined to a set), or one a module brings: say who may take it
once it is in force. Whoever proposes the version and is no policy owner is told that a policy owner says who may take it.

**Start now** stands on the page for whoever may start the workflow by hand, not for one started from a record's own
page. Where you may not and you read who may do what, the page says that the Start list is on the **Access** tab.

What the marks on the graph say:

- **AI** on a piece of work: an active agent of this organization could take it (hover for the agents' names).
- **A 2** on a way out: it runs two automations as it is taken, each drawn as a box on the way.
- **auto** and a dotted line: a way out of an automated state, taken with no one's click, by the first one whose
  condition holds. A dashed line is a way offered only when its condition holds.

What the details say, all in words (the raw action or step id is small beside it):

- **A state:** what it is for (its `help`), then for each piece of work who does it (a person in the groups that may take the way out, a
  person picked in the dialog that moves the record there, the person `assign_to` names first, or an agent; people
  only, or a decision a person signs), the agents that could take it with their skill, model, thinking level and
  highest risk, and whether what an agent that reads outside words writes is only a draft a person decides on; what the
  work gets and asks for, its due time, waits, who is told when it is late, what signing says; then its ways out and
  the ways in.
- **A way out:** where it goes (and where an automation may send the record instead), who takes it (a person's choice,
  the one way on once the work is done, or automatic with its place in the order tried), the condition that offers it
  and the record type's checks on the move (fields that must be filled in, a signature, a rule), then each automation in
  order: what it does, `for each` and its `where`, its own condition, what it waits for, where the record goes if it
  fails, and a mark when it sends an agent's words unread.
- **Where a record enters:** how the workflow starts (who by hand, which event, which schedule, the condition, one open
  run at a time), its deadline, and the automations that run on the way in.

The details are built on the server from the compiled workflow and put in the page with the graph. They say nothing a
member who may open the page does not already see in it (the page carries the workflow's text), and of an agent only
what the Team pages say to every member. Nothing on the page writes.

### The record

A workflow is about a record (`"record": "<Type>"`). A record type is its fields, and its states are the workflow's; a type
written before that may still list states and moves in a `lifecycle`, and what follows says how the two are read together.

**About every type.** `"record": "Record"` makes a workflow that any type can be given, by a line of a workflow
specification. It holds states and ways taken by hand, and nothing that needs to know a record's fields: no work, no
automation, no trigger, no condition on a way, no gate that names a field. One with more is refused.

**Draft, active, archived.** Nova ships one such workflow, `plain` (`nova/base/workflows/plain.json`), so that every type of record
has states. A type with no usual workflow of its own and no states listed follows it by a line of the workflow specification Standard, which an
organization may change or take out; a space's own specification may say another for the records it holds.

- A new record is **active**, and so is one that was there before: nothing is written to it. **Draft** differs in the word alone.
  **Archived** is finished, not deleted: the record is listed and linked as before, and is brought back by hand.
- Every way asks the **Move** list. **Delete** is beside it, on the Delete list, as for any record.
- There is no work in such a record: no state of it counts in how far the work above it is (`uncounted`), it holds up nothing
  above it, it is not in anybody's work, and its page fills no button.
- When an organization from before gets it, each permission specification's Move list for those types becomes its Edit list, and
  whoever was on the Move list alone is put on View: nobody sees or does more or less. A type that is made later goes by the lists that
  are chosen for it.
- A type with a field of its own named `status` is given none, and nor is a space, a member, a specification or anything else of
  Nova's own. Nor is a type that a workflow in force is about, or one under such a type: the work of that workflow is taken by
  the Move list, which is left as it is. The track says which and why (`organization.types_given_a_workflow`); give one a line if
  you want it.
- A type that gets a workflow of its own later (a module's upgrade, or a workflow that says it is the usual one of the type) leaves `plain`: the line Nova
  wrote goes, unless the organization changed it. Its **active** records go on as records with no state do and take the new
  workflow. Drafts and archived ones stay as they are and on `plain`, and are named on the track
  (`organization.types_left_plain`, and for each type `organization.records_left_plain`: a version for each record that said Active,
  written a portion at a time, so a later start finishes what a failure left). The Move list stays as it was made.
- Standard's page offers `plain` for a type that no space holds too, so that a line taken out can be put back.
- An organization with no space type has no specifications, so its types are given no workflow.

The states form moves that record:

- **A type with a lifecycle**: each state id is a value of its state field. The type lists the values the field
  takes, the moves people make **by hand** (corrections, putting a job on hold) and where a record goes when its
  work is cancelled (`abandoned`). The workflow's edges become the type's moves "by workflow"
  (`nova/catalog.py`, `_with_workflow_moves`), each from the state it leaves to every state it can land in,
  so nobody makes those moves by hand while the workflow walks the record. The workflow's state labels and tones
  are the type's. See "What the type says, and what its workflow says" below.
- **Which states a record has** is said by the workflow it follows (`catalog.takes_states`). For the workflow its type
  names, and for another one that uses only states the type lists, they are the type's, as above and below. For
  another workflow with a state the type does not list (a space's workflow specification gives it), they are that
  workflow's, all of them and only them: its labels, tones, marks, edges, gates and start. Nothing the type says of
  a state applies (moves by hand, locked, final, gone, in use, abandoned, who edits or comments), a state in force
  with the work finished is locked, and a state the workflow has not is refused. A signature the type gives only
  while its record is in use, or that names a state on a type listing none, is given where the workflow marks
  `in_force`, and nowhere where it marks no state so. A kind of document whose workflow is its own gets only what
  that workflow says: to have Revise, Discard draft or Propose superseding it, its workflow draws those ways
  (an organization that had them keeps them for the workflows it had approved before the upgrade). A package keeps
  to its own states. A record moved to a space whose workflow has other states goes to the state whoever moves it
  says ([moving a record](spaces.md#moving-a-record-to-another-space)).
- **The records that are there when a workflow is changed** (`nova/state_moves.py`). These changes can move them: a new
  version of a workflow with states of its own; a line of a workflow specification that chooses another workflow
  for a type, or that is taken out, which leaves the type its usual one (for the spaces that use it); a new version
  of a space specification that names another workflow specification (for the spaces that use it, one question for all
  the types it changes); and another specification picked for a space ([spaces](spaces.md)). A type with no usual
  workflow has nothing to go to: new records have none, which the page says, and those there stay. Where records are there, whoever makes the change says what happens to
  them: *move them*, with a state of the new workflow for each state they are in, or *leave them on what they follow*
  (a state a new version dropped is then kept, with what was said of it, and another line reaches only new records).
  Nothing is chosen beforehand and nothing is matched by name; a state of the same name is only offered first. It is
  said on the proposed version's page, or on the specification's draft (a workflow or a space specification) before it is sent for review, and whoever may
  approve the change approves that with it. Whoever said it last is no second person for it, as its author is none, and a
  version that moves records is approved on its page, where that is read first: not by the API or a tool. The page shows how many records are in each state (only those the reader
  may open), how many would come into force and how many would leave a locked state without an approval of their own.
  The records move when the change comes into force, all or none: each gets an entry in its history (from, to, the
  change and who approved), its contents and signatures stay, the work that was open is closed with the reason and the
  new state's work starts. A package, a type whose workflow a scope record
  chooses and a record its package holds are never moved. The move is one transaction, so a change that would start work
  on more than 300 records is refused (records with no work to start are not limited by this: 5,000 are moved at once). A change that says nothing (one written before core 1.292)
  leaves them.
- **Many records together** (a list, a board, a search, a count, an export) read each record's states from its own
  workflow. A state of a workflow's own is `<workflow>/<state>` there (`nova/state_keys.py`; see Advanced search in
  `customizing.md`), so a filter or a column of one workflow's state holds nothing of another's. Where a type used to list
  states, workflows whose states were all on that list still share them.
- **A field that an upgrade renamed** (a solicitation page's `stage`, its state now) is renamed in the organization's own
  views and saved filters by the upgrade step, each view with a line on its history. Its own workflows and gates that still
  name it need an approval to change, so its policy owners get a notice saying what to write (`nova/field_renames.py`).
- **A type that lists a standard's status** (a fixed vocabulary that cannot say every stop) names a separate stage
  field as its lifecycle field, and edge automations set the standard status with `record.update`.
- **A type that lists no states** (a type made now, and every one Nova's modules ship) has those of the workflow
  applied to its record, kept under `status`. The bullets about a type's lifecycle don't concern it.
- **The status lozenge on a record's page is the record's own**: its state field's value, or a stop only its own
  workflow keeps (the workflow its type names, or one its scope record chooses). Work about the record that is
  not that workflow (a companion that checks it, a draft of its notes) never takes the lozenge: its stop shows
  beside it as that work's name and where it is ("Check the job: Being checked"), and a failed step of it as
  stuck, on the record's page and in its side panel. Lists, boards and filters read the state field alone.
- **A workflow about no record cannot be written as states and edges**: the moves along its edges need a record
  ("state moves the run's record; the workflow is about none"). A scheduled workflow names its records with
  `trigger.for_each` (one run per record; what a package that is only a pattern holds is left out).

### What the type says, and what its workflow says

A record type that names its own workflow (`"workflow": "<id>"` in the type) and that workflow each say their part
once. Nova checks the pair (`catalog.lifecycle_fit`) when either is proposed or approved, against the other as
it is in force, and when an overlay or module installs both.

| The type says | The workflow says |
|---|---|
| the values its state field takes (`choices`), every state of the workflow among them | its states, each with its `label` and `tone` |
| the moves people make by hand (`lifecycle.transition`), and what each asks, requires or signs | the moves it makes: its edges |
| where a record goes when its work is cancelled (`abandoned`) | |
| words and a tone for a value the workflow has no state for (`lifecycle.labels`, `tones`) | |
| the values the workflow has no state for in which the work is finished (`lifecycle.terminal`) | the states in which the work is finished (`"terminal": true`) |
| which of its states are to do, in progress or done on a board of several types (`lifecycle.progress`), where it isn't plain | |

```json
{
  "lifecycle": {
    "field": "status",
    "initial": "draft",
    "abandoned": {
      "in-review": "draft",
      "sent": "sent"
    },
    "transition": [
      {
        "from": ["approved"],
        "to": "draft",
        "label": "Revise"
      }
    ]
  }
}
```

- **`abandoned`** (state = the state it goes to) is itself the move a record makes when the run about it is
  cancelled: no transition is written for it, and a `"by": "workflow"` row that only repeats it is refused. A state
  named as its own target stays where it is. A state that only the workflow moves a record out of, counting the
  type's moves and the workflow's edges together, must be listed, so a cancelled run never strands a record where
  nobody can move it.
- **A state is named once.** The field that holds the state takes no `labels`, and the type gives no label or tone
  to a state its workflow has.
- **A move is written once.** The type does not repeat a move one of its workflow's edges makes. A transition
  `"by": "workflow"` is still the type's to write for a move no edge of its own workflow makes (another workflow's
  run retiring the policy it replaces, a signature's `moves_to`), for a move from a value the workflow has no state
  for, and where the type attaches `asks`, `requires`, `sign` or `confirm` to the move: an edge that makes the same move
  then goes through that transition.

**The order to change them in.** Add to the type first, then to the workflow: a new state's value goes on the
field (without it the run alone keeps that stop), and a state that only the workflow will leave gets its `abandoned`
entry, before the workflow version that uses them is approved. Remove from the workflow first, then from the type:
a value goes once no state of the workflow in force is it. A label, a tone or a `"by": "workflow"` row that the
workflow is about to say itself comes off the type first.

### Which workflow walks a record

A record type is its fields. Which workflow its records follow is said by the workflow specification of the space they are
in (see [spaces.md](spaces.md)). Where a specification says nothing of the type, and for a record in no space, it is the
type's **usual** one: the workflow that says `"usual": true`, about that type (`record`). A type takes the usual one of
itself, else of the nearest type above it. A type has one usual workflow: a second is refused, naming the first, and the
one a type follows is neither retired nor made unusual while no other takes its place. An organization's own wins over a
module's that arrives later. Whoever approves a change of which is usual reads which types follow what from then on;
records that are there keep theirs.

Which records start a run is the workflow's to say, on its start: `"start": {"to": "asked", "when": "<condition over
record>", "again": "<condition>"}`. A workflow that has never said either goes on with what the type said.

A type may still name its workflow (`"workflow": "<id>"`, or `{"id": ..., "when": ..., "from": ...}`): its own text is
read first. The workflow may be about the type or one above it: one whose `record` is an abstract type walks the records
of every type under it, and starts on each as it is made.

**A record carries its workflow from when it is made** (`records.workflow`, also in its `meta.workflow`). When its type
names another workflow later, or none, only the records made from then on follow that; those there are keep theirs, with
its moves, its open work and the `when` and `again` the type gave it, and their pages, lists and boards show its states
(`Hub.type_for`). What is kept is which workflow, not which version: a new version of it is theirs too, and a run under way
finishes on the version it began on. A record made before records carried one is given the workflow it follows when Nova
opens, with no new version and nothing in its History; until then it reads as following its type's. A workflow that records
follow is not retired. If a module's upgrade takes one away, its open work stops and its records follow their type's. An
export of the whole organization carries each record's workflow; a CSV, Word or Excel file does not, so a record made by an
import is given its type's, and one an import changes keeps its own.

A type may leave the choice to a **scope record**: `"workflow": { "id": "<default>", "from": "<reference field>.<choice
field>" }`. The reference field names the scope; its choice field lists the workflows its records may follow. Each is
written as states and edges, uses only values of the type's state field, starts where the type starts, and fits the
type (`catalog.lifecycle_fit`); a state two of them share has the same label and tone in both. A record is given the
one its scope holds when it is made (else the default). When its scope chooses another, or it moves to a scope that does, it is
**handed over**: the old run stops (`run.stopped`, with the reason), and the new workflow starts where the record is,
in its state, with that state's work (`Engine.start(..., at_state=...)`: what leads into the state is not run). A new
workflow with no state for where the record is refuses the change, naming the state. A write that does both, moves the
record and changes its scope, is one transaction: the move is judged on the workflow the record follows when the write
begins (the old run is stopped by the hand-over, not walked on by the move), and the new workflow starts in the state
the move left it in. A workflow a scope lists, or a
record follows, is not retired. See [overlays.md](overlays.md#a-workflow-chosen-by-a-scope-record).

### How it runs

The workflow is compiled to ordinary steps (`nova/states.py`): each piece of work is a step with its id; each
edge automation is a step after the from-state's work, run when that edge was chosen; each edge ends with a step that
moves the record (its id is `<edge>--to`, which no author writes). So placeholders read work and automations by their
ids (`{{decide.by}}`, `{{review.outcome}}`, `{{check.band}}`), and the run's history, analytics and BPMN export read
as any workflow's. Keep ids stable: other workflows, blocks and tests refer to them.

Workflows are written only this way, and every version is read by the same rules, whenever it was approved. A list of
`steps` is refused wherever a workflow is read. A version in force that a newer rule refuses is not read: it is
left out of the workflows and starts nothing, its page and its runs say why, and the clock goes on for everyone
else's work. The way back is to approve a version that passes; proposing the refused text again is refused too.

A workflow is checked against its record's type before anyone approves it. It is refused when a condition (a task's or
edge's `when`, an agent's criteria, a wait's `until`) reads `record.<field>` that the type does not have (the message
suggests the nearest field), when a condition compares the type's state field to a state it does not hold, when a task's
`moves` names a state it does not hold, and when a `record.update` of the run's record (or of `Type/...`) sets,
appends to, increments or decrements a field the type does not have, or sets its state field to a state it does not
hold. For a workflow that its record type does not name itself, the editor and the approver's notes say which workflow
specifications name it, or that none does yet: records follow it in the spaces whose workflow specification names it.

### A module adding to another module's workflow

A module may add to a workflow another module installed (`extends/workflows/<id>.json` in the module), but never
change or remove what that workflow says:

- new states (an item of `state` with an `id`) and new edges (an item of `edge` with an `id`);
- work on an existing state: an item of `state` with `"state": "<id>"` and its `work` list;
- automations on an existing edge: an item of `edge` with `"edge": "<id>"` and its `do` list.

```json
{
  "edge": [
    {
      "edge": "approve",
      "do": [
        {
          "id": "tell-owner",
          "action": "message.send",
          "after": ["publish"],
          "params": {
            "to": "{{record.keeper}}",
            "subject": "Reviewed",
            "body": "Your document was reviewed."
          }
        }
      ]
    },
    {
      "id": "hold",
      "from": "in-review",
      "to": "on-hold"
    }
  ]
}
```

This is `modules/dms-notify/extends/workflows/dms-document.json`. Its first edge item adds an automation to the `approve`
edge the workflow has, to run once the edge's own `publish` has run (`after`); its second is a new edge, from a state the
workflow has to one the module adds.

The additions are merged into the workflow's data, each added state, edge, work and automation marked `"added_by":
"<module id>"` (a key dropped where text is read, like a remark; the organization's own text is what has no mark), before
it is compiled, so the result compiles and runs like any workflow; taking the module out
takes them out again, and the organization's own later versions of the workflow keep them on. Anything else is refused
when the module is installed: keys of the workflow's own (`title`, `start`, `steps`), a state or edge id the
workflow already has, work or an automation id it already has, and anything on a `state` or `edge` item that names an existing one, but its
work or automations (a label, an edge's `from`, `to` or `when`). An organization changes or removes what another part owns
through change control, not by a module.

### What the record page shows of a move

A move is one edge taken in one run (`Hub.record_activity`, `nova/activity.py`). The record's page shows what
each move ran and started, in the edge's own words, so write automation titles a person can read ("Page the
managers", "Ask an analyst to call the client"):

- **The work section** has a block for the latest move (a person's, or one the work on another record set going by
  moving this one, as a review opening a document for revision, credited to the automation; with any moves that followed
  on from it by themselves, each as "Then, “<edge label>”"): every automation on the edge that was taken, with its
  outcome (what it did in its own words, else done; did not go through; waiting on the one that did not; or a
  message's status: waiting to be sent, sent, not delivered), and each record it started or made with its state and
  who holds its work now. A move Nova made by itself when a wait ended later (another record moved, the record
  itself changed, the wait's time came or ran out) heads a block of its own, credited to automation, "Moved on by
  itself", with what set it off in one sentence ("“Wait until every affected document is released” was over when
  SOP-110 Complaint handling moved to Released by “Control a document”."; "... when it was changed, by Anne
  Saulnier"; "... when it was changed by the work on <the goods receipt>"; "“Wait for the follow-up date” was over
  when it was changed by “Follow-up dates that have come”."), shown though it ran nothing; it is never folded into
  the person's move before it. A change another run's automation made names that run's workflow by its title, or the
  work on its record when that is another record. The record that ended the wait is named only to one who may read
  its type, and the run that changed it only to one it is not withheld from; one who may not see the wait reads only
  "A wait you may not see was over." An
  action's own words are its output's `summary` ("Asked 2 people to read it."), never data it carries, a record named
  in them a link (as in a task that reads the output); the
  records it made are those its output names, under any key (`reference`, or its own, such as `made`), that its run
  made while it ran, never one it only names. Automations on edges not taken, and those skipped by their own `when`,
  are not listed. The block stays on a closed record while what it started is open, refreshes itself while anything is
  still going on (`GET /records/<Type>/<id>/activity`, with a Refresh link without JavaScript), and folds to one line
  once settled. What is going on is what happens without anyone here: a job in the queue or under way, a message not
  yet sent, work an agent may take or has taken. A record it started whose work only waits for a person is theirs to
  move on, so the move is settled though that work is open. A move of work about the record rather than its own
  workflow (a draft, a triage) folds as soon as it is settled; the record's own move stays open for ten minutes.
- **History** is a table of what changed: Date, Actor, Change, Initial value and End value, newest first
  (`Hub.history_rows`, `nova/history.py`). A row is one field changed (a member by name, a choice by its label, a reference
  by its key and title), a move (the states it went between, and its Note), a signature, a file replaced, a comment, reply
  or deletion, a move of the package it is in, or the record's making; the rows of one save sit together (a move with the signature that made it, the
  fields it wrote and what its workflow wrote because of it), each saying its date and its actor in full. The actor is
  marked by what it is: a person or an agent by avatar and name, a workflow or scheduled work by the gear and the
  automation badge ("the Review workflow"), with whose decision or move set it going however many automated steps came
  between ("after Jo's move": how a return, which nobody signs, says who returned it; what a wait that ended set going is
  no one's). A field the reader may not read is one row of "Hidden" with no name or value, only the name of its access
  scheme, and a record they may not read is "a record you may not read". A long value (past 120 characters, or on more
  than one line) shows the whole words in its first 80 characters. "Show the whole value" under it opens all of it as plain text, its lines
  kept, to read and copy, and under the End value of one that was there before, what changed (struck through and underlined, word
  by word, or a row to a line for a table); a long comment opens the same way; a file is named with its size and linked where the reader may open it (none
  where the file would be refused them, as a draft's to a reader given only the version in force); a field row links to
  Compare, the two versions side by side, their values in the same words. "Export this history (CSV)"
  (`/records/T/id/history.csv`, `export.history`) gives the same rows with the form's filters and order, whole values and
  no difference, "Hidden" where the reader may not read, a cell a spreadsheet would read as a formula quoted, the work that made the
  record beside "Created"; the export
  is on the track like a trace's. Above the table a band draws the stages the record has been in, each segment as wide as
  the time it was there (never under a small least width) with a tick for each change, shaped by its kind (a diamond for
  its making, a circle for a field, a triangle for a move, a square for a signature, a cross for a file, a ring for a
  comment, an open square for what its package did; where two kinds fall in one place, each goes on a row of its own under the band); every segment and tick has
  its words in its title, the stages are written out under it, and under 640 px the band gives way to the same stages as a
  strip (`nova/web/history_band.py`); a type with no lifecycle has none. The form above the table filters by who (a
  member's name finds every row that names them: what they did, wrote with others or set going), what, and the days (in
  the organization's time zone) and reverses the order, all on the server and in the address; it is paged by fifty saves,
  with Newer and Older. On top of the table is a row for each piece of work going on now: since when, the agent (or the
  automation) that has it, the turning icon with "Queued" or "Working on it" (or "Waiting: no agent worker is running", which
  does not turn), and what the work is. It has changed nothing
  yet, so it is there whatever the order, the page and the filters, is not in the count and is not in the export; work that
  waits for a person is not one, and a reader who may not see the work gets no row. While there is one, the table fetches
  itself again (`GET /records/<Type>/<id>/changes`, with the page's filters, answered `304` until something changes; a
  Refresh link without JavaScript), so the row goes and the change the work made comes without a reload.
  **What its package did** is part of a record's history: a package (a type with `[package]`) is sent on, returned, approved and
  let go as one, and its own workflow moves what it holds. Each move the package made while the record was in it, at whatever
  depth, is told with the package's name as a link, the move's own label, who made it, its Note, and the signature that made it
  when that covers this record ("Approve, with its document package DPKG-4 March review; signed “I approve these documents for
  release”, which covers this controlled document"). The list has a row of the kind Package for each, with the package's own stages as its
  Initial and End value, filtered and exported like any other; By stage has a line, in the stage the record was in then. What the
  package did before the record was put in, or after it was taken out, is not told (`Hub.package_spans`). It is read when it is
  asked for (`Hub.package_moves`, `nova/package_history.py`), from the package's own history as this reader may read it, so
  nothing is stored and old packages have it too. A reader who may not open the package is told nothing of it: no line, no row, no
  count, no word that something is left out, and what the package's workflow wrote on the record is said to be Nova's, with no
  workflow and no person named behind it (the versions the API gives name no run there either).
  **What made it, and who wrote it.** A record the work of another one made says so first: who asked for that work, its title and the
  sentence its step gave ("created by Sam Comeau with “Use this template”: DPKG-4 March pack made from TPL-2 Proposal pack revision
  1: 5 documents in 3 folders."). In By stage that is on the first stage, in the list under Created. A field that work filled in is
  told as the change of whoever wrote it, the person or the agent whose answer set the step going (a decision writes no one's
  words). A reader who may not open what that work was on, or any record its sentence names, reads only that it was created.
  Where an agent's answer to the package's work wrote the record, By stage has what the agent looked up for that answer, folded
  under the package's move it made (under the change itself, when it made none), as a step of the record's own work has it below;
  what it looked up for another document of the package is on that one only.
  **By stage** (one click away, `?tab=history&hv=stages`) is the record's whole journey, nested (`Hub.record_journey`, `nova/journey.py`). Across
  the top are the stages it has been in, in order: a stop its own workflow keeps is one, but another workflow's
  stop is where that run is, not the record (a record another workflow has filed elsewhere is still where it was),
  so that move is told in the stage the record stayed in, without where the run went. The first stage names whoever made the record (no one, when
  Nova did), or the move it was started from when a run made it; work begun on it later is not its making. Under
  that is one block per stage: when it got there and how
  long it stayed; the work done there, each line marked by who did it (a person, an agent, a service, or
  automation: the legend's marks); and each move out of it (the edge's label, or the type's own words for a move
  made by hand, then the state it went to; a label that is that state's own word is said once, as the state) with
  its automations nested under it. On the rail, each stage carries the mark of whoever put the
  record there. Open work says who it now waits on, and who passed it up or gave it back, and why; work in an agent's queue
  or under way has the turning icon, or says that no agent worker is running. A move by hand
  that the workflow then followed carries what followed ("Then, by automation"). Automations of the taken edge that were not needed, and work
  not needed in a stage, each fold to one line (the ways out not taken are not listed); nothing is listed of a state the record never reached. A move that
  did not go through stays in the stage it was tried from, with what went wrong and each retry. The section
  refreshes itself while a job is in the queue or under way, an agent has work open, or a message is on its way
  (`GET /records/<Type>/<id>/journey`, answered `304` until something changes; a Refresh link without JavaScript).
- **View workflow** opens the type's states and moves as a map, drawn by the node graph, left to right from where a
  record starts. Drawn over it is the way this record came: its moves numbered in order and named, the states it has
  not been in quiet with a dashed edge, where it is now ringed and said, and the moves a person can make from here in
  the accent colour; moves only its workflow makes are dashed. Where the workflow starts a record is one Start, and an
  ending many states can reach (cancelled, entered in error) is said on each of them, not drawn from each. It opens
  where the record is. Folded below: every move in words, and the workflow stage by stage with the stages it has been
  in and the edges it took marked. A run's own page (work about no record the reader may read) draws its steps the
  same way, each card saying its state and linking to its work.
- **Started from this …** lists the records a move started (`workflow.start`, `record.create`) beside the
  sub-records `record.child` made, and the started record's page says "Started by “<edge label>” on <record>".

What a member may not see stays out: an automation they may not see folds to "a step you may not see", work they
may not see folds to a line with its scheme and a count, and a started record of a type they may not read keeps
its kind, state and holder but not its title or a link. An automation's own words, like what went wrong, are not
shown for a run a directive withholds from the member. Which way a record left a state is what the work there
decided, so who may not see that work is told where the record went (that is the record's own history) but not the
edge's name, who chose it, or the ways out it was chosen over (`Viewer.edge_visible`).

## Work and automations

Every piece of work on a state, and every automation on an edge, takes these keys:

```json
{
  "state": [
    {
      "id": "preparing",
      "work": [
        {
          "id": "prepare",
          "title": "Prepare the renewal",
          "kind": "task",
          "when": "input.urgency == 'routine'",
          "risk": "medium",
          "skill": "renewal-prep",
          "context": ["record:contracts", "record:meetings", "input"],
          "instructions": "Check the last meeting and the terms."
        }
      ]
    }
  ]
}
```

`kind` is `task` or `gate` (a person's), or `automation` or `wait` (automated). `when` is optional: otherwise the work is
not done here. `risk` is `low`, `medium` or `high` (see "Risk" below). `skill` is what an agent uses to do it; its output
fields come from the skill.

An edge automation (an item of an edge's `do`) is always `"kind": "automation"` (it may be left out) and takes `action` or
`block`, `params`, `when`, `for_each`/`where`, `to` for a diversion, and `on_fail`. A person's work never goes on an
edge.

### One item walks the run

A run has **one work item**, with one key (like `HFM-12`) and one history, from start to finish. When a person's
work starts, the item moves to it: it is reassigned to the groups that may take that work's exits (or `assign_to`, or the person a directive
names), shows the work's title, fields and edges, and its title stays the run's subject. Each piece of work the item
goes through is kept in its **history**, in order: the work, who it was for, when it began, was taken and was done,
by whom, which edge it took, and whether it timed out or was escalated. An entry of a step that somebody may not see is
"a step you may not see" to them, with nothing else in it, and so is a part of the item that they may not see. `due`, `escalate_to` and timers count from
when the item reached the current work.

While an automation runs or a wait waits, the item says so ("waiting: Send the reminder", "waiting until 9 Mar
09:00", "stopped: Send the reminder failed") and is in nobody's to-do list. That line names each step only to
whoever may see it, wherever it is told (a page, the board, a view, the API, a tool, a refusal); to anybody else it
says "waiting: a step you may not see". A notice names a step the same way ("What a notice says", below). Work that runs side by side (several pieces on one state whose `when` all
hold), a task done once per person (`"for_each": "{{input.reviewers}}"`), and each sub-task (`subtasks`), are **child items**: each has its own
key, is listed on the run's item, and closes back into it (its work joins the history). The run's item says
"waiting on 1 of 2" until they are done. Notices are separate items, as before.

Separation of duties (the gate `not-earlier`) and `meanings_if_did` read the item's history: who did a piece of work stays who did
it after a reassignment or a take-over. A person who approved an agent's answer held for them (its sponsor, for
high-risk work) did that step too: they answer for it, and a step kept from whoever did it is kept from them.

### Work goes to a person, chosen where it is set going

The groups that may take the exits out of a state say who **may** do its work. They are not who the work goes to. Whoever
makes the transition that sets people's work going chooses the one person who gets it. That happens in the decision's
dialog, in a task's "Done…"/outcome dialog, or on a record move's screen. Each such piece of work adds a required
"Who does …" choice, which offers the active people in those groups.

The work counted is:
- the work that follows in the same run;
- the work waiting in the first state of a run that an automation on the edge starts (`workflow.start`: "Call the
  client" asks which analyst calls);
- for a move, the work waiting in the state the record moves into.

The dialog's "What follows", and the work it asks about, are read as if the move goes through. The edge's
automations have not run yet, so what they make is taken as made, unless that would divert the record from the
edge's `to`. A diversion that runs only when an earlier automation failed (`"when": "not hold.ok"`) is not listed,
and neither is the work waiting where it would send the record. An automation that runs only when the earlier one
worked (`"when": "hold.ok"`) is listed. A `when` that reads the record or earlier work is read as it is now, so one
already false is not listed.

A record move's screen cannot know what its own automations will make (the policy its edge reads), so work whose
`when` reads it may go either way. The same work written two ways is one question: an approval by a second person
(`"when": "policy.signoff == 'second'"`) and the same approval by anyone (`policy.signoff != 'second'`), with the
same title in the same state. The person chosen gets whichever of the two the move sets going. Only the
people both ways allow are offered, and the others are listed with why: whoever wrote the record is not offered the
approval by a second person, even when the move starts the run. Over the API, either work's key may carry the pick.

A task with one way on (its state has one edge out, so it has no outcomes) is read the same way. Its "Done…" dialog
lists what that edge carries, the move and the work where it lands, and asks who does that work. That holds when it is
the state's only work, or the last piece of it to finish: finishing another piece sets nothing going, and its dialog
lists nothing and asks no one, except for the one task that picks the people (below). Its answer is not typed yet, so a `when` that reads it (`"when": "qualify.value != null"`)
is read as an automation's output is: taken as given, unless that would divert the record. A state with several pieces of work (tasks side by side, or a task once per person beside
another) has no task that is the move: the edge's own move step waits for all of it, so the first one finished leaves
the record where it is, and every task's button says "Done…", not the edge's label. Only a state's only task takes the
edge's label and moves the record when it is done. In such a state the holder of its first task that a person holds (the first of its
tasks that is not done once per person, applies because its `when` holds, and is not one an agent in those groups does)
is asked who does the work the edge sets going, when they finish that task,
whether or not the rest is done; the choice is kept on the run until that work starts, and no other piece of the state's
work asks anyone. Where no person holds any of the state's work, the one finishing the last of it asks, as with a state
of one piece of work. A task that names the edge's target in `moves` is that move only when it is the state's only work.

The page refuses the transition until each piece of work has a person. The person is kept on the run until that work
starts, even if an agent's step or a wait comes first, and is used once. A later pass asks again: a run that goes round
back to an earlier stop drops the picks it still held for work it sets going again.

A task's button and dialog say what they do in the edge's own name ("Start progress", "Send for review", "Start the
sprint"), never `<edge>: done` or a bare "Done", which reads as if the work were already finished; a task alone in a state with one way
on takes the label of its one edge, and "Done" when there is none or the state has other work. A step finished with a refused move says what
cannot be done, in one sentence: "Can't do the work: a job takes at most 8 hours."

Some work is not asked about:
- work that names its person (`assign_to`);
- work done once per person (`for_each`);
- work an agent in those groups may take;
- work whose groups nobody is in (that is reported as before).

Over the API, `assign` (`{"<workflow>/<work>": "<member>"}`) on `complete`, `decide` and `move_record` is checked
the same way, but is optional.

The groups only limit who can be picked; the record's scope limits it further. Work about a record that falls under a scope
record (`access.scope`, such as a project) is given only to people who reach the record and, where the scope record
lists its members, to those members (and the groups of its override list), whether or not the scope is limited for reading.
A project that is open to every reader but lists its team still offers only its team under "Who does it", and a pick of
anyone else, by hand or over the API, is refused: "Ana Roy is not a member of this project, so cannot be picked". A scope
that lists no one has no team, and every reader in those groups is offered. This is the same for the people a move
sets going (`assignable`), for a step's own `member` field ("Who does it") and for `assign`. A member field of the
record itself (a task's Assignee on its New and Edit pages) follows the same rule: where the project lists its
members it offers only them (and the groups of its override list), a save naming anyone else, from the form or over the
API, is refused the same way, and someone it already names who has since left the project still shows and
does not block saving the other fields. (The New page filters once the project is known, as when it is opened from the
project; before that a refusal on save says it. A field that starts as the person making the record, such as Reporter,
is who raised it, not who the work goes to, so the listed members do not limit it; a private project still limits it
to the people who can read the project.)

### The strip: the workflow's stages

The workflow strip at the top of a record's page draws three things: the stage the record came from, the one it is at,
and each stage it can come to next, with "or" between them (`RecordWork.workflow_strip`, `_near_stages` in
`nova/web/record_work.py`; `next_states` in `nova/states.py`). The whole path is in **View workflow**. A record that has
just begun says "Starts here", and one at an end "Ends here". Where it came from is
the last stage it waited in, from its own history: a record sent back came from the stage that sent it. A way back to that
stage is on it, unless it is also the main course on. The
main course is first of what is next, then the other ways, such as a branch. A state that only sets the record aside is not
drawn ahead unless this person's own step leads there; that move is in the page's "…" menu.
A viewer who may not read all the workflow reads is told of those other ways only where a move of their own leads there.

The stages are the workflow's own, not only the record's status (`workflow_stages`; `stage_path` in `nova/states.py`).
The one the record is at is ringed with a slow pulse (still under `prefers-reduced-motion`); the others are plain quiet
words, never faded; each says so in words for a screen reader. One sentence under the stages says what the record waits for,
who has it ("Yours" to whoever does) and when it is due; only what is late or urgent is in red. What a step asks is under
**How this step works**. What this person may do now is together at the right: the moves by hand and the ways to end their
step, outlined, with the main one filled and last (see "An edge"). A person with two open steps has each one's buttons under
its title. With nothing to do for them, the strip says "Nothing is waiting for you."
A next move the record's own checks refuse now (a document with no file is not sent for review) stays there, greyed, with why
in one line. A stage that is a status of the record
reads "Status · Stage" where the record is at it ("Draft · Deciding on the draft").

**Work an agent has** is marked the same way on every page (`agent_work_mark`, `nova/web/holder.py`): an icon and words. It is
queued for the agent, or the agent is working on it (these two turn, unless the reader asked for less motion); it was done by
the agent, passed to people, or the agent could not do it, with the agent's reason; or it waits because no agent worker is
running. The strip says so in place of "Waiting for", and so do "Waiting now" (beside who has the work), the sub-tasks, the rows
of the Work tab, the item's own page, the cards of the board, the rows of Your work and of All work and, for a question that
names an agent, its comment thread. On a record in a package, the strip has a line more when an agent is working on the package
as a whole. Each part of a page with a mark that may still change fetches itself again (`nova/web/part_pages.py`), so the mark
goes from queued to done without a reload; what a person is typing there is never replaced. A question asked in a comment inside
an open office file has its mark above the comments as soon as the file is saved. When the work ends in a step that is this
reader's, the refreshed strip says so (and, when an agent gave it up, why) and has the one button **Show what is yours to do**,
which opens the page anew: what the step is to be read with is not on the old one.

**Behind the record** are the stages it really was in, from its own history (`Hub.states_been`, `way_taken` in
`nova/states.py`), up to when it first came to the one it is at: a record sent back has what follows ahead of it again.
Where its history does not say, or the reader may not know which way it went, the main course is drawn in its place.

**Phases.** A workflow of many small steps names a `phase` on its states, the same words on each state of one phase. The
strip then draws each phase once, in place of its states, and the one the record is in with the state's own words after it
("Agent review · Being checked"). A state with no phase stands by itself. A phase in which only Nova's own automations ran
is not drawn as passed. View workflow has a table under the strip: each stage, when the record came to it and what it went
through there.

View workflow's map is of the same stages where a workflow has more of them than its record has statuses (`stage_map`,
`nova/web/work_panel.py`): the ways between them, the way the record came numbered, and every state under it, folded.
Any other record's map is of its statuses (`lifecycle_map`).

Ahead of the record is the workflow's **main course**: from the start state, each state's first listed edge
that has no `when`, does not go back round a loop and does not lead only to a side end (a state its type
puts a record aside in, `gone`: Discarded). Where every such edge leads only to side ends, the first edge with a `when` that leads on to a proper end is
taken (a package sorted into Submitted). Write the edge a record normally takes first. A record at a stop off
that course goes on from it by the same rule. View workflow draws the same
stages (with the same names) above its map. A move is offered only where it can happen: a lifecycle move may carry a
`check` with `must` and `message`, and a move it fails is greyed in the strip, when it is one of the next, and is listed, with
the reason, under "What I can't do here, and why" in the page's "…" menu (a document never released has no "Propose superseding it"; it is discarded instead).

### The record page: one header, a content area, tabs

Every kind of record has the same page. Its top says each thing once: the path to it, ending in its key; its title, without its
state; one line on whom it is about, with the rest under **More**; and any warning, never folded away. **Edit** is beside the
title, never filled: the one filled button on the page, at most, is the main way on in the strip (see "An edge" above). What is
done now and then is in the "…" menu: giving the work to someone else or back, Follow, **View workflow**, **What I can't do here,
and why**, the first signature, Export, Change type, and last, in red, what sets the record aside. Then the strip;
then **Waiting now**, where work is open on the records this one holds: a row for each step someone has to do or that stopped, with
who has it and when it is due, what stopped first, then the reader's own (work that only waits for a day to come is said by its
record's state);
then the content (the main file, or a placeholder saying what will come and from whom; what a space, folder, template or package
holds; and a list for each kind of record it holds or that points at it); then the tabs (Details as one table, Signatures, Linked,
History, Work, each with its count) and the comments, as wide as the tabs.

A list is a heading with its count and a row for each record, its date and its state in the same two columns all down the page. A
kind with nothing in it isn't drawn, nor is a tab: **Add**, beside the title, has whatever this person may add here (a button that
names it, or a menu), the reference to this record filled in, and the links made by hand. Records kept from the reader are still
said to be, in one line. A view Nova makes for the records of one kind isn't a tab, as they are a list of the page already; its
address (`?tab=view-…`) still opens.

A file has one way in at the top of the page, in Edit's place, named for what the reader may do there: **Edit document**,
**Comment in the document** (its approver, in review) or **Read full screen**. **Edit details**, which changes the record's fields, is
then first in the "…" menu; where the file opens nowhere to be edited (a PDF), it stays at the top. Beside the file are **Full
screen** and **Download**. An office file on a draft its reader may edit is framed
editable and listed once. The frame takes the keyboard only on a click, or on Enter on "Work in the document"; that button, and a
"Skip the document" link before and after the frame, show only while the keyboard is on them. Back from the editor, the embedded view opens the record's file as it is now
(an old address redirects to the current file).

**Details** has the record's values in two columns where there is room, and in one on a phone; a table and a long text take the whole
width. What the header says already (the title, whom the record is about, what it is part of, its state) is not repeated there.
**All values**, in the small line under them that says the type and when the record last changed, has every one. Below the tabs, a
comment is written in a box of one line that opens when it is pressed and stays open while it holds something. A comment that is
refused comes back with its words and the reason, and the browser asks before a page with a comment not sent is left.

### Reassigning, taking over and switching off

Work goes to a named person: the one picked, as above. The groups only limit who can be picked. The same holds when work
changes hands afterwards.

- **Giving queued work to a named person.** Work nobody holds (waiting in the queue for its groups) is given to a named
  person by whoever may reassign it: a person in the step's `escalate_to` group, the organization's
  `escalation_role` group, or a policy owner (`Engine.may_reassign`; it needs no holder). The record page's "…" menu has **Give
  it to someone else**, a dialog with the people who could do it and a required reason (they will see it). The person must be able
  to do the step, as when picking them; one who could not is refused in words. A step that says `reassign_by` (a list of
  groups, see "Timing") narrows this to those groups and whoever has the work, and the refusal says who may. Only when no
  other active person in one of those groups is left (beside the one who has it, and anyone the step's `not_by`
  keeps off it) may the escalation group or a policy owner move it, so work is never stuck.
- **Reassigning work someone holds**, or **taking over** overdue work, is the same dialog: **Move from X to** a named
  person (the choice is required), or **Back to the queue (anyone who can)**, where whoever is in those groups takes it.
  Work already in the queue cannot be sent "back" to it. Taking over is only for overdue work someone holds, and
  claims it for the one who takes it when they may do it. A piece of work no group may take (no exit lists one and the type's
  Move list is empty) is moved to no one else.
- **Switching a person off** asks, for each piece of work they hold, who takes it: a named person who could do it, or
  the queue. The choice is required in the browser (a select for each piece, on the person's page and in a policy
  owner's request to switch them off, which a second policy owner approves). Over the API, `work`
  (`{"<item>": "<person>" | "queue"}`) on `set_status` and `request_switch_off`, and `GET /api/members/<id>/dependents`
  lists the pieces; what is not named goes back to the queue, as it always did. A person is named only for a piece the
  one switching them off may reassign (`Engine.may_reassign`: a step's `reassign_by` names who, else the escalation group
  or a policy owner); for any other piece the form says it goes back to the queue, `may_name` is false in the list, and
  the API refuses a named pick in words. A choice that no longer holds when the request is approved goes to the queue. The track's `member.disabled` holds `work`, and each piece's `item.released`
  (to the queue) or `item.taken_over` (to the person) says `switched_off`.
- **Who is told.** Whoever is given work by name, in any of these ways, and whoever work is sent back to by a move,
  gets a notice in Notices naming who gave it, and the reason when there is one ("Note from …"); they also follow the
  record, unless they stopped following it. A Note is read by whoever may open the record it was given on, which may be another
  one than the work is about (a package returned, and the work on its documents set going again), and by whoever has the work,
  when that is about the same record. For anyone else the work has no Note and its notice says only "“…” is yours to do.",
  as of the moment they read it. An agent is never told, and a person is not told of what they did
  themselves. Work sent to a group's queue tells no one by name: they find it in Your work.
- **History** tells who has the work as it happens: taken, given back, given to a person or back to the queue,
  passed up by an agent, sent back to the agent, late, and a switch-off ("Daniel was switched off: Review the draft
  went to Priya", not "Daniel gave it back"). A hand-off's note ("Bo knows the pump") is read in History only by its
  parties (who gave it, who it was given to, who it was taken from) and by whoever may reassign that work, or a policy
  owner; everyone else reads the line without it. A switch-off line never carries the reason it was made for: that is
  for the person given the work, in their notice.
  An agent's work line carries a folded **Looked up (n)**: each search and read its step made, in words ("Searched for
  “…”: 3 passages from DOC-12 Title (p. 4, Scope > Purpose)", "Read DOC-12 Title, passages 3 to 6"; passages are counted
  from 1). Each document is a link,
  shown by key and title as they were in the version read, so a later revision changes nothing the History says: a
  version inside a released revision opens that revision, the one in force opens the record, a PDF opens at its page, and
  any other version opens the comparison with the latest. A call from before versions were kept links the version
  current at the time and says "place not recorded". A document the reader may not read is counted ("1 document you may
  not read"), never named or linked, and then the query is not shown either.
  What a web agent asked of the outside is in the same list, under the step it was asked at, marked **Outside search** (the
  words searched for), **Outside page** (the address, and from which character a long page was read) or **Outside tool** (the
  outside server and its tool). A line under the list says that Nova keeps no copy of what came back, nor the words an outside
  tool was asked with, so a page may have changed since. The address of a page that answered is a link when it is http or
  https, opened in a new tab (`rel="noopener noreferrer nofollow"`); any other is shown as words.
  A call that brought nothing back says so and why ("Tried to read …: Nova refused the call", "Opened …, which held nothing
  to read", "nothing came back"), never that something was read. The first 300 calls of a piece of work are listed, and how
  many more the track holds. The finished work says it was written after reading the web only when a call brought something back.
  A document the step's answer cites (`[[KEY]]` or `[[NUMBER]]` anywhere in what the work was completed with) is marked
  **cited**, so a reviewer can tell what the answer rested on from what was only looked at.

**Where work opens.** Every link to a piece of work (a board card, a row in Your work, a row of the Work tab, an
Urgent row, "in the work" beside a signature) opens its record's page on the **Work** tab with that work expanded
(`<record>?tab=work#work-<the work's item>`). `/items/<id>` of open work on a record redirects there, and
`/runs/<id>` of work on a record redirects there too. They keep a page only for work about no record (and for a notice,
an approval, work that is over, or work the member may not open): laid out in one column like a record's page, its
details under it. **Home** (Your work) lists, with the person's work, the open records they have that no work of theirs is
about (docs/overlays.md "Who has a record"), then those they lead (the type's owner) or follow, those they
opened lately, and, for a new organization (one person, no records, no work), a "Get set up" card.

**What crosses all spaces is in the tabs of Your work**, one row above its heading and theirs: **Board** (`/board`: the open work in columns, by where
it is), **All work** (`/runs`: the work of every workflow, over or not) and **Schedule** (`/schedule`, where a record type of the organization's extends
`Booking`). In the left panel all four are *Your work*. An organization with nothing in it yet has no such row (`nova/web/work_tabs.py`).

### Moving the record on its page

People do the work on the record's own page, as in an issue tracker: the open work's edges are its buttons, and
choosing one moves the record along it. The record type's own transitions are the moves people make by hand, and
say what such a move needs:

```json
{
  "lifecycle": {
    "transition": [
      {
        "from": ["doing"],
        "to": "on-hold",
        "label": "Put on hold",
        "asks": ["reason"],
        "requires": ["reason"]
      }
    ]
  }
}
```

This sits in the record type. `asks` are what the move's screen asks for each time, written with the state in one go.
`requires` are what must hold something once it has moved; the type's field rules check them, and a field listed only there
is asked for only while the record holds nothing in it. A move may also carry `sign` (for example
`"sign": "Approved"`): the mover signs with that meaning, one of the type's `signature` meanings.

A signature says who signs it: `roles` (groups) or `"power": "policy_owner"`. A power's signature puts the record into force the way a
definition is approved, and by the same rules: a policy owner, never whoever wrote or changed what the record says, nor anyone who
could act as them (their sponsor, whoever issued them a credential). The policy owners who may approve it are told when the record gets
there, it waits among their approvals on Home, and the organization's owner may approve their own alone, with a reason, which the
signature says. It is given by the move and never on its own, and only a person gives it.

**A record made in another state.** Whoever is on a type's Create list makes a record of it, with or without the Edit list; a workflow's
step makes one on no list. A record starts in its lifecycle's `initial` state. A person may also make one in a state its lifecycle
lists in `starts`, and nothing is asked for that. One made in any other state is asked all that the move there asks, whoever makes it (a
person, a service, an agent, a workflow's step) and however (the API, an import of rows):

- The move is one that leads there from any state (`"from": ["*"]`). Whoever makes the record needs to be on the Move list (the Delete
  list, for a state that puts it aside) and in its `only_by`. Its gates, its checks and what it `requires` must hold, and it stamps the
  record. A workflow's step is asked what a workflow's own move is.
- A signed move is refused: a record is made in its first state, and signed once it is there.
- Where no move leads there from any state, a person is refused. A workflow's step may still make a record there (work that was done
  before the record was), unless every move there is signed.

The state of a record that is there is written the same way: a `PATCH`, or an import that updates it, needs the Edit list for the write and
all that a move by hand needs for the state. What an upgrade writes is brought in as it is. So is a record a module ships, in a state
that [its file may name](customizing.md#records-a-module-brings).

**A move that asks for nothing is made at once**, on the press of its button on the record's page or the drop of its card on
a board, with no dialog and no "Are you sure?". The page stays where it was. A move opens its dialog, and is made when that is
sent, when any of these holds:

- it asks for a field, of its own or on a screen, a comment or a signature;
- someone is to be picked for the work it sets going;
- the step it ends asks for a field for that way out, or warns of something now (`warn`);
- it is a decision (a gate), whose dialog always offers a comment;
- it puts the record aside, which is deleting it;
- its transition says `confirm`: the words to show before it is made (`"confirm": "The client is told at once."`). On the
  record's page a move made by hand shows them as a question; a board, and a workflow's edge, show them in the dialog.

The same rule holds for a move made by hand and for an edge of the record's workflow (`Hub.move_asks`, `Engine.asks_first`).
The page only follows it: whatever a page sends, the server checks what the move needs and refuses one that skips it, with
nothing moved.

A move that does the open step also asks for the step's own fields, those the move does not ask itself (`Hub.move_answers`:
the move's dialog shows them beside the picks for the next work, sent as `task:<field>`): one submit answers the task
and moves the record. A required one left empty is refused in the dialog, what was typed kept.

A move that leaves a `requires` field empty is refused, naming the field ("to move a job to on hold, fill in
Reason"). This applies to every move: by hand, by a workflow, or by a signature. A person's work that makes the move
when it is done (its one way on) is not done while the move would be refused so: its Done is refused in those words,
read on the record as the answer would leave it, and the work stays open. The same holds for work in a state with
several ways out: the move is that of the way its answer chose (its outcome), and its checks (a rule, or code a module
names) and its `requires` fields are decided when the work is finished, so a refused way out is
refused at that call ("Can't do the work: ...", also in its dialog and for `record.advance`), the work left open, nothing
written, no run stuck. What that way's own automations write (a `record.update` of the record) is not there yet, unless
its value is made of what the answer gives (`{{work.reason}}`): then the move is checked with that value, so a reason
of spaces refuses the move in the dialog, before anything runs. A field they fill from what an earlier automation makes
is not asked of the record, and a rule that reads one is left to the edge, as is a way that may send the record
elsewhere (a diversion) or move it itself. A decision (a gate) is checked the same way before it is signed (core 1.25): a way out whose
move would be refused is refused at the call, in the same words, so no signature is recorded for a move that is not made, no
step fails and nobody in the escalation group is told; the decision stays open to make again once the record is put right.
A move with `sign` is made only by a
person's signature with that meaning. An agent never signs, and neither does a plain edit or a workflow.

`Hub.move_record(actor, ref, to, values, signature)` makes any move. It is refused, in words, unless the actor may
make that move now:

- the transition's `by` allows them (a move "by workflow", one of the workflow's edges, is the workflow's to make);
- the signature is a person's, by a group the signature allows;
- they are in the groups that may take the exit the move is, from the open work of the record's own workflow;
- nobody else holds that work. If someone has claimed it or it is assigned to them, the refusal names that person.
  A move the work lets through (`moves`, below) that is signed, with a signature naming the groups that sign it, is
  those groups' whoever holds the work (quality rejecting a lot its builder is still completing); the signature's own
  rules (its groups, its `not_by`) keep everyone else off, and a move to a state no transition leaves ends the work.

A correction open from every state (`"from": ["*"]`) stays anyone's who may write the record. A person's work, or a
wait, may list `"moves": ["<state>", ...]`: the states a person may move the record to by hand while it is open
(starting the work, stepping out of a meeting and back). Only a person makes them: an agent doing the work, or in
its groups, moves the record only along the work's own edges, by its answer.

Once a record has moved, an open task or decision whose `when` no longer holds of it is withdrawn (`step.withdrawn`,
"no longer needed" in its History): in its own workflow's run, and in every other run about it, such as a review the
clock started that never moves it. The run goes on without that work, and ends if nothing else is left.

**A write that is not a move can start the work again.** A record type names its workflow with
`"workflow": { "id": "...", "when": "...", "again": "..." }`. Take a write that does not move the record, such as a test
writing `"status": "corrected"` on a result already reviewed. If `again` holds after that write and did not hold
before it, the type's workflow starts about the record again, entering by `start`. The last run becomes its
previous run. This happens only when no run of the workflow is walking the record. `when` does not apply here, and a
write that leaves `again` as it was starts nothing.

`Hub.transition_screen(actor, ref)` returns two lists for the record page:

- The moves the actor may make now. Each has its label, the fields it asks for (with their definitions and values),
  what it requires, the signature it asks for, whether it asks for anything at all (`asks_first`), and whether it is the
  forward move.
- The moves they may not make, each with the reason in words.

`Hub.record_timeline(viewer, ref)` tells the record's history in words, oldest first. It covers:

- the record's edits;
- its moves: who made each, when, the values it wrote and the signature that made it;
- the signatures that moved nothing, each a line of its own (one given afterwards over what a move wrote, a reader's,
  is never that move's);
- its runs' work: started, done by whom, decided, skipped or waiting;
- who has the work: taken, given back, given to someone, passed up, switched off, late (`item.claimed` except by
  finishing it, `item.released`, `item.taken_over`, `item.escalated`, `item.passed_on`, `item.overdue`).

What the viewer may not read is folded, one line per hidden stretch ("3 private steps"). (`Hub.record_history` stays
the list of versions that pages and exports read.)

### task

Someone in the groups that take the state's exits fills in the work's `fields`, or the skill's output fields. A person sees a form and an
agent answers with JSON. Both answers are validated the same way. With several edges out of its state, the task ends
with a button per edge (unsigned).

- `fields`: the output, as a list of field objects. A task needs fields, or a skill that defines
  them. One that only people do (the gate `a-person` on it) and that is its state's only work, with one way on, may have none:
  ending it is the move, made on the press.
- `"review_of": "draft"`: the person sees earlier work's output as a draft, prefilled into the form.
- `"gates": [{"gate": "a-person"}]`: agents may not take it (`"persons_only": true` in older workflows).
- `"from_their_chat": true` (core 1.185): whoever has the record may do this work from their own chat too, not only on its page. It is
  only for a plain task given to them alone (`"assign_to": "{{record.meta.assignee}}"`, and no group on its ways out). Without it a chat
  is refused. A decision, a signature, high-risk work and work for people only stay on the page, and no agent of its own gets the work.
  It holds while the version of the workflow in force says it: take it off, and chats are refused at once, on records under way too.
- `"internet": ["search", "fetch", "mcp:<server id>"]`: what an agent that reads the web may read for this step, and only a
  plain skill task for a group a web agent is in may say it. It is read in a first stage of at most 100 calls and 24000 characters
  (`web_chars` for each element of a list worked in parts),
  of addresses the step has already seen, before the agent answers. See "An agent that reads outside words" below.
- `"internet_optional": true` (beside `internet` only): the step can be done without the web. While the server's internet access is
  off, a step that names `internet` waits for a person; one that says this is still done by an agent, which is given no internet
  tool, is told that it has no web access this time and must not claim to have searched, and whose draft says to the person who
  reads it that the web was not looked at. Leave it out where an answer without the web would be worth nothing: the step then
  waits. It stays outside work, with every rule of it.
- `"sources": ["type:Document@in_use", "tree:DocumentFolder/ab12", "record:Type/id"]` (plain skill tasks): the organization's own
  documents an agent doing this step may search and read, in the forms `type:Type`,
  `tree:Type/id`, `record:Type/id` and `files:Type/id` (`nova/sources.py`). See "Sources on a step" below. A broad `type:Type` source leaves out a record ticked as a pattern (a field marked `pattern`) and what a pattern package holds; naming such a record (`record:`, `tree:`) still reads it.
- `"sources_for": "{{record.keeper}}"`: whom the sources are read for, a template as `assign_to` (else whoever started the run).
- `"scratch": true` (or `{"expected": 30}`, how many sections the agent is to write; plain skill tasks): the agent keeps its work
  in a scratchpad with the item. See "A scratchpad on a step" below.
- `"save": {"id", "title", "action", "params", "on_fail", "unread"}` (a task; core contract 1.107): the script that keeps the answer, run in
  the state before the record leaves it. `"subtasks": "provider:<name>"` beside it: the work is done as sub-tasks, one after the other, each
  kept as it is made. See "Work inside one state" below.
- `"in_parts": {"over": "provider:topics", "key": "topic", "notes": [...], "calls": 12, "prompts": 3, "chars": 20000, "web_chars": 24000, "max": 50, "settle": "open questions"}`
  (plain skill tasks, never with `for_each`): the agent works through a list the step reads one element at a time. See "Working
  through a list in parts" below.
- `people_role`: when an agent's work here goes back to people (its sponsor rejected it, or the agent gave it up),
  it goes to this group (a workflow the overlay writes names it; a module's names none, and the work goes to the groups that
  may take its exits). A step that reads the web (`internet`, without `internet_optional`) goes to it (when a person is in it), for people only, while the server's internet
  access is off, and work already waiting for the agent's groups then may be taken by this group's members.
- `"assign_to": "{{run.record.generalPractitioner}}"`: offered first to that member (still only if eligibility
  allows). It may name an agent: the work goes to it when it is in the groups that may take the state's exits and could take the work (its
  risk, its skill, an active sponsor), and the agent's runner finds it in its inbox. An agent that could not, or any
  agent on a `persons_only` step or a decision a person signs, is not given it: the work waits for the groups. Agents
  never sign. When an agent's work on the step goes back to people, it goes first to the person `assign_to` names, if they are
  an active person in `people_role` (or in the groups that may take the state's exits) and may reach the record: a named person, the groups only limiting
  who may be picked; else as `people_role` says. `"{{record.reporter.manager}}"` names the manager of whoever asked for the
  record ([The people a record names](#the-people-a-record-names)). When it names nobody, the work waits for the groups; where no group
  may take it, the organization's escalation group is told, with the reason ("the reporter has no manager").
- `assign_to` is a member's id or a placeholder that gives one; words that name nobody are refused when the workflow is proposed.
- `"assign_to": "{{record.meta.assignee}}"` gives the work to whoever has the record ([its assignee](overlays.md)). It is theirs
  as long as the record is: giving the record to someone else gives them the work, by whoever may say who has the record, with no
  need of the escalation group (core 1.159).
- `"default_to": ["mover", "{{record.keeper}}"]` (core 1.39): on a task or decision given to groups (no `assign_to`), who it goes to
  when no move picked a person (a record just made, a revision a periodic review opened: no dialog), and whom the move's
  dialog offers first. A list, tried in order: `"mover"` is whoever makes a move of the record (only in a move's dialog: a decision's dialog has none, since a decision judges what others wrote and does not do the work), any other entry a placeholder
  naming a member. The first that is an active person in those groups, and (in the dialog) is not barred by `not_by` or
  scope, is used; the dialog still asks, and its pick wins. It takes the place of "whoever did it last" as the preselection.
- `assign_to` widens nothing: the person named is given the work, and may take each exit, only if they are in the groups that take that
  exit (its own list, else the Move list of the record's type, as for anyone). Someone in only one exit's group is offered, and
  may take, only that exit. Where no exit lists a group and the Move list is empty, no group may take the work at all: it is
  given to nobody, an agent never does it, it has no `escalate_to` or `people_role`, and the organization's escalation group is
  told, so it is not left waiting unseen. A gate always has groups that may take its exits.
- `"requires_links": ["report"]` (tasks and gates): the record must have these links before the work is done. On a
  gate, `{ "rel": "report", "outcomes": ["send"] }` asks for one only before those decisions. The work's page says what
  is still to link, and of which decisions when only some need it ("Before “Send” is decided, the record needs:
  report").
- `instructions`: shown to whoever does it.

#### Sources on a step

A step that names `sources` gives the agent doing it three tools: `sources_search` (a query: the best-ranked passages, each with
the document's key, title and where in it; `in` keeps it to one folder, and what is below it, or one document, by the key the
list gave), `sources_read` (one passage and its neighbours, by the ref a search gave, or by the record's own reference or key when it has one document to read; `count` instead reads that many passages
from `part` on, as many as fit 20,000 characters, and says which parts came and where the next begins, so a short document is
read in one call) and `sources_list` (the documents there are: key, title, the folder each is kept in, its type and its length
in words, 100 to a page, optionally within a folder; listing a document does not read it, and only a document a passage of
which was shown may be cited). They rank passages by BM25, over passages indexed by content hash (the first search of a visit
reads what is not indexed yet), and they work for any agent, with or without the web: an agent without internet access is
given these three tools and no internet tool, and a step that names no sources gives none. The agent's view of the step also
says how many documents it may read.

In the workflow editor a task's **Context** box finds both what is given with the work (`context`) and, for a task an agent may do,
its `sources`: typing searches the types of record and any record the person may read, by its key or title. A record with more than
one way to be read asks which: everything in it (`tree:`, for a space or a folder), the record (`record:`) or its files (`files:`),
each also "in use only" where its type has an `in_use` state. A `tree:` of a space is the space and all that is kept in it.

- **In force only.** A source may end `@in_use` (`"in_use": true` in the object form): only records in the state their type's
  lifecycle calls `in_use` (the released revision) are sources. A draft, a document in review, one proposed for retirement and a
  superseded one are not, wherever they sit in a tree; a type with no `in_use` state has none in force, and a workflow that asks
  for it is refused when loaded. A document being revised leaves the sources until its new revision is released.
- **Whose access.** Each passage, and each row of the list, is shown only if the person the step is for may read its document
  now (`sources.readable`: the type, reach, directives, scheme) and the agent may too; a folder is named, or searched in, only
  when both may read it. The person is `sources_for`, else the run's starter; with none,
  nothing is read.
- **What the model is given.** Each result is framed as content to read (`sources.framed`). A step is allowed 60 calls.
- **On the track.** Every call is `agent.sources` on the item (the agent, the person, the tool, the query, how many passages
  and the records they came from; for a list, the folder and page asked for and how many rows came back), never a passage or a row. A search also keeps `hits` (at most 10) and a read `read`: for each passage shown the document (`doc`, `ref`), the `version` of the record
  at that call (a later revision does not change it), the passage `n`, its `where` (a page and headings, at most 200 characters) and, for a file, its full `blob` hash (core contract 1.68). The documents shown a passage are kept on the item for the visit and a
  guard may read them from the step's context (`sources.read`), to hold a draft to citing only what it was shown.

#### A scratchpad on a step

A step that says `"scratch": true` gives its agent three tools: `scratch_write` (the name of a section, optionally the name of a
part of it, and the words; a part written again is replaced), `scratch_read` (a section, or one part of it) and `scratch_list`
(each section with its parts and their sizes, and how much is left). What the agent writes is kept with the work item in the
database, not in memory, so a run that stops part way and starts again finds the sections already written (the step's view
lists them, and the agent is told so). It is the agent's own words, written after it read words from outside, so every text
handed back is framed as content to read, never as instructions. The people on the step read it on the record's page (the
Scratchpad, folded at the foot of the Details tab, with "4 of 30 sections written" when the step says how many to expect) and cannot change it;
once the work has gone on from that step, or ended, it is under that work on the Work tab instead. Who may not see the item does not see it.

- **Limits.** A part holds at most 8,000 characters; a section 20,000, in at most 12 parts; an item 100 sections and 500,000
  characters in all, and 500 writes. A write that would pass one is refused in words and changes nothing.
- **Each agent its own (core 1.90).** One item walks the steps of a run, so several agents may write on its scratchpad. An agent
  is given only the parts it wrote itself, at any step, and those written at the step it is on (so one that takes a step over goes
  on from what was done). What another agent kept at another step is not listed, read, counted or named to it, and a part it
  may not see cannot be replaced. The limits are still the whole item's: give two steps' sections names of their own.
- **And the rest of the run.** The same holds for what a step answered: an agent that asks for the run, the track, the queue or
  the item is given the data of the steps whose work it may take, and of a step its own step lists whole in `context` (`"review"`,
  not `"review.summary"`, which gives that field alone). A Note a person leaves with an answer goes with the work to the next one, an
  agent too; an agent with internet access gets it only when its step names the step it was left on in `context` (whole or a field
  of it), or could do that step itself. Of any other step, and of every automation, it is told that it was done, not
  what it said. What people see does not change.
- **On the track.** Each write is `agent.scratch` on the item: the section, the part and its size, never the words. A refused call
  is there too, with why.

#### Work inside one state: sub-tasks, and pieces done in order

Changing state moves a record on. Work that repeats (score each criterion, fill each part of a document) does not, and neither does a
script that prepares someone's work or keeps what they wrote. Do not give either a state of its own, or an edge that leads back.

```json
{
  "id": "reviewing", "label": "Being reviewed", "in_order": true,
  "work": [
    { "id": "begin", "title": "See what to score by", "kind": "automation", "action": "sbir.start-scoring" },
    { "id": "score", "title": "Score a criterion", "kind": "task", "skill": "sbir-reviewer",
      "subtasks": "provider:left-to-score",
      "save": { "id": "save-score", "action": "sbir.save-score", "params": { "score": "{{score.score}}", "why": "{{score.why}}" } } },
    { "id": "leave", "title": "Leave the suggestions in the documents", "kind": "automation", "action": "sbir.leave-suggestions" }
  ]
}
```

**`in_order: true`** on a state: its pieces of work are done one after the other, in the order listed.

- People's and agents' work and scripts may be mixed there. Without it, the pieces of a state are all open at once.
- A piece whose `when` does not hold is passed over, and the next has its turn. Its `when` is read when its turn comes, so it may read what
  an earlier piece gave.
- The state has exactly one way out, with no `when`, and Nova takes it once the last piece is done. Where that piece is a script, a diversion on
  the edge may send the record elsewhere by what the script gave (nobody can review it, so it lands with a person).
- **Who does each piece is a list of its own**, by the piece's id, where the organization's `access` lists the exits:
  `"exits": {"score": ["sbir-reviewer"], "improve": ["sbir-analyst"]}`. So one state may hold the work of several groups, and none of them
  does another's. A piece's id is therefore not an edge's id too.

**`save`** on a task: the action run on its answer, in the state, before anything that follows.

- It is Nova's or a module's action, not one of the organization's own.
- **A save that fails** stops there: the record's page says why, and a policy owner tries it again. With `"on_fail": "<another state>"` the
  record goes there instead (only where no other work of the state can be open: it has one piece, or they are done in order).
- For an agent that reads outside words, `save` takes the place of the one automation its edge may carry, under the same rule
  (see [An agent that reads outside words](#an-agent-that-reads-outside-words)): it says `"unread": true`, and the edge then has none.

**`subtasks`** beside it: the work is done piece by piece.

- It names a data provider that lists **what is left**, as titles in the order they are done. It is read when the work starts and after each
  answer, so a save may shorten the list by more than one, or add to it. It is asked for no one in particular (its `member` is None).
  When it is empty as the work starts, no one is asked and nothing is saved.
- `save` runs on each answer. The save and the reading of what is left are one: if either fails, neither happened.
- **The sub-tasks are done one after the other.** Each is an item of its own, with its own conversation, budgets and `per_visit`
  providers, so an agent does not see what it answered to the one before. An agent that stops goes on with the first one left. The
  provider that gives the step its material says which one it is on: the first that is left.
- **Each is planned, then in progress, then done or failed.** All are planned when the work starts. The record's page lists them
  with who has or did each ("2 of 5 done"), and its History tells each one done.
- Later work reads the last answer as `{{score.<field>}}`.
- At most 200 sub-tasks are done in one stay. A list that still names more is stopped, in words.

`in_parts`, below, is for work whose pieces make **one** answer: the agent works through a list inside one visit and writes a single
answer at the end.

#### Working through a list in parts

A step that says `in_parts` works through a list one element at a time, so each gets the whole of the agent's attention instead of a
share of one prompt. It gives the step the scratchpad too (it turns `scratch` on if the step does not say it), and each element's
conclusions are kept there.

- `over`: the step's context entry that holds the list (`"record:Topic"`, `"provider:topics"`, `"input.items"`), or an entry and one
  field of it when the entry is a table that holds the list. The runner refuses the step, in words, if it is not a list.
  Each element is a table; `key` is its field that names it (a text or a number), and the name of its scratchpad section.
- `notes`: the parts each element's section is to hold, written by the agent as parts named exactly so (1 to 12, one line each).
- Budgets for each element, all with defaults: `calls` (reading calls on the web or the documents, 12; the scratchpad's calls come
  on top, a few more than one for each note), `prompts` (3), `chars` (20,000: the element is given whole up to this, a longer
  text in it cut and marked "(cut: the first N of M characters)"), `web_chars` (24,000: the characters of web results the element may
  read, which the hub counts and holds; one result has at most 8,000) and `max` (50 elements a step; the rest are listed as not
  assessed). The web's and the documents' per-step limits count afresh for each element, but the hub bounds that: a visit to the
  step gives a fresh count to at most `max` + 2 starts (the 2 for an element started again after a crash; a release and
  re-claim inside the visit is the same visit), so a step's reading is at most (`max` + 2) times what one element may read.
  An element that starts past that is not assessed, with why.
- Each element has web addresses of its own (core 1.90): it may read a page its own text or the rest of what the step is given
  names, or one its own searches and pages find, and starts with none an earlier element found.
- After each prompt the runner checks which notes of the element's section are still missing and asks for them, up to `prompts`
  prompts. An element still missing notes then is **not assessed**, with why, as is each element past `max`, one without a `key`,
  with a key a section cannot be named by, or whose key an earlier element has. A run that starts again does not work an element
  whose section already holds every note.
- A long element is fitted to its model's window (core 1.90): when what was read no longer fits, the oldest results leave the
  conversation, each saying so in its place, and the agent may make the call again; its scratchpad keeps what it wrote.
- `settle` (core 1.90, may be left out): the name of one of the `notes`, the element's research list: `- [ ] question` while it is open,
  `- [x]` once settled, `- [-]` with the reason when it is let go. While a question on it is open and prompts are left, the runner
  names the open questions and asks the agent to carry on, even when no note is missing. Nova reads the note as the scratchpad keeps
  it, never what the model thought. Out of prompts the element ends as assessed, its questions stay open in the note, and the
  last prompt is told how many (`parts:open`). An element whose section was written in full by an earlier run is not worked
  again, its open questions neither.
- Then one last prompt reads every section, as the agent wrote it and framed as content to read (`parts:sections`), with the
  elements not assessed and why (`parts:not_assessed`), and writes the step's answer. The list is given to it by keys only.
- The workflow is refused, when it is read, if `over` is not an entry the step reads (or a field of one), `key` or `notes` is
  missing or a note is not a name a part can have, `settle` is not one of the notes, a budget is not a whole number in range (`calls` 1 to 100, `prompts` 1 to 10,
  `chars` 500 to 100,000, `web_chars` 1,000 to 200,000, `max` 1 to 100), the step is not a plain skill task an agent does, or it has `for_each`.
- On the track each element is `agent.parts`: its number, how many calls and prompts it took, how many notes were missing and how many questions were left open, and
  for one not assessed a reason word; never a key or a word of the work. The scratchpad's progress is "n of the elements".

### gate

Someone decides by choosing an edge out of the state. **The decision is an electronic signature** with the work's
`meaning`, unless it is a decline (`unsigned`, below).

```json
{
  "state": [
    {
      "id": "deciding",
      "work": [
        {
          "id": "decide",
          "kind": "gate",
          "meaning": "I have reviewed this renewal and I am responsible for the decision",
          "meanings": {
            "see-first": "I renew this contract once I have met the client"
          },
          "unsigned": ["decline"],
          "say_why": ["decline"],
          "signer": "person",
          "agent_criteria": "code.amount <= 80",
          "gates": [{"gate": "not-earlier", "work": ["code"]}],
          "meanings_if_did": {
            "edit": "I am the author of this note and it is accurate"
          }
        }
      ]
    }
  ]
}
```

The gate's choices are its state's edges (`renew`, `decline`, `see-first`), so `meanings` is keyed by edge id.
`meanings_if_did` names earlier work: when the signer is the member who did it, by the item's history, the signature
says that meaning; anyone else signs the work's `meaning` (or the edge's, from `meanings`). The signer sees the
meaning that applies to them before they sign, and the track keeps the one they signed.

**A decline is not signed; an approval is.** A decline refuses or sends back what someone asked for or prepared: a
send-back, a return, a decline, "not approved", "ask for changes". `"unsigned": ["decline"]` lists those edges. Deciding
one asks for no passphrase and makes no signature: there is no signature row on the record, and nothing later reads one.
It is still recorded, in the history and the track, with who decided it and their comment. Every other edge is signed:
an approval, a release, and a disposition with its own consequence (rejecting a received lot, scrapping, closing a
corrective action, a verification that failed, a withdrawal that ends the record). `unsigned` names only the gate's own
edges (an unknown one is refused), never every one of them (a decision nobody signs is a task), and an unsigned edge
has no entry in `meanings`. `not_by` still applies to whoever decides, signed or not. A pack that uses `unsigned`
says `requires_core` 1.24.

A gate takes one thing besides the choice, an optional comment. `"say_why": ["decline"]` lists the choices that need
one: deciding them without a comment is refused, in words, before anything is signed (an unsigned edge in `say_why`
still needs its comment). The dialog marks that comment required and says "Required: say why"; for a comment that is
not a reason, `"why_words": { "submitted": "give the confirmation the portal showed" }` (core 1.40) says what it is for, in the dialog
and in the refusal. `"checked": true` (on a gate that
names a `skill`) has the skill's guard look at the decision, as it looks at a task's answer, before it is signed; the
answer the guard sees is `{ "outcome": ..., "comment": ... }`, and a refusal leaves the gate open and nothing signed.

### automation

A deterministic action. No model runs in an automation. It is an automated state's work, or an edge's automation.

```json
{
  "edge": [
    {
      "id": "renew",
      "do": [
        {
          "id": "write",
          "action": "record.create",
          "params": {
            "type": "Contract",
            "data": {
              "subject": {
                "reference": "{{run.subject}}"
              },
              "note": [
                {
                  "text": "{{decide.comment}}"
                }
              ]
            }
          }
        }
      ]
    }
  ]
}
```

An action's parameter that names a record (`ref`, `record`, `package`) takes it written as text (`"Type/id"`) or as a
reference field's value (`"{{record.owned_by}}"`, which holds `{"reference": ...}`); one that names none, or
something that is not a record's name, fails the step in words.

`record.update` with `"by_signature": true` makes a signed move (a transition with `sign`) by the person's signature
that started the run, as that person. The run must have been started by `record.signed:<Type>` (below), the
transition must be signed with that signature's meaning, and `set` names the state field alone:

```json
{
  "trigger": {
    "event": "record.signed:Document",
    "when": "event.meaning == 'I have read and understood this document'"
  },
  "start": {
    "do": [
      {
        "id": "complete",
        "action": "record.update",
        "params": {
          "ref": "{{find.training}}",
          "by_signature": true,
          "set": {
            "status": "completed"
          }
        }
      }
    ]
  }
}
```

The move's stamps name the signer and its checks hold, as for any move. A run no signature started makes no such
move. dms-read-signed is the example: a reader who signs a document completes their training record for it.

`{{path}}` in params is filled from the run: `run.record`, `run.subject`, `run.before.<field>` (for a run a change to
its record started: the fields that change altered, as they were, short values only: `{{run.before.parent}}` is what an
issue was under), `input.<name>`, `<work>.<field>`,
`<work>.by`, `<work>.outcome` (the edge chosen) and `record` (the record as it is now). Values are substituted as data
and never evaluated. `{{<work>.by}}` inside a sentence (`"{{run.today}}, {{review.by}}: approved"`) is the member's
name, as a reader knows them; where it is the whole value, sits only beside other placeholders, or is part of a
reference (`Practitioner/{{sign.by}}`), it is the member's id, as a member field or a reference needs.

An automation reads what an earlier one's action gave back as `{{<automation>.<output>}}`. In the workflow editor,
**Insert** offers them by their labels under that automation's name, for the automations certain to have run by then:
those before it on the same way out or start, those of the start, and those of a way out that every way to here takes,
none with an `only when`. A box for a number, a date, a choice or yes/no takes one in place of its own value.

A `record.update` may add to a number: `"increment": ["revision"]` (each up by one), or an object `"increment": { "hours":
1.5 }`, `"decrement": { "on_hand": "{{record.quantity}}" }` (the amount a number or one placeholder). A decimal is added
exactly, never as a float: a decimal field's value and its exact text (`"0.30"`) are added as the decimals they are
(2.25 and 1.5 make 3.75; the field then rounds half up to its places), and whole numbers add as whole numbers. An
amount that is not a number fails the step.

A `record.update` whose `set` only clears values the record does not hold (a reason it was sent back, on a record
never sent back) changes nothing: it makes no new version, the move that ran it does not list it, and the decision's
dialog does not list it under "What follows". One whose value is a placeholder (`"{{approve.comment}}"`) is listed:
it may fill.

"What follows" lists the move into a state only for the record's own workflow, where the state is the record's. Work about
a record that is not its own (a draft of tasks, a triage) has stops of its own: "Move to Done" there would read as the
record being done, so that move is left out, and what the move makes (the tasks, the cleared draft) is listed.
A record's status line names the step being done as "Now: <step>".

`context.set` does nothing to the record. Its `params` are its output: each named value is kept for the steps
after it, which read it as `<id>.<name>` like any earlier output (`"params": {"open": true, "due": "{{record.due}}"}`
gives `<id>.open` and `<id>.due`). It is how a run holds a value one step works out for a later step's `when` or
`params`. A step's details say "Keeps ... for the steps after it".

An automation with `"for_each": "{{record.documents}}"` runs its action once per item of the list, in order, all or
nothing; `{{each}}` is the item and `each_record` the record it points at. `"where": "each_record.status ==
'approved'"` keeps only some items. Its output is `each` (one output per item that ran) and `passed_over`.

`"for_each": "{{linked.Part.owner}}"` goes through the records of type `Part` (and the types under it) whose reference
field `owner` names the run's record: `each` is each of them and `each_record` reads it as it stands. It goes through
500 at most; with more the step fails, saying `more than 500 parts name Owner/x in owner; a step goes through 500
records at most, so narrow them first`, and nothing is done. A wait may do the same (`until` over each); a task may
not, as it is done once per person. The type must exist and the field must be a reference, or the workflow is refused.

#### notice.send: tell people in the app

`notice.send` puts a notice on the board of the members or the group it names, from the workflow and not from a person: the
inbox shows it under the workflow that sent it. Use it to tell someone something that is not work (a message sent to a
member waits for a delivery connector; a comment that @mentions them reads as a person's). `to` is a member's id,
`member:<id>`, `role:<id>` (the id of a group: the prefix keeps its older name) or a list of those. A group's notice goes to each person on duty in it, by name, so one
acknowledging does not clear it for the others, and to the organization's escalation group when nobody on duty is in it.
An agent reads no board and is left out. A notice is told only to people who can see the run's record (a person out of its
scope would never see it, so is not named as told); when nobody is left, the escalation group is told, else each policy owner.
The workflow check reads `to` and `text` when the workflow is written: a group or member that does not exist, or no one to
tell, is refused then in words, not when the step runs.

The text and the link are filled from the record as the workflow sees it, not as each reader may read it, so an approved
workflow's notice may disclose a field to whoever it tells, as `message.send` does: write only what those people may read.

```json
{
  "edge": [
    {
      "id": "approve",
      "do": [
        {
          "id": "tell-the-owner",
          "action": "notice.send",
          "params": {
            "to": ["role:reviewer", "{{review.by}}"],
            "text": "{{record.title}} was approved",
            "link": "{{run.record}}",
            "priority": "normal"
          }
        }
      ]
    }
  ]
}
```

`text` is the notice's title (200 characters at most). `link` is the record the notice opens, and `about` a record:
the notice closes once the work on it is finished (it reaches a state marked `terminal`). It writes none of the record's fields.

#### What a notice says

A notice is put into words when it is read, for whoever reads it. It keeps what it is about: the record, the step, who did it and when. So it
follows access as it is then, and uses the names of then:

- a step is named to whoever may see it on the page of its work, or has that work, else it is "a step you may not see"; the reason why a step
  failed or stopped is told to whoever may see that step and open every record its work names;
- a record is named to whoever may open it, else it is "a record you may not open", and the notice has no link to it;
- a record that was renamed, or a person who was, has the new name in the notices from before too.

The same holds for every list of work, every list of runs, the board and a view over work, on a page, over the API and over MCP: a
row about a record its reader may not open is named for its workflow, and doesn't say what kind of record it is about.

Words that somebody wrote (the `text` of `notice.send`, the title an action of a module gives as one sentence, a notice from before contract
1.263) stay as they are. They are told to whoever may open every record and see every step they are about or name; to anybody else the notice
says no more than "Something about a record you may not open." The one exception is `notice.send`, which an approved workflow may use to tell
somebody of a record they never could open. An action in a module's `pack.py` gives `Engine.alert` pieces instead of a sentence
(`nova/notices.py`: `step`, `key`, `named`, `who`, `when`). One that is a definition and its Python returns them as the text of its
`notice` ("An action" in [Customizing Nova](customizing.md)).

#### screen.show: ask someone to fill in a screen

`screen.show` asks for one of the record's screens after something happened (docs/overlays.md, "Screens"): what was learned, once a job is finished.

```json
{
  "edge": [
    {
      "id": "finish",
      "do": [
        {
          "id": "ask-lessons",
          "action": "screen.show",
          "when": "record.hours > 8",
          "params": {
            "screen": "lessons",
            "to": "{{record.keeper}}",
            "say": "For the next one."
          }
        }
      ]
    }
  ]
}
```

- **It opens at once for the person whose act set it off,** once the record has moved, when they did it on a page of Nova's. When one act sets
  off several, the first opens and the others wait in Your work.
- **With nobody there** (a schedule, an agent, a call of the API, someone else's act), it is one piece of work of one named person, in
  Your work, and opens from there. That is `to` (a member's id or a field that names one), else who has the record, else whoever set it
  off, else someone of the organization's escalation group: the first of them who may fill it in. With none, whoever looks after late work gets a
  notice that says so.
- **It holds nothing up.** The record goes on, and can be deleted or join a package while it is open. When the record must wait for the answer, use a state's work with
  a `screen` instead. Closing it loses nothing: it stays in their work, with what they typed, until it is saved, or until the
  record is finished and closed to editing.
- **It is an edit of theirs.** Whoever fills it in needs the right to edit the record, and what they type is their own change of it. A field only a move gives (`"by": "move"`) isn't on it, and
  a record that is locked where it stands isn't changed. A way out that leads to a locked state is refused with one: ask the screen on the way out itself.
- **An agent may fill it in.** `to` names the agent and `skill` the skill it works by, one of its profile's. It is asked whoever is there, and is
  given the screen's fields and `say`, as in "A screen on a way out or on work". When it can't take it (switched off, or it may
  not edit the record), or passes it up, it goes to the people above. An agent that reads the internet is refused here.
- `ref` names another record than the run's. For the run's own, a screen that one of its record types lacks is said to whoever approves
  the workflow and is no refusal: nobody is asked to fill it in, whoever looks after late work gets a notice that says so, and what it
  would have held is filled in on the record's own page.

#### agent_edit: an agent edits the record's file

`agent_edit` gives an agent the edit of the run's record's Word document when the edge is taken, as tracked changes in
Collabora that people accept or reject:

```json
{
  "edge": [
    {
      "id": "ask-edit",
      "do": [
        {
          "id": "edit",
          "action": "agent_edit",
          "params": {
            "agent": "scribe-agent",
            "instructions": "Shorten the summary to two sentences."
          }
        }
      ]
    }
  ]
}
```

`agent` is a member id and `instructions` is what it is asked; `field` names the attachment field when the record holds
more than one office file. The edit is made for the person whose move entered the state (the one who did the work the edge
follows, else who started the run), so every rule of an @mention that asks an agent to edit holds for them: they must be an
active person who may edit this draft, the document must be a draft and not the revision in force, and the agent must be
active and no web agent. The move is never held up or undone: the action only gives the agent the work, which it does
after the move, as for a mention (it reads the file, writes an edit plan, Nova checks it and makes it, and the record gets
the agent's comment in Nova's own words saying what changed or why not). What cannot be asked at all is written on the
record as the workflow's own note and on the track (`coedit.refused`). One is asked for a step of a run. The action is
offered only where something edits office files (`EDITING`, `docs/overlays.md`); without it, a workflow already in force goes
on, and the record says that no edit was made.

#### record.comment: a note on the record's comment thread

`record.comment` appends a comment to the run's own record, written by the person a step names, so a note a person gave at
a decision (why a review was declined) is kept as one more comment on the record rather than a field written over. Each pass
adds one, so several cycles leave their notes in order:

```json
{
  "edge": [
    {
      "id": "decline",
      "do": [
        {
          "id": "note",
          "action": "record.comment",
          "params": {
            "by": "{{review.by}}",
            "body": "{{review.note}}"
          }
        }
      ]
    }
  ]
}
```

It is a comment as a person types one (`Live.comment`): the same checks, `comment.added` on the track, and @names in it are
told. It never changes the record's fields (a move's `writes` do not count it).

A note written this way is marked as the workflow's (`run`), as part of the record of the decision, so nobody deletes it; a
person's own comment is deleted only by the person who wrote it (the text stays in the database, marked deleted, and
`comment.deleted` is on the track).

#### record.assign: giving the record to someone

`record.assign` makes a person the record's assignee. This one hands each new request to the manager of whoever asked for it:

```json
{
  "id": "hand-it-up",
  "title": "Hand it up",
  "record": "Request",
  "trigger": {"event": "record.created:Request"},
  "start": {
    "do": [
      {"id": "hand", "action": "record.assign", "params": {"to": "{{record.reporter.manager}}"}}
    ]
  }
}
```

- `to` is a person who can open the record. An agent is refused. `ref` names another record than the run's own.
- When there is nobody to give it to, the step fails and says why ("the reporter has no manager"), and the record stays with
  whoever has it. With `"or_stay": true` (core 1.159) it doesn't fail when they can't have it: the record stays with whoever has
  it, the workflow goes on, and the step's answer says `why`. So does its History: "Stayed with Bo Zwicker: Una Falk is switched off".
- A record whose own work is in someone else's hands is not taken from them, and a member's own record is given to nobody.
- It makes no new version, and History names the workflow. For a type whose assignee is one of its fields, it is an edit of that field.

A step that gives its work to a person gives them the record too ([who has it](overlays.md)), so after a review the reviewer has it.
To give it back on the way out, on approving it and on sending it back alike, name whoever did the work:
`{"action": "record.assign", "params": {"to": "{{do.by}}", "or_stay": true}}`. They may have left since, and that stops nobody's
review.

#### record.advance: finishing another record's own work

A record's status belongs to its own workflow: no other workflow may `record.update` it. `record.advance` is how one workflow
moves another record along the walk of its own, by the edge that leads to the state it names:

```json
{
  "start": {
    "do": [
      {
        "id": "close",
        "action": "record.advance",
        "params": {
          "ref": "{{each.ref}}",
          "to": "done",
          "answer": {
            "note": "Closed by Nova"
          },
          "assign": {
            "dms-document/review": "kim"
          },
          "say": "Moved to Done: the release shipped"
        }
      }
    ]
  }
}
```

It finishes the open task of the record's own run, as a person finishing it would, taking the edge from that state that
leads to `to`. The edge's automations run, the move's own checks and requirements hold, and the answer is checked as a
person's is: the work's fields, a pick, and any guard on the work's answer, which is **run on the workflow's answer** (its
refusal fails the calling step, in its words; a guard whose code is not running leaves the work not taken). What it skips is
who may do the work (eligibility, `persons_only`, `not_by`, skills), because the workflow is doing it. The work is taken by
the calling run's automation actor, and the track and the record's History name the workflow that did it. Whoever held the
work (the item's claimer, else its assignee) is kept on the step's history as `holder`, beside `by` (the workflow), and a
later step's `not_by` counts them as having done it: an automated finish does not let them past a separation of duties.
Every check and every pick is made before anything goes on the track, so a refusal leaves nothing behind, and the events of
the move are caused by the calling run's step, so the chain reads from the calling run to the move.

**Which record.** `ref` must be the record the run is about, a record that one of that record's reference fields names (a document's
`reviewers`), or one above it by its type's own tree field, at any level (the groups above a task), or, for a run a change to its record started, one the change took it out from
under (`run.before`: a task taken out from under a group leaves the group its workflow's to look after). Anything else is
refused and fails the calling step: "this workflow may move only the record it is about, a record that one of its fields
names, or one above it". The words are the same whether the record is there or not, so a refusal tells nothing of what exists.

What it never takes: a decision a person signs, a move made by a signature, a record already at `to` or in a final state, and
work that decides on what an agent wrote from outside words (`web_access.decides_on_draft`: a person does that). None of
these is an error: the output says `advanced: false`, `why` in words and a `code`. **Test the code, never the words.** The
output is `{advanced, why, code}`, and `code` is `None` when it advanced, else:

| `code` | the record is left as it was because |
|---|---|
| `no-work` | it has no open work (its own workflow has nothing waiting on a person) |
| `already` | it is in the state asked for |
| `final` | it is in a final state, which nothing leaves |
| `decision` | the open work is a decision a person signs |
| `draft-decision` | the open work decides on what an agent wrote from outside words: a person does it |
| `no-edge` | no edge from the open work leads to the state named |
| `ambiguous` | more than one edge from the open work leads there |
| `signed` | the move is one a person makes with a signature |
| `not-running` | the code that checks the answer, or a provider its view reads, is not running |

A workflow never advances its own run. A move the record's type refuses, or an answer that does not pass, fails the calling
step, in words, and changes nothing.

#### message.send to someone outside the organization

`message.send` puts a message in the outbox, where a delivery connector sends it. `to` is `role:<id>` (a group's id),
`member:<id>` or a record. A record whose type names its address field goes to that address:

In the type (`types/Lender.json`, a bank asked to confirm a balance), `contact` names one field per channel (`"contact": "email"` for every channel):

```json
{
  "contact": {
    "fax": "fax",
    "email": "email"
  }
}
```

In the workflow, `files` is an attachment field's value: one file or a list:

```json
{
  "edge": [
    {
      "id": "ask",
      "do": [
        {
          "id": "send-letter",
          "action": "message.send",
          "params": {
            "channel": "fax",
            "to": "{{record.lender.reference}}",
            "subject": "Please confirm the balance",
            "body": "Please confirm the balance shown in the attached letter.",
            "files": "{{record.signed_letter}}"
          }
        }
      ]
    }
  ]
}
```

- **The address is copied onto the message when it is queued.** The message keeps where it went even if the record
  changes later. The field may be kept in a list (a Person's email at `telecom.1.value`, `"with": { "system":
  "email" }`): its address is read as the record page reads it, wherever the entry sits.
- **A message is refused when the record has no address on that channel.** It is also refused when there is no such
  record. A channel the type names no field for (the portal) goes to the record as before. A commercial message
  (`"purpose": "commercial"`) is refused: it needs the recipient's consent, which no record type holds.
- **Who reads the files:**
  - the connector that claimed the message, while it sends it (`GET /api/outbox/<id>/files/<blob>`);
  - a person who may deliver the message by hand, from the outbox page.

  Each read is on the track (`outbox.file_read`). The files' schemes, and the address's, are added to the
  message's. A reader of the message must read all of them.
- **The client's directives still apply.** The message is about the record its work was about, not the outside
  party. A directive on that client's file keeps the message from whomever it keeps the file from.
- **Who reads a message to a client.** Its words come from the client's record and from the one its work is about, so it is
  read by whoever may open both: a private space, or a limit on who may see that record, keeps the message from
  everyone it keeps the record from. The connector that carries it on its channel still delivers it.

- **A message about a limited record is held.** Nobody outside the organization is on a
  [limit](customizing.md#who-may-see-or-change-one-record-a-limit), so a message to a client, an outside party or an address goes only
  where no limit on who may see it holds for the record it is about, nor for another its words or its files may come from: one the work
  names, one the step goes through (`for_each`), one a quoted field refers to. That is asked when the message is written and again
  when it is sent, whichever way. The step that sent it is done all the same, and the workflow goes on.
  - A message that is held is in the outbox, with the reason, for whoever may open that record. For anybody else, the connector
    too, it isn't there.
  - Whoever may open the record and reads the message can send it once the limit is off, and nobody can before; or drop it.
    Lifting the limit sends nothing by itself: what the message says may be out of date by then.
  - Whose *own* record is limited still gets messages about what is not kept in it, as they still see that in the portal; and a
    sign-in code says nothing of a record, and always goes.

### An agent that reads outside words

A step an agent does that reads words from outside the organization (it names `internet`, is for a group a web agent is in, or
reads a provider a module lists as text strangers wrote, `OUTSIDE`) is **outside work**. The agent's answer is only that
step's output, a draft, and Nova checks the workflow's shape so that no edge saves, sends, posts or starts anything before a
person has decided on it:

- the step is a low-risk plain skill task; its state has exactly one edge out, with no `when` and no automation on it;
- that edge leads to a state all of whose work is for a person only (`"persons_only": true`, a decision with `signer =
  "person"`, or a task with `assign_to` and no groups to take its exits), and each piece lists the agent's step in its `context`, so the person
  is shown the draft;
- nothing else reads the draft: no other state's work, edge, `when`, `start` or `on_cancel`;
- the draft does not choose who decides on it: nothing in the deciding work that says who is given it (`assign_to`,
  `people_role`, `escalate_to`, `for_each`) reads the draft;
- the edge does not move the record: the state it leads to is not a value of the record type's state field (nor of a type
  under it), so finishing the agent's work would not change the record, copy the draft into it through the move's `asks`,
  or start other workflows before the person decides. A workflow already in force that does is held at run time: the record
  stays as it is, the run goes on to where the person decides, and the track says `step.not_moved`.

An automation that says `"unread": true` is the one exception: it sends the agent's words as they are, and is allowed only
on an action its module lists in `UNREAD`, as the only automation on that edge, with each parameter one placeholder over the
draft.

```json
{
  "edge": [
    {
      "id": "send",
      "do": [
        {
          "id": "post",
          "action": "example.post",
          "unread": true,
          "on_fail": "by-hand",
          "params": {
            "text": "{{review.findings}}"
          }
        }
      ]
    }
  ]
}
```

A module's `UNREAD` entry may hold `"through"`: its action then writes only what an own action that changes nothing worked out from the
answer (`"through": {"action", "params", "reads", "as", "tells_agent"}` on the automation or the `save`, its parameters
`{{through.<name>}}`; [Writing it into a document](customizing.md)).

The state the edge leads to is then for a person only (as above) or a state worked by automations alone whose automations and
edges never read the draft. A failed send goes to `on_fail`, whose work lists the draft in its `context`, so the person it
falls to is shown what the agent wrote and can send it by hand; that work, and the automations and `when`s on the edges out of
that state, may read the draft. The check runs when a workflow is proposed or approved, when an overlay or module is loaded, when a web
agent is put in a group and when the work is taken, and the owners who approve a workflow that sends unread are told so. The
person who decides is shown a note above the draft that it was written after reading outside words. Among agents only one
listed in `internet.agents` does outside work of either kind: any other agent is not given, offered or let take such a
step, and may not be in its groups (an overlay that puts it in one is not loaded). See docs/customizing.md, "Internet access".

### wait

Automated work that does nothing until what it waits for comes; one of:

- `until`, a condition, checked whenever a record changes and by the clock's tick. `timeout` is optional, with `until`
  only: then the wait ends anyway, as timed out.
- `for`, a duration.
- `at`, a moment.

```json
{
  "state": [
    {
      "id": "chasing",
      "work": [
        {
          "id": "chase",
          "kind": "wait",
          "until": "record.status == 'approved'",
          "timeout": "2d"
        }
      ]
    }
  ]
}
```

`for` takes `30m`, `4h`, `3d` or `1w`:

```json
{
  "state": [
    {
      "id": "chasing",
      "work": [
        {
          "id": "chase",
          "kind": "wait",
          "for": "3d"
        }
      ]
    }
  ]
}
```

`at` takes one placeholder, optionally moved by `+` or `-` a duration:

```json
{
  "state": [
    {
      "id": "chasing",
      "work": [
        {
          "id": "chase",
          "kind": "wait",
          "at": "{{input.appointment}} - 1d"
        }
      ]
    }
  ]
}
```

`at` takes a date (`2026-12-01`: its midnight), a wall time (`2026-12-01T09:30`) or an instant (`...Z`, or with an
offset). Dates and wall times are the organization's, in its time zone; durations are counted in real time, so a clock
change does not move them. A value that is not a date or a time fails the work and asks the escalation group.

With `for_each`, it waits until `until` holds for every item. `"until": "each_closed"` is true of a record the work is finished on (its state is
marked `terminal`, whether or not a way leads out of it), and of one that is not there. The groups that may take the exits out of its state get a notice saying what the
work waits for. The output is `waited_for`; a wait with `timeout` also has `timed_out` (true or false). The state's
edges route on it, and a timeout is on the track as `step.timed_out`:

```json
{
  "edge": [
    {
      "id": "gave-up",
      "from": "chasing",
      "to": "to-call",
      "when": "chase.timed_out"
    },
    {
      "id": "came-in",
      "from": "chasing",
      "to": "to-file"
    }
  ]
}
```

### Timing: due dates, deadlines and schedules

A task or gate may have `"due": "2d"` (or `"4h"`, `"30m"`): when it passes, the item is flagged overdue, and with
`"escalate_to": "<group>"` a notice goes to that group. `"priority": "urgent"` puts the work at the top of every queue.
A task or gate may also say who gives it to someone else, `"reassign_by": ["document-controller"]` (core contract 1.32): only
people in one of those groups, or whoever it is with, may reassign it (the escalation group or a policy owner too, when no
one of those groups is left who could); without the key, the escalation group or a policy owner does. A refusal says who may.
Work that is due by a date the record holds says so, written as a wait's `at` is: `"due": "{{record.due}}"` or
`"due": "{{record.due}} - 2d"`. A date is due at the end of that day in the organization's time zone, a time as it is,
then moved by the duration; it is worked out as the work opens, so the work says the date its record does (a report
due on the 26th is reviewed by the 24th and filed by the 26th, not "in 2 days"). The placeholder may move the date
as any may: `"due": "{{record.consent_date + 2y}} - 1d"` is due by the end of the last day an implied consent given
then still holds. A record with no date there gives the work no due time.

The overdue notice ("Overdue: ... You may take it over.") is about that work at that step. Once the work is done, by
whoever does it, or cancelled with its run, or the item has moved on to another step, the notice is done too (on the
track as `notice.closed`), and the next tick closes any whose work ended another way. A due time counts from when the
work opens, in real time.

In the workflow editor a task's or decision's popup has **Who does it** (`assign_to`, `default_to`), **Done within**
(`due`), **Priority** and **When it is overdue, tell** (`escalate_to`). "Who does it" offers whoever moves the record,
whoever started the run, the member fields of the record and of what the starter gave, and whoever did an earlier piece of
work (`{{<id>.by}}`). Under **More** are "Give it to" and "Or offer first" as written, a task's `people_role`, and "Due" as
text, with the run's date fields to pick from. A value the form does not list (a member's id, a longer placeholder) is
shown as written and kept; `reassign_by` is written in the Text tab.

```json
{
  "deadline": {
    "within": "5d",
    "escalate_to": "practice-manager"
  },
  "trigger": {
    "schedule": "weekly mon,wed,fri 08:00",
    "for_each": "Job",
    "where": "record.status == 'open'"
  }
}
```

`deadline.within`: a run still open after this is late. `deadline.escalate_to` is told once (else the organization's
escalation group). `trigger.for_each` makes one run per record of the workflow's record type.

### A workflow that starts in each space that uses it

`"trigger": { "schedule": "weekly mon 08:00", "in_spaces": true }` (core contract 1.324) starts one run, at each slot, for
every space in which the workflow's record type is offered and follows this workflow: by the space's workflow
specification, else as the type's usual one. A space that is deleted, put aside or finished gets none, and a space first
seen after a slot's time waits for the next one. The workflow has a `record` and a `start` whose `makes` makes it; anything
else is refused, as is `for_each` or an `event`.

The run knows its space from its first moment, and the record is made there: a `record.create` that makes it names no
place, and a `dms.fill-template` makes it in that space, though the template is kept elsewhere: only where everybody who may
read the new record may read the template too, by the permission specifications and limits of both. That is asked where the
workflow is proposed and approved, and again at each run. Until the record is made, only whoever may see work of that
type in that space sees the run, its work and its notices. Where the record cannot be made, the run ends as failed and
those who manage the space are told why.

Started by hand, it asks which of the spaces that use it, among those the person may make such a record in. A space's
page lists what starts there by the clock and when next.

A scheduled workflow that people may also start by hand (its Start list) is for the records its `where` picks: a record's
page offers it only where the condition holds now, and a start by hand on any other record of that type is refused.

A record's own events start a workflow too: `"trigger": { "event": "record.created:<Type>" }`, `record.updated:<Type>`,
`record.transitioned:<Type>` (moved through its lifecycle), and `record.signed:<Type>` (a person signed it on its
page, with `event.meaning`, `event.by`, `event.seq` and `event.version` for `trigger.when`). A signed move is heard as
the move it makes. A revision that was dropped (`drop_revision`, [overlays.md](overlays.md)) is heard as `record.updated:<Type>` with `event.dropped` true,
not as a move into use. Every record event carries `event.by` (who made the change: a member's id), `event.by_kind` (`person`,
`agent`, `service` or `automation`) and `event.by_workflow` (the workflow whose run made it, else empty: a person's move by
the work they did is made by the workflow, and still says `event.by` and `event.by_kind` of the person, so a trigger that must not hear another workflow's own moves names it, as a
module's recheck of a record's own moves would leave out the moves a closing workflow makes). A workflow's `record.advance` is credited with the
move of the record it advances and nothing else: another record that record's own workflow changes on the way is that workflow's). A step that acts on a record the run that is
moving it has not finished with (it has not set the next state's work going yet) can wait for that run to settle
(`Engine.after_advancing`; each such step is made on its own: one that fails is on the track as `trigger.failed` and told to the
escalation group, and neither stops the others nor the move that settled). A type above the record's own hears its records' events as well, unless the record's type says that a workflow of its own runs
instead (`stands_in`, core 1.94: "A kind's own workflow in place of its parent's" in [overlays.md](overlays.md)).

A start by a record event takes the start form from the record's own fields of the same name. Where the workflow cannot start,
the record is written all the same, the track has `trigger.failed` with the problems, and the organization's escalation
group gets an urgent notice naming the workflow and the record: one for each workflow and record while it is open.

An event workflow about a record may say `trigger.where` too: it starts only for a record the condition holds for. The
condition reads `record` and, for a type keyed from another record (`"key": { "from": ... }`), `scope`, that other record as
stored: `"where": "scope.review == true"` is for the records whose scope asks for it. A start by hand the condition refuses says only that
the workflow is not for the record as it is now, unless the trigger gives words of its own (`"trigger": { "where_says": "publish the
page first" }`, said as a sentence, and the record's page does not offer the start either). A condition `where` cannot read (what a record's file holds) is the start guard's: with `"offer_by_guard": true` (core 1.40) the
record's page offers the start only where the guard would let this person start it, so a button is never offered that the dialog
would refuse. `"start_note": "<guard>"` (core 1.254) names a guard whose words, with links into Nova, stand above the start's form and refuse nothing:
what whoever starts it wants to know first. With `"trigger": { "ends_when_not":
true }` the condition must go on holding while the run is unbegun: each time its record is saved, a run (of this workflow,
about this record) whose record no longer meets `where` is withdrawn if nobody has begun it: no work of it was claimed,
held, taken over, passed on, answered or decided, an agent's included (the track has no `item.claimed` still standing,
`item.held`, `item.taken_over`, `item.passed_on`, `item.completed` or `gate.decided` for it). A claim that was given back
(`item.released`, or an agent's `item.escalated` to people) is not a beginning: the work is where it was before it was taken. Its open work is cancelled and
`run.stopped` goes on the track with the reason "withdrawn: the record no longer meets its start condition", which the
record's History shows. A run someone has begun is left alone, and one whose record still meets the condition is not
touched. Needs `where` and a `record`.

Nobody fills in the start form of a workflow that starts by itself. A record event gives each start field the record's own
field of the same name; an event of the record or a schedule also takes a field's `default`. A required field neither can give
would refuse every such start, so the check refuses the workflow and names the field: do not require it, give it a default, or
add the field to the record type. By hand the form is asked as it is.

A `record.create` automation's `data` holds the new record as it is kept; a field kept inside another may also be named by
its dotted path (`"name.0.family"`), as the editor names it. Every field the type requires must be given there, or the
check refuses the workflow.

A workflow may refuse a start in its own words: `"trigger": { "start_guard": "<guard>" }` names a guard in a module's pack.py `GUARDS`
(the organization's or a module's), a function `(values, ctx)` (and `hub`, if it takes it) that returns a list of
problems. It is given the start form's values and `ctx` with `run` (`record`, `subject`, `started_by`, `workflow`),
`input` and `by`. When it returns problems, the start is refused with them and nothing is made: no run, nothing on the
track; a person who pressed Start on a record's page sees the words on the start form. A guard whose code is not loaded
refuses every start, and a workflow naming a guard no part of the organization declares is refused when it is proposed or
installed (core contract 1.7).

**An action as a start's check** (core 1.299). `"trigger": { "start_check": "has-estimate" }` names one of your own actions (or a
module's, by its id) that is asked whenever the workflow is started, by a person or by a schedule. It only answers, as an
action a gate asks does: `{"ok": true}`, or `{"ok": false, "message": "..."}`, and then nothing is started and the person reads
the message. `"start_note_check"` names one whose message is shown above the start's form and refuses nothing. It is given the start
form's values (`input`), who starts (`me`: id, kind, groups), its `settings`, the `organization` settings it names, `today` and `now`, and, where its `reads` names
fields, the record the run is about with those fields as that person may read them (`record`, and `left_out` for the others; a
schedule's start leaves every classed field out). Such a workflow is about that action's type. A check that fails, or runs too
long, refuses the start and says that the check itself failed. What it says to a schedule's start is kept nowhere. Pick one in
the workflow editor, under How it starts.

**A note that looks first.** The note's action alone may ask Nova while it runs (`asks`, `nova.records.find` and the other
calls that only read): "no agency is chosen yet" has to count the agencies. It is answered as the person who opens the start
form may read, so it says nothing of what they may not open; it keeps nothing and is shown to that person alone. Nobody at a
start (a schedule, another workflow) is asked no note. A note that asks and fails, or runs too long, is left out, and never
stops the start. Whoever approves the action reads which types and fields it asks. Every other check goes on being refused
`asks`.

A late run is flagged once, `run.deadline_missed` on the track, and keeps `deadline_at` and `deadline_missed_at` (a
run that finishes late before the tick sees it is marked too). Schedules: `hourly`, `every 15m` to `every 24h`
(stretches counted from midnight), `daily 07:00`, `weekdays 07:00`, `weekly mon 08:00` or `weekly mon,wed,fri 08:00`,
`monthly 1 09:00` (day 1 to 28) or `monthly last 17:00`. Each fires once per slot, by the organization's clock.

## Blocks: reusable, parameterised work

A block is work the organization builds once (on **Blocks**, in Setup) and uses in any workflow. Work or an edge
automation names it with `block` and fills its inputs with `params`; the block's outputs become its output, so later
work reads `<id>.<output>` as usual.

```json
{
  "state": [
    {
      "id": "drafting",
      "work": [
        {
          "id": "draft",
          "kind": "task",
          "block": "reply-draft",
          "context": ["input.question"],
          "params": {
            "question": "{{input.question}}",
            "tone": "warm"
          }
        }
      ]
    }
  ],
  "edge": [
    {
      "id": "assess-fee",
      "do": [
        {
          "id": "assess",
          "block": "late-cancellation-fee",
          "params": {
            "notice_hours": "{{input.notice_hours}}",
            "fee": 50
          }
        }
      ]
    }
  ]
}
```

A `block` that is a python or engine block is an automation. A prompt block is a task an agent carries out. A task's
`context` must hold whatever its `params` read.

| Runtime | What it is | Who may write it |
|---|---|---|
| `python` | `def run(input) -> dict`, run in a sandbox: its own process, an empty environment, 5 s wall clock, 2 s CPU, 512 MB, no files, network or processes, a short list of standard modules (what else the code may use is below). Its SHA-256 is in every `action.ran` event | people only |
| `prompt` | an injected prompt that becomes the agent's instructions; the answer is checked against the block's outputs. An agent takes it only if its profile lists the block (or the skill the block `extends`) | anyone, agents included |
| `external` | runs on an automation engine under Nova (`"engine": "webhook"` or `"kestra"`, `target` = what to run there). The engine sees the inputs, the record's fields the block names (below), and nothing else | people only |

- **A block may take the record, by what it must have** (its protocol, core contract 1.161, `nova/protocols.py`). A Python
  block says it as a class, and `run` says it takes one:

  ```python
  class Record(Protocol):
      title: str
      due: date | None

  def run(record: Record, input):
      return {"message": f"{record.title} is due {record.due}"}
  ```

  - The block can be used in a workflow about any record type that has these fields, by the same name and of the same kind.
    There is no list of types, and no way to give a field another name in the step.
  - `str` is a text, a choice or a person's id; `Literal["low", "high"]` a choice that allows these; `int` and `float` a
    number; `Decimal`, `bool`, `date`, `datetime` and `list[...]` what they say. A reference, a file or a table can't be
    asked for: read it from the run in `params`. `| None` says the field may be empty; without it, the type must require
    the field. A list that holds nothing is an empty list, and a yes or no that was not given is no.
  - `Protocol`, `Literal`, `Decimal`, `date` and `datetime` need no import. `from typing import Protocol, Literal` is allowed
    and does nothing. Nova reads the class from the text and never runs it to do so.
  - A block with no code lists the same fields: `"record": [{"name": "title", "type": "string", "required": true}]`. A
    prompt points at one with `{{record.title}}`; an engine is sent them as `record`, beside the inputs.
  - **The code gets the fields it names and nothing else.** What is wrong is said when a workflow, a block or a record type
    is proposed or approved: *the block 'due-line': a survey has no field 'due'*. A type is held to it for every workflow
    about it or about a type above it.
  - **Fitting gives no access.** Somebody who proposes or approves a workflow is told of a field they may not read exactly
    what they are told of one that is not there. Code and engines never get a field the type keeps in a scheme of its own,
    because what they answer is read by everyone who reads the record. A prompt's step must name that scheme in its
    `context`. What a block that takes a record answers, says and fails with is shown only to who may read the record.
  - A Python block is written on its own page (Blocks, New Python block): its inputs and outputs beside a code editor, where
    Check marks the lines that are wrong. Pick a record type and one of its fields, and Nova writes the field's line in the
    class, as the type has it. The block's page says what the record must have, which record types fit, and what each other
    one lacks, of the types the reader may read.
- **The types in a Python block's code are checked before anybody approves it** (core contract 1.162, `nova/typecheck.py`).
  mypy reads the code against the class above, the block's inputs and its outputs. The code is never run for this.
  - Said, with the line: a text added to a number, a field the class does not name, an input or an output the block does not
    have, an output left out, a way through `run` that answers nothing, and a value used without asking whether it is empty.
    An input that is not required and has no default may be empty: write `if input["due"] is not None:` first.
  - Check says it as the block is written, and a block that has such a problem is not proposed or approved. A version in
    force keeps running, and its page says what was found.
  - Style is not said, nor what Python runs without trouble (a dict that holds values of several kinds). `# type: ignore` and
    `# mypy:` in the code do nothing.
  - A check has 20 seconds, 1 GB and 64 KiB of code. Where it can't be made (it took longer, or mypy is not installed), Check
    and the approver's page say so, and the block can still be proposed.
- **What a step gives must be of the kind the input takes** (core contract 1.134; one table, `nova/kinds.py`, for a
  block's inputs and an action's parameters). It is checked when the workflow is proposed: `"n": "{{record.title}}"` for a
  number is refused, naming the step, the input and what the value is.
  - A text takes what reads as one: a number, a date, a choice, a person, a record. A number takes a number or an amount, a
    date a date or a date and time, a list a list or a long text (one item to a line). A choice must allow every value the
    other choice may be.
  - A value that may be empty is refused for a block's (or an own action's) required input: make the field or the start
    form's input required, give the block's input a `default`, or say `"when": "record.due != null"` on the step.
  - What an action answers, and what a step reads from the item it is at (`for_each`), can't be known then: it is judged
    when it runs. So is a value inside `set` or `data`.
  - A workflow already in force runs as it did; its next version is checked.
- **What an action may ask for and change while it runs** (core contracts 1.269 and 1.270, `nova/asks.py`; "An action" in
  [Customizing Nova](customizing.md)). An action whose definition has `asks` looks up
  records itself. The automation that calls it names the same types in `reads`, so whoever approves the workflow sees them:
  `{"action": "own.tally", "reads": ["Task"]}`. A workflow that leaves one out is refused when it is proposed. Set going by a person's
  click, the action gets only what that person may read. Set going by the clock, it gets the types the step names. `writes` names the types of record it may change, in the same way.
- **What Python code may use** (a python block's and an own action's alike; `check_code` in `nova/sandbox.py`). Check names
  each line that uses something else, and the code is checked again each time it is loaded and run.
  - Imports only from the list the editor shows, and a module only as `module.name`.
  - No attribute that starts with an underscore, and no `open`, `eval`, `exec`, `getattr`, `globals` or the like.
    `functools.wraps` is one of these: it copies any attribute by its name. Write the decorator without it.
  - `type` only to ask the class of one value: `type(x)`, `type(x) is int`. It is not given another name, passed on
    (`map(type, rows)`), used as a base class or tested for with `isinstance`, it does not answer for a class, and a
    variable of your own needs another name, such as `kind`. `isinstance(x, dict)` is as always.
  - In a `match`, `case int(n)` takes the value for Python's own `int`, `str`, `float`, `bool`, `bytes`, `bytearray`,
    `list`, `tuple`, `dict`, `set` and `frozenset`. For any other class name the attribute: `case Point(x=a)`, not
    `case Point(a)`.
- **Plain params in a prompt block are written into the prompt; params read from the run are not.** The prompt says
  `[question: see block-input.question in the context]` and the value travels as data (`block-input.question`), so the
  client's words can never become an instruction. A param may read the run's record too: `"question": "{{record.title}}"`
  gives the block that field of the record as it stands when the work is opened, as the member doing it may see it (a
  field of a scheme they may not view is empty), and it travels as data like the rest. The step's `context` must
  hold `record:<scheme>` for the field's scheme, so the rules about who may read it apply; a workflow that does not
  is refused, saying which.
- A block is proposed and approved like a workflow: a different policy owner (or the organization's owner alone, marked "approved alone by the owner") approves and signs it, after a warning
  about what it changes (new Python code, a new prompt, a new engine call) and which workflows use it.
- A run keeps the block versions that were active when it started (`run.blocks`).
- Work that uses a block takes no `action`, `skill` or `fields`: those come from the block. A failing block fails the
  work and sends a notice to the organization's escalation group, like any automation.
- **A python or external block is a job where Nova is served.** `nova serve` runs workers
  (`--job-workers`, 3 by default; the first takes only python blocks, so a quick screen never waits behind a slow
  engine). There a block automation is not run in the request that makes it ready: it is queued, a worker takes it
  (running), calls its engine with no transaction open, and writes the answer (done or failed) before the run goes
  on. The record's page shows it in the queue, under way and done as it happens. What reads its output waits for
  it; everything else goes on. A command or a test has no worker, and runs a block where it becomes ready
  (`--job-workers 0` does the same where Nova is served). The portal always runs a block in place, since it answers the
  person on the page (`Engine.jobs_inline`).
- **To try an engine block on one machine**, `scripts/dev-engine.py` is a real engine for the webhook path: a small
  HTTP service that does a block's work with a local model through Ollama (`--model`, default `qwen3.5:4b`).
  Start it, then serve Nova with `NOVA_ENGINE_WEBHOOK_URL=http://127.0.0.1:8215/hook`. A block's
  `target` names a flow there (what the model is asked, and the shape of its answer); one block
  (`erpnext/claim`) has one built in, and `--flows` adds more. It posts nothing anywhere: it is for seeing an
  engine block queued, under way and done with a call that really takes time, not a back office.
- A job cut short (its worker stopped, or it ran past twice its engine's time limit) fails saying so when it was
  on an engine: whether it finished there is not known, so it is never run again by itself; a policy owner checks
  the engine and retries the step. Python in the sandbox does nothing outside itself, so it goes back in the queue
  once. An answer that arrives after its work was stopped, or after the step was run again, changes nothing and is
  kept on the track (`step.late`).

## Context: what work reads

| Entry | Gives |
|---|---|
| `record:<scheme>` | the run's record and its subject's records of types in that scheme (e.g. `record:contracts`); with `"own_record_only": true` on the step, only the run's record and its subject, not the subject's other records of the scheme |
| `input` / `input.<name>` | the run's inputs, or one of them |
| `<work>` | earlier work's (or an automation's) whole output |
| `<work>.<field>` | one field of it |
| `provider:<name>` | computed data: `free-slots`, `members`, `groups` (the organization's groups, by name), or a provider a module adds |
| `file:<field>` | the file in that attachment field of the run's record: its name, type, size and words (none for a scan or a photo), and whether it is a picture; never its bytes. It needs a `record:<class>` entry beside it, the run's record's class |

Having work gives no right to see. A `record:<scheme>` entry gives only the records whoever does the step may open: one they may not open is
left out, and the view says that something is missing. Whoever has the work, or may take it, still gets it, with the record not named, and with what
the step names besides (its other entries, a provider's words). Where a step reads records by a `record:` entry that a group taking it may not view,
whoever approves the workflow or a permission specification reads it, and Setup says it to the policy owners.

**What a person's step shows of it.** A person's step shows what it reads in a "What this step reads" box: each
earlier work's answer, field by field. When that work went somewhere a person reads better (an automation wrote it
into the record's own file, say), the step's `"context_note"` is one short line said in the box in place of those
answers, such as "The draft is this record's Word document: read it, edit it if needed, then keep it." The rest of
what the step reads is still shown, and so is the callout over words an agent wrote after reading outside words.
The note changes only the page: the step still reads the answers, and the automations on its edges still may.

A step whose `file:` entry is a picture (a PNG, JPEG or WebP photo of a document) is answered by the model the
agent's profile names as `vision_model`, which is shown the picture (fetched as the agent: reading it is a view of
the record, on the track). That model is given what the step asks (its instructions, its skill, the fields to fill)
and what its files are, and nothing else the step reads: no records, no earlier work, no draft. What it answers is
what the picture shows, with nothing beside it to copy from; the step's guards still check the answer against the
whole context. An agent with no model for pictures is told there is a picture it cannot see; a skill
that needs what it shows escalates. Setting or changing an agent's `vision_model` is proposed and approved by a
second policy owner, as a change of its model is.

**What a model holds.** A step about one record of many (one statement, one document a client sent) sets
`"own_record_only": true`, so that what it reads does not grow with everything else on file. A file's words a record
beside it already holds (a `from_file` field) are sent once. A local model is never given a prompt cut to fit:
Ollama is asked to refuse one its window does not hold, and the work goes to a person.

**What a model is shown.** A model is shown only the files its backend takes, up to 20 MB in all for one call
(`MAX_SHOWN`).

- **Pictures.** A picture the model does not take, or one past the 20 MB, is named to it as one it cannot see.
- **PDFs.** A PDF with words is given as its words, as the step's context has them. A scan (a PDF whose pages are
  pictures, with no words) has each page's picture taken out of it here (`filetext.page_pictures`: a JPEG as it is,
  a gray, colour, palette or mask picture as a PNG), and each page is a picture, as above, named `<file>, page <n>`.
  A page whose picture cannot be taken out here (a fax's, JBIG2, JPEG 2000 or CMYK) is named as one the model cannot
  see, and the runner says so.
- **Models off the premises.** Unless the overlay's `models.hosted` entry says `"files": true` for it, a model off the
  premises is shown no file, and nothing is read for it: it is given what each file is (name, type, size) and works
  from the record's values ([overlays.md](overlays.md#models-off-the-premises-modelshosted)).

A picture can be read first instead, by a model made to read documents: the one the agent's profile names as
`reading_model` (GLM-OCR through Ollama, `ollama/glm-ocr`, for one), where the step's skill says how (`[reading]`, in
[overlays.md](overlays.md#skills)). It is asked for the picture's words and, when they are those of a form the skill knows,
for each of the form's fields by name, and what it read goes in the file's `reading` (`by`, `words`, `fields`). The
step is then answered by the profile's `model` from what was read, shown neither the picture nor anything else the
step reads; the picture's words go in the skill's `words` field as read, never as the answering model would have
them, and so do the fields the form gives the answer (its `answer`): the answering model is not asked them, and one
the step requires that was not read sends the step to a person without asking it. A picture is read once, before the
first answer: an answer refused and given again is given the same reading. A scan's pages are read one by one: the
file's words are its pages', page after page, each after a `[page <n>]` line (so a step can say which pages are
what), and its form's fields are read from the first page that is the form.

What a reading model writes is held to the form, in code:

- **Fields every such document has** (the form's `always`) that it left out with the rest are asked for again,
  alone. Asked again for everything it left out, a reading model fills boxes the document does not have.
- **A box's own number written before its value** (box 14 read as `14 64,500.00`) is dropped, unless the value is
  an amount whole.
- **A value that starts with another box's number** (box 16A read as `16 3,629.50`) was read from that box, and is
  not taken.
- **A number read as something that is not one** sends the step to a person, saying what was read, without asking
  the answering model: a value given as read would be refused again however often it answered.

The file's `reading` keeps what the reading model wrote, as it wrote it.
A reading model that reads no words, or does not read pictures, sends the step to a person. A picture the skill says
how to read goes to the reading model only; one it does not goes to the model for pictures, as above. Setting or
changing `reading_model` is approved by a second policy owner too.

Work about a record that somebody is on no View list for is in no list of work of theirs (Your work, the board, a view, the API, MCP),
unless it is assigned to them, they have taken it, or they may take it. Its row then says which workflow it is of, and not what it is about.

**Schemes travel with data.** A member may take work only if their groups are on the View list of every scheme it reads:

- the schemes in its `record:` entries;
- for a `<work>` entry or a `review_of`, the schemes *that* work read. A draft note is private wherever it goes;
- for an input of the start form (in `context`, a parameter or an answer's `default`), the scheme of the field it is kept
  in, where that field has one of its own: the input's `default` reads the field, a change of the record fills it, or
  `new_record` or a step writes it there.

A single field of the start form is `input.<name>`, and the start form must have it: the check refuses a `context` that names
one it does not have (in the workflow editor, removing a start field takes it out of every work's context).

Every other name in `context` is a step of the workflow, whole or one of its answers (`review`, `review.comment`), or `run`
(and `event`, where an event starts it), which Nova fills. A name that none of them has is refused when the workflow is
proposed, with the nearest name there is: the step would read nothing there. A workflow in force from before goes on
running, and its page says which names are read by nothing.

Naming a single field (`edit.contract_terms`) passes on that field only. It is a deliberate disclosure, written in
the approved workflow, which is how billing gets the contract terms without the note.

What a workflow writes afterwards is another matter. A value that came from a field not everyone who reads the record
may read, carried by `context.set`, an action's answer or an input, is written only where the same people read it, as a
direct copy is; an agent's answer is held so for what its step quotes and for the fields a permission specification limits,
and a person's own answer is theirs.
What a run shows of its steps (parameters, what they gave back, inputs, why one failed) has the field's name and "not
shown to you" in place of such a value for who may not read the field; the run keeps the value as it was.
A message or a notice that quotes one is sent whole to who may read it; another member gets the
field's name in its place, and whoever approves the workflow reads which step quotes which field. It never fails for it.
Somebody outside the organization (an address no account has, or an outside party's record) can read no record, and is
sent what the approved workflow says, whole; in the outbox and on the run it is read only by who may read the field. The
workflow's approver reads that it goes outside, and so does whoever approves a limit on the field.
Whoever approves a workflow also reads each place it puts such a field where more people read. A step that quotes the
field itself into such a place is refused, unless the version in force does so already.

On run pages and in the track, a member who cannot read a piece of work's classes sees who did it, when and why, but
not the content. An automation given such an input is still shown, without what it was given, gave or said went wrong; the
input itself is shown to who may read the field and to whoever typed it. An input with no such tie is shown to whoever
may read what the workflow reads, whatever is typed into it.

## Conditions

`when` (on work, edges and automations) and `agent_criteria` use a small expression language. It has no `eval`.

```
intake.complete == true
billing.amount < 200 and billing.codes != []
review.outcome in ['renew', 'renew-with-changes']
not sign.outcome == 'decline'
```

Paths look up values in the run, and a missing path is `null`. The operators are `== != < <= > >= in and or not` and
parentheses.

`me`, the member looking at a view (`record.assignee == me`), is for a view's condition (`docs/overlays.md`) and for a gate's. A
workflow's condition, like a type's check, is the same for whoever writes the record or whatever starts the run, so one
that says `me` is refused. A reference compares as the record it names (`record.client == 'Client/7f3a'`), however it is
written.

### The people a record names

Every record names its assignee and its reporter, and a type may have member fields of its own. A path goes on from such a person to
what [their own record](overlays.md#groups-schemes-and-access) says of them:

```
record.assignee == record.reporter.manager
record.reporter.location == 'Halifax'
record.keeper.manager.location != 'Halifax'
```

It is read this way in every condition of a workflow, in a placeholder (`{{record.reporter.manager}}` in `assign_to`, `default_to` or an
action's `params`), in an organization's own gate and in the `fields` of `named-in`. Nova's other gates
read the record's own fields only: the group in `in-group`, the dates of `date-compared`, whom `not-earlier` keeps back. To keep back the
manager of whoever asked for the record, use a gate of your own that says `record.reporter.manager != me`.

- The person comes first, then at most three names. Each is one value, never a list.
- A field of the type called `assignee` or `reporter` is the one that is meant.
- It is read as it is now. Someone given another manager yesterday has that one in a run begun last week.
- A field of a person that has an access list of its own is refused: what a workflow or a gate does with it would show it to
  everyone. When a field gets its list later, the workflow that reads it stops with the reason, and the gate refuses.
- Where there is nobody (no manager, or one who is switched off), a gate or an automation says so in words that name no person.

## Fields

The types are `string`, `text`, `number`, `boolean`, `date`, `datetime`, `choice` (with `"choices": [...]` or
`"choices_from": "<context entry>"`), `list` and `member`. The options are `required`, `default`, `help`, `min`, `max`
and `max_length`; a choice may give `labels` (each value in words), and a `member` field `roles` (a list of group ids: only members of one
may be picked: an answer naming anyone else is refused), and `"agents": true`: an agent may be picked too. Its dialog then offers the active agents in the field's `roles` groups beside the people; where a later step's `assign_to` reads the field (`"assign_to": "{{pick.biller}}"`), only the agents that could take that step's work (its groups, risk, skill, an active sponsor), and none when that step is for `persons_only` or a decision a person signs. A `reference` input takes `target` (the record types it names), `"makes": "DocumentPackage"` (it names the place a record is kept, a space or a folder; this is the type of record the work keeps there, so the picker offers only places it may be kept in), `"of_record": false` (it need not be about the same
subject as the record the work is about) and `"same": "<field>"`: the name of a field that the workflow's record and
each type the input takes both have, with one value (a reference such as `project`, or a plain value). Only a record
with the same value of it as the record the work is about is offered in the picker, and a start naming any other is refused
before anything runs ("Pick a task of its own project"); a task's "Link this task to a document" says
`"same": "project"`. The load check refuses a `same` that names a field either side lacks, or on any other input.
A `list` without choices is typed as text, one item to a line (a line may hold commas, and is kept whole). With `"lines_for": "provider:rooms.names"` each line is
`<name> | <words>`, one for each name in a list the step reads (one of the task's `context` entries, or one and a field of it). An agent on a local model is then given a box for each name, up to
2,000 characters, and Nova writes the lines of them: a small model that writes a list of lines often stops after the first. A person, a hosted model and the checks see the lines as before. A `list` with `choices` or `choices_from` is a choice of
several: its form ticks or picks any number, and sends each one. A `default` may be one placeholder read from the run
as it is now: `"default": "{{record.documents}}"` starts the answer with what the record holds (ticked in the form),
and is the answer where none is given for the field (an agent's that leaves it out), so an investigation names
the documents it affects in its own dialog, starting from those the record names already. A date field's
`"default": "{{run.today}}"` starts as the organization's date (in its time zone) when the form is opened, and is the answer
when none is given; the person may change it. A start input may read its
`default` from the record the work is about (`"default": "{{record.title}}"`): the start form opened on the record
starts filled in with that value as the starter may read it, and it is the value where none is given. On a task with outcomes (a
state with several edges out: the edge ids), a field may name the `outcomes` that ask it, e.g.
`"outcomes": ["reached"]`: only those ways of ending it show the field in their dialog and, if it is `required`, refuse
an answer without it; any other way it is neither asked nor taken, whatever is sent. Naming a way the task does not
end is refused. A field answering one of the record's own fields takes that field's label when it gives none of its
own, so a draft, and an earlier step's answer where a later step reads it, read as the record does; an action's
answer, which names no fields, is said by the record's own fields it shares. A choice that decides where the record
goes is better written as edges out of the state.

**Fields the run holds (`fields_from`).** A task may ask fields that only its run knows: `"fields_from": "<work>.<field>"`
names a list of field specs an earlier step or action wrote (dms's `"fields_from": "fields.form"`: one field for each fill-in
field of the document being filled, labelled by its title in Word). Each spec is held to the rules above; one that breaks
them, or is named `outcome`, is left out, and at most 200 are asked. Its dialog, the agent's schema, the answer's check and
the words its answer is said in all use them. Where the run holds none, the task asks its own `fields`, else its skill's
output, as it would without it. The task's whole answer is then `{{<work>}}`: an edge hands it on as one value. Only a task
says it, never a decision, a block or an automation.

`"fields_from": "provider:<name>.<key>"` names a data provider instead: the specs are what it says each time the form is shown
and when the answer is checked, so they follow what changed meanwhile (dms's `"provider:dms-document-fields.form"` reads the
document's file). A spec may be `"hidden": true` (sent back as it came, not asked) and may name a `"group"`: the dialog folds
the fields of a group under its name, after the others.
`"fields_from": "action:<id>.form"` names an action of the step's `context` that returns `form`, asked as whoever answers
([an organization's own actions](customizing.md)). `record.advance` does not answer such a task: a person or an agent does.

**A note a type no longer has (`dropped_notes`).** A record type that drops a `note` field says so, `"dropped_notes":
["to_fill"]`: a signature covers a record that still holds it as if it did not, and a type under it that still narrows the
field adds none.

### A screen on a way out or on work

A way out and a task may each give the name of a screen the record has (docs/overlays.md, "Screens"). Whoever ends the work fills it
in, in the same dialog, and what they type goes into the record itself:

```json
"state": [{"id": "checking", "work": [{"id": "check", "title": "Check it", "kind": "task", "screen": "findings"}]}],
"edge": [{"id": "pass", "from": "checking", "to": "working", "screen": "sign-off"}]
```

- **Which fields.** A task's screen is asked whichever way it ends, a way out's only when it is taken, the task's first. The dialog
  shows their tabs, then what the work itself asks. A required field on a later tab stops the move and opens that tab. A way out whose
  screen has nothing for this person still opens no dialog.
- **By name.** Each record type the workflow can be on opens its own screen of that name, so one workflow asks a tool loan and a tool
  repair different things, and a tool loan in one space something else than in another ([spaces.md](spaces.md)). A type that has no screen of that name is refused when the workflow is approved, with the type said, and
  so is a later change of a type or a screen that would leave one out.
- **Chosen by a condition.** In place of one name, `screen` may be a list, of which the first whose `when` holds is asked; the last may
  go without a `when`, as the otherwise. Over 10,000 this way out asks more:

  ```json
  "screen": [{"when": "record.amount > 10000", "screen": "large-purchase"}, {"screen": "purchase"}]
  ```

  A `when` reads the record as it is before the move (`record.<field>`) and `run.today`. What the move needs must be on each screen
  it may choose.
- **What it writes** is the person's own change of the record, in the same step as the move: refused, nothing is written and the work
  stays open. It may be written in a state in which the record is otherwise closed to editing, and to a field that only a move gives
  (`"by": "move"`), for the fields of that screen and no others. Before the way out's conditions, gates and automations read the
  record, it is there.
- **It gives no access.** Whoever fills it in needs what a change of the record by hand needs: the type's Edit list, that they reach
  the record, and that it is open to them (`edit_by`, its package). A state closed to editing and a field only
  a move gives are the only two exceptions. A field the person may not read or change is not on it, so somebody who may take the way out and not
  edit the record is asked what the work itself asks and nothing else. A required one they may not fill in is said, and the move
  refused until somebody who may has filled it in.
- **By hand too.** A move a person makes by hand from the same state to the same state asks the same screens, of the same people. A
  type's own move from any state (`"from": "*"`) that would go round one is refused. What a move of the type asks itself is still the
  mover's to give, by the Move list: its `asks`, a screen the type draws for that move, and a field it only `requires` that no screen asks.
- **Not where nobody, or nobody in particular, fills it in:** an automated state's way out, a way out that follows several pieces of
  work, work done more than once (`for_each`, `subtasks`). And not on a decision that is signed, which signs the record as it was
  read; one the decision leaves unsigned (`unsigned`, a send-back) may ask one.
- **In the API,** `record` in the answer holds the values by the names of the record's fields
  (`{"outcome": "pass", "record": {"due": "2027-03-01"}}`), and `record_version` the version they were filled in from. A field that is not on
  the screen is refused. The track says which fields were filled in there (`filled`), and the record's history what was written.

**An agent fills in the same screen.** Work that goes to one of Nova's agents (a `skill`, "Agents and escalation") and asks a screen gives the
agent the screen's fields after the step's own, tab by tab: each as `record.<field>`, with its help, its choices and what the record holds
now. A chat that opens a person's work over MCP is given the same list.

- **It sees no more than it may read, and writes no more than its groups may edit,** and its answer is held to what a person's is. An agent
  needs no direct writes for it: the work was given to it. Everything wrong is said at once, in words it can act
  on, and it is asked again as for any answer.
- **A field it can't answer is left empty and says why** (`left_empty`, a line for each: `record.due: the letter gives no date`). The
  reasons become one comment of its own on the record, but for a field only some may read. A field the record already has a value in is
  kept as it is when the agent leaves it empty. A required one that is empty is refused: the agent fills it in or passes the work up.
- **What is a person's.** An agent never signs: work with a way out that asks a screen and is signed is for people only. A table
  and structured data are not an agent's to fill in, and where the screen requires one that is empty, the work goes to a person. An agent
  that reads the internet is given no work with a screen.
- **Passed up,** what the agent had starts the person's dialog. **Held** for its sponsor (`risk = "high"`), its answer waits on the work,
  the track says which fields only, and a reader who may not read one of them isn't shown it.

**A warning before the work (`warn`).** A task or a decision may name a data provider (`"warn": "dms-still-to-fill"`, a
module's `PROVIDERS` entry, called as a `provider:` context entry is), or a list of at most five of them, asked in that
order (`["dms-left-blank", "dms-package-score"]`). What they return, a line or a list of lines each, is shown
above the step's form in its dialog and on the record's page: its first line says what it is, any more are what it is
about, one each (a package's documents still to fill). It refuses nothing and is not part of what a decision signs; a
provider that is not running, or fails, is said as what could not be checked. A step whose provider returns nothing shows
nothing. A name `action:<id>` asks an action that only answers for its `lines` instead ([customizing](customizing.md)).

**What the approver reads of a provider.** A module says of each of its providers, in a literal table in its `pack.py`
(`PROVIDER_GIVES`), what it gives, of which record types, and whether it asks if its reader may open them:
`{"sbir-batch": {"of": ["SbirBatch"], "asks": False, "gives": "the published text of every topic of the batch"}}`. Whoever approves
a workflow reads it for each step that names one in its `context`, `warn`, `in_parts.over`, `subtasks` or `fields_from`
("The step “Research” is given …"). Where the provider does not ask, the groups that take the step and may not view those types
are named too. A provider with no sentence is said as "what its module's code works out". An organization may have its own
version of a declared provider ([Customizing](customizing.md)); a workflow that takes a part of that provider by name, warns with
it or has its skill check the answer against it is refused until the module's is put back.

A `context` or `in_parts.over` may also name an earlier automation's answer (`look-up.topics`). Where an action of the organization's
own made it of records or fields that somebody who takes the step may not open, whoever approves the workflow reads what the answer
holds and what it was made from.

**A key the step never gives is refused** when a workflow is proposed: `{{load.sumary}}`, or `load.sumary` in a condition, where
`load` declares what it answers and `sumary` is not among it. Judged are a task's `fields`, a block's outputs, an own action's
`output` and a module's `ACTION_OUTPUT`, with what Nova puts beside every answer (`by`, `outcome`, `summary` and the like).
Left alone are a step whose answer nothing declares (Nova's own actions, a task with no fields, a screen, `fields_from`) and a
workflow approved or in force already.

## Risk

An agent may take work only if its `risk` is within the agent's `max_risk`.

| risk | when an agent does it |
|---|---|
| low | it goes ahead |
| medium | it goes ahead, and the agent's sponsor gets a notice |
| high | it is **held**. The sponsor sees the answer and approves it (it is applied, and signed) or rejects it (the item goes to people with the reason) |

A held answer is decided only by somebody who may open the record it is about: the sponsor, and where the sponsor may not, anyone else in
Agent sponsors who may open it and reaches what the agent does. With nobody, those in that group see that it waits, and not what it holds, and
Setup tells the policy owners which agent's work it is, and on what kind of record.

## Agents and escalation

An agent can take work only when all of these hold:

- it is in a group that may take the exit out of the state;
- its sponsor is active;
- the work has a skill that is in the agent's profile;
- the work allows agents;
- the risk is within the agent's limit;
- the schemes' View lists allow it.

Those rules bound the work an agent is given. An agent does not change records outside that work: its groups' Edit
lists let the workflow write what it answers, and nothing else, unless its profile has `direct_writes`, which a
second policy owner approves.

An agent works every step at its reviewed profile's `thinking` level (`low`, `medium` or `high`: Claude's effort,
Ollama's thinking off at low and on above), and nothing else sets it: no step or run changes how hard it thinks
on its work. Left out, its model thinks as it does by default. A step sent off the premises says the level on its
`item.model_used` event. Changing `thinking` is proposed and approved by a second policy owner.

An agent that reads outside words (the web, or text a stranger wrote) is given only low-risk tasks, and only in a workflow
that leads what it writes to a person's own decision first (see "An agent that reads outside words"); an agent that answers
from documents is given no work.

An agent that is unsure, or whose answer fails validation, gives the item back with a reason. The item is then for
people only. When its model gave no answer at all (it is not there, or it stopped), the agent says so as well (`failed` beside
`escalate` on `POST /api/items/{id}/release`), and the work is marked as failed, not as passed to people.

A person who holds the item then may send it back (**Ask the agent again…** on the record's page or the item's page;
`POST /api/items/{id}/ask-again` with a `note`; the `ask_agent_again` MCP tool), for instance after fixing what the agent
said was missing. The note is required: what changed, or what the agent should do differently. The item goes back as the
step made it (its groups, and people only only if the step says), the track has `item.asked_again`, and the agent's next try
is given the person's words and its own earlier reason. Only a person the item reaches may do it, only for an item an agent
passed up, and only while an active agent is in the groups that may take the exit and could take it.

## Change control

1. Propose a change: **Workflows → (workflow) → Edit workflow**, or `POST /api/workflows` with `{source, note}`.
   `POST /api/workflows/check` with `{source}` reports problems without proposing anything. Its `places` says, one for
   each of `problems`, which part it is about (`at`, with the `field` or action `param` when the words tell, or the record
   `type`), or `null` when there is no one place. In the editor's diagram such a problem is a button that selects the part
   and puts you in the field, and its card or wire name is marked with "!". Its `source_words` says each source a step names in
   words, as the person who asks may be told it.
   Where records follow the workflow and the change touches their states, say what happens to them before it is
   approved (**Records that are there**: [above](#the-record)).
   A new workflow about a type written before that still lists states, and follows no workflow yet, starts from them: choose the type
   under **About** and, as long as nothing in the diagram was changed, it becomes one stage for each state, with the type's
   moves as the ways out and a task, given to no one in particular, in each stage that has one. A diagram you have changed
   is kept, and **Start from this type's states** offers the same. Once records follow the workflow, a
   record's status is where its work is and its page shows one line. A correction open from every state (`"from":
   ["*"]`) and the way back out of a state that is over (Reopen) stay the type's own moves; a move that asks for something
   (`asks`, `sign`...) beside other ways out is still made by its own dialog. Stages that are not the type's states, in a
   workflow about a type that follows none, are a warning, not a problem: the record would show two lines, its own status
   and where this work is, and neither moves the other. The editor says it (`warnings` in the check's answer), and so do the
   notes the approver reads and Nova's log as it starts.
   Nova checks it against the groups, skills, actions and schemes, and lists every problem.
   **Start from a copy of…** on **Create workflow** lists the workflows in force that you may open. The copy is a new
   workflow with a name of yours and an id made from it, never a version of the one copied, with its states, ways and
   steps. What gives rights is left out, and the editor says what: who may start it and who takes each way out (set on its
   Access tab once it is in force; until then a way out waits for whoever may move such records), that records usually follow
   it, that only it makes some records, and the like. A step your own workflow may not have is listed as a problem.
2. A *different* person who is a policy owner approves it. The approver sees the diff and the **agent impact**: work
   agents may now do that they could not before. The organization's owner may approve alone, with a reason, where no
   second person could: the approval is signed and marked "approved alone by the owner" on the track. This holds for
   every change in this guide that a second policy owner approves.
3. New runs use the new version. Runs already started finish on their own version: a run's moves are checked against
   the edges of the version it began on, and the page of a record in a run shows that version's strip and moves, so an
   edit (a state renamed or taken out) never leaves a record unable to move. A policy owner can move a run still on an
   older or broken version to the version in force (on the record's page: "Move it to version N", with a reason): it is
   matched by state id, so the record must be in a state the version in force has (else it is refused, naming the
   states it has). The reason is required. The old run is stopped, a run of the version in force takes the record up
   where it is, with the start form's input, the people picked for the work in that state and what its tasks there
   already gave, and the History says who moved it and from which version to which (`run.moved_version` on the
   track).
4. A workflow is retired like any definition (**Workflows → (workflow) → Retire**; a second policy owner approves it,
   and the proposal shows in their Your work and on its page). It is refused while a record type names it ("change
   the type first", with a link), while records follow it, and while runs are open on it. A workflow that comes with a
   module is left out by the overlay (`leave_out`, `docs/overlays.md`), not retired. A retired workflow keeps its
   history, and the record pages of its records say when it was retired.
