# Agents edit workbooks in Collabora (issue #193, phase P5): spike notes

The plan's P5 says: `set` steps for .xlsx (`.uno:GoToCell`, `.uno:EnterString`), and tracked changes in Calc; if Calc's
change tracking is too weak, a comment per change instead. This is what the spike found on the test Collabora (CODE
26.04.5.2, hash 42745e44dd, `scripts/test-collabora.sh`) with invented workbooks, and what was built.

## Findings (over the websocket to coolwsd, the transport P1 chose)

**Change tracking in Calc does not exist here.** Joined as an agent to a workbook, Collabora says `status: {"type":
"spreadsheet", ...}` and never tells `statechanged: .uno:TrackChanges=...` (Writer tells it at once). Sent as `uno
.uno:TrackChanges`, with or without a `TrackChanges` argument, it draws no reply of any kind; the same for
`.uno:ShowTrackedChanges`. After cell entries made with it "on", and a save, the .xlsx holds no `xl/revisions/` part, no
`revisionHeaders.xml`, no log. So there are no tracked changes to accept or reject, and the plan's fallback applies: **a
comment per changed cell**.

**Reaching a cell.** `.uno:GoToCell {ToPoint: "B2"}` goes to the cell; `"$'Q2 plan'.B2"` (the sheet quoted, even with a space in
its name) goes to a cell of another sheet; an unquoted `Q2 plan.B2` works too. A cell that is not there (no such sheet, row
past the end, `A0`) gets **no reply at all**, and `B2:C3` selects a range. The editor says what it did:

- `celladdress: B2`, only when the cursor's address **changes**. Moving to the cell it is already in says nothing, and moving
  to the same address on another sheet says nothing either.
- `status: {... "selectedpart": "1", "parts": [{"name": ...}]}` when the sheet in view changes (before or after the
  `celladdress`; the order varies). The sheets' names come from `parts`.
- `cellformula: <content>`: the raw content of the cell moved to (a formula as `=B2+B3`, a text kept as words, a text that
  looks like a number as `'007`). **It is not sent again when it equals the last one sent**, so a cell with the same words as
  the one before says nothing. `gettextselection` after the move gives the cell's shown text (`01/02/26` for a date entered
  as `1/2`), which is not the raw content.

So that the editor always answers, the step first goes to another cell of the sheet (`A1`, or `B1` when the cell is `A1`),
then to the cell, and waits for `celladdress: <cell>`. The old content is the last `cellformula:` up to that reply.

**Setting a cell.** `.uno:EnterString {StringName: "99"}` enters the value as typed into the cell the cursor is in. The
reply is `cellformula: 99`, the cell's content as the editor now holds it; that is the read-back. What Calc then does is what
a person typing would get: `1/2` becomes the date `01/02/2026`, `007` the number 7 (`'007` keeps the words), `12.50` the
number 12.5, `=1+1` a formula (so formulas are refused before they are sent), and a value typed into a cell already
formatted as a date is read as a date. A step compares the reply with what was asked and takes the entry back when they
differ. Undo (`.uno:Undo`) takes an entry back and says `cellformula: <the old content>`.

**Comments.** `.uno:InsertAnnotation {Text}` adds a comment to the cell the cursor is in. The reply is `comment: {"comment":
{"action":"Add","id":1,"tab":0,"author":<the view's member>,"text":...,"cellRange":"1 1 1 1"}}`; `tab` is the sheet's number
and `cellRange` starts with the zero-based column and row, so a step checks the comment is on the right cell. (Unlike
Writer's, the message has `text` and no `html`.) A cell that **already has a comment takes no second one**: the editor says
nothing. Undo of a comment says `comment: {"action":"Remove",...}`. Saved, the comment is in `xl/comments1.xml` with the
agent's name as its author, and it survives with the cell's value.

**Saving.** The same as Writer: `save dontTerminateEdit=1 dontSaveIfUnmodified=0`, answered by `unocommandresult:
".uno:Save"`, then Nova's own PutFile (a version made as the agent). The saved .xlsx keeps the values, the formulas the file
had, and the comments.

## What was built

`set {cell, value, sheet?, why?}` in `nova/integrations/coedit.py`, for `.xlsx` and `.ods` files. Each step:

1. The sheet is named (needed when the workbook has more than one) and exists; the cell is reached and its old content read.
2. A cell holding a formula, or already holding the value, is reported as not applied and left alone.
3. **A comment is made first** (Nova writes it in the agent's name: `Was "<old>", now "<new>". <why>`), and read back from the
   `comment: ... Add` reply on the right sheet and cell. A cell that already has a comment is reported as not applied, with
   nothing changed: the editor takes no second comment.
4. The value is entered and read back from `cellformula:`. A value the editor took as something else is taken back, the entry
   and the comment, and reported with what the editor made of it.
5. The edit saves once, as every edit does, and the version is the agent's.

A value is plain text or a number. A value starting with `=`, or with `+` or `-` when it is not a number, is refused when the
plan is checked (the model's words are never run as a formula); an apostrophe first enters such words as text. An empty value
is refused (clearing a cell is not a step).

Track changes are not touched in a workbook, and the join no longer waits for a state Calc never tells. A text step in a
workbook, and a `set` step in a document, are reported as not applied.

## Open

- The words a model reads of a workbook (`nova/filetext.py`) name each sheet and give its rows with ` | ` between cells, with
  no row numbers or column letters, and skip empty rows. A model can name a cell from it only by counting. Giving the rows
  their addresses is a change in `filetext`, not here.
- The cell comment is the only record of a change inside the file. Undoing a change is putting the old content back by hand
  (the comment says what it was), or restoring the earlier version in the revision history.
