# Spaces (`spaces`)

A space is the level above everything an organization keeps: a project, a department, a manual, with all that belongs to it. Every
organization has them, because the base organization requires the module (`"requires": ["spaces"]` in `base/base.json`). The module
needs only the core. Of what a space holds it brings one thing, pictures; the rest is other modules' to say.

A `Space` (key `SPACE`) has a name and what it is for. The left panel lists the spaces, each opening
where it stands ([What the left panel lists](#what-the-left-panel-lists-inside-a-space)); its heading **Spaces** opens them all as an outline.

The module names no groups. It declares one **scheme**, `spaces`; the organization's lists (`access`,
[Overlays and modules](overlays.md#groups-schemes-and-access)) say who may view, create, edit, delete and move a space and its pictures.
Who may do what with anything kept in a space is said by the permission specification the space follows.

## How a space is put together

![Record types, workflows, screens and groups go into four specifications; a space specification names the four, and a space picks it](pictures/space-model.svg)

A record gets its fields from its type, its states and moves from the workflow it follows, the way it is shown from its screens, and who
may do what with it from the permissions. The last three are the space's to say: it picks one space specification, which names a record
specification (the types it holds) and the workflow, screen and permission specification written for that one. So the same type can work
differently in two spaces, and several spaces can use the same specification.

## Private spaces

A space is open to whoever may read spaces and what is in them, unless it is limited to some people and groups. A private space, and
everything kept in it at any depth, is seen only by the people on its limit and by who is in a group on it. For everyone else it isn't
there: not in the tree, a list, a search, a count, a link's name, an answer over MCP or what an agent is shown. (A number that must be
unique and is used there is still taken: the refusal says that and nothing more, and a new view with the title of one there gets an address that ends in
`-2`.) It is the same
[limit](customizing.md#who-may-see-or-change-one-record-a-limit) that any record can have, so all that is said there holds here.

- **Making a space private.** In the form of a new space, under **Who may see it**, choose *Only these people and groups*. For a space
  that is there: **Who may see this…** in the "…" menu of its page. Whoever does it is on the limit themselves.
- **It only narrows.** Someone on it still needs the right to read what is in it (the View lists of `spaces` and of each type's
  scheme), and to write, move or approve there, the lists that say so. Only people are picked by name: an agent is let in by its group.
- **Who makes a space private and changes its limit** is who may edit a space (the Edit list of `spaces`) and sees it: someone who may
  edit spaces and is not on a private one's limit cannot open it or add themselves. Whoever makes a new space may make it private too.
  No group reaches every private space.
- **Only a person, on the page.** A space has no field that says who may see it, so a form, the API, a chat or an import that sends one is
  refused. A module's code may make a space that is private from the start, as `sbir` does.
- **Somebody has to be on it who can sign in.** When everyone on it has left, the organization's owner finds the space on **Limits
  nobody can open**, in Setup under Audit, and puts one person on it.
- **A single record in a space can be limited too.** Then a person has to be on both limits. A lock
  stands beside it in its type's list, the tree, what holds it, a view's table, list, board, tree or calendar, and what a search finds. Links made
  by hand, the bars of a timeline and the cards of work show none.
- **At once, both ways.** Someone added sees everything in the space on their next request. Someone taken off, or whose group is
  taken off, sees nothing of it, and the open work they had there goes back to be given to someone else. A record moved into the space
  takes what it holds with it. One moved out is open to whoever may read the place it is in now, and its History says of what was
  written in the private space only when and by whom: *Kept in a place that is not open to you*.

## Why can't someone open this?

The "…" menu of a record's page has **Why can't someone open this?**, for whoever may limit the record and for the policy owners, as long as
they may open it. Pick a person, and it says of each of the seven things (view, create, edit, move, comment, delete, limit) whether they may, and why:

- *Only the Office staff group may open documents in Website, and Daniel Tremblay is not in it.*
- *The space Website is limited to Office staff, and Daniel Tremblay is not one of them.*
- *The folder Contracts is limited to Legal, and Daniel Tremblay is not one of them.*

Where they may not, it gives the first thing that stops them, and under it what would have to change and who can change it: who can put them in a
group, whoever may limit the space or the record, or a policy owner who proposes another list, which a second one approves. Where they
may, it says what lets them.

- **It is the answer Nova itself acts on** (`Hub.may`), put into words, so the two never differ. It says who may, not whether it can be done now: nobody
  edits a record that is final. Nor does it say what someone asked to have withheld of their own file.
- **It names nothing that you may not open.** A space, or something with a limit on it, that is closed to you is said to be there: not which it is, nor
  who is on it.
- **Each question is on the track**, with the record and whom it was about, for the policy owners to read. A person asks; there is no tool for a chat
  or an agent.

## How a space works: its specifications

A space is set up by **specifications**. Each says one thing about how a space works, and is a record of its own, so many spaces can
share one, and two spaces can share one and differ in another:

| Specification | It says |
|---|---|
| **Record specification** (`RecordSpecification`) | which types of record the space offers, and in which order (every type a space may hold, or only those listed), and nothing else |
| **Workflow specification** (`WorkflowSpecification`) | for each type, the workflow it follows there (a type with none named follows its usual one) |
| **Screen specification** (`ScreenSpecification`) | for each type, the screens it is shown on, for a new one, a change and its page, and under any other name a screen is asked by (a `sign-off` that a move asks: where a space's specification names none under such a name, Standard's holds). **Standard** also holds for a record in no space, for a space that names no screen specification, and may name a type that no space holds. What nothing names is shown on the screen the type's text says, if it says one, else with its fields in their order; and what the left panel lists inside the space ([below](#what-the-left-panel-lists-inside-a-space)) |
| **Permission specification** (`PermissionSpecification`) | which groups may view, create, edit, move, comment on, delete and limit each type of record in the space; a type it does not name is closed to everybody there |

A space does not name those four one by one. It names one **space specification** (core contract 1.339), which names them:

| Specification | It says |
|---|---|
| **Space specification** (`SpaceSpecification`) | the record and permission specification, and where wanted a workflow and a screen specification, all written for that record specification, and nothing else |

**A new space takes a name and one pick, its space specification,** Standard first, with under each the types that come with it (those
the reader may open). Standard names the four Standards. A space's page shows the space specification and the four it names; the page of
a space specification shows the four and the spaces that use it, counting those the reader may not open.

- **A policy owner writes one, and another approves it.** It names what is in force, the three written for its record specification, or
  it is refused in words that say which one isn't. What it names is not retired while it is in force.
- **A space that is there is given another** on its page: one policy owner proposes it, beside who gains and who loses, and another
  approves.
- **A new version** holds for every space that uses it, from its approval: open work of whoever may not finish it goes to others.
- **A space whose space specification is missing or retired gives nobody anything.**
- **A workflow or screen specification is used once a space specification names it.**
- **What no space specification reaches says so** on its page (a record type, a workflow, a screen, or one of the four), to whoever may
  change something about it, with a link to what to change.
- **An organization from before** is given one for each set of four that its spaces use (Standard for the four Standards), at start and
  on an import. What everybody may do is compared before and after; where one answer would differ nothing is changed, and the policy
  owners are told.

**The workflow, screen and permission specification are each written for one record specification** (core contract 1.323), which their form
asks for and their page names, and a space specification names three that were written for the same one. A record specification's page lists what is written for it, with **Write one** where a kind
has none; one the reader may not open is counted, not named. A space with no workflow specification has every type on its usual workflow;
one with no screen specification has every type on the screens that Standard names, and the usual left panel.

A specification's page shows its lines to everyone who may open it, whatever types they may read. A search doesn't follow: a line about a
type you may not read is no part of what your words find a specification by (nor of any count), since that type is to you no type.

- **A workflow or screen specification has a line for each type of its record specification,** in its order, each with its pick; a type with
  nothing picked says its usual workflow, or usual screens. A line of a type since taken out stays, marked *Not used*.
- **Which record specification it is written for is chosen when it is made** and does not change once it has been approved: to write for
  another, start another one. **Copy the lines of another**, on a new one, fills in those of one in force for the types both have.
- **A new screen specification starts with Standard's lines** for the types of its record specification, to keep, change or take out. What
  it names nothing for is shown with the type's fields in their order.
- **Installing a module that brings screens** puts their lines into Standard. Its page offers the other screen specifications that hold
  every type too, each ticked; one you untick is left as it is. Removing the module takes those lines out again.

**A permission specification is written for one record specification** (core contract 1.304), which its form asks for and its page names:

- **The link says which types need a line, and nothing else.** Nobody may do more, or less, by naming one, by another one or by none.
- **Its page lists the types of that record specification in its order,** each with its line; where it offers every type, the lines are shown
  as they are. A type with no line says *No line yet: nobody may open these*, and on a draft **Add a line** writes it.
- **A line for a type the record specification no longer lists stays** and is marked *Not used: the record specification doesn't list this
  type*. A new line for such a type isn't taken. What only comes along with other records, as a part of one does, has its line without being
  listed.
- **Copy the lines of another**, on a new one and on a draft, fills in the lines of a permission specification the writer may open, for the
  types both have. It is saved and approved as any change.
- **Who approves one** is told which record specification it names, and that it names another one than before. Who approves a record
  specification that adds a type is told which permission specifications have no line for it: nobody may open such records until a line is
  approved.
- **A record specification that a permission specification in force names is not retired.**
- **Changing what a permission specification names** changes what every space that follows it has, once it is approved.
- **One from before** is given its record specification when Nova opens, also from an export: Standard the standard one, any other the one that
  every space using it names. Where they name none or several it names none yet, says so, and goes on working as before.

What follows from them:

- **Only the types the space offers can be made there**, at any depth: the "+" in its tree and the buttons on a page offer no others, in
  the order the specification lists them, and a form's list of places leaves the space out. Anything else that would put one there (a
  move, an import, the chat, an agent, a workflow) is refused in words: "Shed does not offer sketches: its record specification, Loans,
  lists only equipment loans." A part of a record, and what only its workflow makes, are not asked about: they come with what makes them.
- **A new record starts on the workflow the space gives its type**, and keeps it for as long as it is kept in that space.
- **A record that is there stays.** When a specification no longer offers its type it is still read, changed and finished.
- **A record moved to another space** goes with all it holds, or not at all where the space does not offer one of the types. It is asked
  first, and then works as that space says ([below](#moving-a-record-to-another-space)).
- **A screen is picked, or made, from the specification.** Beside each type and name stand **Edit** and **New screen for this**
  (`docs/customizing.md`, "Screens"); they stand on the record type's page too. A new one is put into the specification once it is approved, and the specification's change then
  waits for its own approval.
- **A record is shown on the screens its space gives its type**: its page, its forms, a change in a list and its export. Moved to another
  space, it is shown on that one's; what it holds stays, whether a screen shows it or not. A new record's form is the one of the place it was
  opened for: another place chosen on the form does not change what it asks.
- **A move, a piece of work or an automation that asks a screen by its name** gets the one the record's space gives (core contract 1.168), so
  one workflow asks a short sign-off in one space and a long one in another, and a record moved between them is asked the other's from then
  on. A specification is refused when a screen it gives leaves out what a move needs, or gives a name the type has no screen by, and so is
  a change of the screen, the type or the workflow that would make it so. The record's Details list its screens, and which of them its
  space chose, for whoever may change them.
- **A workflow or a screen that a specification gives is not retired**, and neither it nor the type is changed so that the two no longer fit.

- **Who may do what goes by the space** (core contract 1.219). Somebody can read quotes in one space and not in another, and has the same
  answer wherever they ask: the page, a list, a search, a number, a view, an export, a tool, the chat. A record moved to another space goes by that
  one's at once, with all it holds, and whoever moves it must be allowed to make it there. A record in no space goes by the one the organization chose for those (below), Standard until then. An action the
  organization wrote makes records only where the same permission specification holds as for the record it read.

- **A field may be read or changed by fewer** (core contract 1.295). Under a type's line, **Limit a field** names which groups read a field,
  and which change it. It only narrows: whoever may not read the record doesn't read its field, and whoever changes the field reads it and may
  edit the record. A field that isn't said is as the record is. It holds in the spaces that follow that specification, so one field can be read
  in one space and not in another; what a type's own text says of the field (`scheme`, `change_by`) holds as well. What says which record it is
  (its state, its owner, its parent, its subject) is not limited.
  - A workflow and an action are checked as for a field with a scheme of its own: what takes its value where others read it is refused when it
    is proposed or approved, a prompt step that reads it names `record:field:<type>.<name>` in its context, and whoever approves a specification
    that limits a field is told which actions, blocks and workflows in force take it there. What a step answers is read by those who read the
    limited fields it was given.
  - Limiting a field leaves open work assigned as it was; whoever has it reads what they may.
  - Where it is closed, the field is on no page, form, history or export of that record, and is empty in its row of a list.
  - What reads many records at once without a record to go by (a filter, a sort, a group, a number, a chart, a search by words, a record's
    title, a workflow's editor) takes the stricter answer: a field that any space of yours closes is closed there.
  - The page of a specification says what another one limits and it doesn't, and whoever approves a change is told who reads and changes each
    limited field more, or less, by name.
- **Standard** is the specification of each kind that Nova brings: every type a space may hold, each on its usual workflow and screens. It names no
  types (its screen specification's form also lists the types that no space holds, whose screens only it names), so those of a module installed later are in it already. The form for a new space starts with it. A space made before there were
  specifications was given it, so it works as it did. The organization may change it like any other; **Back to the default**, on its page, sends
  what Nova brought for review again. Not the standard permission specification: that one holds the organization's own lists
  (below), and there is no default to go back to.
- **The standard permission specification is written, not copied** (core contract 1.286). It is changed on its own page as any other is: a
  policy owner writes a next version, a second one approves it, and both see who gains, who loses and how much open work goes to others. Its
  lists are its own. It alone names types that are kept in no space, which go by it; a type that no line covers is closed, and its page says
  which those are. Who may view the groups, the people and Setup can't be taken from everyone. It is never deleted or retired.
  - **From an earlier Nova,** the first start takes the lists as they stand and gives Standard lists of its own. It compares every type, group and
    act first; if anybody would do more, or less, nothing is changed, the policy owners are told, and access goes on as before.
  - **What Nova still writes in it:** a line for a type that is new and that no line covers (with the groups of its scheme at that moment,
    else closed; a type under another goes by its line where it names no scheme of its own or the same one, and otherwise gets a line of its own), and the change of an overlay or a module to a scheme's lists, in the lines made from
    that scheme which the organization has not changed. Whoever approves either is told first, with the groups by name for each act.
  - **A record type's scheme decides nothing else.** Fields that name a scheme of their own still go by that scheme's lists, on the **Access**
    tab of the type whose scheme it is.
  - **Going back to the Nova before** shows access as it was on the day of the upgrade: the schemes' own lists are left as they were, and
    what was changed in Standard since is lost there.
- **To make one**, open **Record specifications**, **Workflow specifications** or **Screen specifications** in Setup and choose **New**, or choose
  **Write one** on a record specification's page. Types, workflows and shared screens (`docs/overlays.md`) are picked from what the organization
  has. A record specification's form is a list of types: **Add a type** searches those there are, the arrows put them in order, and the cross
  takes one out. A workflow specification's line for a type shows the **Workflow** it follows, with that workflow's states (a click on it offers
  the others about that type, and says of each that can't be chosen why not); a screen specification's shows its **Screens** side by side: for a new
  one, its page and a change, each saying which is used where none is set, and the left panel is below them. A type left alone follows its usual
  workflow and screens, also when those change later. Each is checked each time it is saved: a type is one a space may hold and is listed once; a type kept only in records of another type (a comment
  on a boat) is listed with one that holds it; a workflow is in force, about that type, and fits its states; a screen names only fields the type has,
  and one for a new record asks for every field it needs; and a workflow or a screen is named only for a type the specification offers.
- **A new space like one there is**: **New space like this one**, in the "…" menu of a space's page, opens the form with the permission
  specification that space follows. Nothing else of it is taken over: its records, its people and what it lists stay its own. The two then share the
  specifications, so a change of one reaches both; give either another one to part them.
- **To say otherwise who may do what in some spaces**, a policy owner opens **Permission specifications** in Setup, chooses **New** and gives it a
  name. It names its record specification and starts as a copy of one in force, for the types both have: a line for the types that share their lists, and in it one for each thing somebody may do (view, create, edit,
  move, comment, delete and limit) with the groups that may. **Change** on a line opens those lists: a cross takes a group off, and **Add a group** searches the
  others. Types taken from a line get one of their own. A group that the reader may not open is counted, not named, and stays when the line is saved. A type no line names is closed to
  everybody, and the page says which those are. Who comments is whoever may view, unless a line gives other groups. Who limits a space is whoever may edit it, unless its line says otherwise; of anything else, the groups
  on Limit do, where they may edit the record too. Before it is approved, its page says
  who would gain and who would lose what, by name, and the approver is shown it again. A draft gives nobody anything. Policy owners write one, themselves: no
  agent, chat or automation does. Whoever manages members reads it too.
- **To put back what one said before**, a policy owner opens **Put an earlier version back** on its page and picks one of the versions that were
  approved. That is there while it is a draft: the draft then says what that version said, and counts once it is approved.
- **To change what a space uses**, a policy owner chooses **Change what this space uses** on the space's page and picks, in one proposal, a permission
  specification and the workflow and screen specification that go with it, and is shown for each who would gain and who would lose. Where
  records there would follow another workflow, they say whether to move them by a mapping of states or leave them as they are. Another
  policy owner approves it, on the page of the permission specification picked, and is told beforehand which specifications, types,
  workflows, screens and panel entries change and what becomes of the records. An approver who may not open the space is told what
  changes, and not which space it is. It holds at once for all that the space has.
- **Open work changes hands with the lists**, when a space, or the records in no space, get another permission specification, and when a new version
  of one takes a group off:
  - Work waits for the groups that do it now. Whoever has some and is in none of them no longer has it.
  - What somebody can no longer open goes to whoever has what it is under, with its work.
  - Work that nobody may do now stays with whoever has it, and the policy owners are told.
  - Everyone it concerns gets one notice, and so does each group, however much it is. What is finished stays as it is.
  - Whoever proposes the change and whoever approves it is told first how much open work would go to others, and how much nobody could do.
  - An exit of a workflow with a list of its own is taken by that list in every space, whatever its permission specification says. A change of that list
    moves open work [in the same way](workflows.md).
- **Records in no space, and who makes spaces**, go by one specification that the organization chooses: Standard at first. A policy owner chooses
  **Choose another for records in no space** on the page of the one in use, and another policy owner approves it, as for a space. A type that is never
  kept in a space goes by Standard.
- **The space's page says how it works**: the record specification and the three written for it by name, a table of each type, its
  workflow and its screens, and, where the permission specification has no line for a type, **No line yet**. A
  specification's page lists the spaces that use it; one whose lists keep the reader out is counted, not named, and of a private one nothing is said. The name of the permission specification is
  told to whoever may open the space, what it says to who may open it. A policy owner is told, too, how many of the space's records nobody is shown. A
  type's **Access** tab says, for each permission specification that is followed, who may do what with its records, and links to the
  line there. It changes nothing.
- **A specification's page** says which spaces use it, then what it says, line by line as its form does, and marks what differs from **Standard**. While
  a change of one in force is being written, whoever may see the draft reads what the draft says. A workflow or a screen that the reader may not
  open is not named. Fields the organization added to a specification are shown below, as on any record.
- **What a change does is said before it is sent for approval**, on the draft's own page under the spaces that use it, and to whoever approves it: which types
  nobody can make there any more and which are new, that the records there stay, which workflow a new record follows instead of which, while those there
  keep the one they began with (unless the change moves them: a workflow specification with records there, or a space specification
  that names another one, asks before it is sent for review whether to move them by a mapping of states or leave them; see *The records that are there when a workflow is changed* in `workflows.md`), which screens are others, and what the left panel no longer lists or lists anew. It is said by what then holds, so
  one written in another way that comes to the same changes nothing. Records are counted as far as the reader may open them. One that was never in
  force is compared with Standard. Its form names the spaces it reaches before the first field.
- **It counts once it is approved.** Send it for review; a policy owner approves it ([Who approves](#who-approves) says whether it may
  be who wrote it), and is shown the spaces it
  changes and what it does in them before they sign. A change is a new version: the
  spaces go on with the one in force until the change is approved, and then all of them have it. Only one in force can be chosen for a space.
- **One that a space uses is not retired or deleted**: give its spaces another one first.
- **Who chooses** a space's space specification is whoever makes the space, among those in force that they may see. Afterwards it takes two
  policy owners: nobody changes it by editing the space.

Code that makes a space (an action, an upgrade, a script) gives it the standard one: `hub.create_record(actor, "Space",
{**hub.space_defaults("Space"), "name": "Harbour"})`. Code or a chat from before that still names a record, permission, workflow or screen
specification on a new space gets the one space specification in force that names all of them; where none or several do, it is refused and
told to name the space specification.

**Spaces from before** named a record specification beside the permission specification. When Nova opens such an organization, or loads an
export of one, each pair in use where the permission specification does not name the space's record specification gets a new permission
specification, "<its name> for <record specification>", with the same lines. Before anything is written, who may view, create, edit, move,
comment on, delete and limit each type in each space, and each field with its own lists, is compared before and after, with the types,
workflows, screens and left panel. If one answer would differ, nothing is changed, the policy owners are told why, and it is tried again at
the next start. The policy owners are also told that editing a space no longer changes its record specification.

Record specifications said the workflows, the screens and the left panel before (core contract 1.303). When Nova opens such an organization,
or loads an export of one, it writes what they said into workflow and screen specifications of their own, one set for each record
specification, approved as they stand. Every space then answers as it did, with no approval, since nothing that holds changes; if one answer
would differ, nothing is changed, the policy owners are told, and it is tried again at the next start.

**Spaces from before any specification** (core contract before #577) name none once the `spaces` module has the field. Each is given
the space specification for what it followed: the standard record specification and the usual permission specification, so `Standard`,
or one written as "<name>, as it was". Who may do what there is compared before and after for every member, act and type. A space where
one answer would differ, or which once named a specification, is not guessed at: it stays closed, and the policy owners are told.

**A space nobody can open** (it names no space specification, or one that is not in force, or whose permission specification is not) is
listed on Setup for the policy owners, by its key and the reason and nothing else of it. One of them chooses a space specification in
force there, and it is approved as any change of who may do what. The records in it stay as they are.

### A space specification and its four in one go

A policy owner can write a space specification and what it names from one form.

- **New**, beside each of the four, opens that kind's own form, written for the record specification chosen or just made there, and
  comes back with it filled in. What was typed is kept as the writer's own draft.
- **Start from a copy of…** takes a space specification in force that the writer may open, and copies those of its four they tick; the
  others stay shared. A copy of the record specification needs a copy of the others, which are written for it. A copy is a draft, and
  nothing follows it before it is approved.
- A draft may name a specification that was never in force. **Approve all together**, on the space specification's page, sends every
  such part and then approves them in one step, or none. Each is signed as on its own. Who wrote or sent any part approves none of it
  where a second person is asked; the organization's owner alone may, with a reason. A part that changed since it was sent stops the
  whole.

### What the left panel lists inside a space

The left panel has **Your work** at the top, then the spaces: Setup and the others by name (the first 25, and the way to all of them).
A record that no space holds is in Setup: under **Records** there, each such type has a line. A line opens where it stands, the panel is open to what the page shows and marks it, and a page
about something in a space has no second column beside it. Inside a space:

* the sections its screen specification says, in that order;
* **Your saved filters**, last: the lists of what is in this space that the reader filtered and saved. One saved on the list of everything is on that list.

A view of the whole organization is of no space: Setup lists those, and whoever wants one at hand pins it. Board, All work and Schedule cross
all spaces: they are the tabs of Your work. A space lists the first 50 of what is kept in one place, and then says that there is more.

A screen specification has **Left panel**: a line for each section, from top to bottom (core contract 1.256). Its page shows them as the panel does. In its
form, **Start with what Standard lists** fills in Standard's lines to go on from, **Add a line** adds one, and the arrows put them in order.

| Shows | In the panel |
|---|---|
| **Its views** | the space's views, but for those with a line of their own |
| **One view** | the view of that name, on a line of its own; a space with no view of that name has no such line |
| **One type of record** | one line for the records of that type: it leads to their list in the space, or to the view of that name, and opens to the records, each over those under it (a task over its own) |
| **Every other type of record** | a line for each other type of record the space offers, once there is something of it that the reader may open |
| **Its outline** | the records that hold records of other types, with what is kept in them, under one another as deep as they go: folders and their documents; not those of a type with a line of its own |
| **A heading** | its words over the rows that come after it, down to the next heading |

- **Standard** has the views, then the outline and a line for each other type of record. A specification whose table is empty has it as Standard
  has it, so a change of Standard reaches those spaces too.
- **A change counts once it is approved**, for every space that uses the specification, as any other change of one.
- **It is checked when it is saved**: a type is one a space may hold, a view is one that some space open to whoever writes it has (every space has List,
  Board and Calendar), each has one line, and a heading has something under it. What is refused says what to do.
- **Nobody sees more or less by it.** What a reader may not open is in no section, and nothing says that something was left out.
- **An organization from before** has Standard's structure from its next start on, with nothing for anybody to do.
- **Setup** follows no specification: Nova gives its structure (`nova/space_panel.py`).

### What a person does to their own left panel

What the panel lists, and in which order, is the space's. A person folds and pins, and both are theirs alone: they change nobody else's panel,
and they are on no track.

- **Fold and open.** A line that a person opened or folded is so on every page, wherever they sign in.
- **Pin.** The pin on the line of a space or a view puts it at the top of the panel, under **Pinned**; the same button takes it down. It is there when the
  pointer is on the line, or the keyboard. **Pin to the left panel** does the same in the "…" menu of a space's page and on a view's own page, also
  without a mouse. A view of the whole organization is pinned from its page.
- **The order is the one they were pinned in**, the last one last. A pinned space opens where it stands and is not listed a second time below; a pinned
  view is a line that leads to it, and stays listed under its space too. Two views of the same name say which space each is of.
- **At most 20.**
- **A pin opens nothing.** A space or a view that the person may no longer open is not in their panel, pinned or not, and nothing says so; when they
  may open it again, it is back where they pinned it.

## Pictures of what a space holds

A `SpacePicture` (key `PIC`) is a chart or a drawing of what is kept in a space, in the outline beside the rest of it; no list of its own
is in the left panel. A space offers **New picture**, a form, and **Draw a picture…**, where you say in words what you want to see. How either works,
and who approves the code of a drawing, is in
[Customizing Nova](customizing.md#a-picture-of-your-data-and-the-drawing-it-is-drawn-with).

- **Who.** The lists of the scheme `spaces`: who may make a space makes its pictures, and who may edit one changes them. A private space's
  pictures are as private as the space.
- **What it draws.** Everything in its space, at any depth, that whoever looks may read. For another place, choose it in the **Place** of a
  line of its data: one of the spaces you may open, any record by its key, or everywhere. Someone who may not open that place is told so,
  and not which it is: its Details, its form and its History [say in its stead](customizing.md#a-place-you-may-not-open) that it is not open to them.
- **Moved to another space,** it draws what that one holds.
- **Listed by another space,** it still draws what its own holds, and that space may
  [show it as a tab](customizing.md#a-picture-of-your-data-and-the-drawing-it-is-drawn-with).
- **Drawings.** The form offers the drawings in force and your own drafts.

## Keeping something in a space

A module whose records are kept in spaces requires `spaces` and says so on its own type; nothing is changed here:

```json
{ "id": "Boat", "extends": "Record", "owner": ["Space"] }
```

The boats of a space are then in its outline, a new one is offered there, and they are as private as the space is. A type whose
records nest names itself too (`"owner": ["Space", "Boat"]`, [owner](overlays.md)). A module that wants a field on the space itself adds it
in `extends/types/Space.json`, as `sbir` does.

A type is a space because it says so (`"space": true`, core contract 1.146), not because of its name or of what it holds. A space is
kept in nothing: the core refuses the key on a type that has an owner.

## Moving a record to another space

A record is dragged to another space, sent there with *Move to…*, or given a place there as its Location; a chat (`move_to_place`), the
API and an import do the same. It goes with everything under it, and Nova asks first. The question says, for this very move:

- **The key** it gets, and how many under it get new ones. The next number of the space is given; a record that comes back has the
  number it had there. The old key goes on finding it, and History shows both.
- **The workflow** each kind of record follows there, where the new space gives it another one than the space it leaves. This is the
  same for a kind whose type has no states of its own, whose states are the workflow's the space gives it (`plain`, or another):
  - What has not begun begins at that workflow's first state.
  - What is under way goes on from the state it is in, where the two workflows share it (both use the states their type once listed)
    and a record gets there without anybody being asked for a signature, an approval or a gate.
  - For any other state, whoever moves it says where it goes, once for each kind of record in each state: to a state a record gets to
    with no check on the way, or to where one begins. A state behind anything that has to hold or be done first is not offered: a field
    that has to be filled in, what is under the record being finished, a condition, a signature, an approval, or work of a state that has
    to be done before the record leaves it. The state of the same name is offered besides, where a record gets there without anybody being
    asked: the record stands there already. It is chosen beforehand on the page, and pressing *Move* confirms it. A chat, an import and code give it (`states`); without it nothing moves, and the words name what may be chosen. A record that
    goes to another state gets a version that says so, and its history says from which to which, and who.
  - What is finished goes to the finished state of the same name, where it may; else it stays as it is, as what is in force, locked or
    signed, or held by a package, does, with its signatures. Such a record follows the new workflow from its next change on, if it is
    then in a state the new workflow has under the same name.
- **Who may open it afterwards**, and who no longer may. What somebody has and cannot open there goes to whoever has what it is under.
- **What stays behind:** its section, and its line in the old space's list. That space goes on listing it only if you ask for that
  ([below](#in-the-list-of-another-space-too)).

Nothing moves until it is agreed to, and all of it moves or none. What the question says may change meanwhile: then it is asked again.
The work under way under the old workflow ends as moved, and the new one gives it to whoever had it, if they may have it. Everyone whose
work it is gets one notice, however many records it is about. No record has a new version, and no signature is touched.
Where the new space follows another permission specification, open work goes to the groups that do it there: whoever has it keeps it only as
one of them. Work that nobody may do there stays with whoever has it, and the policy owners are told.

Whoever moves a record may edit it, and may make one of its type in the space it goes to: a move gives it a place there, as making one
does. Of a type that [only a workflow makes](overlays.md#a-type-only-a-workflow-makes-made_by) nobody makes one, so there it is enough
that they may edit those. The space must offer every type that goes, and take it: a locked package, a closed folder or period, a place
out of your reach at either end, and more than 16 levels are refused as for any move. A move of more than about 300 records is made with
everyone locked out of Nova, as [a large upgrade](overlays.md) is. Only a policy owner starts one, in the tree.

From code: `hub.place(member, ref, to)` raises `MoveAsks`, whose `ask` has the question and its `mark`; `agreed=mark` moves it, with `states` for the states the
`ask` says to choose. An API
write of a Location there answers 409 with the same `ask`, and takes the mark as `_agreed`; `nova import` takes it as `--confirm`. A type
that has more to say of such a move answers in `nova/move_words.py`.

## In the list of another space too

A record is kept in one place, which decides its key, its workflow and who may open it. **Add to space**, on the Details of its page, has
another space list it as well: the drawing a contractor keeps in *Refit* is then in the list of *Winter storage* too, with a section of that
space and the day that space needs it by.

- **It is a line in the space's list and nothing else.** The record is not copied. It has no new version, its signatures stand, and its
  key and its own dates stay as they are. *Also in*, on its Details, says which spaces list it, and History when each began to.
- **The space's page has it under *Also listed here***, below its contents, with the space it is kept in, its status and who has it, and
  it is in the space's *List*, *Board* and *Calendar*, there on the day it is due by its own date. How far the space's own work is doesn't
  count it.
- **It opens the record to nobody.** Who may not open it does not see it in the list. Where the lists of the space it is kept in keep them out,
  the list says that there is something they may not open, and no more. Of a record that is limited to others, or kept in a private space, it
  says nothing, and the record's page says nothing of a private space that lists it.
- **Whoever may edit the space says what it lists**, of the records they may open themselves. A space lists only types that its record
  specification offers, never another space, and nothing it already holds.
- **Taking it out leaves the record** where it is kept. One that is deleted is off the list until it is restored.

In code: `hub.add_to_space(member, ref, space, section=…, needed_by=…)`, `hub.take_out_of_space`, `hub.spaces_listing(member, ref)` and
`hub.listed_by_space(member, space)` (`nova/space_lists.py`).

## Setup: the space that holds how the organization works

Nova makes one space itself, with the organization: **Setup** (`Setup/setup`, `nova/setup_space.py`). It holds a record of each
[definition](customizing.md#1-change-a-running-organization-in-the-browser) the organization runs by: its workflows, record types, screens,
skills, blocks, own actions and gates, and the [specifications](#how-a-space-works-its-specifications) spaces are set up by. The other spaces only use them. It is the first of the spaces on the left, and its page says how many
definitions of each kind are drafts, wait for approval, are in force or were retired. Below that it lists every space with the
specifications it is set up by. A space whose lists keep the reader out is counted there, not named, and of a private one nothing is said.

**Who works here** is found in Setup too: the people, the agents, the services and the groups, each a type of record of its own (`Person`, `Agent`,
`Service`, `UserGroup`). Its page says how many there are of each, above the
definitions, and each has a list; a person's page and a group's stand in Setup, with the others of their kind beside them. The people, the agents and
the services together are the type `Member`, and `/records/Member` lists them all. Whoever may add one does it
from **Add** or at the row: a group, an agent, a service, and a person unless people come from the sign-in service. The whole team on one page is at
`/team`, with who is in which group. A search finds them by the place, `under "Setup"`. Everyone reads Setup, and that gives nobody a name
they could not read before: a reader who may not read the people's records, or the groups', sees no row, no number and no name of them.

It also has a record of each **module** the organization installed, or was given and has not put in force yet (`nova/module_records.py`): its version, the
version that waits, what it adds and how much it brings, with links to the definitions that came with it. It is *Installed*, *Waiting for approval* (a
version waits, and the one in force counts until then) or *Not installed* (removed, or dropped before it was put in). A policy owner reviews, installs,
upgrades and removes the module on this page. Nova keeps the record in step with what is installed, and nobody writes one; what people
add is who looks after it, comments, and who follows it. An organization that is there already has them from its next start.

**None of what follows holds for who works here, nor for the modules.** It is said of the definitions. Who may read, change and limit a person's or a group's record, and what a
workflow may do with it, is said by their own access and their own way of being changed ([Groups, schemes and access](overlays.md#groups-schemes-and-access)).

- **It is always there.** Nobody makes a second one, renames it, makes it private, empties it or deletes it: not on a page, by import or
  in the chat, and whatever the lists say. If somebody takes it away in the database, `nova verify` says so and the next start puts it back.
- **It is none of the spaces people work in.** No list or choice of spaces has it, and it follows no specification.
- **Nova says what goes by its rules.** Its own type and those of the definitions' records can't be changed, and no other type may say it is kept
  there. A kind of definition that is written as a record itself, as a specification is, says `"owner": ["Setup"]` in the text Nova brings it with, and is
  then under all of this. Whoever writes one isn't asked where it is kept.
- **It holds automations and runs none.** No workflow, schedule, own action or import is about a definition, and a step of a workflow in
  another space that reaches for one is refused, also when only its run shows what it reaches. An automation could otherwise change the
  rules it runs by. Nova's own steps stay: telling the approver, reminders, putting an approved version in force.
- **Everyone here may read it**, as they may read the definitions' pages, and no change to an access list takes that away: whoever changes how the
  organization works always gets back to it. Definitions change only by a proposal that a second policy
  owner approves (or the organization's owner alone, with a reason).

An organization that has a record type of its own called `Setup` keeps it, and has the definitions' records without the space. One that has a type of
its own called `Member` or `UserGroup` keeps that too, and it isn't listed in Setup. One that has its own `Person`, `Agent` or `Service` keeps it
beside Nova's, which is then called "Person here" (`MemberPerson`).

**So is every record that no space holds**: an agency, a training record, a watched page, a type of the organization's own that no space was
given. Each such type is under **Records**, in the panel and on Setup's page, for whoever may read it; **In Setup** of a search or a view finds
its records, and the way back from one starts at Setup. They are only found there: who may do what with them, the approvals their workflows
ask and what an automation may do are as their types say. A type that is given a space is found in that space instead.

In code these are two questions: `Hub.found_in_setup(ref)` for what a reader finds there, and `Hub.ruled_by_setup(ref)` for what goes by the rules.
`Hub.types_in_no_space()` lists the types no space holds.

### Setup's workflow

Everything in Setup goes from a draft into force by one workflow, definitions and specifications alike: draft, in review, in force, retired.
It has a page of its own, **How it works** on Setup's page (`/define/setup/setup`), where **Propose a change** opens its editor. The editor
works on your own draft of it, one button for each thing that can be changed:

- **States**: add one, name it, move it up or down, take it out. A state between *Draft* and *In force* is one in which somebody looks at a
  change; there may be several, one after another. *Draft*, *In force* and *Retired* are always there, under whatever name.
- **Moves**: add one, name it, take it out.
- **What a move asks**: which groups make it (none named: whoever does today), a comment, a signature, and gates of the
  [library](workflows.md#gates-what-has-to-hold-before-a-record-takes-a-way-out). Of Nova's own gates there are two for it: only a person, and not
  whoever wrote the change. On a move that approves or retires, two more things are said as gates ([Who approves](#who-approves)). Your own may be named where they are for every record; one that is a module's code may not.

That is all it can say. There is no automation, action, code, agent or schedule in it: the editor offers none, and Nova refuses one in the text
and from the chat.

**Always kept**, whatever it says: what is in force came there by an approval that a policy owner signed. A text without such a way, or with one
that nobody here could go, is refused with the reason. So is one that takes out a state in which something still waits.

#### Who approves

Whether a second person approves a definition, or its retirement, is said by the moves that do it, not by Nova. As Nova comes, both say:

| In the editor | In the text | What it asks |
|---|---|---|
| *not whoever asked for it* | `{"gate": "not-earlier", "wrote": true}` | whoever approves is not who proposed it, nor their sponsor, nor someone who gave them a way to sign in |
| *or the organization's owner, alone, with a reason that is kept* | `{"gate": "owner-alone"}`, only as `{"any": [{"gate": "not-earlier", "wrote": true}, {"gate": "owner-alone"}]}` | the organization's owner (or whoever holds its key) stands in for the second person |

Take the first off a move and one policy owner proposes and approves. Keep it without the second and nobody stands in, the owner
neither. An agent approves nothing either way. **Taking a definition out of use** (*Retire*, and *Not used here*) goes by the move from
*In force* to *Retired*; bringing one back into use goes by the moves that approve.

A change that was already waiting keeps what was said when it was proposed, and the change of this workflow that takes a gate off is
itself approved under what was said before. A text written before the gates said this (it has no `"approvals": "gates"`) is read with
both. An organization that had changed its own copy gets them added to it once, as a new version with a note.

The same move says who signs **a specification or a drawing** into force, with its groups and gates; one that was sent for review keeps
what was said then, and its page says where no second person is asked. A drawing waits in *In review* whatever states the workflow
has: where no move leads from there into force, all that do are asked. A definition **an upgrade proposes** beside one the organization
changed is approved by the workflow like any other.

**Who is a second person** is one question, asked the same way of every approval, a code review and an install included: not the one who
asked or wrote, not their sponsor, and not someone who gave them a way to sign in. Nor is it someone the one who asked can still sign
in as: a credential they issued, a setup code of theirs not yet used, or a passphrase set with their code and not changed since. So
in a new organization each person sets a passphrase of their own once before approving what whoever gave them their code asks for.

**A specification or a drawing is retired** by the *Retire* move: where it asks a second person, the first to make it asks for it,
and it stays in force until a policy owner who is a second person makes it too (the owner alone, with a reason, where the move says
that). Whoever asked, or a policy owner, may take the ask back.

Setup lists, under **Who approves**, each rule about a second person and the workflow that says it, with a link, or that Nova's code does.
`tests/test_rules_in_code.py` lists every place in the code that asks for one, each with why, and fails on a new one.

#### What is asked for

Beside Setup's workflow there are workflows of the same small kind for what is asked for and then approved, each a record in Setup with its
versions and approval:

| Workflow | id | What it approves |
|---|---|---|
| People and groups | `people` | giving somebody a group that approves or manages, switching somebody off, a way in for a member who decides here |
| Agents and services | `agents` | what an agent may do (its profile) and the Frames every agent is given |
| Outside connections | `outside` | who may connect to an outside service (MCP), internet access, hosted models |
| Access and settings | `rules` | access lists, permission specifications of a space, groups and what they may do, groups by signing in, settings, the overlay's own changes |
| Modules and connectors | `modules` | installing, upgrading and removing modules and connectors, the review of their code and of the overlay's, where a connector reaches |

In **Modules and connectors** the two who are asked for are whoever reviewed the code and whoever puts it into force. With *not whoever
asked for it* taken off, one policy owner may do both; the review is still signed first, for code runs only as reviewed. The move's
`groups` hold for the review and for putting into force alike. A review keeps the gates it was made under until what it reviewed is in force.

Each has two states that are always there, *Asked for* (`asked`) and *In force* (`in-force`), and one move, *Approve*. An organization changes
that move: its `groups` (only they approve) and its two gates. It takes no other state or move, no comment and no gate of the
organization's own, for what waits is no record. Its change is proposed like any definition's and approved by Setup's workflow.

As Nova comes, both gates are on. With *not whoever asked for it* taken off, one policy owner asks and approves, and the history names them
as both. A request keeps the gates it was asked under; one asked in the place of a waiting one keeps the stricter of the two, and one from
before an upgrade has both. Whatever a workflow says: whoever approves is a person, active, and a policy owner; an approval is signed; an
agent approves nothing; a group or a switch-off is not approved by the member it is about, nor a way in by the member it is for (the
organization's owner may approve their own alone, with a reason, where the move lets the owner stand in).

**It goes by itself.** A change of this workflow goes through the workflow as it stands, and is proposed on its own, not together with others.
Once it is in force, all that waits goes on by the new one.

**When it doesn't work.** If nobody can go it any more, say because people left, the organization's owner opens its page and puts back the one
Nova came with, or an earlier version, under **Put it back**. That takes a reason, holds at once, and is on the track. What waited in a state that is
gone then waits in the first one there is; nothing is approved by it.

In code: `Hub.setup_flow()`, and `nova/setup_flow.py` for the rest. The states of the definitions' and the specifications' record types come from it.

## An organization that had document spaces

Until dms 100 a space was document control's *document space* (`DocumentSpace`, key `DSPACE`, scheme `document-spaces`). With this
version the records become spaces where they are: their ids, keys (`DSPACE-4` stays `DSPACE-4`), links, versions, signatures, history
and lists stay, and a new space is `SPACE-1` and on. Everyone may do exactly what they could before: Nova asks for every member before and
after, and undoes the upgrade when one answer differs. Old addresses, saved filters and tools that name `DocumentSpace` still lead to the
spaces.

The order, each step approved as any module is (one policy owner reviews, another puts it in force):

1. **Install `spaces`.** Nova says it is missing as soon as it starts on this version (Setup, Modules; `nova module list`).
2. **Upgrade `dms`.** It hands the type over. An installed `sbir` names the old type, so it is reviewed first too and is upgraded in the
   same go; `nova module plan dms` says so.
3. **The overlay** needs no change. One that says `document-spaces` or `DocumentSpace` is read by the new names; write `spaces` and
   `Space` in its next version.

Step 2 is one transaction: seconds for a hundred spaces, half a minute for 500, and past that it may need a longer limit on the MongoDB
server ([how long it takes](overlays.md#a-module-gives-one-of-its-types-to-another-module-hand_over-in-modulejson)).

It is refused, and nothing is changed, while a version of one of these definitions or a change to these lists waits for approval, and in
the other cases [Overlays and modules](overlays.md#a-module-gives-one-of-its-types-to-another-module-hand_over-in-modulejson)
lists. An overlay that replaced `DocumentSpace` with a text of its own keeps that text, as `Space`, until it takes the module's:
`"hand_over": [{"to": "spaces", "types": ["Space"]}]` in its next version.

## An organization that had private spaces

Until `spaces` 8 a space said in three fields who may see it: **Private**, **Also open to** and **Groups that may see it**. From `spaces` 9
that is its limit, and the fields are gone. Everybody sees what they saw, nobody's work goes back, and nothing has to be done to a space.

1. **Start Nova on this version** (core contract 1.238). As it opens, every private space gets a limit with the people and groups its fields
   name. Until the module is upgraded the fields still say it: a change of them changes the limit with it, and the page **Who may see
   this…** says that the space's own fields decide. Where somebody had also set a limit on a space on that page, both held; the limit there
   is now lets in who was let in by both, until the fields are changed.
2. **Upgrade `spaces` to 9**, and `sbir` to 31 with it where that is installed (*Upgrade everything that waits* takes them in their order).
   Each limit is then the space's own, with the reason *It was a private space.* What the fields said stays in the space's versions.

What is different after it:

- **A list of people on a space that was not private** let nobody in or out, but work about what is in the space was given to these people only.
  Now it can be given to anyone who may see it and do it.
- **Whoever is kept out is told nothing.** Before, a notice about something in a private space reached them without its words. Now none does.
- **A page that lists where a specification or a definition is used** counted the private spaces that its reader is not in. It says nothing of
  them now, not to whoever approves a change either.
- **Giving somebody a group** waits for a second policy owner while the group is on the limit of a space that the one who gives it isn't on, as
  for any limit.
- **A view, a saved filter or a script of your own** that names one of the three fields finds no such field: take it out.
- **A module or an overlay with a type of its own that lists its members** (`members`, [Overlays and
  modules](overlays.md#access-scoped-to-a-records-members)) keeps its fields, and they go on deciding: the limit of such a record is written from them
  with every change. One thing is new: where such records are kept in a space (`"owner": ["Space"]`), or sit under a record that is limited,
  that limit holds for them too. Somebody whom only the record itself lists no longer sees it until they are on the limit above as well.

Each of the two steps is one transaction: whole, or not at all. With 400 private spaces that hold 120,000 records, on a busy test server, that
first start took 35 seconds in all and the upgrade 2. To go back to an earlier `spaces` is refused while a space is limited to
others than its old fields say, since it would give that limit away.
