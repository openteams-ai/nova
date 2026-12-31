# A weekly sales report, every Monday

The steps of the video "Build a weekly sales report in Nova", with the files it uses. Northside Supply, its people and its
deals are invented.

Every Monday at eight, a new report is made from a Word template. Nova adds up the deals, an agent writes the words, and a
sales manager approves and signs it.

## The files

| File | What it is |
|---|---|
| `weekly-sales-report-to-finish.docx` | The report template without its last field, as the video adds it |
| `weekly-sales-report-finished.docx` | The same template with every field |
| `add-up-deals.json`, `add-up-deals.py` | The action that adds up the week's deals: its definition and its code |
| `sales-report.md` | The Report agent's skill |
| `deals.csv` | Twelve deals, with the state each is in |

## Before you start

The video starts with these already there.

- **A new Nova, you as its owner:** `nova init --name "Northside Supply" --timezone America/Halifax --owner "Sarah Martin"`,
  then `nova serve` ([getting started](../../getting-started.md)).
- **Document control installed:** Setup, Modules, add Document control (`dms`), say you have reviewed it, install it.
- **The other people** (David Clark and Emily Wilson): add each on Setup, Person, and give each the one-time setup code from
  their page; each then signs in and sets a signing passphrase. Set your own under Your passphrase.
  (`nova serve --dev` lets you sign in as anyone, on your own machine only, to try it.)
- **A model for the agent** (the video uses Claude Haiku 5.5): the server needs `ANTHROPIC_API_KEY` and
  `NOVA_ALLOW_EXTERNAL_MODELS=1`. The organization's leave to send the model data is given on screen, under Settings,
  Where data goes.
- **The agent worker**, in a second terminal beside `nova serve`, with the same environment: `nova agents run`. The agent's
  page then says "Its worker is running".

Each change below is proposed and then approved. As the organization's owner you may approve alone, with a reason and your
passphrase.

## 1. Config

1. **Groups:** Sales team (David, Emily), Sales manager, Report writer (agents only). On their own page, put David in
   Document author (he writes the template) and Sarah in Sales manager. As the owner, Sarah is a Document controller already.
2. **Agent:** a new skill from `sales-report.md`; a new agent "Report agent", its owner Sarah. Under
   Settings, Where data goes, let it use the model; then give it the skill, the model and the group Report writer.
3. **Record type Deal** (several of them: Deals): Customer (short text), Value (amount, CAD), Closing date (date), Next step
   (short text), Salesperson (a person). Who may do what with them: everyone may view deals; the two sales groups create,
   edit and move them.
4. **Workflow "Deal stages":** Lead, Quoted, Negotiating, then Won or Lost, which finish a deal. Each open stage is a task for
   the salesperson. Winning sets the closing date to today.
5. **Record type Report,** based on Controlled document: Week (date), Won (amount), Still open (amount), Open deals (number),
   Change from the week before (amount). The sales groups view it; its managers write it.
6. **Action:** new action from `add-up-deals.json` and `add-up-deals.py`, chosen together. It reads deals and writes on
   reports, so both types come first.
7. **Workflow "Weekly sales report":** Draft, In review, Released. It starts every Monday at 08:00: makes a report from the
   template of the name "Weekly sales report" in the space, adds up the deals, puts in the key numbers. The agent writes what
   was won, what is still open and what needs attention. A sales manager approves and signs, or returns it.
   Released finishes the work and is marked as the state in force (`"in_force": true`): the report is then locked. A
   report's pages offer only what this workflow draws, so it has no Revise or Discard draft unless you draw those ways.
8. **Screen "Deal form":** Customer, Value, Closing date, Belongs to, Next step, Salesperson.

## 2. Specification

Make a record specification "Sales" (deals and reports), then a workflow, a screen and a permission specification written
for it, and last a space specification "Sales" that names the four.

## 3. Spaces

1. A new space "CRM" with the space specification Sales.
2. A folder "Templates" in CRM.
3. **The template:** in that folder, add a document with the file `weekly-sales-report-to-finish.docx`, titled exactly
   "Weekly sales report". In the editor, click under "What needs attention", type what belongs there, select it, and choose
   Form, Rich Text, then Properties: Title "What needs attention", Tag "attention". Mark it a template, send it for review and
   approve it.
4. Import `deals.csv`, with Status as the state.
5. A view "All deals" (a table), and a view "Dashboard": the total won so far, the open deals by stage, and the deals still
   to close.

## 4. Execution

On Monday at eight the report appears.

Without waiting for Monday: a workflow that the clock starts is offered under Start work only to the groups on its "Who may
start it" list. In Setup, Workflows, "Weekly sales report", Access, choose Sales manager under Start, propose the change and
approve it. Then Start work, Everything else, "Weekly sales report", choose CRM and Start. It makes another report for the
same week.

Don't add a report by hand (Add, Report): it starts with an empty text document and gets stuck.

## 5. Result

A sales manager reads the report, approves and signs it. Its history says who wrote what and who approved it.
