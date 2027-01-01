# Document control (`dms`)

Controlled documents (policies, procedures, forms) that are reviewed, released and read. The module needs the core and
[spaces](spaces.md), which every organization has.

The module names no groups. It declares one **scheme** (`documents`; the spaces have their own, `spaces`) and its workflows say what happens
at each exit; the organization's overlay names the groups (a document controller, a document author, and whatever it calls them)
and lists them in the schemes and on the exits (`access`, [Overlays and modules](overlays.md#groups-schemes-and-access)). This page
says "a document controller" for whoever the organization lets approve a release, and "a document author" for whoever it
lets write one. Until the overlay lists a group, nobody may do what the list is for, and Nova says so in plain words.

## A document is a page

`Document` extends the core's `Page`: it has a `title`, a `parent` and a `keeper` (read on screen as **Owner**), so it sits in the one page
tree with every other kind of page, and `[[Title]]` (or `[[SOP-014]]`, its number) links it. Its key
is `DOC`, its scheme `documents`. The owner (the `keeper` field) is the person who writes its revisions (before module version 11 this
was the document's own `owner` field; the module's upgrade carries each document across). It has no body (version 57): its words are its file. Text an older document held stays in its stored record and is shown once as a comment by Nova (`dms-57-body-to-comment`; no new version, so signatures stay current; for a document being revised the comment holds the version in force's text, never the draft's, which stays in the record). A change of a document's kind drops a key the new kind does not declare from the stored record (its versions and the track keep it), so the comment is where that text stays shown. A template fill writes no note and no link to the record it was filled for (owner decision): the new document's first version has no change summary, and versioning is in the template's own text. `made_from` names the template, with `made_from_version` and `made_from_revision` (the exact version and revision filled, as it stood then, so a later revision never changes an earlier fill's).

## Where documents are kept: spaces and folders (version 13)

Every controlled document is kept in a **space** (`Space`, key `SPACE`: a name and what it is for; [spaces.md](spaces.md)) or in a
**document folder** (`DocumentFolder`, key `DFOLD`) of one, and never loose and never under another kind of page: a document's owner is
a space or a folder (required) and its `parent` is a folder. Folders nest. A
folder is a kind of the core's `Folder` (a page that holds pages and has no text of its own, `nova/base/Folder.json`): it has
no review and no signature, and its page lists the folders and documents it holds. Whoever the organization's lists name makes and renames
spaces (their own scheme, `spaces`); whoever may write controlled documents makes
folders. Moving a document or a folder is a write like any other, on the track. The left panel lists the spaces, and under the open one its folders and documents
([Spaces](spaces.md#what-the-left-panel-lists-inside-a-space)). The upgrade `dms-13-spaces` moves each document that was not in one into the space
*Controlled documents*, into a folder named after the page it sat under (one folder per page), or to the space's top.

A **document number** is unique among all controlled documents, of any kind (`"unique": [["number"]]` on `Document`): a second
FRM-002 is refused, and the refusal names the document that holds it and its status ("FRM-002 is held by 'Pump manual', which is
withdrawn"). A number is held until its document is discarded: a discarded draft was never released, so its number is free to use
again, but a released number is never reused, as in document control, so a superseded or withdrawn document keeps it. Documents
already sharing a number before this was said are not stopped from being edited otherwise.

A kind of document (a type that extends `Document`) is a document throughout: it shows its document number in lists, a draft that
was never released is discarded by its own kind's history, and a folder, a template or a document made from one is made as that
kind (a folder as its own kind of document folder). A document made again from a template (or into a template from a folder) is a new draft that follows its own workflow in the package or template it is made into (version 100), and in a kind of package that releases its documents together it starts none. A folder, a space, a template or a package page has a **Holds** list of the
folders and documents directly in it, beside the tree.

**What is made from a template or a folder is a copy of its contents, and of nothing else** (version 117). No limit on the original comes
with it: who may open or change the copy is said by where it is kept. Each package, template, folder and document made says **Copied
from** in its Details, with a link to the one it was made from, and that one has its copies under **Linked**, each for whoever may open it.
Nova writes the link with the copy (the core's `copied_from`, kept in `made_from`), and nobody types or changes it.

**Location** is the one choice that says where a document, a folder, a template or a package is kept (version 31, one question since 36): a space, or a
folder shown by its path (*Quality manual › PRC-1 Procedures*). The form asks it once; the record's `parent` follows it, as the
owner always did. It offers only places the record may go: not a space or a folder of another space (a record already made moves
within the space it is kept in), not the record itself or a folder inside it, and not a folder a package locks or keeps as it was
(a released template's own folders). Use this template and Make a template from this folder ask the same Location, and their
start checks it before anything is made: a locked or kept-as-it-was place, or the source itself or inside it, is refused in the
start dialog, in words, and no run is started (so no failed run is left on the template).

It is one question, `Places.problem` (`nova/places.py`), that the picker asks of each place, the start guards ask before anything
runs and the server's own checks agree with, so what is offered is what the server accepts: a folder inside a template or package
still being drafted is not offered for a new template or package either ("a package never holds another"), nor a closed place.
The server keeps a record in its space: a person, an agent or a tool that changes where a folder tree's record is kept to a place of
another space is refused ("... is kept in <space>: it moves only within it"); a workflow's step may move one across. The places are
read once for a form (not once for each place), a list of more than 300 is a search box that finds any place by its path, and a path
leaves out the name of a place the person may not read. What the one who makes it may not read is left out, and the note about it
(`gaps`) says that some was, not how much. The start inputs of Use this template and Make a template from this folder
say what they make (`makes`), which is how the picker knows the type that is to be kept there.

Both also copy a kind of document or folder that only its own workflow makes (`made_by`) as a plain document or
folder, so a template made from a folder of such records holds documents and starts none of their workflows.

**Each document in a template or a document package is reviewed, approved and signed by itself** (version 100). While the template is a
draft (the package: drafting), a document in it, at any depth, follows `dms-document` as any other does: its owner sends it for review, a
document controller who did not write it releases it, and its page shows that approval. The template writes nothing into its documents.

- **A template is released, and a document package approved, only once every document in it is finished**: released, superseded or
  discarded. The approval is refused until then and says how many are still open ("2 records under it are still open"), unless some of
  them are not the reader's to read, and links those they may open; return it, and finish them. This is the gate `under-finished` on
  the approval ([workflows.md](workflows.md)). An organization that does not want it takes it off in its own version of `dms-template`
  or `dms-package`; the package's release then releases the drafts with it.
- **While it is in review its documents are locked and their own work waits**: a document not yet released stays where it is, and its work
  is open again when the template is returned. So release the documents first, then send the template.
- **A document needs its file to be sent for review**, so a document in a template with no file is given one or discarded.
- **Revising or withdrawing a template leaves its documents as they are.** To change one, revise the template, then the document.
- **A template's documents are not documents in use**, though they are released: nobody is asked to read one or told of it, it has no
  *Review by* and no yearly review, the Documents list, views, an agent's sources and the facts workbook leave it out, and the approval of
  one does not warn of fields still to fill. What is made from the template is new drafts, each to be reviewed by itself in its package.
  A document package's documents are in use from their own release: their readers are asked to read them then.
- **Templates made before version 100**: no upgrade changes a document in one. A released template goes on as it is; when it is
  revised, its documents are drafts that are each released before it is released again.
- **A kind of document package whose own workflow releases its documents together** says so: `"package": {"own_workflows": []}`
  ([overlays.md](overlays.md)). An SBIR submission does.

A folder's, a space's, a template's and a package's page has a **Holds** list (folders and documents directly in it), beside the
tree, and the tree's "+" offers the types that may be kept there and that a person may make by hand: a type a workflow makes
(`made_by`, core 1.35) is never offered by Start or a "+".

What a released or reviewed template holds is **locked**, and its page offers nothing the save would refuse: no Edit, Attach, Change
kind, New document or add-under (the tree's "+" too). One banner says it: *Locked: part of the template TPL-1, which is released. Revise
TPL-1 to change it.* (`Hub.package_lock`, `package_lock_words`). A writer who may not open that template or package reads that it is in one
that is not open to them, and nothing else of it (`Hub.package_told`).

**A withdrawn template comes back** (version 102) by **Pull back** on its page, with a reason: it is a draft again, given to somebody, and
its number stays. Nothing is made from it until it is released again, as its next revision: the one that was withdrawn is in use for nobody.
**Revise** on a released template asks why too. A superseded document never comes back, and a discarded draft is restored by its owner.

**A folder is a draft, active or archived.** A folder begins active; its page shows where it is, and who may move it moves it there by hand. Moving
from the archive asks why. Archived is finished: the folder stays in the tree, marked Archived, and nothing happens to what it holds. No
state of a folder counts in how far the work above it is. An upgrade changes no list of who may move; where a permission specification
gives Move and Edit to different groups, the upgrade names it.

**Remove folder** (version 83) takes away an empty folder: one in a space, or one in a template or a document package that is a draft. It
is a button on the folder's page and on its row in the tree, and it is what **Delete…** in the folder's menu does. It is for the Delete
list of the `documents` scheme, and it asks why. By the API it is `DELETE /api/records/DocumentFolder/<id>` with a `reason` (or the
change `{"status": "removed", "_comment": "why"}`), and by the tool `delete_record` (`delete_documentfolder` for an agent).

- It is refused, saying why, while the folder holds something (*It still holds 2 document folders. Move or delete them first.*), and
  while the template or the package it is in is not a draft (*Locked: part of the template TPL-1, which is released. Revise TPL-1 to
  change it.*). A folder already removed, or a draft discarded, in it counts as nothing, so folders kept in one another are removed
  from the inside out.
- It is put aside, never erased (the `put_aside` mark of its workflow, `dms-folder`): it leaves the tree, the lists, the search, the
  places offered and what the next release signs, so a package made from that release does not have it. Its link still opens it, its
  history says who removed it and why, and nothing is kept in it or made from it again. An organization owner or a policy owner
  restores it ([Deleting a record](overlays.md#deleting-a-record-and-restoring-it)), while what it was in is a draft.
- A revision released before is not changed: read as it was signed, it has the folder, and until the next release a package is still
  made with it. What was made from the folder keeps its *Copied from* link.
- Whoever removes a folder a released revision holds has changed the template, so they are not the one who releases the next one.

To clear folders a template no longer needs: **Revise** the template, move the documents in them up (drag them, or *Move to…*; a move makes
no new version of a document), remove the inner folders and then the outer ones, and send the template for review as usual.

### Private spaces (version 88)

A private space, and every folder, document, template and package kept in it at any depth, is seen only by the people and the
groups on its limit: see [Private spaces](spaces.md#private-spaces). A document number held there is still taken: the refusal says that and
nothing more.

Until version 100 a space was a type of this module, `DocumentSpace`. It is the module spaces' `Space` now, with the same records and the
same lists: see [An organization that had document spaces](spaces.md#an-organization-that-had-document-spaces).

## Its content is an office file

The document's `file` field says `office = true` (docs/overlays.md, "A file edited in the office suite"): a Word, Excel or
PowerPoint file, or an OpenDocument one (`.odt`, `.ods`, `.odp`), is edited together in Collabora Online while the document is a draft, and each save is a
new version of the document. **New document** on a page makes a blank Word document, Excel workbook or presentation to
write in (OpenDocument text and spreadsheet when the organization chose them, below). Once it is sent for review the file opens
read-only. A PDF is kept as it was filed.

**The kinds of file.** The `file` field takes Word, Excel, PowerPoint, OpenDocument, PDF, text and picture files (`accept`, core
1.36: a list of extensions on an attachment field, docs/overlays.md); a write that names a new file of another kind is refused in
words (a file already kept is never refused for it). **A document is its file:** it cannot be sent for review while it holds
none (a check on the move: the page lists "Send for review" with the reason instead of offering it).

**Export.** A document's Export offers *The document's own file* first: the file as it is kept (marked OBSOLETE once superseded),
then its fields as a Word table, as JSON and as a print view. A list exports to CSV and an Excel workbook. **Print is marked
"Uncontrolled copy"** (at the top and on the foot of every printed page): a paper copy is not the revision in force. It is said
for any record whose type numbers its revisions (`version`), and Collabora's own print carries only the OBSOLETE watermark.

**Word or OpenDocument.** An exported record or list is made as Word (`.docx`) and Excel (`.xlsx`) unless the organization chose
OpenDocument: Settings > Organization > Office files, "Exports are made as" (`office_format`, `word` or `opendocument`; a policy
owner changes it, tracked). A file already made stays as it is, and both kinds are always taken by name (`?format=odt` and
`?format=docx` both answer).

**Blank files.** Which blank files a person may start a document from (New document) is the organization's `blank_kinds` setting:
a checkbox for each kind Nova makes (Word, Excel, PowerPoint, and OpenDocument text, spreadsheet and presentation), under "Blank
files offered". Until it is saved, it follows `office_format` (Word, Excel and PowerPoint, or the three OpenDocument kinds). A field offers only the
ticked kinds its `accept` lists and Collabora can edit; a kind not offered is refused. A file is never limited by this setting:
anything a field accepts can still be attached.

On the create form, a single office file field shows one drop-down: the blank kinds on offer, then "Attach a completed file" (which
shows the file box; a PDF, which Nova cannot edit, goes in that way). The first blank kind is the default. Creating from a blank
makes the file named after the title, keeps it in the field and opens it in the editor; a blank chosen with a file also sent is
refused ("choose one"). With no blank kind on offer, or no Collabora, only the file box shows.

**A type made from a template by its workflow** (its `start.makes` step is an action that marks its template parameter
`"from_template"`, as `dms.fill-template`, `dms.use-template` and `dms.make-package` do) offers no blank file. **Add** opens that
workflow's start form, for whoever may start it, with a link to add one with a completed file instead. Who may not is told so on
the create form. Where spaces give the type different workflows and the place is not said yet, the form names the workflow and
links to it. A list's title box is a link to the form for such a type (#792).

Word files are written in the browser, with no download. Where Nova runs as a Tapas app, Collabora Online (the CODE
edition) runs inside Nova's own pod and the browser reaches it through Nova (`<prefix>/cool/...`), so the document page
shows a `.docx` or `.xlsx` live and a draft is edited in the same frame ([tapas.md](tapas.md#collabora-in-the-app)).
Elsewhere `NOVA_COLLABORA_URL` names the Collabora server. With neither, the office buttons stay off and nothing else
changes. A reader who may not edit sees the file read only, and a draft being revised shows everyone else the revision
in force. CODE is a development edition, capped at 10 open documents; production needs a Collabora subscription build.

## Its workflow: `dms-document`

States: **draft**, **review**, **released**, **superseded**, and **retiring** (a proposal to supersede a released
document or a draft, decided by a document controller: superseding it is signed; kept, it goes back where it was, and
keeping it, a decline of the proposal, is not signed).

- draft: whoever the move to draft picked (a document author, chosen in the dialog of Revise, or of a return: the groups that may take the exits out of the
  state only limit who can be picked) writes the revision and sends it for review (a task, due in 14 days, escalated to a document controller). The
  dialog offers first the person making the move (Revise), then whoever opened this revision (a return goes back to them), then the
  owner (`default_to`, core 1.39); each only when a document author and not barred. A document just made, or a revision a
  periodic review asks for (no one's move), goes to its owner.
  Only its owner, whoever has written it, whoever the revision was given to (while it is theirs: `edit_by.work`, core 1.40) and a
  document controller edit a draft (`edit_by`, contract 1.32); anyone else is refused in words and can comment instead. The owner starts as whoever makes the document (the form's default), so its
  author can discard a draft never released, or is told why not. **Revise** is the owner's or a document controller's, and
  asks *What changes, and why* (`revision_reason`, kept on the revision and shown to its reviewer); a revision a periodic
  review asks for says so itself. **Send for review** asks *What changed since the last revision*, starting from that reason.
  In the office suite a draft opens to edit only for those people; everyone else is given the read-only view (the page says they
  can comment). Someone who only opens a draft to edit is no author of what is saved: only a person whose save changed the file
  is. What Collabora has saved but nobody has made a version of is made one before any move of the document (and the page asks
  Collabora to save first); a save that comes after the record locked is refused, and kept on the session and on the track
  (`office.save_refused`) so it can be found.
  **Whoever loses the document while they have it open** is out of it within a minute, usually within seconds: by a limit (*Who may see or
  change one record* in [customizing.md](customizing.md)), a group, the permission specification of its space, or being switched off. Nothing
  more of it is saved in their name or sent to them, and their page says so and closes the document. What they had typed since it was last saved, as
  far as the page had heard of that, is offered there as a text file, their own words and nothing else, kept by the page alone. A page is shown what is typed only where
  Collabora runs under Nova's own address; elsewhere it says whether what was typed is still in the document, with the others who
  have it open. Whoever loses only the right to change it goes on reading, in the same page. The others go on without a break: what was typed
  stays in the document they share, and is in the next version, by whoever saves it. What Collabora had already saved becomes a version by somebody
  else who wrote in it and still may; where only they had, it is kept on the session and is no version. The lock Collabora held for them goes
  with the save that was not taken, so whoever opens the document next may write in it.
  Under Nova's own address Nova ends their connection. Where Collabora has an address of its own (`NOVA_COLLABORA_URL`) Nova joins the
  document for a moment and takes their view out; the others may see *Nova* among those who read it for as long as that takes. That needs no
  administrator's rights in Collabora.
  It is not sent for review while a tracked change an agent made is still open in it (see **No approval while an agent's change is open**).
- **Comments in the file.** Anyone who opens a document to edit may add, answer, resolve and delete comments in Collabora
  itself, and a reader sees them; Collabora's CODE build has no comment-only mode, so a reader comments on the record
  (the editor page says so), whose own Comments section is unchanged. An `@` in a Collabora comment lists the record's
  members who may read it, and a name picked is a link to that member's page in Nova. A member is told only when Nova keeps a
  save (a version of the document): each member the saved `.docx` or `.odt`'s comments newly link to, or a `.pptx`, `.xlsx`,
  `.odp` or `.ods` comment newly names in words (`@Rana Haddad`: Collabora keeps no link in one), is mentioned, by the
  person who saved, with that comment as the quote, as in a comment on the record (someone who may not read the document is
  not mentioned, and the same mention is not sent again on the next save). A comment written and left sends no notice, and
  neither does one in a file of any other kind (`.doc`, `.xls`, `.ppt`, `.rtf`, a template): Nova does not read its comments
  (`filecomments.READ_KINDS`), and the editor page says so to whoever may comment in it. The file is untrusted: what is read from it is limited as a file's
  words are (`nova/filecomments.py`). A fill may also leave comments at a draft's fields (see **Comments left by a fill**).
  In review the document is locked, but whoever the approval is given to (or took) opens a Word, Excel, PowerPoint or
  OpenDocument file with editing so that they can comment in it (`comment_by`, core 1.43; the page says "In review: your
  comments are kept; changes to the text are not."). A save is kept only when the document's words are unchanged apart from
  comments (body, tables, headers, footers, footnotes and endnotes; a workbook's cells and formulas; a deck's slides and
  notes), and the comments stay in the file the record holds. It makes the reviewer no author of the revision (their version
  is marked `commented`, `file.commented` is on the track), so they still approve it, and the approval's signature covers the
  file with the comments in it. A save that changes the words is refused, in words ("In review, only comments are kept. Undo
  the change to the text, or return the document to its author to change it."), and the record's file is unchanged. A
  reader with no review task, and a file of another kind (a PDF), stays read only, and comments on the record.
- review: a document controller signs the release, or returns it with the reason (written on the document as *Returned
  because*). Not anyone who wrote it, revised it (*Revised by*, stamped by Revise) or sent it for review (the owner may approve a revision someone else wrote). A
  return needs its reason, which is shown as required in the dialog; it is a decline: it is not signed, and the history keeps
  who returned it and why. The owner gets a notice with the reason. The same holds for returning a package or a template,
  and for asking for a revision at a periodic review. An approval is given to someone else only by a document controller or
  whoever it is with (`reassign_by`).
- released: in force until it is revised (back to draft, the next revision) or superseded. The release sets *Effective
  from*, *Review by* (a year on) and asks each person the document names to read it (`dms-training`).
  While a released document is revised everyone who only reads it sees the revision in force: its page and file, its status and
  every other field in lists, tables, trees, boards, charts, numbers, exports and an assistant's tools, what a filter, a sort or a
  search finds it by, and in the office suite (the draft's file does not open for them). Wherever a page names it (a link, a
  choice in a form, the work about it) they read the name of the revision in force, not a new one the draft has.
  The draft is beside it; whoever writes it, or holds work on it (the approver at its review), is shown there what it changes,
  each field as it was and as it is now.
- revisions: a document or template that was released has a **Revisions** tab on its page, beside Details and History:
  a table, newest first, of a draft (only to those shown it), the revision in force and the superseded ones, each with
  when it was released. An earlier revision has a page
  to read (`/records/<Type>/<id>/revisions/<version>`): its fields, text and file as released, and what has changed
  since. Its Word, Excel, PowerPoint or OpenDocument file opens in Collabora read only, in a session of its own that no
  save reaches, watermarked SUPERSEDED. Everyone who reads the record reads its released revisions; the draft's address
  opens to nobody as a revision.
- superseded: no longer in force; nothing walks it. Its page says "Superseded on <date> by <key> <title>" (linked; *Superseded
  on* and *Replaced by*, with the proposal's *Proposed by*, who does not decide it), its badge is muted, its *Review by* is
  cleared, and what it holds is marked OBSOLETE (`obsolete`, contract 1.32): a PDF download is stamped on every page (a PDF of more than
  2000 pages is not stamped, only named), any other download has OBSOLETE in its name, and the Collabora view, print and export of
  a Word or Excel file carry an OBSOLETE watermark (the WOPI `WatermarkText`; the bytes Collabora is given are not changed). Each person asked to read it, and its owner, get a notice (the action `dms.notify`).
  Use this template and Make a template from this folder leave it out, as they leave out a discarded document.
- discarded (version 16, **Discard draft**): a draft that was never released (no released revision anywhere in its history) is
  put aside by its owner or a document controller, who says why (*Why discard it*). It is locked and nothing moves it again but restoring it (an administrator, from Setup, Deleted); it
  leaves the document tree, the navigator, the count on Contents and a package's or template's contents (so it never
  blocks a release), and Use this template and Make a template from this folder do not make it again. It stays on record: its
  link opens it and its history shows. A document that was released once, even one revised back to a draft, is never discarded:
  the move is not offered, and `dms.never-released` refuses it however it is written. Drop the revision (next), or propose superseding
  the document. In a document package or template that is editable
  (drafting, draft) a person may discard what is in it; once it is locked, only its own workflow moves what it holds. This is the
  core's lifecycle key `gone` (contract 1.22).

**Drop this revision** (version 93) undoes a Revise made by mistake. It is on the page of a draft of a document that was released, for its
owner and document controllers, and it asks why. The released revision is the document again: its text, its file and its dates as they were,
with the approval that was given over it, and where the document is kept now. Nothing is deleted: the draft's versions and comments stay in the
history, with who dropped it and why. The next revision opened takes the number this one had. What the draft had started ends with it: its
writing task and any work that is only for a draft (Fill in a document), training still waiting to be read at another revision (withdrawn) and
page watches made since it was opened (paused) by `dms-revision-dropped`, and links people made from the document by hand since are as they were
before. A review that had asked for the revision, and is still due, asks again the next morning. In review, a document is returned
first. This is the core's lifecycle key `drop_revision` (contract 1.125, [overlays.md](overlays.md)).

`dms-periodic-review` is a separate workflow started by the clock: a released document past its *Review by* date goes to
its owner to confirm it is still right, or to ask for a revision, which `dms-document` opens.

An organization that does not run some of this leaves it out in its overlay (`leave_out`, `docs/overlays.md`): the training
workflows (`dms-training`, `dms-training-ask`, `dms-training-due`, `dms-read-signed`, with the `TrainingRecord` type and the
Training view), `dms-periodic-review` and `dms-template-fill` can each go, and `dms-document` goes on releasing and
superseding documents (version 14: releasing then asks nobody to read it, and says so in the step). The document's own
*Who must read it* fields and the read-and-understood signature stay on the document and do nothing without them. The
openteams overlay leaves all six out.

**A workflow of your own** has to number its revisions itself, as `dms-document` does (`record.update` with
`"increment": ["revision"]` where a revision is opened), and to clear and set the dates. One that takes documents through
their states and never changes the revision is warned of, in the editor and above its approval; nothing is refused (#792).

## Templates: fill a Word document through Collabora (version 12)

A document can be a **template**: a Word file (`.docx`) with fill-in fields, which Word calls content controls (Developer tab,
Insert a plain text, rich text, drop-down or date control; give each a **Tag**, the key the values are given under, and a
**Title**, its name). The document's author ticks **Template** on it while it is a draft; the flag is reviewed with the
revision, so a released template is the one that was approved. Only a **released** template is filled, and only one with a
`.docx` file.

A document author starts **Fill a document template** (`dms-template-fill`) on a released template, giving the new document's
title and, if there is one, the record it is for. Nothing is made if the document is not a released `.docx` template, or
if Collabora is not set up: the start is refused in a sentence.

1. **Its fields are read.** Collabora lists the template's fields (`/cool/extract-document-structure`) and Nova takes the
   template's own words around each (the table row or paragraph it sits in, and the template's text), and puts them in the
   run for whoever supplies the values: each field's tag, name, kind, how many times it appears, and those words. Pictures
   and check boxes are left as the template has them, and so is a field of any kind Nova has not tried against Collabora
   (the run says so).
2. **The values are supplied.** A document author, or an agent in the document authors' group and the skill
   `dms-template-values`, gives the words for each field, each asked on its own (version 22): one box for each fill-in
   field, labelled by its Title in Word (its tag written as words when it has none), with what the template shows in it and the words it takes
   below it, never its tag (the step's `fields_from`, the form `dms.template-fields` reads). A value may be long; a field left empty stays as
   the template has it, and at least one must have words. The answer is held to the template: a value that is not text is
   named back and nothing is filled. (A workflow that asks the skill's own answer instead gives one JSON object keyed by each
   field's tag, a value for every one of them.)
   `**Words**` in an answer are bold in a Word file's rich-text field (dms 122) and written without the marks in a plain-text
   field, a sheet or a slide; words from a fact or a record are written as they stand.
   Several lines in a rich-text field that stands alone in its paragraph are one paragraph each, in that paragraph's style
   (a bullet each in a list), also after the editor has saved the file, and so are those of a plain-text field alone in a
   bulleted or numbered paragraph (the editor turns a block-level field into one); beside other words, and in a plain-text
   field elsewhere, they are line breaks.
3. **The template is filled and filed.** Collabora fills each field by its index
   (`/cool/transform-document-structure`), so a tag that appears twice (a worksheet and a layout page) gets its value in
   both places; Nova then takes the placeholder look (`showingPlcHdr`, the placeholder run style) off every field it
   filled. The result is filed as a **new draft document**: titled as given, kept by whoever started it, naming the
   template (and the record it is for) in its text, and walked by `dms-document` like any draft: sent for review,
   released by a controller who did not write it. The template itself is not changed. One template may be filled any
   number of times.

The fields are read and written by the document converter (`lib/docfill.py`, with the limits of the core's, `nova/integrations/convert.py`), editor installed or not: `NOVA_COLLABORA_URL`,
or `NOVA_COLLABORA_CONVERT_URL` (Collabora as Nova reaches it, for conversion and templates alone: it turns on no Open
or Edit buttons and needs no WOPI, which is the setting for Nova as a Tapas app). Kinds filled (checked against Collabora
Online 26.04): plain text, rich text (its words, without formatting), drop-down, combo box and date (written as the
text given). A Word file whose properties lack the page and word counts is read by Collabora but its fields are not
written; Nova converts it once, which adds them, and fills it again.

## Fill in a draft's own fields (version 20)

A document made from a Word template (by **Use this template**, or `dms.make-package` from a workflow) is a draft that keeps
the template's guidance in its fields. Which fields are still to fill is read from the file alone, never kept on the record.
Its owner,
or anyone who may write documents, starts **Fill in its fields** (`dms-document-fill`) on its page. The button is offered
while the document is a draft whose own Word file has a field still to fill, read from the file whatever way it came (made
from a template, attached later, saved in the office editor), by the workflow's `offer_by_guard`: the page offers the start
only where its start guard would let this person start it. A card beside the page, **Fields still to fill** (the screen
`dms-document-beside`, the action `dms.fields-to-fill`), names each field and how it is unfilled. Nothing is made if the document is not a draft, is a template, has no `.docx`, `.xlsx` or `.pptx` file, has no field
left to fill, or (for a Word file) Collabora is not set up: the start is refused in a sentence.

1. **Its fields are read** from the file each time the form is shown (the provider `dms-document-fields`): the same tag, name, kind, count and surrounding words as for a template,
   from the draft's own file. A workbook is read the same way: one form field for each `fill_` name of a single cell (titled by the
   name in words, with where the cell is, the words beside it and the sheet's own input message), and its cells are written by Nova
   itself (no Collabora). A number given as text is written as a number in a cell of the General format, as a spreadsheet does
   when it is typed, so a total counts it (version 93); it stays text in a cell of the Text format, with a leading zero (a
   code), with more than 15 digits, or with anything but digits, a sign and one decimal point. A `fill_` name that is a table of rows is not asked: it is said, and written in the office editor. A cell
   marked {REQUIRES INPUT}, in the cell or in the note on it, is asked like an empty one, and its red goes when it is given words. A number or date cell refuses words
   that are not one, in the dialog.
2. **The values are supplied**: a document author, or an agent in the document authors' group and the skill
   `dms-document-values`, gives the words for each field, each asked on its own by its Title with what it holds in its box (and, for a value Nova filled when the package was made, where it came
   from: "Filled from SBIR-12", or, when a member wrote it from the documents it read, "Filled by Ana from DOC-12 and DOC-31" or "Written by Ana, no document named"). That is kept on the history event of the write that put the words there, and said only while the field still holds them. A field that already holds words starts with them in its box, after the unfilled ones, folded under **Already filled**. A box left empty or unchanged writes nothing, and a field changed in the file after the form was shown is named to whoever answered and left as the file has it. A draft with no fill-in field (no content control with a tag) is refused
   before anything starts: it is written in on its page.
3. **The draft is filled in place** (`dms.fill-document`): Collabora writes each field, the draft's file is replaced by the
   filled one (a new version of the same record, as a saved edit is; nothing is copied and it stays a draft). A field given
   `""` keeps what it has. A workbook is then calculated once, and the result names any error value (below, version 94).

`dms.fill-document` may also be called from any workflow's edge, with `document` (the draft; the run's record when not given)
and `values` (a JSON object keyed by tag; a tag left out stays as it is), or `answer` (`{{<task>}}`, the answer of a task
that asked each field on its own). It refuses a document that is not a draft, in words. Only Word files are filled so far:
an Excel copy keeps its mark.

**Approving what is still to fill (version 22).** A document still marked to fill can be approved: nothing stops it, and the
approval releases it with the template's guidance in those fields. Its approval says so above the decision, and a package's
approval lists the documents in it still to fill, by key and title (the gate's `warn`, the provider `dms-still-to-fill`), then
the documents left blank and the figures drawn (both below).
A document marked as a template is not warned of: its fields are meant to be empty (#792).

## A template found by its name in the space (version 134)

`dms.fill-template` takes `template_named` ("Or the template of this name in the space") instead of `template`: when the step
runs, the one released template of exactly that title kept in the run's space, in any folder of it, is filled. A workflow is
so written before the spaces that use it exist, and each space has its own template. The run must be set in a space, or be
about a record kept in one, and the new document is made in that space. Only templates that everybody who may read what is
made may read are counted; with none, or more than one, the step fails and says what to do. A workflow that runs in no space
is refused where it is proposed. The workflow's editor offers the fields of the released template of that name in a space
that uses the workflow, where the writer may open one; else a field's tag is typed. The workflow's page says which template
is filled and what is made.

`makes` ("What is made") is the type the filled document is made as, a kind of Document (none: the template's own kind):
so a report is made from a controlled document's template, and has the report's checks, fields and workflow. The space's
record specification must hold the type. Another kind than the template's is made only in a space, and only where everybody who
may read it there may read the template too.

## Figures under text fields (version 81)

A template has no figure field: whoever fills a text field decides whether a figure says something better than words.
`dms.fill-template` needs a value for every field of the template (`""` leaves a field showing its prompt) unless `rest_later`
("Leave the other fields for later") is on: the fields with none stay fields of the new document, named in the step's answer
(`left`) and in the document's history. It does not apply to `answer`. A proposal that gives a fixed template only some of its
fields without it is refused (`ACTION_CHECKS`).

`dms.fill-template` and `dms.fill-document` take `figures`, `{tag: {kind, source, caption?}}` (kind `dot`, `chart` or `svg`,
drawn by `lib/figures.py`), keyed by the tag of a text field. The picture goes in a paragraph of its own **just after the
field** (after the field's paragraph, or after a field that holds paragraphs), in the same table cell when the field is in
one, with a caption under it. The field is not touched and holds only its words.

A field can take a figure when it is a rich-text field of the document's body with no field inside it, and it is either a
block (it holds paragraphs of its own) or all its paragraph holds, marks of comments and bookmarks aside. There must be room:
the page's text width (one column of it, or the field's table cell, read from the cell's width or the table's columns) is at
least 80% of the page's text width. A field beside other words, in a narrower column, in a cell whose width the file does not
say or in a row of a fixed height, in a text box, a header or a footer, or in the last paragraph of a section takes none. Any
such field, or a tag the document does not have, refuses the fill and names the tag.

A package's next chunk (the provider `dms-next-to-fill`) marks the fields that can take one (`figure: allowed`), lists their
tags in `figure_tags`, and gives the drawing guide, once, as `figure_guide`. Neither is there when no field of the chunk can
take a figure. The guide is a text of its own after the form, not part of it: a prompt cut to its model's window cuts each
long text from its end, and lines of the form are read as the template's words.

A fill refuses all its figures when one is wrong. Whoever would rather keep the good ones sorts them first (version 82):
`templates.sort_figures(raw, takes, shown)` answers `({tag: figure} that can go in, [(tag, why)])`. It reads `raw` as the fill
does, and a figure is bad when its tag is not one of `takes`, when it comes after the twelfth, when it is not a figure, or when
`figures.check` finds something wrong with its source (below). When the text is not JSON as a whole (a double quote not escaped
in one source), the figures that do read are kept and the one where it breaks is named. It writes nothing, makes no PNG and raises for nothing.
Graphviz has 15 seconds over all the graphs of one sorting, and each at least one second.

Why after the field and not inside it: a save in the office editor keeps only the first paragraph inside a field (issue
#368), so a figure inside one would be pushed out. A rich-text field inside a paragraph stays one through such a save and can
be given a figure again. A field that holds paragraphs becomes a plain-text one, which takes none.

The picture is as wide as its room. It and its caption are centred, carry no paragraph style (so in a list neither is an item
of it, and the list's numbering goes on) and stay on one page. The caption is `Figure N.` in bold, N a Word `SEQ Figure`
field, then its words, in the font and size of the field's text: a package's smallest type size (`limits`, `format`) counts captions too.

Writing a field's words again takes out the figures drawn for it, wherever they are by then; a field marked `{REQUIRES INPUT}`
keeps its figure, and so does a field whose blank is filled in an open editor session. A figure is no words: a field with a
figure and none stays blank, with its guidance or mark, and counts as unfilled. A picture a person put in is never taken out
with a figure, and a person's comment on a figure or its caption stays in the file when the figure goes.

A document that shows a figure is filled by Nova alone, as one with a field of several paragraphs is: Collabora, writing a
file, draws the figure's print PNG again at a third of its size. A save in the office editor does that too; the SVG beside the
PNG, which Word and Collabora show, is kept as it was.

The sources are kept in the file, not on the record: a custom XML part (namespace `urn:nova:figures:1`) with one
`<figure id name tag kind>` for each, holding its `<caption>` and `<source>`; `id` and `name` are the picture's `wp:docPr`,
and the picture is found by its name, since an office program renumbers the ids when it saves. A source whose picture was
deleted is dropped at the next fill.

**A revision draws a figure again from its source.** `dms.document-fields` (and the provider `dms-document-fields`) gives, beside a
Word draft's fields, `figures`: what each figure the draft shows was drawn from, by its field's tag, as `dms.fill-document`
takes it. Whoever revises the document changes the source and gives it back. The new figure takes the old one's place, and the
old picture's file leaves the document with it, unless something else in the file still shows that picture: the office editor
keeps one file for pictures that look the same.

**Whoever approves is told which figures were drawn.** Above the decision, the approval of a document, and of a package, says each
figure Nova drew for this revision: its caption as the page has it, what it is (a diagram, a chart, a drawing), the field it is
under, and "drawn again" where the revision in force had one there. A figure is new when the file last released does not show
it, so both files are read and nothing is kept on a record. A package's lines begin with the document's key and title, and a
document the approver may not read is left out. The lines come last in `dms-still-to-fill`; the `warn` `dms-figures-drawn` gives
them alone, for a workflow of an organization's own.

A picture control is ordinary content: never a field, never counted unfilled.

## Withdraw a package from a workflow (version 24)

When the work a package was made for is withdrawn, the edge that withdraws it calls `dms.withdraw-package` with `package`
(`{{record.<field>}}`, the field naming the package) and `reason` (written on the package as **Withdrawn because**). A package
still drafting or in review is withdrawn by the calling run: any other workflow's work open on a document in it (a fill-in)
is stopped first, and the package's own run stops with the move, so its owner's task and its approval are closed and nobody
is left with work on it. A package already approved, released or withdrawn is left as it is, and the action's summary says
so in the history of the work that called it. No package, or a move that is refused, is said in words too, and never fails
the calling workflow. The approval of a package lets a package in review be withdrawn (its `moves`), as its lifecycle says.

## Write a table as an Excel workbook (version 25)

`lib/xlsx_write.py` writes a table as an `.xlsx` and reads it back, with the standard library alone, for an overlay's or
another module's code (as `lib/word_write.py` writes a Word file); nothing in dms itself calls it yet. It is reached as
`next(m.module for m in hub.pack.modules if m.id == "dms").lib.xlsx_write`.

- `workbook(columns, rows, sheet=..., lists="Lists")`: one sheet whose first row is the headers (bold, shaded, kept in
  view while the rows scroll) and one row under it for each item. Each column is a dict: `header`, `width` (characters),
  `wrap`, and for a drop-down `choices` with its `prompt` and `error` words. A drop-down is a list check on the column's
  rows: Excel and Collabora offer its choices, take a blank and refuse anything else. Its choices are kept on a hidden
  sheet under a defined name (`choices_1`...), so the list is not bound to the 255 characters a list written inline may
  hold; Collabora keeps the check, the hidden sheet and the name when it saves the file. A value is a text, a number, or
  True and False (written as Yes and No). The same table makes the same bytes.
- `read_rows(data, sheet="")`: the headers of the first sheet (or the one named) and its rows, each `(row number,
  {header: text})`, as a person left them (shared or inline strings, numbers without a needless `.0`, TRUE and FALSE).
- `set_cells(data, {(row, header): value}, sheet="")`: those cells written, each keeping its style (a new one takes its
  column's), every other cell and part as it was. A header not on the sheet, or the header row, is refused in words
  before anything is written.

Filling an Excel template (`xlsx_fill.fill`) is unchanged: its writing of cells is now its own function, `write_cells`,
which `set_cells` uses too.

## Every field required (version 27)

A document package may say that every field of its documents is required (`every_field_required`, set when it is made by
`dms.make-package` or `dms.use-template` with `"every_field_required": true`). Such a package is not sent for review, approved or
released while any document in it has a field that is empty, still shows the template's guidance, or holds `{REQUIRES INPUT}`
(the check `dms.package-filled`, on the moves **Send for review**, **Approve** and **Release**). A field is a Word content control
with a tag (of a kind whose words are written), a workbook's `fill_` name or a presentation's `fill_` shape. The refusal is one sentence naming each document
by its key and title and each field by its title and how it is unfilled ("DOC-12 Cover sheet: Principal investigator (marked
{REQUIRES INPUT})"), and says to write them in the office editor (**Edit**) or with **Fill in its fields**. A document the reader may
not open is not named or counted, there or in the warnings of who sends or approves the package, in what is over a limit and in what is
left blank: the words say only that the package holds such documents (`package_fields.told_to`). The approval is
checked as sending it is, before anyone signs: its dialog says first that approving it is refused, with the same words (in place
of the warning of version 22), and deciding **Approve** is refused at the call, so no signature is recorded, no step fails and
the approval stays open; **Return to the owner** still goes. (A package reaches review unfilled only if the option was set
after it was sent.) The release is checked too. A package without the option keeps the warning of version 22 and is never
stopped by it.

- **In a package that is there already**: `dms.use-template` with `into` (`{{run.record}}`, and no other record) makes the
  released template's folders and documents in the document package the run is about, in place of making one. The package has
  to be in a state in which its documents may be changed, and one that has documents gets none. It is made only where
  everybody who may open the package may open the template and what it holds; the person the run runs for has to be able to
  open the template too (a run nobody started reads it as the package's owner). `values` and facts fill as for a new package;
  `key_field` names a field that takes the package's own key, and `key_said` what the history calls that key.
- **A new template as a copy** (version 138): `dms.use-template` with a `kind` that is a kind of Template makes a new draft
  of it from the released version of the source, never a newer draft. It is read as the person whose move or start set the
  run going, and refused where nobody did; that person also has to be able to make one in the place named. It is made only
  where no more people may open it than may open the source and what it holds. Marks on words an agent wrote and nobody has
  read go along, as does "Copied from". It is not released or offered until it is reviewed. With `into`, the action's
  answer also has `headings`, the headings of the documents it made.
- **Values known when it is made**: `dms.make-package` and `dms.use-template` take `values`, an object keyed by a field's tag
  (Word) or `fill_` name, with or without `fill_` (Excel). On a package just made, each field still unfilled that a value is
  given for is written (Word in the file's own XML, Excel through `xlsx_fill`), and each document's history says which: "Filled
  from what was known when it was made". A package found again is left as it is.
- **`dms.package-fields`** (`package`, the run's record when not given): each draft document with a field still to fill, by
  its key and title, and each such field's key, title and state (empty, guidance, marked).
- **`dms.fill-package`** (`package`, `values`, `mark`, `said`): fills the package's draft documents from one map of values. A
  field already filled is never written over. With `mark`, every field still unfilled after holds `{REQUIRES INPUT}` in red:
  a run coloured FF0000 in Word (the guidance look is taken off), a copy of the cell's style with a red font in Excel, where a
  cell that is calculated with has its mark in a note instead (below). A value
  written later into a marked field takes the red off (here, and in **Fill in its fields**). `said` leads what each document's
  history says it filled ("Filled by the analyst agent"); the history lists what was marked too.

**Fill in its fields** counts a marked field as still to fill, so the button is offered for a document that holds a mark.
Typing over a mark in the office editor fills the field, but the words keep the red until the person changes their colour.

**A marked workbook still calculates (version 94).** `{REQUIRES INPUT}` in a cell turns every formula that reads the cell into
`#VALUE!`, the grand total with it. So a cell that takes a number or a date, and any cell a formula of the workbook reads, is left
empty when it is marked, and the totals add up what is there:

- **The note on the cell** is Nova's, whoever fills, and begins with `{REQUIRES INPUT}` and the question: the field's title and the sheet's own input message, else the words beside or above
  the cell. A note the template already has there is kept, below that line, and so is the comment of whoever fills. A cell whose note cannot be written holds the mark itself.
- **The cell is red while it is empty**, by a rule of the sheet (conditional formatting), so a value typed there has the template's own look.
- **It counts as before**: such a field is marked, wherever fields left to fill are counted, listed or refused (`dms.package-filled`), and a reviewer agent reads
  the mark where the cell is. Once the cell has a value it is filled, whatever its note still says: Nova takes the line out when it writes the value; a person who types one deletes the note, or leaves it.
- **What reads a cell** is found in the formulas (`lib/xlsx_formulas.py`): a cell, a range, whole columns or rows, another sheet, a defined name, a table, a shared formula. A
  cell reached only through `INDIRECT` or `OFFSET` is not found: words marked there hold the mark, and the check below names the error.
- A cell marked before version 94 keeps its mark until it is filled.

**A package's score is in its fields (version 103).** Where a workflow's reviewer agent scores a package (the SBIR module's does; no workflow of this module
does), the package's page has the total (Score), what to know of it (About the score), and a table each of the criteria (Score by criterion), the
Suggestions, What the score rests on, and the documents that were Not read in full. Only the workflow writes them, and no signature covers
them. A row about a document the reader may not open is left out, and it is said that there are some. No other line names a document (its key or title). The upgrade `dms-103-score-fields` wrote the fields of each package that had a score, once, with
no new version. A package's page had two cards that said the same for those whose fields did not: they are gone. A page whose view screen has no place
for a field shows nothing of it, and `dms-scores-in-fields` says once, in the track, which packages (their keys, up to 50, the rest and any under a limit
counted) have fields that don't say what the assessment does: "its scores and suggestions are in its fields; what an earlier version of Nova kept beside
them is still in the record". It writes nothing to them.

**Scoring a package from a workflow of your own (version 144).** `dms.start-score` begins a round on the package its run is about, from `criteria`
(`[{name, asks, weight}]`) and `checks` (`[{id, title, asks}]`; a check with `if_blank` is made only when a document of the package is left blank, and one with `counted` is shown what Nova
counted over the package's limits), at most 50 of each and each named once; given neither, `note` says on the package why there
is no score. `dms.save-score` keeps one answer, on the criterion or check that is next (`about`, when given, must name it), and ends the round after the last.
Both write only the run's own record, only a package, and only while it is a draft, and only what everybody who may read each of the score's fields
may read. A round asks at most 200,000 characters. Nothing else writes these fields. Who scored is who Nova says answered, not what the step types.

The work that scores reads the package by the provider `provider:dms-scoring` (what is next, the five levels and the documents, cut to what the model holds;
one that whoever does the step may not open is left out and said so, and no passage is looked for in it) and is split into sub-tasks by
`provider:dms-left-to-score` or `provider:dms-left-to-check`. Its words are written after reading words from outside, so `dms.save-score` is its `save`, with
`"unread": true`, and only an agent listed with internet access takes it. What an agent wrote is marked as not read by anybody; a person who does the step
with a score of their own is saved unmarked, and no agent's answer replaces it. A person who goes on with no score ends the scoring there, and the package
says so.

**Acting on a score's suggestions (`dms.save-changes`, `dms.leave-suggestions`).** The work that changes reads
`provider:dms-changes`: each open suggestion that is an agent's to make, at a field, and that field as it stands. A field is offered only when an agent
wrote it and no person has changed it since, in a draft document of the run's own draft package that is no template and not left blank. One that signs, or
that a person answers, is never offered, nor is one in a document kept closer than the package. A document whoever does the step may not open is left out,
and only the number left out is said.

`dms.save-changes` is the step's `save`, with `"unread": true`, and takes `changes` (lines `DOCUMENT | TAG | the field's new words`), `done` (lines
`NUMBER | done or left | what was changed, or why not`), `agent`, `by_kind` and `outside`. What is open in the office editor is saved first, and what may
be changed is worked out again at the write, so a field somebody edited meanwhile is left as it is. The documents and the package are marked as not read by
anybody, with who answered said by Nova. Words that do not fit the field, a web address, HTML and a placeholder are left out and said beside the
suggestion. A field somebody has only read, without editing it, is still the agent's: it may be written again, and is then unread again. A person who goes
on without an answer changes nothing, and every suggestion stays open.

`dms.leave-suggestions` takes nothing. It puts each suggestion still open, once, as a comment into its document, in the reviewer's name, drafts only, and only where everybody who may open
the document may read the package's suggestions.

**A filled workbook is calculated once (version 94).** After `dms.fill-package` or `dms.fill-document` (and the SBIR module's fill, and its changes after a score) has written a workbook with formulas, the
office editor calculates a copy of it, and the result says `checked` and `errors`: each formula that shows an error value, by its sheet and
the words beside it ("Summary, Total price: #VALUE!"), at most 12 of them, and `more`, how many others there are. The summary names them too. It is reported and stops nothing. When the office editor is
not set up or does not answer in time, the fill has still succeeded, and the summary says the workbook could not be checked. The workbooks of one fill have 20 seconds
together: each has what the ones before it left, and one that is not reached could not be checked. The copy is not kept.

## A document intentionally left blank (version 84)

A template holds every document that may be needed. One that does not apply this time is not deleted and not filled with
nothing: it is marked **intentionally left blank**, with why.

- **Leave it blank** (`dms-leave-blank`), on the document's page, asks for the reason (one or two sentences) and marks it.
  **Needed after all** (`dms-needed-after-all`) takes the mark off, and its fields are to fill again. Both are for a person who
  holds the document or may write documents, while the package is being drafted: in review, approved or withdrawn, nothing
  changes. An organization that lists who starts each workflow lists these two (`access.workflows`).
- **A marked document is not asked about.** Its open fields are not still to fill, so the send, the approval and
  `dms.package-filled` pass over it; it is not in `dms-next-to-fill`, its values are not in the digest, and no limit of the
  package (words, sections, pages, format) is held against it.
- **Its file says only that** (version 86): a Word document with the one line "Intentionally left blank", whatever kind of file the
  form is. The reason is on the document's page, not in the file. Needed after all brings back the file it had, with what was
  written in it. Nothing is written into the blank page, and a save that changes the file is refused in words while the
  mark is on (the code `dms.left-blank`): take the mark off first. Words typed in the office editor are not lost: the
  editor's refused save keeps them, as any refused save does.
- **It is said.** Its title reads "Letter of support (intentionally left blank)" wherever it is named, so in the package's
  outline too. Its own page and the package's give the reason, who marked it and when, in a card beside the page
  (the screens `dms-document-beside` and `dms-package-beside`), and so does the dialog of whoever sends the package
  on (`dms-package-left`) and whoever approves it (`dms-still-to-fill`); a workflow of an organization's own may say it at any
  step with the `warn` `dms-left-blank`, which gives those lines alone. The release signature covers the marks.
- **The release** of a document so marked, by itself or with its package, leaves it as it is marked, so that the record is whole. It is not part of what is sent,
  has no yearly review, and nobody is asked to read it. Revised later, it is a draft again and the mark comes off there.
- **A template says when a document is needed**: *Needed only when* (`needed_when`, one line) on a document of the template, empty
  for one that is always needed. A document made from it keeps it. While nobody has written in such a document, the chunk
  `dms-next-to-fill` gives of it holds those words (`needed_when`) and a line of the form says it may be left blank instead, so
  that whoever fills the package decides first whether it applies.
- **An agent** starts neither workflow. The automation of a workflow's own step may mark a document for the agent that decided it
  (`left_blank.mark(engine, actor, ref, reason, by, run_id)`), and `left_blank.agent_refusal(hub, ref)` says, in words, why it may
  not: the document is always needed (its template says nothing of when), a person changed it, a field of it was filled by anyone but Nova from a record, or a person
  took the mark off it before.

## Write a body into a template's place (version 40)

`lib/word_write.py` `fill_place(data, tag, markdown, link=None)` writes a body into a Word file's place for one: a fill-in field tagged `tag`
that is a rich-text field on a line of its own (or one Collabora handed back as plain text alone in its paragraph, which is made a rich-text field
again). The markdown is headings, paragraphs, lists and tables, as `document` writes them, in the file's own styles (what it needs is added as for
`insert_after_note`); the field stays, holding words, so it is found again by its tag, and its placeholder look is left off. A file with no such place,
or one that shares its line with other words, is refused in words (`OfficeError`). It is for an overlay or module that makes a document from a released
template with more than a line in a field; one line is `package_fields.fill_file`, and the two together fill a copy (`word_controls.put_block` is the
field half). It is reached as `next(m.module for m in hub.pack.modules if m.id == "dms").lib.word_write`.

## A table field in a Word file (moved)

The two actions that wrote a record's table field into its Word file with a drop-down of people, and read the choices back (version 50), moved to an overlay in version 71, with the helpers only they used. The module keeps the Word primitives they were built on (`lib/word_write.py`, `lib/word_controls.py`, the office editor's save). Stored data is unchanged.

## Fill a package a chunk at a time (version 53)

A workflow that has an agent fill a big package, such as one of 350 fields, hands it a chunk of one document at a time.

- **`package_fields.next_to_fill`** (`hub`, `pkg`, `limit` 30, `max_chars` 24,000) finds the first chunk to fill, or says there is none.
  The chunk comes from the first draft document of the package, in the package's order, that has a field still empty or still
  showing the template's guidance. A field that is marked `{REQUIRES INPUT}` is passed over, so each pass leaves fewer to fill. It holds
  that document's first fields, at most `limit` of them while their titles, the words around them and their guidance total at most
  `max_chars`: each field's tag, title, state (empty or guidance), the words around it and its guidance (`guidance`), with how many
  fields and documents are still left in the package. A field's guidance is the text it shows while unfilled: a Word field's
  placeholder, a workbook name's input message. It is on one line and cut at 400 characters (at a word, ending in an ellipsis). It is
  left out of a field that shows none: once a Word field is empty, written or marked its placeholder is gone from the file.
  `package_fields.package_digest` (`cap` 12,000) gives the values filled so far, one `tag: value` line each, grouped by
  document and cut at `cap`, so that what is written next agrees with what is written already.
- **The context provider `dms-next-to-fill`**, for a run whose record is a document package or a kind of one, shows that chunk to a
  step: whether one was found, the package and document, the form as words, the tags, the digest and the number of fields left.
- **A table that is a list can take more rows.** `lib/word_rows.py` finds such a table in a Word document by its shape, with nothing
  marked in the file: a row of column headings and, under it, rows whose every cell is one fill-in field and nothing else (a cell that is
  empty or only counts the rows, `1` or `Task 1`, may be among them). A row with words of its own (`Total`) ends the list, so new rows go
  above it, and a form of labels and answers is no list. The chunk names those of its tables that can take more (`tables`: the tag of the
  first field in the table's last row, the headings, the rows it has and how many more), and `fill_document` takes `rows`,
  `[{table, cells, from}]`, in the same version as the values. A new row is a copy of the row above it: its height, borders and type, a count
  gone on by one, and fields of its own, tagged `<tag>.row3` and titled `<title> (row 3)`. So they are in the digest, the fill-in form, the score and
  the limits like any other, and are held to the definition of the field above them. An empty cell, and one in a column a person answers, is
  marked `{REQUIRES INPUT}`. A table grows once, to 20 rows in all, or to as many as a definition of one of its fields says (Limit: `6 rows`,
  alone or after its other limit, `40 characters; 6 rows`). Rows with merged cells, a repeated heading, a table or a picture inside, or an
  unsettled tracked change are not copied. `package_fields.sort_rows` parts the rows given into those that can go in and those that are wrong,
  with why, and writes nothing. Workbooks and presentations do not grow.
- **`mark` is a set of tags** as well as a yes or no, in `fill_file` and `fill_document`. With a set, only the fields it
  names are marked `{REQUIRES INPUT}` in red; with yes, every field still unfilled is, as before. A step that answers some of a chunk's
  fields can then mark just the ones it left empty.
- **`dms.package-fields`** says `next`, true while a chunk is left to fill, so a workflow can go round again until it is not.
- **`dms.make-package`** takes `fields`: an object of the new package's own field values, which `{{record.<field>}}` may name in the
  action's other params. The package's kind validates them as it does any record's fields.

## Watched pages (version 56)

A `WatchedPage` (key `WATCH`) is an outside web page that a controlled document or template follows: a standard's page, a regulator's
notice, a customer's instructions (ISO 9001 7.5.3.2, external documents). It holds the page's `address` (https only: the check
`dms.page-address` refuses anything else), `about` (the document or template to keep in step), `watcher` (a named person, required,
picked), and `paused`. It is a record of its own, so a released document stays locked while the watch stays editable.

- **Nova reads it, not an agent.** The clock's `dms.watch-pages` (every 15 minutes) reads each page that is due through the core's
  `Hub.read_page`: public addresses only, every redirect checked again, scripts, menus and forms left out. A page is due a day after its
  last good read, or when Check now was chosen. At most five are read in one pass, the longest unread first. Each read is on the
  track as `outside.called`. A watch that is paused, or put aside by a lifecycle an organization gives the type, is not read.
- **What it refuses.** An address that is not https, on a port other than 443 or 80, or whose host has any address that is not public, at
  the start and at each of at most five redirects; an answer that takes longer than 20 seconds, or goes silent for 10; one that is
  not text (a picture, a scanned PDF, a PDF over 2 MB). Each is a failed read, and the record says why.
- **A long page is read in part.** The first 2 MB of a page and 200,000 characters of its text, or a PDF's first 50 pages. The record
  then says that a change past the part Nova reads is not noticed.
- **What "changed" means.** The page's readable text, with its whitespace collapsed (`nova/pagewatch.py`). A changed word or date counts;
  a new tracking tag or a menu does not. The first read, and the first after the address is edited, only sets the baseline.
- **A change is a task.** `dms-page-changed` gives the watcher a task, due in 7 days and escalated to a document controller, with the
  difference in a card beside the record (`dms.page-change`, **What changed**) and the linked document opening beside it. They revise it under document control
  (Revise, a reason, review, release), then choose **Updated** (signed), or **No change needed** (not signed; the comment is required).
  A second change while the task is open starts no second task; the difference then shows both, from the text the watcher last
  dealt with.
- **A page that cannot be read.** Each failed read is counted on the record and tried again after 1 hour, then 6 hours, then each
  day; the third in a row starts `dms-page-unreadable` for the watcher: **Fixed** (read again at once) or **Stop watching** (pauses it,
  with a comment). A read that works clears the count, and takes the task back if nobody has begun it. A stopped watch that is taken up
  again counts from the start, so its watcher is told again if the page still cannot be read.
- **Check now** (`dms-check-page-now`) asks for the page to be read at the clock's next pass.
- **Who may use it.** The record is in the `documents` scheme. The organization says who starts Check now and who takes each exit.
  An organization may replace a workflow by its id to word the task its own way, and may extend `WatchedPage` for its own kinds. A
  module that adds a kind with a workflow of its own for a changed page has that workflow say which one it takes the place of
  (`"stands_in": {"<its kind>": "dms-page-changed"}`, core 1.94, [overlays.md](overlays.md)), or the watcher gets both tasks.

## Field definitions (version 64)

A template may hold one **definitions workbook**, its `field_definitions` file (an `.xlsx`, edited in Collabora while the template is a
draft, locked and released with it under the same signature). One row per field tag, so a field used in several of the template's
documents is defined once, and the definition stays after the field is filled. The header row names the columns, in any order:
Tag, Title, What goes in it, Example, Kind (short text, narrative, number, date or choice), Limit, Choices, Required, Answered by
(agent or person), Source, Used in and Remark. A blank Kind is any text, a blank Required is yes, a blank Answered by is the agent.

- **`field_definitions.read(data)`** gives `({tag: definition}, problems)` with `xlsx_fill.Book` and no other library. A bad row is left
  out and said in words, with its row and tag: an unknown kind, a limit that is not a number (text: `500`, `500 characters`, `300 words`;
  a number: `0 to 100`, `at least 0`, `at most 100`), choices missing or on a kind that takes none, a Required or Answered by that is not
  one of its words, a tag defined twice (the first is kept), a row with no tag.
- **`field_definitions.of_package(hub, pkg)`** gives the definitions of the template a package was made from (`made_from`), as it was at
  the revision it was made from (`made_from_revision`): the last version of the template that was in use at that revision, never a draft
  of the next one. A workbook is read once for each file (the cache is its hash).
- **`field_definitions.value_problems(definition, words)`** says in words why an answer does not fit its kind, limit or choices; an empty
  answer fits.
- **The fill-in form** (version 74) says beside a field with a limit in characters or words how long the words it holds are ("Now
  1,680 of 3,000 characters."), counted as `value_problems` counts them; nothing for a field that is empty or marked.

### Refresh and check (version 65)

- **Refresh the field list** (`dms-template-definitions`, the action `dms.template-definitions`) is offered on a draft template. It
  reads every document's fill-in fields (Word content controls with a tag, the `fill_` names of a workbook and the `fill_` text
  shapes of a presentation) and writes the workbook as a new version, or makes it when the template has none. A tag with no row gets
  one: its title, a Kind guessed from its control (a plain text field is short text, a rich text field or a text shape a narrative,
  a date field a date, a drop-down a choice, a cell by its number format; a field in several files gets a kind all of them take),
  the guidance it shows as What goes in it (left empty when all it shows is Word's own "Click or tap here to enter text."), Required
  yes, Answered by agent. New rows go below everything a person wrote. **Used in** is written from the documents (their keys). A row
  whose tag no document holds has its **Used in** emptied and "Unused: ..." put at the start of its **Remark** (taken off when the
  tag comes back). Every other cell of an existing row, and every other part of the file, is kept as it is. Nothing is written when
  nothing changes. Tags are matched as filling matches them: capitals, and a `fill_` in front, make no difference.
- It comments on the template how many fields there are, how many lack a definition (no row, or a row that says nothing of what goes
  in it), are unused or conflict. A **conflict** is a tag that is two kinds of field in files of one sort (a text field in one Word
  document and a date field in another), one no Kind fits everywhere it is (a date field and a number cell), or one defined as a
  Kind its field cannot take (a choice in a plain text field, a number in a date field). A fact a Word document, a workbook and a
  presentation share under one tag is no conflict.
- **`dms-template-undefined`** gives the same problems as lines. The step that sends a template for review (`revise`) warns with it
  in its dialog, and so does Send for review on the template's own page; it warns and never refuses, so a template can be reviewed
  while its definitions are still being written.

**Filling uses them** (version 66), as they were at the revision the package was made from. An agent is given each field's
definition with the fields it is to answer, and is not given the ones a person answers: those are marked `{REQUIRES INPUT}` for a
person. The fill-in form shows the definition under each field. The checks of the answers (`dms-template-values`,
`dms-document-values`) refuse one that does not fit its kind, limit or choices, in words that name the tag. A field the template
says is not required does not keep a package from going on.

## Facts a package is filled from (version 67)

An organization keeps its standing facts in one **facts workbook**: a released Document (an `.xlsx`, revised and approved like any
other) whose title is the setting **Title of the facts workbook** (`organization.dms.facts_workbook`, Settings > Document control).
Each sheet is a table: the header row names the columns and each later row is one fact, found by its first column. A fact's value is in
the first column headed `Value`, else in the second column. Sheet names and keys are compared with case and spacing aside. Nothing in
the workbook is run (a formula cell is the value last saved in it); `xlsx_write.read_tables` reads it within bounds (40 sheets, 5000
rows, 60 columns, 100000 cells) and a workbook past them is refused in words, never read in part.

A field names its fact in the **Source** of its definition, written `<Sheet> / <Row>` (`Company Profile / Registration number`). Any
other Source stays words for a person. When `dms.use-template` makes a package it fills each such field of the new documents from the
workbook as it was last released, and the document's history says "Filled by Nova from DOC-14 revision 3: ...". A later revision of
the workbook reaches the next package made, never one already made. These are left for a person, as before: a row that is not there,
an empty value, a row found twice with different values, and a value the field's own kind, limit or choices refuse. A workbook the
person making the package may not read is not used; one that cannot be read is said in the package's summary. An organization whose own
action makes its packages fills them the same way by calling `facts.fill_package` last, after what it knows itself.

Another module may leave rows of the workbook out of what agents find and read in it (`AGENT_READS`, [overlays.md](overlays.md)): the
SBIR module does, for past performance nobody has verified. A person reads all of it.

## PowerPoint templates (version 70)

A `.potx` is a template like a `.dotx` or `.xltx`. Its fields are **text shapes whose name starts with `fill_`** (PowerPoint's
Selection Pane, Impress's Name dialog), the key being the name without `fill_`; `lib/pptx_fill.py` reads and fills them with the
standard library alone (Collabora has no way to fill a presentation). The alt text of a shape is its guidance (CODE drops the alt
text of a title or body placeholder when it saves a .pptx); a shape whose text is in square brackets (`[Project title]`) is
showing its placeholder and is still to fill. A value goes in the shape's own first run, one paragraph for each line, and nothing
else in the file changes; a blank value leaves the shape. Tables, charts and pictures are not filled.

- **Upload check.** The save of a `.potx` is refused in words for a name used twice, a `fill_` shape with no text body, macros
  (`.potm`), Strict Open XML, or an encrypted or unreadable file; a template with no `fill_` shape is told to be uploaded as a plain `.pptx`.
- **Use this template** makes a `.pptx` draft from a `.potx`, marked to fill. **Fill a document template**, **Fill in its
  fields** (`dms.fill-document`) and the agent's package fill (`package_fields`) fill it as they do a Word file; the agent's
  `{REQUIRES INPUT}` marks, in red, a shape it cannot fill.
- **The field list.** Refresh the field list has a row for each `fill_` shape of the template's presentations, and what the
  list says of a field (what goes in it, its limit) is beside it in the form and given to the agent, as for a Word field. An
  agent's words in a shape can be written again by an agent (`scores.change_fields`); a person's cannot.
- The templates' text says "Word, Excel or PowerPoint template" where it names the kinds.

## Comments left by a fill (version 74)

`package_fields.fill_document` and `fill_package` take `notes`, a list of `{"keys": [field key, ...], "text": words}`. After the
values and the `{REQUIRES INPUT}` marks are written, each note becomes **one comment** in the file, by the member named in `by`
(else the one filling), at the first of its keys that is a field of the file and can hold one. The values, the marks and the
comments are one new version, made also when a call only adds comments, and the history says how many comments were added.

- **Word**: a comment at the field (around a field in a sentence; inside the first and last paragraph of one on a line of its
  own). Word keeps comments for the body alone, so a field in a header, a footer or a text box, or one that holds table cells or
  rows, takes none. Each comment can be answered in Collabora as any other. A comment is known by its author, its date to the
  second and what it replies to, so each new one is dated a second of its own: the time of the fill and on from there, past
  every second that member already has a comment at in the file. A reply therefore lands under the one it answers.
- **Excel**: a note on the field's cell (a range's first cell), made by Nova as Excel's classic note. A cell has one note: one that
  holds only Nova's own mark (version 94) takes these words below it, and their writer's name; a cell with any other is passed over for the note's next field, and two notes of one call on one cell are one. Every `@` is
  taken out of a note, since a typed `@name` in a workbook mentions that person.
- **PowerPoint**: none.
- A note about more than one field ends `Also: <title>, <title>` (at most 12, then `and N more`). A comment is at most 5,000
  characters, and control characters are taken out of it.
- With `notes` given (an empty list too), the fields the template's definitions say a person answers, when this call marks them,
  get one comment: "The template says a person answers this field."
- The answer holds `noted` (the comments added), `unplaced` (the notes that could not be placed) and `note_keys`: for each
  comment added to a Word file (the person fields' too), `{"key": ..., "keys": [...]}`, the comment's key as `comments_in` gives
  it (what a reply names) and the note's fields that are in the file. It is empty for a workbook. `fill_package` answers it for
  each document. When nothing changes but a
  note could not be placed, no version is written and the answer still says so. A document that is not a draft, or has no file
  Nova fills, answers nothing. Without `notes`, filling is as it was.

Writing a field keeps the comments at it: the writers in `lib/word_controls.py` put the comment's marks back around the new
words. Collabora's own fill drops a comment marked inside a field it writes, so **Fill in its fields** has Nova write a field
that holds one and leaves the others to Collabora. Collabora, saving a file, also leaves only the first paragraph inside a
field that holds several and puts the others after it, so a document with such a field has every field written by Nova. The words of a comment are escaped and never read as anything but words; the
writers are in `nova/filecomments.py`.

## No approval while an agent's change is open (version 98)

An agent edits an open document as tracked changes, and a person accepts or rejects each. A document or a package is not sent for
review, and not approved, while one is still open: "to move the document to in review: 2 tracked changes an agent made are still open
in its file: a person has to accept or reject each of them first". For a package it is every document in it, and the words say in how
many. A file in review is locked, so a document that got there with one open is returned to its author.

- **It is a gate** (`dms-agent-changes-settled`, see [workflows.md](workflows.md#gates-what-has-to-hold-before-a-record-takes-a-way-out)),
  on *Send for review* and *Approve* of `dms-document` and `dms-package`. It takes no settings and needs no person. It is for any record type: another
  workflow whose records hold a Word file or an OpenDocument text names it on its own ways out.
- **The record's page** has a card, **Open tracked changes** (the action `dms.open-changes`, on the screens beside a page), with how many
  there are and whose. A package's lists its documents.
- **A person's own** open changes are counted there and hold nothing back.
- **Whose a change is** comes from the file, which keeps its author's name and not who they are in Nova. It is an agent's when an agent here has that
  name, switched off or not. A person with the same name as an agent counts as the agent.
- **What is read:** a Word file (its text, headers, footers and notes) and an OpenDocument text. A workbook and a presentation have no tracked change of
  an agent: a cell an agent sets carries a comment instead, which holds nothing back.
- **What the editor has saved** and is no version yet is what a move is judged by, since the move makes it one: changes settled on the
  screen are settled. The card shows the version.
- **A file that cannot be read** (damaged, locked with a password, too large) holds a move back only if an agent has written in it here.

A template's workflow does not name the gate. The code is `lib/openchanges.py`.

## The office editor is a connector (version 119)

Document control holds no editor and names none. A file is edited by whichever **editor is installed**: Collabora is a
connector Nova comes with (`connectors/collabora/`), and installing document control installs it too (below). One
removed on its own is added again in Setup, Connectors: one policy owner reviews it, another
installs it. It connects to a Collabora Online server; it brings none. Its page says whether it found one, where, and what
is missing if not. Without it a Word or Excel file shows its name and a download, and every move, comment on the record,
version, template fill and approval works as before (a template still needs the converter, below).

- **The server's settings win.** `NOVA_COLLABORA_URL` and `NOVA_COLLABORA_DISCOVERY_URL`, set where Nova runs, are used
  whatever the connector's settings say, and its page shows that they are set. `NOVA_WOPI_BASE` is set there only. A
  server given in the browser alone edits files; reading them for agents and filling templates still go by the server's
  variables (`nova/integrations/convert.py`).
- **Who may open, edit and comment is the record's to say,** as before. The connector is handed a file for one person at a
  time. Which field is edited is the type's `office = true`, on a type of any module.
- **The addresses are the same** (`/wopi/`, `/cool/`, `/dms/office.js`, `/dms/open`, `/records/<type>/<id>/office/...`),
  and they answer only while the connector is installed and running.
- **Two editors for one ending:** the organization setting `file_editor` says which; until set, the one installed first.
- **Removing it** makes a version of every open copy (one that cannot be is set aside and said on its record), ends the
  sessions and leaves the documents as they are. What somebody typed and Collabora had not yet saved to Nova is not in it.

**It is installed with this module** (version 120, `"connectors": ["collabora"]`), whether or not a server is set: by an
install, by an upgrade from a version that did not name it, and in a new organization whose overlay requires document
control. The module's page says so before anybody signs, with what the connector reaches and its settings, and the one
approval (review by one policy owner, install or upgrade by another, or the organization's owner alone with a reason) puts
both into force, or neither. On an upgrade, open copies are made versions in the same step, and a page left open goes on.
It is not installed where it is here already, where another part edits office files, or where the organization removed it.
With no server set, its page says "No server found" and what to do, and a file shows its name and a download. Removing
document control leaves the connector installed.

The connector's `lib/`: `editor.py` registers it (`ROUTES`, `VIEWERS`, `EDITING`, `SELFCHECKS`, `ENV`, see
[overlays.md](overlays.md)), `wopi.py` serves files to Collabora and keeps what it saves, `coedit.py` and `coolws.py` are an
agent's seat in an open file, `office_pages.py` the pages, `coolpass.py` the way through to a Collabora in Nova's own pod,
`doorkeeper.py` what takes somebody out of a document in a Collabora elsewhere, `collabora.py` what Collabora can do,
`pptx_blank.py` an empty presentation. The comments inside a file are read and written by the core (`nova/filecomments.py`).

## Lessons for new people (version 111)

**Learn Nova**, in everyone's own menu, has three lessons about document control where the module is installed: write a document and
send it for review, approve a document or return it, and read a document and sign it. Each shows Nova's own pages with invented
people and documents in them, lights up what to press, and waits for the person to do it; **Play** runs it by itself, as a video, until they press something. It all happens in their browser: no
document, signature, notice or history is made in the organization. Whoever may create a document, approve one or sign their
reading has that lesson near the top; the others are under **More**. An organization that leaves `dms-training` out has no lesson
about it.

The lessons are `modules/dms/lessons/*.json`, and the pages they show are recorded from Nova by `scripts/lessons/record.py`, in the
invented organization of `scripts/lessons/dms.py`. They are recorded without the office editor, so a document's page in a lesson says
that the live view comes with Collabora.

## How a drawn figure looks

`lib/figures.py` draws a figure from a source (`dot`, a JSON `chart` spec, or `svg`). `GUIDE`, a constant there, is the plain
text an agent reads before it writes one: which kind for what, the 680-unit canvas (the page's text width), the colours, the
text sizes, the room a label needs, and one worked example. It says nothing about any one organization. A package's next
chunk carries it (above). Its SVG is written with single quotes, so that a source goes into a JSON answer as it is.

Nova's own charts are drawn in that style, always 680 units wide, so their text prints at one size. Bars carry their values
and lines the value they end at, when there is room for them; the series are named in a row above the plot; long x labels are
wrapped, and a long run of them thinned. A `dot` graph is given the same boxes, colours and type as Graphviz's defaults, which its
source may change, and one narrower than the page's text is centred on a canvas as wide, so its text prints at the size it was
drawn (10.5 pt in a box) and three boxes do not fill a page. A Gantt chart is coloured by group, its milestones say when they are, and its header
counts in months, or in days, weeks, months or years as the dates ask. A Gantt chart takes month numbers up to 100,000.

The SVG kept is at the drawing's own size. The PNG beside it is made for print, from a copy sized at 3 pixels for each unit
of the drawing (about 300 to the inch at the text width), at most 4000 pixels on a side. Collabora Online itself holds a
PNG to 2048 on a side, so a very tall figure comes out with fewer.

`problems(svg, width_pt=468)` checks a drawn figure as placed `width_pt` points wide and answers at most six sentences an
agent can act on, each naming the text: smaller than about 8 pt on the page (a drawing taller than the page is placed smaller, and
judged so), outside the picture, wider than the box it sits
in, or on top of another label. It judges only what it can measure surely and lets the rest pass: text that is moved and
scaled is followed; rotated text, paths, `use`, nested drawings and anything styled by a `<style>` element are not judged.
Text widths are taken on the narrow side. `check(kind, source, width_pt=468)` is the same for a source not yet drawn: why it
cannot be drawn, else what `problems` finds. Sorting figures uses it (above); a fill itself does not. Drawing also refuses an SVG that is not UTF-8 or that
nests more than 200 elements deep.

## Version 11 (from 10)

| Before | Now |
| --- | --- |
| workflow `dms-review` | `dms-document` (replaces it) |
| status `in-review` / `approved` / `obsolete` | `review` / `released` / `superseded` |
| field `owner` (member) | `keeper` (the page's) |
| edge `obsolete` | `supersede` |

The module's upgrade (`dms-documents-are-pages`) renames each stored document's status and owner and takes it up in its
workflow where it is. A workflow that names a document's states uses the new ones.
