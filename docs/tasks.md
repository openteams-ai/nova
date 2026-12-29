# Tasks (`tasks`)

What has to be done, by whom and by when. The module needs the core and [spaces](spaces.md), which every organization has; document
control is not needed. It names no groups: it declares one **scheme**, `tasks`, and the organization's lists (`access`,
[Overlays and modules](overlays.md#groups-schemes-and-access)) say who may do what:

| List | Who it is for |
|---|---|
| View | whoever may see the tasks (of a private space: only those the space lists, too) |
| Create, Edit | whoever writes them, and says who has one |
| Move | whoever starts, finishes and approves them |
| Delete | whoever may delete one |

## Where a task is

A **task** (`Task`) is kept in a space or under another task, to any depth up to 16 levels. Its **Location** is that one place. All the
tasks of a space are numbered together, whatever they are under: `WEB-1`, `WEB-2` and so on in the space Website.

- The letters are the space's **Code**, a field this module adds to a space. Left empty it is made from the name: Website is `WEB`,
  Customer portal is `CP`. It can be changed until a task has it. A space from before the module has its code with its first task.
- A task moved to another place in its space keeps its number, its version and its history, and so does what is under it.
- **A task is added by its title.** A space's *List*, the first column of its *Board* and the list under a task end in a box: type a
  title, press Enter, type the next. What else a task says is on its page, or in the form behind **Add**.
- A task moved to another space gets that space's next number and works as that space says, with everything under it, once you agreed to
  [what that changes](spaces.md#moving-a-record-to-another-space). Its old number still finds it.
- A **section** (`Section`) is a heading in a space's list, made and named by its people. It says where a task is listed, and nothing of
  how far it is. A task under another task has none.
- **Milestone** is a tick on a task: a point the plan is read by.

## How a task goes

Whoever makes a task has it, until someone gives it to someone else (**Change**, beside who has it). Giving the task gives the work.

| Workflow | Stages |
|---|---|
| **Task** (`tasks-simple`), the usual one | To do, In progress, Done |
| **Task with review** (`tasks-review`) | To do, In progress, In review, Done |

Both have Won't do. A space chooses for its own tasks with its **workflow specification** ([spaces](spaces.md)): make one that gives
`Task` the workflow **Task with review**, have it approved, and name it on the space. Tasks that are there keep the workflow they
were made with.

- **A move that needs nothing is made on the press**: Start, then Done.
- **A task with open tasks under it can't be finished**, at any level, nor sent for review. It says how many are open. One that won't be
  done is not waited for, and isn't counted in how far the work above it is.
- **Whoever did the work does not approve it.** Approving is signed. Sending it back is not, and says why. Either way the task is then
  with whoever did the work.
- **A wrong move is put right by moving back.** A task that is done, or that won't be done, is reopened by hand, with a reason, which
  History keeps.

## An agent writes a first draft

**Change**, beside who has the task, also offers **An agent writes a draft**: choose one that can open the task and say what to write. It
answers in the task's comments, and nothing of the task changes: whoever has it takes what is useful, and moves the task on. The agent never
starts, finishes or approves a task, and can open no more than before. Giving the task to someone else takes the agent off.

An agent answers only what it may open: let its group **View** the spaces and the tasks (Access), or it isn't offered.

## Past its date

The morning after a task was due (06:30) and is not finished, whoever has it is told in their work, once (`tasks-overdue`). They are told
again only when the date is changed and passes too. The notice has the task's number and the date, and nothing of what the task says.
Nobody else is told, but for a task that nobody can be told of: then it is whoever the organization names for late work.

## In a chat

A chat connected to Nova works on tasks in plain words; the tools are generated from the types ([MCP](../README.md)), and nothing has
to be learned first. "Set up a website space with these ten tasks", "Give WEB-12 to Sarah, due Friday, and start it", "Put the header
task under the design task" and "What's late in Website, and who has it?" are each one or a few calls.

- Several changes are confirmed once and saved together, or none of them is.
- Where a name fits two people or two tasks, the chat is told both, and nothing is changed until one is chosen.
- A chat does what the person it acts for may do, and is refused what their page refuses, in the same words.
- Starting and finishing a task is for the chat of whoever has it: both workflows say so (`"from_their_chat": true`). Take that off in
  your version of the workflow, and it is done on the task's page only, at once.
- **It approves nothing.** It sends a task for review and gives the link; a person approves on the page.

Four prompts start one, in a client that offers prompts: **Plan a project** (from a goal, or from a document that says it: the tasks are
proposed as a list first), **What's on my plate**, **What's late** and **Weekly update**.
