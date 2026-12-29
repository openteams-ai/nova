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
  done is not waited for.
- **Whoever did the work does not approve it.** Approving is signed. Sending it back is not, and says why. Either way the task is then
  with whoever did the work.
- **A wrong move is put right by moving back.** A task that is done, or that won't be done, is reopened by hand, with a reason, which
  History keeps.

## Past its date

The morning after a task was due (06:30) and is not finished, whoever has it is told in their work, once (`tasks-overdue`). They are told
again only when the date is changed and passes too. The notice has the task's number and the date, and nothing of what the task says.
Nobody else is told, but for a task that nobody can be told of: then it is whoever the organization names for late work.
