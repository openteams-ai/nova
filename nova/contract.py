"""The data contract between the core and the packs: the core's base types, as Avro schemas.

A pack depends on the core, never the other way. The core reads a pack's records only through a base type
(``schema.project``) and writes them only through one (``schema.compose``); this module states that shape as Avro
record schemas (Apache Avro 1.11 JSON form), versioned with ``CORE_CONTRACT``:

    nova contract export                  the core's base types
    nova contract export --overlay <dir>  and the overlay's (or --module's) types, each naming the base it extends

A pack says which contract it was written for (``requires_core = "1"`` in ``[organization]``, or ``[module]``); a core
with another major version refuses to load it rather than read its records wrongly. Within a major version the
contract only grows: a new optional base field (with a default) is a minor change.

Nothing here needs an Avro library: the schemas are JSON, and ``conforms`` checks a projected value against one, so
a test (or another system reading the export) holds the core to it. Standard library only.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from . import schema
from . import decimals

CORE_CONTRACT = "1.117"  # 1.1: a decimal field (exact text) and a table field (an array of rows); 1.2: a type under
# another of the pack's (its extends names that type, its core the base at the root) and abstract types; 1.3: a key
# from a scope record (``key = { from }``, a field marked ``key_code``) and a workflow chosen by a scope record
# (``workflow = { id, from }``); 1.4: a move that names code working out what it writes (``writes``), a trigger's
# ``where`` read on the record and its scope and a run withdrawn when it no longer holds (``ends_when_not``), a history
# chart's ``kept`` list and a window end that is a list, a key's ``adds``, and ``empty`` on a step's choice; 1.5: access
# scoped to a record's members (``[members]`` on a scope type, ``[access] scope`` on a type under one); 1.6: a type's
# ``[keep]`` (``text``, ``title``, ``by``: a person may keep an agent's answer as a record of it), a count or chart over a
# record's whole subtree (``via`` its type's own tree field), clock work a module brings (``TICKS``), a credentialed
# outside client for module code (``Hub.outside``), the workflow action ``record.advance`` (with ``say``, the words its move's History gives), a record page's side panels a module
# brings (``PANELS``), and work for an agent that
# reads outside words (a step's ``internet``, an automation's ``unread``, a module's ``OUTSIDE`` and ``UNREAD``); an organization's ``[internet]`` is pinned, and a pack
# written for an earlier core with an empty ``tools`` list on an ``[[internet.mcp]]`` must name its tools (until it does that server
# gives none); 1.7: a workflow's ``trigger.start_guard`` (a guard that may refuse a start in its own words); 1.8: an
# agent profile's ``thinking`` (low, medium or high) and, until Nova's own chat was removed, ``max_thinking`` and a chat's thinking level; 1.9: a reference field's ``back`` (the record it names lists, under those words, the records naming it,
# and the record shows it beside its title), a workflow's ``[start] open`` (the person who started it lands on the
# record it made) and a start input's default read from the record (``default = "{{record.title}}"``); 1.10: a view's stacked bar chart (``stack`` on a chart, its parts as
# ``[[widget.column]]``), a timeline's ``progress``, a widget's ``add`` and ``empty``; a module's
# own page (``PAGES``);
# 1.11: a trigger's ``when`` reads ``event.by_kind`` and ``event.by_workflow`` (who made the change), a check that
# names code may say a whole sentence of its own (``schema.Sentence``), a step may act after the run moving its record
# has settled (``Engine.after_advancing``), and lists sort the numbers in text by value (``nova.natural``);
# 1.12: a move's ``only_by`` (only a member a field of the record names, or one holding a role, makes it), a trigger's
# ``where_says`` (the sentence a start refused by its ``where`` says), a type under another names a workflow of its own
# (``workflow`` is no longer fixed to its parent's), and a module's ``UPGRADES`` run as an organization's do, and when a module
# is installed (what a new version does to the records an older one left), a module names the workflows it ``replaces``,
# a record's own ``[[check]]`` may name code (``code``, given the record and what it was) and a type's page offers to add
# under it only while ``adds_when`` holds, and a table's column may say ``row_key`` (a row of its grid left without it is
# dropped, as a blank one is; each row has a Remove button), and ``record.advance`` may name the record the change that
# started the run took its record out from under (``run.before`` holds the fields the change altered, as they were);
# 1.13: an agent profile's ``settle`` (it keeps a research list in its own words, a markdown task list, and is asked
# to carry on, a bounded number of times, while a question on it is open; each message holding a list carries a
# ``research`` part), and a thinking level ``max`` (``thinking`` may be low, medium, high or max);
# 1.14: ``Hub.outside(..., public=True)``, a keyless, read only client for a public JSON service;
# 1.15: the workflow action ``record.comment`` (a comment appended to a record's thread, by the person who made the move)
# 1.16: a core base type Page; types under a base that names a parent share one tree
# 1.17: a widget's ``every_kind`` (a table or tree of a type in a tree of kinds lists every kind of page the reader may read)
# 1.18: an organization's ``[internet.comments] agents = [...]`` (a web agent listed there answers a person's @ of it with a comment in that thread, and writes nothing else)
# 1.19: a record type's ``owner`` (and ``hidden``; ``part_of`` is the older spelling of both): a required reference ``owned_by``, a key and a workflow taken from the nearest owner
# (``key = { from = "owner" }``, ``workflow = { id, from = "owner" }``); a type's permitted ``[links]`` (a module links only to core types, its own and the modules it requires); a core root type
# ``Record``; an attachment field's ``office`` flag; the base organization (``base = "base"``, an overlay's ``requires``), connectors (``connector.json``), an overlay's ``scripts/``;
# an organization's words for what a module brings: ``[types.<Id>]`` (key, label, plural, summary, and the pattern of a number series) and a module's or connector's ``replaces_types``
# (an upgrade turns the records of a type it renamed into the new one in place, ``record.retyped``)
# 1.20: a core base type Folder, under Page: a page that holds pages and shows no text of its own (a core base may extend another core base; a field's ``show = false`` keeps a narrowed field out of its forms and pages)
# 1.21: an overlay's ``leave_out`` (``{"workflows": [...], "types": [...], "views": [...]}`` of its pack.json: definitions of the modules it uses that it never installs; an upgrade that adds one retires it), and ``"optional": true`` in the params of a ``workflow.start`` step (skipped when that workflow is not in force)
# 1.22: a lifecycle's ``gone`` (states a record is put aside in: locked, no move leaves one, and trees, outlines, the navigator and a package's contents and counts leave the record out; it stays on record)
# 1.23: a task's ``fields_from`` (its answer asked field by field from field specs the run holds, ``<work>.<field>``) and a person's step's ``warn`` (a data provider whose words warn whoever does it, in its dialog; it refuses nothing)
# 1.24: a gate's ``unsigned`` (its own outcomes decided without a signature: a decline, a send-back, a return; no passphrase, kept in the history with who and the comment)
# 1.25: a type under another may hold back a move its own workflow makes (a lifecycle row by "workflow", in the edge's words, with from, to and its check or requires), and a decision whose move would be refused is refused before it is signed
# 1.26: a ``[[link]]``'s ``same_owner`` (the picker and the link offer only records of the same owner, as before a link offered every record of its types) and ``refuse_states`` (states a record it points at may not be in); a widget's ``via`` and a check's ``linked.<Type>.<rel>`` (and a ``for_each``) also read the links made by hand
# 1.27: a record type's ``change_kind_by`` (who changes a record's kind: a member named in one of its fields, or one holding a role), and a kind change keeps the record's comments, followers, history and links
# 1.28: a choice field's ``default`` (one of its choices: what a new record's form starts with)
# 1.29: the workflow action ``notice.send`` (a notice in the app for members or a role, from the workflow and not from a person); prompt block parameters read ``{{record.x}}``
# 1.30: a scope type's ``[members] roles``: a field of each scope record listing the roles that reach that record alone (the override of one record, where ``override`` is the override of every record of the type)
# 1.31: an overlay's ``settings`` (groups of its own organization settings with a schema: key, label, fields; Settings shows and proposes them), and a role's ``people_only`` (an agent or a service is refused it, enforced)
# 1.32: a lifecycle's ``edit_by`` (in some states only the people a field names, a role and, with ``authors``, whoever wrote the record so far edit it; others comment), its ``obsolete`` (states a record is out of use in: its page says since when and by what, its files are marked OBSOLETE as they are downloaded and printed), and a person's step's ``reassign_by`` (the roles that move its work to someone else)
# 1.33: a type under another may drop a signature meaning of its parent's ({"meaning": "...", "drop": true}): a kind that is never signed that way
# 1.34: an edge automation's ``run_anyway`` (it runs even when an earlier automation of the edge failed; without it an automation waits for every earlier one, so a failed one stops the edge and the record does not move), and one reader for an action's parameter that names a record, from text or a reference field's value
# 1.35: a record type's ``made_by`` (the one workflow that makes a record of it: no page offers New for it, and no person makes one by hand); a workflow's ``[start] open`` may name any start automation whose answer holds the ``reference`` of the record it made (not only ``record.create``); a start input's ``makes`` (the type of record kept in the place a reference input names, so the picker offers only places it may be kept in)
# 1.36: a package's ``pattern`` (true: it is only a pattern to make others from: what it holds is left out of the lists and views of its contents' types)
# 1.37: a record type's ``pattern_field`` (a yes/no field marking a record of it as only a pattern to make others from: a step's ``type:`` source leaves it out, a source that names the record still reads it); and a ``type:`` source leaves out what a pattern package holds
# 1.38: an attachment field's ``accept`` (the kinds of file it takes, by extension: a write that names a new file of another kind is refused, in words); the organization setting ``office_format`` (word, the default, or opendocument: what a new document and an export are made as)
# 1.39: a step's ``default_to`` (who work goes to when no move picked a person, and who the move's dialog offers first: a list of ``"mover"`` and placeholders naming a member, the first that holds the step's role and is not barred; the work is still picked in the dialog)
# 1.40: a workflow's ``trigger.offer_by_guard`` (a record's page offers the start only where its ``start_guard`` would let this person start it: for a condition held in a file, which ``where`` cannot read), a gate's ``why_words`` (what the comment of an outcome in ``say_why`` is for, when it is not why), and a lifecycle ``edit_by``'s ``work`` (step ids: whoever open work of one of them on the record was given to, or took, edits it too)
# 1.41: an overlay setting of kind ``url`` (an https address, checked when it is proposed), and a public outside service's declared ``forms`` (``submit_form``: a search page's own form posted back, its answer as bytes)
# 1.42: a record type's ``one_file`` (it and its kinds hold one file)
# 1.43: a record type's ``comment_by`` (who comments in its file while it is locked)
# 1.44: groups and access as lists of groups: ``groups`` and ``members[].groups`` (a role is a group of its id), ``schemes``
# and a type's and field's ``scheme`` (an access class is a scheme of its id; a kind may name its own), an organization's
# ``access`` (a scheme's view, create, edit, delete and move lists, a workflow's start and exit lists, the organization's
# policy_owner, member_admin and break_glass lists), and the one checker ``Hub.allowed``; ``role:`` and ``data_class:``
# tuples are ``group:`` and ``scheme:`` ones; the core base type ``Group`` (a group's record: name, what it is for, only
# people, only agents, no longer defined; a group's ``agents_only`` is the other side of ``people_only``: a person is refused it), and the type ``UserGroup`` under it that Nova keeps, one record for each group; the older keys (``roles``, ``data_classes``, ``grants``, ``role_words``, ``members[].roles``, a type's or field's ``data_class``, ``trigger.starters``, a work's ``role``) are refused at load, who takes a state's work is the groups that take the exits out of it (an exit with no list uses the Move list of the record type's scheme), and Settings has no role or access class proposals
# 1.45: an overlay may name no people: a member of an overlay may say ``"sponsor": "first-owner"`` (an agent or service made with the organization's first owner as its sponsor, when that person is made), and the first owner (``NOVA_TAPAS_OWNER``'s first visit, or ``nova init --owner``) also holds the organization's ``owner`` relation
# 1.46: under ``strict``, a top-level key no field declares that the record already held, unchanged, still saves (a new or changed one is refused): a type may drop a field and its records keep what they held
# 1.53: no demo picker: Tapas mode has no ``/pick`` page and no one acts as another person, a signature there asks for no passphrase, ``nova member set-passphrase`` and ``nova selfcheck --fresh`` are gone, the self-check only reads, and an upgrade drops the ``demo_picks`` collection
# 1.54: an own action (a new kind of definition, ``action``, under the same change control as a Python block: a person proposes it, a different policy owner approves it, and what is signed names its code and the writes it declares); the record fields it reads and sets, the types it creates and whether it comments are declared and checked when it is proposed
# 1.55: every action declares its parameters: the core's in ``CORE_ACTION_PARAMS``, a module's or connector's in a literal ``ACTION_PARAMS`` table in its pack.py (the parameters of its own ``ACTIONS`` only), and a workflow that gives an action a parameter it does not have, leaves out one it needs, or writes a literal of the wrong type is refused when it is written (a value with ``{{...}}`` passes, an action that declares none is not checked); ``own`` is reserved for the actions people write in the web (no module, connector or overlay takes the name, and no ``ACTIONS`` key starts with ``own.``)
# 1.56: ``Hub.history_rows(viewer, ref)``: a record's history as rows (date, actor, kind, change, initial and end value, group), as the viewer may read it, for the History tab, its export and the API; ``record_history`` now leaves out the draft versions of a revision from a reader with no part in it (the History fold, the API and MCP too)
# 1.57: the organization setting ``blank_kinds`` (the kinds of blank file an organization offers to start a document from: a list of extensions Nova can make; when unset it follows ``office_format``, which now names only what exports are made as)
# 1.58: a workflow step may name an own action in force (``own.<id>``): it runs in the sandbox at the version its run started with, returns ``set``, ``create``, ``comment`` and ``output`` (a closed set of keys, each checked against what the action declared), and Nova applies them as the automation inside the step's savepoint; Python blocks and own actions run with their limits where the host gives no OS boundary (Tapas), and the self-check reports which
# 1.59: a module's pack.py may bring four more tables (``nova/hooks.py``): ``ROUTES`` (an address it answers: a prefix with an access of its own, a pass-through prefix that may take a websocket, or a segment under a record; any may also be served on the extra ``--route-host`` addresses), ``VIEWERS`` (how a kind of file, by extension, is shown, embedded, committed before a move in a record's page), ``SELFCHECKS`` (checks ``nova selfcheck`` runs) and ``ENV`` (``NOVA_`` variables listed in ``nova --help``); a prefix is none of the core's own nor a subject's path, a segment none of the reserved ones nor a part type's slug, and no two parts claim the same prefix, segment or extension; a segment under a record is asked only for a person who may read the record; no id starts with ``core.``; ``nova serve --route-host`` (its earlier name stayed as an alias until 1.104)
# 1.60: ``Hub.read_page(url, *, actor)``: one outside web page read as readable text through the web agents' checked fetch (https only, public addresses, redirects checked), with a fingerprint of its text, each read on the track as ``outside.called`` for the service ``page``; and ``nova.pagewatch`` (``readable_fingerprint``, ``diff``).
# 1.61: a record type's ``offered_in`` (a condition over the root owner of a place: the type is offered by a "+" or New only in the places whose root owner it holds for; it offers, it does not refuse)
# 1.62: a provider (a module's ``PROVIDERS`` function) may say its answer is new at each visit of a step, the next piece of a loop, with a function attribute ``per_visit = True``; a step's context view then lists those keys under ``per_visit``, and the model's prompt keeps what stays the same between visits first (``models.Prompt.held``), which Anthropic's cache reuses
# 1.63: a step that names ``sources`` gives its agent a third tool, ``sources_list`` (the documents the person the step is for and the agent may both read: key, title, folder, type, length in words; optional ``folder`` and ``page``), ``sources_read`` takes an optional ``count`` of passages (as many as fit 20,000 characters, and the answer says which parts it gave), ``sources_search`` takes an optional ``in`` (a folder or one document, by the key the list gave), and the step's view says how many documents there are (``sources.documents``); a listed document is not a document read
# 1.64: an agent profile's ``answer_sources`` (sources in a step's form: ``record:``, ``files:``, ``tree:``, ``type:``, each may end ``@in_use``): besides the record it was asked on, what an agent answering a mention may search and read with ``mention_search`` and ``mention_read``, each passage still read only as the agent AND the person who asked may; proposed and approved like the rest of a profile, taking a source away is a reduction
# 1.65: the mention an agent is given (``context``) says ``follow_up`` when a person's reply in a thread it is in gave it (not an @ to it); in the thread, each of its own earlier replies is marked ``yours``, the replies are the latest 20 within 12000 characters (the first comment always), and ``left_out`` counts those not given; ``mention_search`` answers also say ``searched`` (documents looked in), ``found`` (passages) and ``withheld`` (files kept from its model), counts only.
# 1.66: ``Engine.sources_shown(run, step_id)``: the documents the agent working a step was shown a passage of in the visit (a copy of what the hub kept; ``{doc, ref, key, number, title}``), for a script or guard that holds what an agent cites to what it was shown
# 1.67: a workflow step's ``scratch`` (``true``, or ``{"expected": n}``, for a plain skill task an agent does): the agent is given three tools, ``scratch_write`` (a section, a part of it and its words), ``scratch_read`` and ``scratch_list``, over a scratchpad kept with the work item in the database (``scratch``, ``nova/scratch.py``), so a run that starts again finds the sections already written; limits on a part, a section, the sections of an item, its characters in all and its writes; every text given back is framed as an agent's words written after reading outside words; the step's view (``context``) says ``scratch``: the tools, the sections written (names and sizes) and how many of those expected; people who may see the item read it, read only (``GET /api/items/<id>/scratch``, the record page's Scratchpad); each write is ``agent.scratch`` on the track by section, part and size, never the words
# 1.68: ``agent.sources`` on the track also keeps, for each passage a search shows (at most 10, ``hits``) or a read shows (``read``), ``{doc, ref, version, n, where}`` and, for a file, ``blob`` (its full SHA-256): the version of the record read at that call, the passage number and its place (a page and headings, at most 200 characters); still never a passage's text
# 1.69: words Nova wrote may name records by key apart from the words (``nova/keylinks.py``): a field spec's ``help_links`` and ``Hub.update_record``'s ``comment_links`` (kept on the version, given to the history as a row's ``note_links``) are ``[{"at": offset, "key": "DOC-12"}]``, kept only where the words hold that whole key; the web page links each key for a reader who may open the record and leaves it as text for anyone else, and a key that appears in the words without being listed is never linked
# 1.70: ``pptx`` (a PowerPoint presentation) is a kind of blank file (the office editor's ``BLANK_KINDS``) an organization may list in its ``blank_kinds`` setting, made by the editor's ``blank_document("pptx")``; an organization on the Word default (no stored setting) is offered Word, Excel and PowerPoint (PowerPoint in place of the OpenDocument presentation, as #120 S2 says), and nothing stored is changed; ``odp`` is named "Presentation (OpenDocument)"; ``ppt`` has its MIME type
# 1.71: a workflow step's ``in_parts`` (``{"over", "key", "notes", "calls", "prompts", "chars", "max"}``, for a plain skill task an agent does, with no ``for_each``; it gives the step the scratchpad too): the agent works through the list the step reads one element at a time, each in its own conversation with its own budgets (reading calls, prompts, characters given, elements at most), each element given whole up to its own limit with a cut text marked, the notes its scratchpad section still lacks asked for again up to ``prompts`` prompts and then the element listed as not assessed with why, elements past ``max`` the same, a section written in full by an earlier run not worked again, the web's and the documents' call counts fresh for each element (the hub gives at most ``max`` + 2 fresh counts in a visit, so a step's reading is bounded by (``max`` + 2) times one element's, and refuses an element number outside 1 to ``max``), and one last prompt that reads every section; ``POST /api/items/<id>/parts`` and ``Engine.parts``, ``agent.parts`` on the track (numbers and a reason word, never a key or text)
# 1.72: advanced search (``nova/query.py``): ``Hub.search_records`` takes a list of record types (the readable ones worked out before the page is cut), ``Hub.count_records`` takes a query's words, condition and joins, and the record store's ``search`` and ``count`` take ``joins`` and ``max_ms`` (``TooCostly`` past it); no change to the schemas.
# 1.73: a record's journey tells what an agent looked up (``retrievals`` on a work line, ``nova/retrievals.py``): each call of a step's sources (``agent.sources``) and of the web (``agent.internet``), the documents as they were in the version read (key, title then, version, place, a link to that version) and, for a call written before versions were kept, the version at the call time and no place; a document the viewer may not read is counted and never named, and then the query is not shown; an outside page is its query or address and the date, with no version; never for a run withheld from the viewer
# 1.74: a ``.potx`` is a template type (the office editor's ``TEMPLATE_TYPES``: the editor is asked about the ``.pptx`` it makes, never about the template), like ``.dotx`` and ``.xltx``; nothing stored is changed.
# 1.75: an agent's answer to a comment inside an office file goes into the session people have open (the office editor's ``reply``): the seat sends it as a reply under the comment (``.uno:ReplyComment``), made by Nova from the answer's words and never a step of a model's plan, and saves it as the agent's comments-only version (``commit(..., reply=True)``). The authority is the comment writer's right to comment (``may_reply``), so a document in review takes a reply. ``reply_in_file`` answers ``{"where": "live"}`` then; when the seat cannot, the reply is held in ``office_replies`` with ``seat`` saying why (the record page says it). No stored data changes.
# 1.76: a workbook's text, as a model reads it (``nova/filetext.py``), names its cells: each sheet's rows start with a line of column letters (``   | A | B``) and each row with its own 1-based number (``3 | Rate | 120``); empty rows are still left out, hidden sheets still unread, so a number never shifts. Indexed text of workbooks changes; see AGENTS.md
# 1.77: ``ModelGateway.text_room(spec, used_chars)``: the characters of a file's text a model's window still holds; ``filetext.text_of`` takes ``max_chars`` (default ``MAX_TEXT``; None cuts nothing), ``max_pages`` (default ``MAX_PAGES``; None reads every page) and ``page_breaks`` (a form feed between a PDF's pages). The defaults read as before; nothing stored is changed.
# 1.78: a record page that frames an office file redraws its cards, tabs and file head lines when a save changes the file, without touching the frame: it asks ``GET /records/<type>/<id>/files-stamp`` (an ETag of the record's attachment values, 304 while unchanged). Nothing stored is changed.
# 1.79: a record type's ``dropped_notes`` (notes it no longer has: signatures leave out what a record still holds there, and a kind's narrowing of one adds no field); ``Hub.update_record(wrote=...)`` keeps what a write put where on its ``record.updated`` event; a step's ``fields_from`` may be ``provider:<name>.<key>``, read each time the form is shown; a form field spec's ``group`` folds it with the others of its group, and a ``hidden`` one is sent back unseen. Nothing stored is changed.
# 1.80: Nova writes new comments into a closed office file (what reads and writes a file's comments, document control's since 1.104): ``docx_comments`` (the comment parts of a Word file; the caller marks each place in the document), ``add_cell_notes`` (Excel's classic notes on cells) with ``noted_cells``, ``rewrite`` and ``clean``. ``add_reply`` answers as before. Nothing stored is changed.
# 1.81: the office editor's ``fill_blank``: an agent asked in a comment fills one fill-in field of a Word file in its open session, by its tag, only when it holds exactly the mark its caller names (the title and a drop-down's choices are the caller's too); track changes are off for that moment and put back, the fields are read again and anything else than the value asked is taken back; it saves as the agent's version and is on the track as a step of the seat's (``op`` ``fill_blank``). ``filetext.docx_outside_controls`` names the fields of a Word file's headers, footers and footnotes, which are not filled (a file with one in a header or footer is not filled at all: the editor crashes listing its fields). An agent's seat whose edit is over may still release its own lock (``UNLOCK``). A live reply's seat (1.75) saves with what people have typed and not saved when the comment's writer may edit the draft: that version is no longer comments only. For every agent's seat (reply, ``fill_blank``, ``edit``) the people who have the document open to edit are authors of the saved version, beside the agent, only when it holds changes that are not the seat's own (unsaved when the seat read the session, or typed since); and a mention in a comment a person had not saved, which the seat's save carries, is sent on that save, never one the agent wrote. ``filetext.xlsx_entered`` reads what was entered in each cell. Nothing stored is changed.
# 1.82: the organization's overlay is kept in its database (``overlay_files``, ``nova/overlay_store.py``): ``organization.installed`` and ``upgraded`` name the files digest (``files``) and folder name put into force, and a database that had none keeps a copy at open (``organization.files_kept``). Nova unpacks that copy under its state directory and runs it; the folder it came from may change or be gone. ``nova overlay review [<folder>]`` keeps the reviewed files, ``upgrade`` puts them into force, ``nova overlay export <folder>`` writes the copy in force. Trust is as before: the unpacked files are held to the signed digests, and the stored bytes to the files digest.
# 1.83: an own action's Check (and so a proposal) refuses code that reads a field of the record or sets a field, creates a type or writes a comment it did not declare, naming the line (``actions.undeclared_access``); the workflow editor's action list offers own actions in force, with their declared parameters; see AGENTS.md
# 1.84: a step's guard may start a problem with ``nova.fields.ONCE`` ("once: "): to be fixed if possible. An agent's answer is refused for it once on a take of the item, in words without the mark, and its next answer is taken with it (the unmarked problems refuse as before), for the step's own action to deal with; a person's, a model's acting for a person and a workflow's own answer are never refused for it. Nova knows the agent was told from ``item.answer_refused`` on the track (``Engine._to_refuse``).
# 1.85: no demo: ``nova init --demo`` and ``nova module install --demo`` are gone, and so are ``Hub.install(..., demo=)``, ``Hub.as_of`` (use ``clock.back_dated``), ``Hub.is_demo``, a module's or connector's ``demo(hub)`` and ``DEMO_REPLACES``, and an overlay's ``scripts/demo.py``; the ``demo`` flag is no longer written to ``organization.installed`` (an older track keeps it)
# 1.86: an overlay's scripts may declare ``ACTION_PARAMS`` (action id -> its parameters, field specs, ``[]`` for none) as a literal table, read from the bytes that are hashed and never run (``overlay_scripts.declared_params``), so the editor draws a typed form for the overlay's own actions and a workflow's step is checked against them as against a module's; it names only an action the scripts give, a table not written out is refused; nothing stored is changed
# 1.87: ``Engine.skill_of(run, step)``, the skill behind a step at the version its run started with, for module and overlay code (it was the private ``_skill``); nothing stored is changed
# 1.88: a workflow in force that names an action, data provider or start guard nothing loaded gives (a module or an overlay's code stopped offering it) is said, naming the workflow, the step and the name: when a command opens the hub, in ``nova overlay status`` and to policy owners on the Modules page; nothing is switched off and nothing stored is changed
# 1.89: record types, workflows and views may be proposed together (``Hub.propose_together``, ``Hub.approve_together``): each is still a version of its own definition, and they share a ``together`` id on ``type_versions``, ``workflow_versions`` and ``view_versions`` and in ``data.together`` of their events; one approval signs an event for each, whose ``signed.together`` names them all; approving one alone is refused, and declining or withdrawing one closes all
# 1.90: a step's scratchpad is an agent's own (``scratch.own``): of what the item's scratchpad holds, an agent lists, reads, counts and replaces only the parts it wrote or that were written at the step it is on, never what another agent kept at another step; people still see all of it, and nothing stored is changed; an agent is told of a run only the steps whose work it may take and those its own steps list whole in ``context`` (``Viewer.step_visible``), so another step's answer, an automation's parameters and what they left on the work item (``Engine.item_given``) are not given to it by the run, the track, the queue or the item; a step that names ``internet`` counts, in the one sentence that asks who could take it, the groups the organization's files put a web agent in as well as those one is in now, so an organization with two web agents makes them one at a time (who may take it is unchanged); a step that names ``internet`` may say ``internet_optional`` (true): while the server's internet access is off an agent does it without the web and is told so, where a step without it waits for a person as before (``web_access.waits_for_web``, ``without_web``), and its draft's ``outside`` mark says ``without``; the newest ``MAX_SEEN`` addresses a step's results named are kept (the oldest were, so a late search's pages were refused), and an element of ``in_parts`` starts with none but those its own text and the rest of what the step is given name; ``in_parts.web_chars`` (whole number, 24000, 1000 to 200000) is the characters of web results one element may read, counted and held by the hub as a step's are; a person's Note reaches an agent with internet access only from a step its own names in ``context`` (whole or by a field) or whose work it may take (``Viewer.web_note_given``); ``Engine.web_opened(run, step_id)`` gives the pages an agent read with success in the step's visit (``{url, final, title}``), and the addresses an outside MCP server's successful results named (``via``); ``in_parts.settle`` (one of the ``notes``; may be left out) names the note that holds an element's research list (``nova/settle.py``): while a question on it is open and the element has prompts left the agent is asked to carry on, and what is still open then is told as open (``parts:open``, and ``open``, a number, on ``agent.parts``); an agent finds nothing of another step on the web's own pages either (the inbox, the board, an item's page, the work on a record): ``Engine.inbox`` and ``queue`` give an agent its items as ``item_given`` does; past-due work passed up to a group (``escalate_to``) is taken by a person of that group also where the work's own group is ``agents_only``; anyone else is refused it as before, and nobody joins the group by it; ``internet.search`` with provider ``searxng`` may leave ``url`` out: the server's ``NOVA_SEARCH_URL`` is asked then, read when it is used and never pinned; an organization's own ``url`` stands over it, and with neither there is no ``web_search``; a model off the premises may be in two ``models.hosted`` entries for different agents, each with its own ``files``; twice for one agent is refused as before; a web search that finds nothing while a search engine did not answer (SearXNG's ``unresponsive_engines``) is a failed call, and one that finds something names the engines that did not; the calls of a reading step are given to its model reply by reply, so a provider's cache reads the earlier rounds back; the conversation of an element of a step in parts is fitted to its model's window, the oldest results left out first, each saying so
# 1.91: a lifecycle of a first state and ``gone`` ones alone (``RecordType.only_aside``: a record that goes through no stages, only put aside) draws no workflow strip and no status; its move is a button of the record's page and of its row in a tree, each shown only to who may make it now; lists, searches and counts leave out the records put aside unless they ask about the state (``Hub.search_records(aside=True)``), and a signature covers the same with its first state as with none; a record filed before its type had a lifecycle is offered the moves of its first state (``RecordType.state_of``); a place put aside takes nothing new; putting a record aside is the Delete list's by every way of writing it (it was asked only of the move on the page); whoever puts aside what a package held when it was signed counts among who wrote it (``Hub.package_writers``); a package read back as it was signed has each record where it was kept then, also one moved after its last version (``Hub.package_as_signed``: a move makes no version); nothing stored is changed
# 1.92: agents are given Frames, the organization's own context from a Frames registry the installer names (``NOVA_FRAMES_URL``, ``NOVA_FRAMES_TOKEN`` or ``NOVA_FRAMES_TOKEN_FILE``; without them nothing is offered; ``nova/frames.py``, ``nova/agent_frames.py``): each at a fixed version a second policy owner approved, from the copy Nova keeps (``frame_copies``, new), for every agent (the ``agent_frames`` setting, a ``frames`` policy change) and for one (``frames`` in its profile); a work item keeps which it was claimed with (``items.frames_given``) and ``item.claimed`` names them; a step's view has them as ``frames``, outside ``context``; the clock looks at the registry once an hour (``core.frames`` in ``tick_last``) and says a newer version once (``frames.newer``), which changes nothing; no overlay names one, and none of the registry's variables may be another server's ``auth_env``
# 1.93: a workflow's state may name its ``phase`` (the same words on each state of it): a record's page draws the phases in place of the states, and what is behind the record from its own history (``Hub.states_been``, ``states.way_taken``), no longer from the shortest way there (#91).
# 1.94: an overlay's ``hand_over`` (definitions of its own that a module it requires brings now: the upgrade installs the module, renames and hands them over, and the organization keeps its records and its work: nova/handover.py) and a module's ``needs_groups`` (the groups it names, which the organization defines); a record type's ``instead_of`` (``{"<workflow of a type above it>": "<workflow of its own>"}``): for its records and those of the types under it, the first is started by nothing (an event, a schedule, another workflow's step, a person) and the second runs in its place, on the same event of the type; until the second is in force the first goes on, and a run under way finishes (``Hub.runs_instead``)
# 1.95: any record can be deleted, by whoever is on its scheme's Delete list, saying why, and none is erased (``Hub.delete_record``, ``nova/deletion.py``): a type with a ``gone`` state makes that move, any other record is marked (``meta.deleted``), leaves every list, search, tree, count and export, and opens by its link; ``Hub.restore_record`` puts it back (an organization owner or a policy owner); a move into a ``gone`` state is for the Delete list alone, not the Move list too, and asks for a reason; a query sees the ones a lifecycle put aside only when it names that state; a move's ``only_by`` may say ``escalation`` (the organization's escalation group); ``DELETE /api/records/<Type>/<id>``, ``POST .../restore`` and the ``delete_<type>`` tools; ``record.deleted`` and ``record.restored`` are on the track (#231, #126). No stored data changes.
# 1.96: history says who acted: a row's ``actor`` has ``via`` (``seq``, ``id``, ``name``: the member's own act that set an automation going, however many automated steps lie between) and ``members`` (everyone the row names, by any of whom the actor filter finds it), what a move set its workflow writing is in the move's group, the CSV's Actor says it in the tab's words (``history.actor_line``), and ``Hub._record_changes``' ``unread_classes`` is a list of scheme ids (#90); a file saved again under its name is a row of its own that says which version it is and that only comments changed (``saved``), a step's agent whose plan was refused says the reason in the record's thread, the event of an edit that stopped has the steps applied before the stop, an agent's seat that saved nothing no longer leaves its lock on the file (``_seat_gone``), and what a person typed before leaving that seat in the file is saved as theirs, or kept as a refused save when the agent's unfinished change is in it (``left`` on ``office_drafts``, ``_left_behind``) (#193); a step whose exits are taken by ``everyone`` alone is offered in every person's inbox and taken by any person who may otherwise act on the record, never by an agent (``Hub.everyone_alone_takes``); a move into it asks for a named person; work a step gives one person (``assign_to``, ``for_each``) stays theirs (#193, #73); a document in a work line's ``retrievals`` says whether the step's answer cites it (``cited``, read from the track), and ``retrievals`` has the calls to an outside MCP server's tools (``outside_tool``), ``span`` for a read of several passages, and in ``outside`` ``read``, ``start``, ``server`` and ``tool``; an ``agent.internet`` event of a page that held nothing to read has ``read`` false; the finished work's ``outside`` mark has ``read`` and ``without`` (#88); what a person writes in a thread while an agent answers it is not taken as answered: the mention keeps the newest reply it was given (``seen``, new and optional on ``mentions``), and what came after it is asked again; what a mentioned agent reads first is asked in a prompt of its own (``MENTION_READING``; ``reply_system`` and ``reply_prompt`` take ``system``); ``models.clean_reply_body`` cuts an answer's envelope lines out of its words (#77); the mention an agent is given for a comment written inside an office file has the comment's ``thread`` as the file holds it now (``Mentions.file_thread``: the first comment and the replies, its own marked ``yours``, a web agent's ``outside`` and framed so, the latest 20 within 12,000 characters, ``left_out`` the rest; none when the file's words stay on the premises), read, as the file's text is, from the copy people have open when the editor has saved it since the last version, except for a member given only the revision in force; ``follow_up`` for a reply there that names nobody; ``comments_in`` gives a workbook's cell or a deck's slide as ``passage``; an answer that can never go into the file is on the record's page at once; a search that matched nothing no longer takes the file's text from the agent, and a mention's search says ``late`` while documents are still being read (#75, #74); every approval the organization's owner may make alone goes through one check, which also refuses a model acting for them, and a change of groups is approved by a person only; what waits also lists switch-offs and requests to connect to an MCP server; ``Hub.approved_alone`` lists the signed approvals once each with their version and ``Hub.versions_approved_alone`` marks them in tables of versions; ``Track.list`` takes ``subject=``, and a member's History is read by them, member admins and policy owners (#121); the record type editor shows an unsaved change as its form, its preview or its text; the workflow editor offers to propose both when the record type does not name the workflow, and ``/api/workflows/check`` answers ``unnamed``; a type's impact says when its records follow another workflow and that the old one's open work stops (#448); ``Hub.read_page`` says why an answer was not read, ``internet.fetch`` marks a PDF of more than 50 pages truncated and reads a page that names a charset for no text as UTF-8, and ``Hub.update_record(tell=False)`` is a write followers are not told of (#162); the editor's page says that an @ in a file's comments tells no one, for each kind whose comments Nova does not read (``reads``); a file its viewer does not frame has that viewer's buttons, and an earlier revision its read-only link; the editor's ``blank_words`` names a blank kind inside a sentence; the self-check asks the editor for .pptx too (#120); a record's move dialog shows what the step it does warns of (its ``warn``), above the form, as the step's own dialog does (#78); advanced search has its page (``/search/advanced``) with export, completion and a form that writes the query, the MCP tool ``query_records`` (the read call ``query`` for a web agent) and the organization's setting ``search_seconds``; ``Hub.search_records`` and ``Hub.count_records`` take ``as_seen``; a list sorted by status goes by the state in force; in a query a key needs no quotes, a choice is found by its label, a value that does not fit its field is an error, and a deleted record is left out, one its lifecycle put aside being found only by a condition that names that state (#93). No stored data changes.
# 1.97: where a gateway signs people in (Tapas), whoever is let through to Nova is a member from their first visit, in no group (``Hub.join_from_sign_in``, ``member.joined``), and their name and email follow their sign-in (``Hub.follow_sign_in``, ``member.details_changed``; not a member a seed's load linked); an organization that would rather an admin admits each one sets ``ask_to_join`` (Settings > Organization), off unless set, also in an organization upgraded to this; nobody joins before there is an owner, nor by an MCP call; a person is not added by hand there (#516).
# 1.98: an input of a start form that may hold the value of a field kept in a scheme of its own (its default reads the field, the record's change fills it, or ``new_record`` or a step writes it there: ``visibility.input_classes``) is kept as the field is: the run's input (whoever typed it still sees it), work given it (taken only by who may read the scheme) and what an automation given it says; a work item at no step is read as its own words, no longer an error; nothing stored is changed.
# 1.99: where a gateway signs people in, the groups a person is in there give them groups here, by one list (``organization.sign_in_groups``: ``{"<group there>": ["<group here>"]}``; an overlay may bring it, Settings > Groups from signing in proposes the organization's own, a second policy owner approves: ``policy_changes`` kind ``sign_in``); read at every visit (``Hub.follow_sign_in_groups``; ``sign_in`` on a member: what they are in there and which groups here came that way), never taking what was given by hand nor the last policy owner; a model's token only takes away (#516).
# 1.100: one sign-in on a cluster: with ``NOVA_AUTH=gateway`` Nova takes the sign-in of a cluster's gateway, which signs people in with Keycloak and passes their access token on (``nova/integrations/gateway.py``): checked at every request against the realm's keys, the issuer and the gateway's own client; it is a page's sign-in, never an API caller's, and opens no MCP server; passphrases, ``/login`` and ``/setup`` are off; a signature's ``through`` is ``{"how": "gateway", "name", "issuer", "client"}``; joining, asking first and the groups from signing in are as behind Tapas (1.97, 1.99); ``NOVA_GATEWAY_OWNER`` names a fresh install's first owner; the chart's ``gatewaySignIn``. Off unless set (#516).
# 1.101: a seed's owner may be a member of their own (``nova seed load --new-owner``, ``NOVA_SEED_NEW_OWNER``; ``nova/seed_owner.py``): the seed's people are switched off and keep their names on what they did, their open work, the records they keep and their agents go to the owner, every sign-in the seed carried is ended, and ``member.owner_at_seed`` says all of it; who came in by themselves stays as they were; a seed that has the owner as a member of their own already is loaded as it is; the installer may cancel a run, and ``Engine.release_claims_of`` gives one person's own work to whoever is named for it (#516).
# 1.102: a module's pack.py may bring one more table (``nova/hooks.py``): ``EDITING``, who edits office files here (the session host kept as ``hub.editor``, an agent's edit and which file it is about, the comments in a file and a reply to one, the kinds of blank file and the page a new one opens at); one part of an organization registers one, a second is refused at install; without one the ``agent_edit`` action and the ``edit_file`` tool are not offered, an edit is refused in words, and the blank kinds setting is not shown; the office editor, still the core's here, is the built-in entry, so nothing changes for an organization (#30).
# 1.103: the modules' files are kept in the database (``module_files``) and the hub runs the copy put into force: ``module.installed`` and ``module.upgraded`` name ``files`` (the files digest), ``module.files_kept`` says a copy was kept for a database that had none; a version that comes with Nova waits for its review and upgrade while the one in force runs; ``Hub.offered_module(mid)`` says what there is to put in force, ``Hub.module_as_in_force(mid)`` reads the one that is, ``packmod.load(modules_at=)`` reads an overlay over them; ``OLDEST_MODULE``: the oldest ``requires_core`` a module in force may say and still run; an overlay that needs a newer module than the one in force is not upgraded to; a seed's copies of modules are dropped as it is loaded; a module's module.json may say ``libraries``, the names Python imports that Nova's image must have (``["h5py"]``); a module can be one signed file, ``<id>-<version>.nova-module`` (``nova/module_package.py``, ``nova module build`` and ``nova module check``), taken only from a publisher in ``nova/publishers.json`` or in the file ``NOVA_MODULE_PUBLISHERS`` names, and refused where a library it names is missing (#526).
# 1.104: the office editor is the document control module's, no longer the core's (its ``lib/``, registered through the tables of ``nova/hooks.py`` as any module's): the core has no entry of its own in ``ROUTES``, ``VIEWERS``, ``EDITING`` or ``SELFCHECKS``, and in ``ENV`` only the converter's setting, so an organization that has no module with such an entry, or whose module's new version is not approved yet, offers an office file to download and edits none, said in words; ``office`` is no reserved segment any more, and the editor's prefixes are none of the core's (a module may claim them), and a part type made on the web may not take as its slug a segment a module answers under a record (``hooks.segments``); the editor page's script is at the module's own address, no longer under ``/static/``; ``hub.office_commit`` is gone (a move asks the ``commit`` of each viewer, since 1.59); ``nova serve --route-host`` has no second name any more. Settings, words and the editor's other addresses are as they were. No stored data changes (#30).
# 1.105: a seed runs the modules it carries (before, their copies were dropped as it was loaded: 1.103): the copy in force of each is let in when the seed is pinned, a publisher this Nova trusts signed exactly these files (``package`` on ``module_files``, ``module_package.read_kept``), or they are the files that come with this Nova; any other is dropped, and a seed that cannot do without one is refused before anything is written; ``seed.loaded`` names the ``copies`` and what let each in; ``nova seed check`` says it for each module (#526).
# 1.106: a policy owner adds a module to a running Nova as a signed file (the Modules page, ``nova module add``): it is kept and waits (``module.added``, ``module.dropped``; ``Hub.waiting_package``), comes before what came with Nova (``Hub.offered_module``, origin "package"), and is reviewed and put in force as any version; its signature is checked again until then; ``module.installed`` and ``module.upgraded`` of one name its ``publisher`` and ``package``; its ``module_files`` document carries ``package`` (manifest, signature, sha256); a module whose ``libraries`` this Nova lacks is not run, installed or upgraded, and says which (#526).
# 1.107: work inside one state (#535). A task's answer may be kept by a script in its state (``save``), before the way out is taken. A task may be done as sub-tasks (``subtasks``: the provider that lists what is left, as titles): each is an item of its own under the run's, one after the other, planned, in progress, done or failed (``Engine.subtasks``), kept by ``save`` in one go with reading what is left. A run's step keeps ``about``, ``over`` and ``planned``, and a round of ``runs.laps`` that is a sub-task says which work it was (``answer``). A state's work may be done in order (``in_order``), people's work and scripts mixed: ``follows`` on a step is what it comes after in its state, and who does each piece is a list of its own in ``access`` (``exits``, by the piece's id). An agent that reads outside words may have its ``save`` say ``unread = true`` in place of the one automation of its edge, under the same rule.
# 1.108: a workflow may have any number of loops, one inside another or sharing states (#535): going back starts only the work of the state gone back to (``came`` on its step), and later work when the record arrives there again (``spent``: the ways in it took before). Back from a stop inside a status to that status goes round in the same run (``within`` on the move's step), where the run used to end with nobody's work open.
# 1.109: the way out of a state done in order may say where the record lands (a diversion with no action), when a script of the state comes last, also after an agent's work from outside words (#535). A record in a state only the start's automations send it to is drawn on its way from there on.
# 1.110: a workflow about a record may be started with none, by its schedule or by hand, and make it as its first act (``start.makes``, #535): the run has no record until that automation has answered. ``Hub.carry_exit_lists`` carries a workflow's Start list too (``":start"``).
# 1.111: an edge's automation may refuse the answer that took the edge, in its own words (``refuses``, #535): nothing of the answer is kept or signed, and the work stays open. A new version of a workflow with a way out that leads back to the state it leaves is refused; one in force since before still runs.
# 1.112: a task's list field may say ``lines_for`` (``<context entry>.<field>``, a list of names the step reads): its lines are ``<name> | <words>``, one for each name, and an agent on a local model is given a box for each, so that none is left out (#419). The step's view says which names under ``lines_for``.
# 1.113: a move that asks for nothing is made on the press or the drop, on the record's page and on a board, by hand or along a workflow's edge (``Hub.move_asks``, ``Engine.asks_first``; ``transition_screen`` says ``asks_first``, #562). A field a move ``requires`` and does not list in ``asks`` is asked for only while it is empty; a type's row for an edge's move may say ``confirm``; and a ``persons_only`` task that is its state's only work, with one way on, may have no fields.
# 1.114: an organization's first owner (``Hub.make_first_owner``) is in every group a person may be in as they are made (``Hub.groups_for_a_person``, which a loaded seed's new owner is given too), so they can make the first space (#561); before, only in those that approve changes and manage members. A module that finds its person by a group finds the owner in it too. An organization that has an owner is not changed. The page of a tree with nothing in it says who may make the first.
# 1.115: a view's table or list of records may say ``edit`` (#510): a value of a field that holds one plain value (``schema.in_place_fields``) is changed where the list shows it, by whoever may change it on the record's page, saved as an edit there is. ``Hub.edit_refusal``, ``Hub.field_refusal`` and ``Hub.change_by_refusal`` say beforehand why someone may not.
# 1.116: an MCP call names people and records plainly (#510): wherever a tool takes a record, its key or its name does as well as its id or ``Type/id``, and a person goes by name (or ``me``), among those the page's picker offers for the field (``naming.people_offered``). Two that fit are both given back (``isError``, ``error: "which"``, ``matches``) and nothing is written; one the caller may not see is answered as a name nobody has. The tools' input schemas say so and no longer hold the ``Type/id`` pattern; a service's calls are read as before.
# 1.117: several changes in one MCP call (#510): ``change_several`` on every server with a tool that makes, changes or moves a record (one on ``all``, for every server's), for a person and a model acting for one, never an agent or a service. All are saved, in one transaction, or none; every one refused says why (``changes``), and ``$1`` is the record change 1 made. Each is on the track as a call of its own, caused by the whole.
NAMESPACE = "ca.nova.core"

# a base field's type, as Avro (datetimes and dates are ISO text: a booking keeps its local time as written)
_AVRO = {"string": "string", "text": "string", "markdown": "string", "number": "double", "boolean": "boolean", "member": "string",
         "reference": "string", "choice": "string", "date": "string", "datetime": "string", "decimal": "string"}
# a decimal travels as its exact text ("1234.50", ``ph.scale`` places), never as a double that could round it
_LOGICAL = {"date": "iso-date", "datetime": "iso-datetime", "member": "member-id", "reference": "type-slash-id",
            "decimal": "decimal-text"}


def major(version: str) -> str:
    return str(version).split(".", 1)[0]


def check_requires(pack_name: str, wanted: str | None) -> None:
    """A pack written for another major version of the contract is refused (an absent ``requires_core`` is 1)."""
    if wanted is None or str(wanted).strip() == "":
        return
    if not re.fullmatch(r"\d+(\.\d+)?", str(wanted).strip()):
        raise ValueError(f"{pack_name}: requires_core = {wanted!r} is not a contract version (e.g. \"1\" or \"1.0\")")
    if major(wanted) != major(CORE_CONTRACT):
        raise ValueError(f"{pack_name} was written for the core's data contract {wanted}; this core keeps "
                         f"{CORE_CONTRACT}: upgrade the pack (or the core) so they agree")
    if "." in str(wanted) and tuple(map(int, str(wanted).split("."))) > tuple(map(int, CORE_CONTRACT.split("."))):
        raise ValueError(f"{pack_name} needs the core's data contract {wanted}; this core keeps {CORE_CONTRACT}")


# The oldest ``requires_core`` a module put into force may say and still be run by this core. An organization runs the copy of
# a module it keeps (``nova/module_store.py``), so its code may be much older than the core it meets, where a module read
# from Nova's own folder never was. Nothing is refused yet. Raise it when the core takes away something such a module's
# code or definitions use (a function of the hub or the engine, a key of a definition) and does not keep it working: to
# the contract version from which modules could do without it. Then the modules Nova ships must say at least this
# (``tests/test_module_kept.py`` holds them to it), and an organization that runs an older one is told to upgrade it.
OLDEST_MODULE = "1.0"


class TooOldToRun(ValueError):
    """A module in force that was written for a core older than this one still runs (``OLDEST_MODULE``)."""


def _at_least(version: str) -> tuple[int, int]:
    big, _, small = str(version).strip().partition(".")
    return int(big), int(small or 0)


def check_still_runs(name: str, wanted: str | None) -> None:
    """Refuse a module whose ``requires_core`` (absent: 1) is older than what this core still runs."""
    if _at_least(str(wanted or "").strip() or "1") < _at_least(OLDEST_MODULE):
        raise TooOldToRun(f"{name} was written for the core's data contract {str(wanted or '').strip() or '1'}, and this core "
                          f"({CORE_CONTRACT}) runs modules written for {OLDEST_MODULE} or later: a newer version of it has to "
                          f"be put in force")


def _field(bf: dict) -> dict:
    t: object = {"type": _AVRO.get(bf["type"], "string")}
    if bf["type"] in _LOGICAL:
        t["logicalType"] = _LOGICAL[bf["type"]]
    if bf["type"] == "decimal":
        t["ph.scale"] = bf["scale"]
    if bf["type"] == "table":  # its rows, each a record of its columns
        t = {"type": "array", "items": {"type": "record", "name": f"{bf['name']}_row",
                                        "fields": [_field(c) for c in bf["columns"]]}}
    if bf["type"] == "reference" and bf.get("target"):
        t["ph.targets"] = list(bf["target"])
    if bf.get("list"):
        t = {"type": "array", "items": t}
        out = {"name": bf["name"], "type": t, "default": []}
    elif bf.get("required"):
        out = {"name": bf["name"], "type": t}
    else:
        out = {"name": bf["name"], "type": ["null", t], "default": None}
    if bf.get("label"):
        out["doc"] = bf["label"] + (f": {bf['help']}" if bf.get("help") else "")
    return out


def avro(rt: schema.RecordType) -> dict:
    """A base type as an Avro record schema."""
    out = {"type": "record", "name": rt.id, "namespace": NAMESPACE, "fields": [_field(bf) for bf in rt.fields],
           "ph.contract": CORE_CONTRACT}
    if rt.summary:
        out["doc"] = rt.summary
    return out


def pack_type(rt: schema.RecordType) -> dict:
    """A pack's type, as the contract sees it: what it extends (a core base type, or another of the pack's types,
    with the core base at the root of its chain as ``core``), which of its own fields hold each base field, and
    whether it is abstract (no records of its own). The record schema of its own fields is the pack's affair; this
    is what the core relies on."""
    mapping = {}
    for name, m in rt.base_map.items():
        mapping[name] = {"when": m["when"]} if "when" in m else {"fields": list(m["fields"])}
    direct = rt.extends in schema.bases()
    out = {"type": rt.id, "extends": f"{NAMESPACE}.{rt.extends}" if direct else rt.extends}
    if not direct and rt.base:
        out["core"] = f"{NAMESPACE}.{rt.base}"
    out["base"] = mapping
    if rt.abstract:
        out["abstract"] = True
    return out


def export(types=None) -> dict:
    """The contract: every base type, and (given a pack's record types) how each one that extends a base holds it."""
    out = {"protocol": "NovaCore", "namespace": NAMESPACE, "version": CORE_CONTRACT,
           "types": [avro(b) for k, b in sorted(schema.bases().items())
                     if k != schema.ROOT]}  # Record has no fields: every type is under it, so it is implicit
    if types:
        out["extensions"] = [pack_type(rt) for rt in sorted(types, key=lambda r: r.id) if rt.extends]
    return out


def _is(value, t) -> bool:
    if isinstance(t, list):
        return any(_is(value, x) for x in t)
    if t == "null":
        return value is None
    if isinstance(t, dict):
        if t["type"] == "array":
            return isinstance(value, list) and all(_is(v, t["items"]) for v in value)
        if t["type"] == "record":
            return isinstance(value, dict) and all(
                _is(value.get(f["name"]), f["type"]) for f in t["fields"]) and set(value) <= {f["name"] for f in t["fields"]}
        lt = t.get("logicalType")
        if lt == "decimal-text":  # exact text, or the Decimal a record holds
            v = decimals.text(value) if isinstance(value, decimals.Decimal) else value
            return isinstance(v, str) and bool(re.fullmatch(r"-?\d+(\.\d+)?", v)) and \
                (len(v.partition(".")[2]) == t.get("ph.scale", len(v.partition(".")[2])))
        if not _is(value, t["type"]):
            return False
        try:
            if lt == "iso-date":
                date.fromisoformat(value)
            elif lt == "iso-datetime":
                datetime.fromisoformat(value)
        except ValueError:
            return False
        if lt == "type-slash-id" and not re.fullmatch(r"[A-Za-z][\w]*/[\w.-]+", value):
            return False
        return True
    return {"string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool),
            "double": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)}[t](value)


def conforms(base: str, value: dict) -> list[str]:
    """What is wrong with ``value`` (a record projected onto ``base``) against the base's schema; [] when it fits.
    A field the record type leaves out of its ``[base]`` (``false``) is absent, which an optional field allows."""
    sch = avro(schema.bases()[base])
    bad = []
    for f in sch["fields"]:
        if f["name"] not in value:
            if "default" not in f:
                bad.append(f"{f['name']}: required, absent")
            continue
        if not _is(value[f["name"]], f["type"]):
            bad.append(f"{f['name']}: {json.dumps(value[f['name']], default=decimals.jsonable)[:60]} is not {json.dumps(f['type'], default=decimals.jsonable)[:80]}")
    extra = set(value) - {f["name"] for f in sch["fields"]}
    bad += [f"{n}: not a field of {base}" for n in sorted(extra)]
    return bad
